"""K12-KGraph 理科知识图谱清洗、对齐、防环与幂等融合导入脚本。

职责：
1. 只读读取 K12-KGraph/subject_specific_KG 下的 math.json / physics.json /
   chemistry.json / biology.json（绝不修改源目录）。
2. 默认仅导入 Concept / Skill / Experiment（严禁导入 Exercise 避免污染知识点图谱；
   Book / Chapter / Section 仅在 --include-structure 参数下导入）。
3. 节点对齐合并与幂等写入：
   - Concept 优先按 (subject, grade_level, normalized_name) 匹配已存在概念节点，
     命中则不新建重复节点，仅合并更新 source_ref；
   - 未命中的 Concept 与 Skill / Experiment（及可选结构节点）作为新节点插入，
     code 前缀 `k12kg_` + 清洗后原 id（严格 <= 64 字符）。
4. 边映射与严格 DAG 防环：
   - prerequisites_for -> PREREQUISITE（与库中已有 PREREQUISITE 边合并后执行 DFS 防环）
   - relates_to -> RELATED
   - is_a -> IS_A
   - verifies -> VERIFIES
   - leads_to -> LEADS_TO
   - appears_in / is_part_of -> 仅 --include-structure 时映射为 PART_OF
   - tests_concept / tests_skill -> 跳过
   - 剔除悬空边、自环边、重复边。

用法示例：
  python scripts/import_k12_kgraph.py --dry-run
  python scripts/import_k12_kgraph.py --database-url "postgresql+asyncpg://..."
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
import uuid
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

# 允许从仓库根目录直接执行
_REPO_ROOT = Path(__file__).resolve().parents[1]
_API_ROOT = _REPO_ROOT / "apps" / "api"
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from sqlalchemy import inspect, select, text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine  # noqa: E402

from app.db.models import KnowledgeEdge, KnowledgeNode  # noqa: E402

SOURCE_FILES = ("math.json", "physics.json", "chemistry.json", "biology.json")
ALLOWED_SUBJECTS = {"math", "physics", "chemistry", "biology"}

DEFAULT_SOURCE_DIR = Path(r"d:\Gemini\StarPlus-data\k12-kgraph\K12-KGraph\subject_specific_KG")

CORE_LABEL_MAP: dict[str, tuple[str, int]] = {
    "Concept": ("concept", 3),
    "Skill": ("skill", 4),
    "Experiment": ("experiment", 4),
}

STRUCTURE_LABEL_MAP: dict[str, tuple[str, int]] = {
    "Book": ("book", 1),
    "Chapter": ("chapter", 1),
    "Section": ("section", 2),
}

EDGE_TYPE_MAP: dict[str, tuple[str, float]] = {
    "prerequisites_for": ("PREREQUISITE", 1.0),
    "relates_to": ("RELATED", 0.6),
    "is_a": ("IS_A", 0.9),
    "verifies": ("VERIFIES", 0.9),
    "leads_to": ("LEADS_TO", 0.8),
}

STRUCTURE_EDGE_MAP: dict[str, tuple[str, float]] = {
    "appears_in": ("PART_OF", 0.7),
    "is_part_of": ("PART_OF", 0.7),
}

SKIPPED_EDGE_TYPES = {"tests_concept", "tests_skill"}

PUBLISHER_MAP = {
    "rjb": "人教版",
    "bsdb": "北师大版",
    "sjb": "苏教版",
    "hjb": "沪教版",
    "hk": "沪科版",
    "zjb": "浙教版",
    "lk": "鲁科版",
    "xj": "湘教版",
}

_CN_NUM = {
    "1": "一",
    "2": "二",
    "3": "三",
    "4": "四",
    "5": "五",
    "6": "六",
    "7": "七",
    "8": "八",
    "9": "九",
    "10": "十",
}

_ID_PREFIX_RE = re.compile(r"^([a-z]+)_([a-z0-9]+)_([a-z0-9]+)(?:_|$)", re.IGNORECASE)
_CODE_CLEAN_RE = re.compile(r"[^A-Za-z0-9_-]+")
_MULTI_UNDERSCORE_RE = re.compile(r"_+")
_PUNCT_TRANS = str.maketrans(
    {
        "（": "(",
        "）": ")",
        "，": ",",
        "。": ".",
        "；": ";",
        "：": ":",
        "、": ",",
        "　": "",
    }
)


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    s = str(value).replace("\r\n", "\n").replace("\r", "\n").strip()
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s


def normalize_name(name: str) -> str:
    """用于跨数据源概念对齐的规范化名称键。"""
    s = _clean_text(name).lower().translate(_PUNCT_TRANS)
    s = re.sub(r"[\s\u3000]+", "", s)
    return s


def make_node_code(raw_id: str) -> str:
    """生成全局唯一且严格 <= 64 字符的 KnowledgeNode.code（前缀 k12kg_）。"""
    cleaned = _CODE_CLEAN_RE.sub("_", _clean_text(raw_id))
    cleaned = _MULTI_UNDERSCORE_RE.sub("_", cleaned).strip("_")
    if not cleaned:
        cleaned = hashlib.sha1(str(raw_id).encode("utf-8")).hexdigest()[:12]
    code = f"k12kg_{cleaned}"
    if len(code) <= 64:
        return code
    digest = hashlib.sha1(raw_id.encode("utf-8")).hexdigest()[:8]
    return f"{code[:55].rstrip('_')}_{digest}"


def parse_node_prefix(
    raw_id: str,
    fallback_subject: str,
) -> tuple[str, str, str] | None:
    """从 K12-KGraph 节点 id 解析 (subject, grade_level, grade_detail)。

    返回 None 表示无法识别年级前缀或非 K12 学科。
    grade_detail 严格 <= 32 字符。
    """
    m = _ID_PREFIX_RE.match(_clean_text(raw_id))
    if not m:
        return None
    subj_raw, grade_raw, pub_raw = m.group(1).lower(), m.group(2).lower(), m.group(3).lower()
    subject = subj_raw if subj_raw in ALLOWED_SUBJECTS else fallback_subject
    if subject not in ALLOWED_SUBJECTS:
        return None

    pub_label = PUBLISHER_MAP.get(pub_raw, pub_raw.upper())

    grade_level: str | None = None
    grade_label: str | None = None

    m_num = re.fullmatch(r"(\d+)([ab]?)", grade_raw)
    if m_num:
        g_num = int(m_num.group(1))
        sem = m_num.group(2)
        sem_cn = "上" if sem == "a" else ("下" if sem == "b" else "")
        if 1 <= g_num <= 6:
            grade_level = "primary"
        elif 7 <= g_num <= 9:
            grade_level = "junior_high"
        elif 10 <= g_num <= 12:
            grade_level = "high_school"
        if grade_level:
            grade_label = f"{g_num}年级{sem_cn}"
    else:
        m_xz = re.fullmatch(r"xzxbx(\d+)", grade_raw)
        m_bx = re.fullmatch(r"bx(\d+)", grade_raw)
        if m_xz:
            idx = m_xz.group(1)
            grade_level = "high_school"
            grade_label = f"选择性必修{_CN_NUM.get(idx, idx)}"
        elif m_bx:
            idx = m_bx.group(1)
            grade_level = "high_school"
            grade_label = f"必修{_CN_NUM.get(idx, idx)}"

    if not grade_level or not grade_label:
        return None

    grade_detail = f"{grade_label} · {pub_label}"[:32]
    return subject, grade_level, grade_detail


def _clean_str_list(val: Any, *, max_items: int = 20) -> list[str]:
    if not val:
        return []
    items = val if isinstance(val, list) else [val]
    out: list[str] = []
    seen: set[str] = set()
    for it in items:
        s = _clean_text(it)
        if s and s not in seen:
            seen.add(s)
            out.append(s)
            if len(out) >= max_items:
                break
    return out


def build_source_ref(raw_id: str, node_type: str, props: dict[str, Any] | None) -> dict[str, Any]:
    """按节点类型提取规范化 source_ref 字段。"""
    p = props if isinstance(props, dict) else {}
    ref: dict[str, Any] = {
        "sources": ["k12-kgraph"],
        "kgraph_ids": [raw_id],
    }

    if node_type == "concept":
        for key in ("definition", "importance", "unit", "formula"):
            s = _clean_text(p.get(key))
            if s:
                ref[key] = s
        for list_key in ("examples", "aliases"):
            lst = _clean_str_list(p.get(list_key))
            if lst:
                ref[list_key] = lst
    elif node_type == "skill":
        desc = _clean_text(p.get("description"))
        if desc:
            ref["description"] = desc
    elif node_type == "experiment":
        instruments = _clean_str_list(p.get("instrument"))
        if instruments:
            ref["instrument"] = instruments
        if p.get("is_student") is not None:
            ref["is_student"] = bool(int(p["is_student"])) if str(p["is_student"]).isdigit() else bool(p["is_student"])
        for key in ("process", "phenomena", "conclusion"):
            s = _clean_text(p.get(key))
            if s:
                ref[key] = s
    else:
        for key in ("subject", "grade", "publisher"):
            s = _clean_text(p.get(key))
            if s:
                ref[key] = s

    return ref


def merge_source_ref(existing: dict[str, Any] | None, incoming: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """幂等合并两个 source_ref 字典，返回 (merged, changed)。"""
    base: dict[str, Any] = {}
    if isinstance(existing, dict):
        for k, v in existing.items():
            base[k] = list(v) if isinstance(v, list) else (dict(v) if isinstance(v, dict) else v)

    changed = False
    list_keys = {"sources", "kgraph_ids", "examples", "aliases", "instrument"}

    for key, val in incoming.items():
        if val is None or val == "" or val == []:
            continue
        if key in list_keys and isinstance(val, list):
            cur = base.get(key)
            cur_list = list(cur) if isinstance(cur, list) else ([] if cur is None else [cur])
            cur_set = set(cur_list)
            added = False
            for item in val:
                if item not in cur_set:
                    cur_list.append(item)
                    cur_set.add(item)
                    added = True
            if added or key not in base:
                base[key] = cur_list
                changed = True
        else:
            cur_val = base.get(key)
            if cur_val is None or cur_val == "" or cur_val == []:
                base[key] = val
                changed = True

    return base, changed


def _has_path(adj: dict[uuid.UUID, set[uuid.UUID]], start: uuid.UUID, goal: uuid.UUID) -> bool:
    """检查有向图 adj 中是否存在从 start 到 goal 的路径（DFS 防环）。"""
    if start == goal:
        return True
    visited: set[uuid.UUID] = set()
    stack = [start]
    while stack:
        curr = stack.pop()
        if curr == goal:
            return True
        if curr in visited:
            continue
        visited.add(curr)
        for nxt in adj.get(curr, ()):
            if nxt not in visited:
                stack.append(nxt)
    return False


async def _load_existing_graph_readonly(
    engine: AsyncEngine,
) -> tuple[list[dict[str, Any]], set[tuple[uuid.UUID, uuid.UUID, str]], bool, bool]:
    """只读加载数据库中已有节点与边（兼容迁移前尚未加列的表结构）。

    返回: (nodes_list, existing_edges_set, has_node_type_col, has_source_ref_col)
    """
    async with engine.connect() as conn:
        def _inspect_schema(sync_conn: Any) -> tuple[bool, set[str]]:
            insp = inspect(sync_conn)
            tables = set(insp.get_table_names())
            if "knowledge_nodes" not in tables:
                return False, set()
            cols = {c["name"] for c in insp.get_columns("knowledge_nodes")}
            return True, cols

        has_nodes_table, node_cols = await conn.run_sync(_inspect_schema)
        if not has_nodes_table:
            return [], set(), False, False

        has_node_type = "node_type" in node_cols
        has_source_ref = "source_ref" in node_cols

        select_cols = ["id", "code", "name", "subject", "grade_level", "grade_detail"]
        if has_node_type:
            select_cols.append("node_type")
        if has_source_ref:
            select_cols.append("source_ref")

        node_rows = (await conn.execute(text(f"SELECT {', '.join(select_cols)} FROM knowledge_nodes"))).mappings().all()
        existing_nodes: list[dict[str, Any]] = []
        for r in node_rows:
            nid = r["id"]
            if not isinstance(nid, uuid.UUID):
                nid = uuid.UUID(str(nid))
            raw_ref = r["source_ref"] if has_source_ref else None
            if isinstance(raw_ref, str):
                try:
                    raw_ref = json.loads(raw_ref)
                except json.JSONDecodeError:
                    raw_ref = {}
            existing_nodes.append(
                {
                    "id": nid,
                    "code": str(r["code"]),
                    "name": str(r["name"]),
                    "subject": str(r["subject"]),
                    "grade_level": str(r["grade_level"]),
                    "grade_detail": r["grade_detail"],
                    "node_type": str(r["node_type"]) if has_node_type and r["node_type"] else "concept",
                    "source_ref": raw_ref if isinstance(raw_ref, dict) else {},
                }
            )

        def _has_edges_table(sync_conn: Any) -> bool:
            return "knowledge_edges" in inspect(sync_conn).get_table_names()

        existing_edges: set[tuple[uuid.UUID, uuid.UUID, str]] = set()
        if await conn.run_sync(_has_edges_table):
            edge_rows = (
                await conn.execute(text("SELECT source_id, target_id, relation_type FROM knowledge_edges"))
            ).all()
            for s_id, t_id, rtype in edge_rows:
                su = s_id if isinstance(s_id, uuid.UUID) else uuid.UUID(str(s_id))
                tu = t_id if isinstance(t_id, uuid.UUID) else uuid.UUID(str(t_id))
                existing_edges.add((su, tu, str(rtype)))

        return existing_nodes, existing_edges, has_node_type, has_source_ref


def _serialize_stats(stats: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in stats.items():
        if isinstance(v, Counter):
            out[k] = dict(v)
        elif isinstance(v, dict):
            out[k] = _serialize_stats(v)
        else:
            out[k] = v
    return out


async def run_import(
    source_dir: Path,
    database_url: str | None,
    *,
    dry_run: bool = False,
    include_structure: bool = False,
) -> dict[str, Any]:
    # 1. 只读解析 4 个学科 JSON
    raw_nodes_all: list[tuple[str, dict[str, Any]]] = []
    raw_edges_all: list[tuple[str, dict[str, Any]]] = []
    source_counts: dict[str, dict[str, int]] = {}

    for filename in SOURCE_FILES:
        fpath = source_dir / filename
        if not fpath.exists():
            raise FileNotFoundError(f"缺少源数据文件：{fpath}")
        fallback_subject = fpath.stem.lower()
        payload = json.loads(fpath.read_text(encoding="utf-8"))
        nodes = payload.get("nodes") or []
        edges = payload.get("edges") or []
        source_counts[filename] = {"nodes": len(nodes), "edges": len(edges)}
        for n in nodes:
            raw_nodes_all.append((fallback_subject, n))
        for e in edges:
            raw_edges_all.append((fallback_subject, e))

    stats: dict[str, Any] = {
        "dry_run": dry_run,
        "include_structure": include_structure,
        "source_dir": str(source_dir),
        "source_files": source_counts,
        "existing_db": {
            "connected": False,
            "has_node_type_col": False,
            "has_source_ref_col": False,
            "nodes": 0,
            "edges": 0,
            "prerequisite_edges": 0,
        },
        "filtered_out": Counter(),
        "aligned": Counter(),
        "deduped": Counter(),
        "inserted_nodes_by_type": Counter(),
        "inserted_nodes_by_subject": Counter(),
        "inserted_nodes_by_grade": Counter(),
        "inserted_edges_by_type": Counter(),
        "total_planned_new_nodes": 0,
        "total_planned_new_edges": 0,
        "total_updated_existing_nodes": 0,
    }

    # 2. 连接数据库（dry-run 下严格只读加载）
    existing_nodes: list[dict[str, Any]] = []
    existing_edges: set[tuple[uuid.UUID, uuid.UUID, str]] = set()
    engine: AsyncEngine | None = None

    if database_url:
        engine = create_async_engine(database_url, echo=False, future=True)
        existing_nodes, existing_edges, has_nt, has_sr = await _load_existing_graph_readonly(engine)
        stats["existing_db"] = {
            "connected": True,
            "has_node_type_col": has_nt,
            "has_source_ref_col": has_sr,
            "nodes": len(existing_nodes),
            "edges": len(existing_edges),
            "prerequisite_edges": sum(1 for _, _, rt in existing_edges if rt == "PREREQUISITE"),
        }
        if not dry_run and (not has_nt or not has_sr):
            await engine.dispose()
            raise RuntimeError(
                "目标数据库 knowledge_nodes 缺少 node_type 或 source_ref 列，请先执行 alembic upgrade head。"
            )
    elif not dry_run:
        raise ValueError("正式导入必须提供 --database-url 或设置 DATABASE_URL 环境变量。")

    # 3. 构建已有节点索引（优先非 k12kg_ 的既有概念节点，确保优先对齐原图谱）
    node_id_by_code: dict[str, uuid.UUID] = {}
    concept_id_by_key: dict[tuple[str, str, str], uuid.UUID] = {}
    existing_ref_by_id: dict[uuid.UUID, dict[str, Any]] = {}
    existing_code_by_id: dict[uuid.UUID, str] = {}

    # 非 k12kg_ 节点先写入索引，确保同名概念优先对齐到既有 cn-math-taxonomy 节点
    ordered_existing = sorted(existing_nodes, key=lambda x: (1 if x["code"].startswith("k12kg_") else 0, x["code"]))
    for row in ordered_existing:
        nid = row["id"]
        code = row["code"]
        node_id_by_code[code] = nid
        existing_code_by_id[nid] = code
        existing_ref_by_id[nid] = row["source_ref"]
        if row["node_type"] == "concept":
            ckey = (row["subject"], row["grade_level"], normalize_name(row["name"]))
            if ckey not in concept_id_by_key:
                concept_id_by_key[ckey] = nid

    # 4. 构建已有 PREREQUISITE 邻接表用于严格 DFS 防环
    prereq_adj: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for s_id, t_id, rtype in existing_edges:
        if rtype == "PREREQUISITE" and s_id != t_id:
            prereq_adj[s_id].add(t_id)

    # 5. 节点清洗、对齐与合并规划
    label_map: dict[str, tuple[str, int]] = dict(CORE_LABEL_MAP)
    if include_structure:
        label_map.update(STRUCTURE_LABEL_MAP)

    # raw_id -> target UUID
    raw_id_to_uuid: dict[str, uuid.UUID] = {}
    # 待插入新节点：uuid -> dict
    new_nodes: dict[uuid.UUID, dict[str, Any]] = {}
    # 待更新 source_ref 的已有节点：uuid -> merged_source_ref
    updated_existing_refs: dict[uuid.UUID, dict[str, Any]] = {}
    # 记录原始 ref 以检测真实变更
    working_existing_refs: dict[uuid.UUID, dict[str, Any]] = dict(existing_ref_by_id)
    # 防止同批次 code 碰撞
    used_codes: set[str] = set(node_id_by_code.keys())

    for fallback_subject, n in raw_nodes_all:
        raw_id = _clean_text(n.get("id"))
        raw_label = _clean_text(n.get("label") or n.get("type"))
        name = _clean_text(n.get("name"))

        if raw_label == "Exercise":
            stats["filtered_out"]["node_exercise_excluded"] += 1
            continue
        if raw_label in STRUCTURE_LABEL_MAP and not include_structure:
            stats["filtered_out"]["node_structure_excluded"] += 1
            continue
        if raw_label not in label_map:
            stats["filtered_out"][f"node_unknown_label:{raw_label or 'empty'}"] += 1
            continue
        if not raw_id or not name:
            stats["filtered_out"]["node_empty_id_or_name"] += 1
            continue

        parsed = parse_node_prefix(raw_id, fallback_subject)
        if not parsed:
            stats["filtered_out"]["node_unrecognized_prefix"] += 1
            continue
        subject, grade_level, grade_detail = parsed

        node_type, node_level = label_map[raw_label]
        code = make_node_code(raw_id)
        incoming_ref = build_source_ref(raw_id, node_type, n.get("properties"))

        # 5.1 已按 k12kg_ code 存在（重跑幂等或同批重复 ID）
        if code in node_id_by_code:
            target_id = node_id_by_code[code]
            raw_id_to_uuid[raw_id] = target_id
            if target_id in new_nodes:
                merged, _ = merge_source_ref(new_nodes[target_id]["source_ref"], incoming_ref)
                new_nodes[target_id]["source_ref"] = merged
                stats["deduped"]["node_duplicate_code_in_batch"] += 1
            else:
                merged, changed = merge_source_ref(working_existing_refs.get(target_id), incoming_ref)
                working_existing_refs[target_id] = merged
                if changed:
                    updated_existing_refs[target_id] = merged
                stats["aligned"]["node_matched_existing_code"] += 1
            continue

        # 5.2 Concept 按 (subject, grade_level, normalized_name) 对齐合并
        if node_type == "concept":
            ckey = (subject, grade_level, normalize_name(name))
            if ckey in concept_id_by_key:
                target_id = concept_id_by_key[ckey]
                raw_id_to_uuid[raw_id] = target_id
                if target_id in new_nodes:
                    merged, _ = merge_source_ref(new_nodes[target_id]["source_ref"], incoming_ref)
                    new_nodes[target_id]["source_ref"] = merged
                    stats["deduped"]["concept_merged_in_batch"] += 1
                else:
                    merged, changed = merge_source_ref(working_existing_refs.get(target_id), incoming_ref)
                    working_existing_refs[target_id] = merged
                    if changed:
                        updated_existing_refs[target_id] = merged
                    existing_code = existing_code_by_id.get(target_id, "")
                    if existing_code.startswith("k12kg_"):
                        stats["aligned"]["concept_matched_existing_k12kg"] += 1
                    else:
                        stats["aligned"]["concept_matched_existing_taxonomy"] += 1
                continue

        # 5.3 确保 code 全局唯一（防御截断冲突）
        final_code = code
        if final_code in used_codes:
            digest = hashlib.sha1(raw_id.encode("utf-8")).hexdigest()[:8]
            final_code = f"{code[:55].rstrip('_')}_{digest}"
            counter = 1
            while final_code in used_codes:
                suffix = f"_{counter}"
                final_code = f"{code[:64 - len(suffix)]}{suffix}"
                counter += 1

        new_id = uuid.uuid4()
        used_codes.add(final_code)
        node_id_by_code[final_code] = new_id
        raw_id_to_uuid[raw_id] = new_id
        if node_type == "concept":
            concept_id_by_key[(subject, grade_level, normalize_name(name))] = new_id

        new_nodes[new_id] = {
            "id": new_id,
            "code": final_code[:64],
            "name": name[:128],
            "subject": subject,
            "grade_level": grade_level,
            "grade_detail": grade_detail[:32],
            "node_type": node_type,
            "source_ref": incoming_ref,
            "node_level": node_level,
            "graph_version": 1,
        }
        stats["inserted_nodes_by_type"][node_type] += 1
        stats["inserted_nodes_by_subject"][subject] += 1
        stats["inserted_nodes_by_grade"][grade_level] += 1

    # 6. 边映射、清洗与严格 DAG 防环
    edge_map: dict[str, tuple[str, float]] = dict(EDGE_TYPE_MAP)
    if include_structure:
        edge_map.update(STRUCTURE_EDGE_MAP)

    seen_edges: set[tuple[uuid.UUID, uuid.UUID, str]] = set(existing_edges)
    new_edges: list[tuple[uuid.UUID, uuid.UUID, str, float]] = []

    for _, e in raw_edges_all:
        raw_rtype = _clean_text(e.get("type") or e.get("relation")).lower()
        if raw_rtype in SKIPPED_EDGE_TYPES:
            stats["filtered_out"][f"edge_skipped:{raw_rtype}"] += 1
            continue
        if raw_rtype in STRUCTURE_EDGE_MAP and not include_structure:
            stats["filtered_out"]["edge_structure_excluded"] += 1
            continue
        mapped = edge_map.get(raw_rtype)
        if not mapped:
            stats["filtered_out"][f"edge_unknown_type:{raw_rtype or 'empty'}"] += 1
            continue

        rel_type, weight = mapped
        raw_src = _clean_text(e.get("source"))
        raw_tgt = _clean_text(e.get("target"))
        src_id = raw_id_to_uuid.get(raw_src)
        tgt_id = raw_id_to_uuid.get(raw_tgt)
        if not src_id or not tgt_id:
            stats["filtered_out"]["edge_dangling_endpoint"] += 1
            continue
        if src_id == tgt_id:
            stats["filtered_out"]["edge_self_loop"] += 1
            continue

        ekey = (src_id, tgt_id, rel_type)
        if ekey in seen_edges:
            if ekey in existing_edges:
                stats["deduped"]["edge_existing_in_db"] += 1
            else:
                stats["deduped"]["edge_duplicate_in_batch"] += 1
            continue

        if rel_type == "PREREQUISITE":
            # 若存在 tgt -> ... -> src 路径，加入 src -> tgt 会成环，必须丢弃
            if _has_path(prereq_adj, tgt_id, src_id):
                stats["filtered_out"]["edge_cycle_prevented"] += 1
                continue
            prereq_adj[src_id].add(tgt_id)

        seen_edges.add(ekey)
        new_edges.append((src_id, tgt_id, rel_type, weight))
        stats["inserted_edges_by_type"][rel_type] += 1

    stats["total_planned_new_nodes"] = len(new_nodes)
    stats["total_planned_new_edges"] = len(new_edges)
    stats["total_updated_existing_nodes"] = len(updated_existing_refs)

    if dry_run:
        if engine is not None:
            await engine.dispose()
        return _serialize_stats(stats)

    # 7. 事务写入数据库（单事务保证一致性）
    assert engine is not None
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    batch_size = 500

    async with session_factory() as session:
        # 7.1 更新命中已有节点的 source_ref
        if updated_existing_refs:
            existing_ids = list(updated_existing_refs.keys())
            for i in range(0, len(existing_ids), batch_size):
                chunk_ids = existing_ids[i : i + batch_size]
                objs = (
                    await session.execute(select(KnowledgeNode).where(KnowledgeNode.id.in_(chunk_ids)))
                ).scalars().all()
                for obj in objs:
                    obj.source_ref = dict(updated_existing_refs[obj.id])
                await session.flush()

        # 7.2 批量插入新节点
        node_items = list(new_nodes.values())
        for i, item in enumerate(node_items, start=1):
            session.add(KnowledgeNode(**item))
            if i % batch_size == 0:
                await session.flush()
        await session.flush()

        # 7.3 批量插入新边
        for i, (src_id, tgt_id, rel_type, weight) in enumerate(new_edges, start=1):
            session.add(
                KnowledgeEdge(
                    source_id=src_id,
                    target_id=tgt_id,
                    relation_type=rel_type,
                    weight=weight,
                )
            )
            if i % batch_size == 0:
                await session.flush()

        await session.commit()

    await engine.dispose()
    return _serialize_stats(stats)


def _resolve_database_url(cli_url: str | None) -> str | None:
    if cli_url:
        return cli_url
    env_url = os.environ.get("DATABASE_URL")
    if env_url:
        return env_url
    try:
        from app.core.config import get_settings

        return get_settings().database_url
    except Exception:
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description="清洗、对齐、防环并幂等融合 K12-KGraph 到 StarPlus 1.0")
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=DEFAULT_SOURCE_DIR,
        help="K12-KGraph/subject_specific_KG 目录（只读）",
    )
    parser.add_argument(
        "--database-url",
        type=str,
        default=None,
        help="目标异步数据库连接串（默认读取 DATABASE_URL 环境变量或 app.core.config）",
    )
    parser.add_argument(
        "--include-structure",
        action="store_true",
        help="同时导入 Book/Chapter/Section 结构节点与 appears_in/is_part_of (PART_OF) 边",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="仅执行解析、只读库对齐与统计，不写入数据库",
    )
    args = parser.parse_args()

    db_url = _resolve_database_url(args.database_url)
    report = asyncio.run(
        run_import(
            args.source_dir,
            db_url,
            dry_run=args.dry_run,
            include_structure=args.include_structure,
        )
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
