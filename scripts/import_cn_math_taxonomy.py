"""cn-math-taxonomy 知识图谱、标准考点与公共题库清洗、筛选、去重与融合导入脚本。

职责：
1. 只读读取 cn-math-taxonomy/data/ 下的 topics.json、dependencies.json、questions.json（绝不修改源目录）。
2. 清洗与筛选：
   - 严格限定 K12（1~12 年级），剔除大学/扩展级（grade > 12 或非法年级）；
   - 保留 K12 核心学科（九科 + science，morality 归一至 politics），剔除非 K12 学科（ai_literacy / coding）；
   - 剔除 self 自评题、空题干/空答案/空解析、或依赖外部缺失图形（figure）的不可独立作答题；
   - 依赖边剔除悬空边、自环边、重复边，并对 PREREQUISITE 边执行 DFS 严格防环校验。
3. 去重与幂等融合：
   - 知识点/考点按 code 与 (subject, grade_level, normalized_name) 双重去重；
   - 题目按 SHA-256(subject | grade_level | normalized_stem_plain) 严格去重；
   - 幂等写入 knowledge_nodes、knowledge_edges、exam_points、exam_point_knowledge_map、
     questions、question_versions、question_exam_points 与 index_outbox。

用法示例：
  python scripts/import_cn_math_taxonomy.py \
      --source-dir "./data/cn-math-taxonomy" \
      --database-url "postgresql+asyncpg://starplus:starplus_dev_change_me@127.0.0.1:55436/starplus"
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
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

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.db.models import (  # noqa: E402
    Base,
    ExamPoint,
    ExamPointKnowledgeMap,
    IndexOutbox,
    KnowledgeEdge,
    KnowledgeNode,
    Question,
    QuestionExamPoint,
    QuestionVersion,
)

ALLOWED_SUBJECTS = {
    "math": "math",
    "chinese": "chinese",
    "english": "english",
    "physics": "physics",
    "chemistry": "chemistry",
    "biology": "biology",
    "history": "history",
    "geography": "geography",
    "politics": "politics",
    "morality": "politics",  # 道德与法治归一至政治/道法
    "science": "science",
}

DIFFICULTY_MAP = {
    "basic": 2,
    "standard": 3,
    "challenge": 4,
    "advanced": 5,
}

QTYPE_MAP = {
    "choice": "choice",
    "numeric": "calculation",
    "short": "general",
}


def _clean_text(text: Any) -> str:
    if text is None:
        return ""
    s = str(text).replace("\r\n", "\n").replace("\r", "\n").strip()
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s


def _normalize_key(text: str) -> str:
    """用于内容去重的规范化键（去空白、小写、统一常见全角标点）。"""
    s = _clean_text(text).lower()
    s = re.sub(r"[\s\u3000]+", "", s)
    return s


def _grade_to_level(grade: Any) -> tuple[str | None, int | None]:
    try:
        g = int(grade)
    except (TypeError, ValueError):
        return None, None
    if 1 <= g <= 6:
        return "primary", g
    if 7 <= g <= 9:
        return "junior_high", g
    if 10 <= g <= 12:
        return "high_school", g
    return None, None


def _format_question_stem(raw: dict[str, Any]) -> tuple[str, str]:
    prompt = _clean_text(raw.get("prompt"))
    choices = raw.get("choices")
    if isinstance(choices, list) and choices:
        lines = [prompt, ""]
        for c in choices:
            if not isinstance(c, dict):
                continue
            k = _clean_text(c.get("key"))
            t = _clean_text(c.get("text"))
            if k and t:
                lines.append(f"- **{k}.** {t}")
        stem_md = "\n".join(lines).strip()
        plain_choices = " ".join(
            f"{_clean_text(c.get('key'))}.{_clean_text(c.get('text'))}"
            for c in choices
            if isinstance(c, dict)
        )
        stem_plain = f"{prompt} {plain_choices}".strip()
        return stem_md, stem_plain
    return prompt, prompt


def _has_path(adj: dict[str, set[str]], start: str, goal: str) -> bool:
    """检查有向图 adj 中是否存在从 start 到 goal 的路径（用于 DAG 防环）。"""
    if start == goal:
        return True
    visited: set[str] = set()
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


async def run_fusion(
    source_dir: Path,
    database_url: str,
    *,
    dry_run: bool = False,
    syllabus_version: str = "cn-math-taxonomy-2026",
) -> dict[str, Any]:
    data_dir = source_dir / "data"
    topics_path = data_dir / "topics.json"
    deps_path = data_dir / "dependencies.json"
    questions_path = data_dir / "questions.json"

    for p in (topics_path, deps_path, questions_path):
        if not p.exists():
            raise FileNotFoundError(f"缺少源数据文件：{p}")

    raw_topics: list[dict[str, Any]] = json.loads(topics_path.read_text(encoding="utf-8"))
    raw_deps: list[dict[str, Any]] = json.loads(deps_path.read_text(encoding="utf-8"))
    raw_questions: list[dict[str, Any]] = json.loads(questions_path.read_text(encoding="utf-8"))
    aliases_path = data_dir / "id-aliases.json"
    raw_aliases: dict[str, Any] = {}
    if aliases_path.exists():
        alias_payload = json.loads(aliases_path.read_text(encoding="utf-8"))
        if isinstance(alias_payload, dict) and isinstance(alias_payload.get("aliases"), dict):
            raw_aliases = alias_payload["aliases"]

    stats: dict[str, Any] = {
        "source": {
            "topics": len(raw_topics),
            "dependencies": len(raw_deps),
            "questions": len(raw_questions),
        },
        "filtered_out": Counter(),
        "deduped": Counter(),
        "inserted": Counter(),
        "by_subject": Counter(),
        "by_grade": Counter(),
    }

    # ------------------------------------------------------------------
    # 阶段 1：清洗、筛选与去重 topics -> knowledge_nodes & exam_points
    #         同时记录去重重定向表 dup_redirect，避免丢失指向重复节点的边与题目
    # ------------------------------------------------------------------
    kept_topics: dict[str, dict[str, Any]] = {}
    name_to_canonical: dict[tuple[str, str, str], str] = {}
    dup_redirect: dict[str, str] = {}

    for t in raw_topics:
        tid = _clean_text(t.get("id"))
        name = _clean_text(t.get("name"))
        if not tid or not name:
            stats["filtered_out"]["topic_empty_id_or_name"] += 1
            continue

        raw_subj = _clean_text(t.get("subject") or "math").lower()
        subj = ALLOWED_SUBJECTS.get(raw_subj)
        if not subj:
            stats["filtered_out"][f"topic_non_k12_subject:{raw_subj}"] += 1
            continue

        grade_level, grade_num = _grade_to_level(t.get("grade"))
        if not grade_level or grade_num is None:
            stats["filtered_out"]["topic_non_k12_grade"] += 1
            continue

        if tid in kept_topics:
            stats["deduped"]["topic_duplicate_id"] += 1
            continue

        name_key = (subj, grade_level, _normalize_key(name))
        if name_key in name_to_canonical:
            dup_redirect[tid] = name_to_canonical[name_key]
            stats["deduped"]["topic_duplicate_name"] += 1
            continue
        name_to_canonical[name_key] = tid

        semester = _clean_text(t.get("semester"))
        chapter = _clean_text(t.get("chapter"))
        domain = _clean_text(t.get("domain"))
        desc = _clean_text(t.get("description"))
        criteria = [
            _clean_text(x)
            for x in (t.get("mastery_criteria") or [])
            if _clean_text(x)
        ]

        grade_detail = f"{grade_num}年级{semester}" + (f" · {chapter}" if chapter else "")
        grade_detail = grade_detail[:32]
        ep_code = f"EP-{tid.upper()}"[:64]

        # 从 domain / chapter / description 提炼辨析提示，保证字段充实且无空壳
        distinguish = " / ".join(p for p in (domain, chapter) if p)
        pitfalls: list[str] = []
        if len(criteria) >= 2:
            pitfalls.append(f"易忽略要求：{criteria[-1]}")

        kept_topics[tid] = {
            "tid": tid[:64],
            "ep_code": ep_code,
            "name": name[:128],
            "subject": subj,
            "grade_level": grade_level,
            "grade_detail": grade_detail,
            "definition_md": desc or f"{name}（{distinguish}）",
            "distinguish_hint": distinguish,
            "general_tips": criteria[:6],
            "common_pitfalls": pitfalls,
        }
        stats["by_subject"][subj] += 1
        stats["by_grade"][grade_level] += 1

    def _resolve_topic_ids(raw_tid: str) -> list[str]:
        """将原始 topicId 解析为规范 kept_topics ID 列表（支持去重重定向与 id-aliases 兼容）。"""
        if not raw_tid:
            return []
        if raw_tid in kept_topics:
            return [raw_tid]
        if raw_tid in dup_redirect:
            return [dup_redirect[raw_tid]]
        alias_entry = raw_aliases.get(raw_tid)
        if isinstance(alias_entry, dict):
            targets = []
            for t_id in alias_entry.get("targets") or []:
                c_id = dup_redirect.get(t_id, t_id)
                if c_id in kept_topics and c_id not in targets:
                    targets.append(c_id)
            return targets
        return []

    # ------------------------------------------------------------------
    # 阶段 2：清洗、筛选与严格 DAG 防环 dependencies -> knowledge_edges
    # ------------------------------------------------------------------
    kept_edges: list[tuple[str, str, str, float]] = []
    seen_edges: set[tuple[str, str, str]] = set()
    prereq_adj: dict[str, set[str]] = defaultdict(set)

    for d in raw_deps:
        # prerequisiteId -> topicId（先修指向后继）
        raw_src = _clean_text(d.get("prerequisiteId"))
        raw_tgt = _clean_text(d.get("topicId"))
        if not raw_src or not raw_tgt or raw_src == raw_tgt:
            stats["filtered_out"]["edge_self_or_empty"] += 1
            continue

        src_list = _resolve_topic_ids(raw_src)
        tgt_list = _resolve_topic_ids(raw_tgt)
        if not src_list or not tgt_list:
            stats["filtered_out"]["edge_dangling_endpoint"] += 1
            continue

        if raw_src in dup_redirect or raw_tgt in dup_redirect:
            stats["deduped"]["edge_redirected_from_duplicate_topic"] += 1

        strength = _clean_text(d.get("strength") or "hard").lower()
        rel_type = "PREREQUISITE" if strength == "hard" else "RELATED"
        weight = 1.0 if rel_type == "PREREQUISITE" else 0.6

        for src in src_list:
            for tgt in tgt_list:
                if src == tgt:
                    stats["filtered_out"]["edge_self_after_redirect"] += 1
                    continue

                key = (src, tgt, rel_type)
                if key in seen_edges:
                    stats["deduped"]["edge_duplicate"] += 1
                    continue

                if rel_type == "PREREQUISITE":
                    # 若存在 tgt -> ... -> src 路径，则加入 src -> tgt 会成环，必须剔除
                    if _has_path(prereq_adj, tgt, src):
                        stats["filtered_out"]["edge_cycle_prevented"] += 1
                        continue
                    prereq_adj[src].add(tgt)

                seen_edges.add(key)
                kept_edges.append((src, tgt, rel_type, weight))

    # ------------------------------------------------------------------
    # 阶段 3：清洗、筛选与内容指纹去重 questions -> questions & associations
    # ------------------------------------------------------------------
    kept_questions: list[dict[str, Any]] = []
    seen_qids: set[str] = set()
    seen_hashes: set[str] = set()

    for q in raw_questions:
        qid_raw = _clean_text(q.get("id"))
        raw_tid = _clean_text(q.get("topicId"))
        resolved_tids = _resolve_topic_ids(raw_tid)
        if not resolved_tids:
            stats["filtered_out"]["question_orphan_or_non_k12"] += 1
            continue
        tid = resolved_tids[0]
        if raw_tid in dup_redirect:
            stats["deduped"]["question_redirected_from_duplicate_topic"] += 1

        qtype_raw = _clean_text(q.get("type")).lower()
        if qtype_raw == "self":
            stats["filtered_out"]["question_self_eval"] += 1
            continue
        qtype = QTYPE_MAP.get(qtype_raw, "general")

        # 依赖外部未托管图形（figure）的题在纯文本题库中缺图，过滤保证每题可独立作答
        if q.get("figure"):
            stats["filtered_out"]["question_missing_external_figure"] += 1
            continue

        stem_md, stem_plain = _format_question_stem(q)
        answer_md = _clean_text(q.get("answer"))
        solution_md = _clean_text(q.get("explanation"))
        if not stem_md or len(stem_plain) < 4 or not answer_md or not solution_md:
            stats["filtered_out"]["question_incomplete_content"] += 1
            continue

        if qid_raw and qid_raw in seen_qids:
            stats["deduped"]["question_duplicate_id"] += 1
            continue

        topic_meta = kept_topics[tid]
        norm_key = f"{topic_meta['subject']}|{topic_meta['grade_level']}|{_normalize_key(stem_plain)}"
        content_hash = hashlib.sha256(norm_key.encode("utf-8")).hexdigest()
        if content_hash in seen_hashes:
            stats["deduped"]["question_duplicate_content"] += 1
            continue

        if qid_raw:
            seen_qids.add(qid_raw)
        seen_hashes.add(content_hash)

        diff = DIFFICULTY_MAP.get(_clean_text(q.get("difficulty")).lower(), 3)
        kept_questions.append(
            {
                "tid": tid,
                "subject": topic_meta["subject"],
                "grade_level": topic_meta["grade_level"],
                "grade_detail": topic_meta["grade_detail"],
                "question_type": qtype,
                "difficulty": diff,
                "stem_md": stem_md,
                "stem_plain": stem_plain,
                "answer_md": answer_md,
                "solution_md": solution_md,
                "content_hash": content_hash,
            }
        )

    if dry_run:
        stats["dry_run"] = True
        stats["ready_to_import"] = {
            "knowledge_nodes": len(kept_topics),
            "exam_points": len(kept_topics),
            "knowledge_edges": len(kept_edges),
            "questions": len(kept_questions),
        }
        return _serialize_stats(stats)

    # ------------------------------------------------------------------
    # 阶段 4：幂等批量写入目标数据库
    # ------------------------------------------------------------------
    engine = create_async_engine(database_url, echo=False, future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with session_factory() as session:
        # 4.1 查已有 knowledge_nodes
        existing_kn_rows = (await session.execute(select(KnowledgeNode.code, KnowledgeNode.id))).all()
        kn_id_by_code: dict[str, uuid.UUID] = {r[0]: r[1] for r in existing_kn_rows}

        for tid, item in kept_topics.items():
            if tid in kn_id_by_code:
                stats["deduped"]["db_existing_knowledge_node"] += 1
                continue
            kn = KnowledgeNode(
                id=uuid.uuid4(),
                code=item["tid"],
                name=item["name"],
                subject=item["subject"],
                grade_level=item["grade_level"],
                grade_detail=item["grade_detail"],
                node_level=3,
                graph_version=1,
            )
            session.add(kn)
            kn_id_by_code[tid] = kn.id
            stats["inserted"]["knowledge_nodes"] += 1
        await session.flush()

        # 4.2 查已有 exam_points
        existing_ep_rows = (
            await session.execute(
                select(ExamPoint.code, ExamPoint.id).where(ExamPoint.syllabus_version == syllabus_version)
            )
        ).all()
        ep_id_by_code: dict[str, uuid.UUID] = {r[0]: r[1] for r in existing_ep_rows}

        for tid, item in kept_topics.items():
            ep_code = item["ep_code"]
            if ep_code in ep_id_by_code:
                stats["deduped"]["db_existing_exam_point"] += 1
                continue
            ep = ExamPoint(
                id=uuid.uuid4(),
                code=ep_code,
                name=item["name"],
                subject=item["subject"],
                grade_level=item["grade_level"],
                syllabus_version=syllabus_version,
                definition_md=item["definition_md"],
                distinguish_hint=item["distinguish_hint"],
                common_pitfalls=item["common_pitfalls"],
                general_tips=item["general_tips"],
                content_version=1,
                status="published",
            )
            session.add(ep)
            ep_id_by_code[ep_code] = ep.id
            stats["inserted"]["exam_points"] += 1
            session.add(
                IndexOutbox(
                    entity_type="exam_point",
                    entity_id=ep.id,
                    entity_version=1,
                    op_type="upsert",
                    status="pending",
                )
            )
        await session.flush()

        # 4.3 考点 <-> 知识节点主映射
        existing_maps = set(
            (await session.execute(select(ExamPointKnowledgeMap.exam_point_id, ExamPointKnowledgeMap.knowledge_id))).all()
        )
        for tid, item in kept_topics.items():
            ep_id = ep_id_by_code[item["ep_code"]]
            kn_id = kn_id_by_code[tid]
            if (ep_id, kn_id) in existing_maps:
                continue
            session.add(
                ExamPointKnowledgeMap(
                    exam_point_id=ep_id,
                    knowledge_id=kn_id,
                    is_primary=True,
                )
            )
            stats["inserted"]["exam_point_knowledge_map"] += 1
        await session.flush()

        # 4.4 知识图谱边
        existing_edges = set(
            (
                await session.execute(
                    select(KnowledgeEdge.source_id, KnowledgeEdge.target_id, KnowledgeEdge.relation_type)
                )
            ).all()
        )
        for src_code, tgt_code, rel_type, weight in kept_edges:
            src_id = kn_id_by_code[src_code]
            tgt_id = kn_id_by_code[tgt_code]
            if (src_id, tgt_id, rel_type) in existing_edges:
                stats["deduped"]["db_existing_edge"] += 1
                continue
            session.add(
                KnowledgeEdge(
                    source_id=src_id,
                    target_id=tgt_id,
                    relation_type=rel_type,
                    weight=weight,
                )
            )
            existing_edges.add((src_id, tgt_id, rel_type))
            stats["inserted"]["knowledge_edges"] += 1
        await session.flush()

        # 4.5 公共题目 + 版本 + 考点关联 + 发件箱（按批次提交保持低内存）
        existing_hashes = set(
            r[0]
            for r in (await session.execute(select(Question.content_hash).where(Question.content_hash.is_not(None)))).all()
        )
        batch_size = 500
        for idx, q_item in enumerate(kept_questions):
            if q_item["content_hash"] in existing_hashes:
                stats["deduped"]["db_existing_question"] += 1
                continue
            qid = uuid.uuid4()
            ep_id = ep_id_by_code[kept_topics[q_item["tid"]]["ep_code"]]
            session.add(
                Question(
                    id=qid,
                    subject=q_item["subject"],
                    grade_level=q_item["grade_level"],
                    grade_detail=q_item["grade_detail"],
                    question_type=q_item["question_type"],
                    difficulty=q_item["difficulty"],
                    stem_md=q_item["stem_md"],
                    stem_plain=q_item["stem_plain"],
                    answer_md=q_item["answer_md"],
                    solution_md=q_item["solution_md"],
                    media_keys=[],
                    content_hash=q_item["content_hash"],
                    license_scope="open_taxonomy",
                    publish_status="published",
                    current_version=1,
                    vector_sync_status="pending",
                )
            )
            session.add(
                QuestionVersion(
                    question_id=qid,
                    version_no=1,
                    stem_md=q_item["stem_md"],
                    stem_plain=q_item["stem_plain"],
                    answer_md=q_item["answer_md"],
                    solution_md=q_item["solution_md"],
                    content_hash=q_item["content_hash"],
                    change_note="融合自 cn-math-taxonomy（经清洗/筛选/去重）",
                )
            )
            session.add(
                QuestionExamPoint(
                    question_id=qid,
                    question_ver=1,
                    exam_point_id=ep_id,
                    sort_order=1,
                    confidence=1.0,
                    tagged_by="human",
                )
            )
            session.add(
                IndexOutbox(
                    entity_type="question",
                    entity_id=qid,
                    entity_version=1,
                    op_type="upsert",
                    status="pending",
                )
            )
            existing_hashes.add(q_item["content_hash"])
            stats["inserted"]["questions"] += 1

            if (idx + 1) % batch_size == 0:
                await session.flush()

        await session.commit()

    await engine.dispose()
    return _serialize_stats(stats)


def _serialize_stats(stats: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in stats.items():
        if isinstance(v, Counter):
            out[k] = dict(v)
        else:
            out[k] = v
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="清洗、筛选、去重并融合 cn-math-taxonomy 到 StarPlus 1.0")
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=Path(r"D:\Gemini\IKM-1.0\zstp\cn-math-taxonomy"),
        help="cn-math-taxonomy 根目录（只读）",
    )
    parser.add_argument(
        "--database-url",
        type=str,
        default=None,
        help="目标异步数据库连接串（默认读取 STARPLUS_DATABASE_URL）",
    )
    parser.add_argument("--dry-run", action="store_true", help="仅执行清洗/筛选/去重统计，不写入数据库")
    args = parser.parse_args()

    from app.core.config import get_settings

    db_url = args.database_url or get_settings().database_url
    report = asyncio.run(run_fusion(args.source_dir, db_url, dry_run=args.dry_run))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
