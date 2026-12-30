"""K12-KGraph Schema 迁移与幂等融合导入脚本隔离单测（基于 SQLite）。"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

_REPO_ROOT = Path(__file__).resolve().parents[1]
_API_ROOT = _REPO_ROOT / "apps" / "api"
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.db.models import KnowledgeEdge, KnowledgeNode  # noqa: E402
from scripts.import_k12_kgraph import (  # noqa: E402
    make_node_code,
    merge_source_ref,
    normalize_name,
    parse_node_prefix,
    run_import,
)


def _alembic_cfg(sync_url: str) -> Config:
    cfg = Config(str(_API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_API_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", sync_url)
    return cfg


def test_parse_node_prefix_and_code_limits() -> None:
    assert parse_node_prefix("math_1a_rjb_cpt1", "math") == ("math", "primary", "1年级上 · 人教版")
    assert parse_node_prefix("math_6b_rjb_skl2", "math") == ("math", "primary", "6年级下 · 人教版")
    assert parse_node_prefix("physics_8a_rjb_exp1", "physics") == ("physics", "junior_high", "8年级上 · 人教版")
    assert parse_node_prefix("physics_9_rjb_cpt3", "physics") == ("physics", "junior_high", "9年级 · 人教版")
    assert parse_node_prefix("chemistry_9b_rjb_cpt1", "chemistry") == ("chemistry", "junior_high", "9年级下 · 人教版")
    assert parse_node_prefix("biology_bx1_rjb_cpt1", "biology") == ("biology", "high_school", "必修一 · 人教版")
    assert parse_node_prefix("math_xzxbx3_rjb_cpt1", "math") == ("math", "high_school", "选择性必修三 · 人教版")
    assert parse_node_prefix("invalid_node", "math") is None

    long_id = "chemistry_xzxbx3_rjb_" + "very_long_segment_" * 6
    code = make_node_code(long_id)
    assert code.startswith("k12kg_")
    assert len(code) <= 64
    assert code == make_node_code(long_id)
    assert code != make_node_code(long_id + "_diff")

    assert normalize_name(" 勾股定理（基本） ") == normalize_name("勾股定理(基本)")


def test_alembic_upgrade_constraints_and_downgrade(tmp_path: Path) -> None:
    db_file = tmp_path / "mig_test.db"
    sync_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _alembic_cfg(sync_url)

    # 先迁移到 0001 并插入一条历史节点
    command.upgrade(cfg, "20261220_0001")
    engine = create_engine(sync_url, future=True)
    old_id_1 = uuid.uuid4().hex
    old_id_2 = uuid.uuid4().hex
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO knowledge_nodes (id, code, name, subject, grade_level, grade_detail, node_level, graph_version) "
                "VALUES (:id1, 'old_1', '旧节点1', 'physics', 'junior_high', '8年级上', 3, 1), "
                "       (:id2, 'old_2', '旧节点2', 'physics', 'junior_high', '8年级上', 3, 1)"
            ),
            {"id1": old_id_1, "id2": old_id_2},
        )

    # 升级到 0002
    command.upgrade(cfg, "20261222_0002")
    insp = inspect(engine)
    cols = {c["name"] for c in insp.get_columns("knowledge_nodes")}
    assert "node_type" in cols
    assert "source_ref" in cols

    with engine.begin() as conn:
        row = conn.execute(
            text("SELECT node_type, source_ref FROM knowledge_nodes WHERE code = 'old_1'")
        ).mappings().one()
        assert row["node_type"] == "concept"
        assert json.loads(row["source_ref"]) == {}

        # 新边类型均允许写入
        for rtype in ("PREREQUISITE", "RELATED", "IS_A", "VERIFIES", "TESTS_SKILL", "PART_OF", "LEADS_TO"):
            conn.execute(
                text(
                    "INSERT INTO knowledge_edges (source_id, target_id, relation_type, weight) "
                    "VALUES (:s, :t, :r, 1.0)"
                ),
                {"s": old_id_1, "t": old_id_2, "r": rtype},
            )

    # 非法 node_type 与 relation_type 被检查约束拒绝
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO knowledge_nodes (id, code, name, subject, grade_level, node_type, source_ref, node_level, graph_version) "
                    "VALUES (:id, 'bad_nt', '非法类型', 'math', 'primary', 'exercise', '{}', 3, 1)"
                ),
                {"id": uuid.uuid4().hex},
            )

    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO knowledge_edges (source_id, target_id, relation_type, weight) "
                    "VALUES (:s, :t, 'INVALID_REL', 1.0)"
                ),
                {"s": old_id_1, "t": old_id_2},
            )

    # 清理扩展边后测试 downgrade -> upgrade
    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM knowledge_edges WHERE relation_type NOT IN ('PREREQUISITE', 'RELATED')")
        )
    command.downgrade(cfg, "20261220_0001")
    cols_after_down = {c["name"] for c in inspect(engine).get_columns("knowledge_nodes")}
    assert "node_type" not in cols_after_down
    assert "source_ref" not in cols_after_down

    command.upgrade(cfg, "20261222_0002")
    cols_after_reup = {c["name"] for c in inspect(engine).get_columns("knowledge_nodes")}
    assert "node_type" in cols_after_reup
    assert "source_ref" in cols_after_reup
    engine.dispose()


def _write_fixture_kgraph(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    math_data = {
        "nodes": [
            {
                "id": "math_7a_rjb_cpt1",
                "label": "Concept",
                "name": "有理数（基础）",
                "properties": {
                    "definition": "整数和分数统称为有理数。",
                    "importance": "核心",
                    "examples": ["1/2", "-3"],
                    "aliases": ["Rational number"],
                },
            },
            {
                "id": "math_7a_rjb_cpt2",
                "label": "Concept",
                "name": "绝对值",
                "properties": {"definition": "数轴上表示数a的点与原点的距离。"},
            },
            {
                "id": "math_7a_rjb_cpt3",
                "label": "Concept",
                "name": "相反数",
                "properties": {"definition": "只有符号不同的两个数互为相反数。"},
            },
            {
                "id": "math_7a_rjb_skl1",
                "label": "Skill",
                "name": "数轴比较大小",
                "properties": {"description": "利用数轴上的位置判断有理数大小。"},
            },
            {
                "id": "math_7a_rjb_exe1",
                "label": "Exercise",
                "name": "求-3的绝对值",
                "properties": {"stem": "求-3的绝对值", "answer": "3"},
            },
            {"id": "math_7a_rjb", "label": "Book", "name": "七年级上册", "properties": {"publisher": "人教版"}},
            {"id": "math_7a_rjb_ch1", "label": "Chapter", "name": "第一章 有理数"},
            {"id": "math_7a_rjb_ch1_s1", "label": "Section", "name": "1.1 正数和负数"},
        ],
        "edges": [
            # 库中预置了 相反数 -> 绝对值，因此 JSON 中 绝对值 -> 相反数 必须被 DFS 防环拦截！
            {"source": "math_7a_rjb_cpt2", "target": "math_7a_rjb_cpt3", "type": "prerequisites_for"},
            # 合法先修：有理数 -> 绝对值
            {"source": "math_7a_rjb_cpt1", "target": "math_7a_rjb_cpt2", "type": "prerequisites_for"},
            # 多跳成环：绝对值 -> 有理数（与 有理数 -> 绝对值 成环）
            {"source": "math_7a_rjb_cpt2", "target": "math_7a_rjb_cpt1", "type": "prerequisites_for"},
            # 合法关联与分类与演化
            {"source": "math_7a_rjb_cpt1", "target": "math_7a_rjb_cpt3", "type": "relates_to"},
            {"source": "math_7a_rjb_cpt3", "target": "math_7a_rjb_cpt1", "type": "is_a"},
            {"source": "math_7a_rjb_cpt1", "target": "math_7a_rjb_skl1", "type": "leads_to"},
            # 应跳过/过滤
            {"source": "math_7a_rjb_exe1", "target": "math_7a_rjb_cpt1", "type": "tests_concept"},
            {"source": "math_7a_rjb_exe1", "target": "math_7a_rjb_skl1", "type": "tests_skill"},
            {"source": "math_7a_rjb_cpt1", "target": "math_7a_rjb_ch1_s1", "type": "appears_in"},
            {"source": "math_7a_rjb_ch1_s1", "target": "math_7a_rjb_ch1", "type": "is_part_of"},
            {"source": "math_7a_rjb_cpt1", "target": "math_7a_rjb_cpt1", "type": "relates_to"},
            {"source": "math_7a_rjb_cpt1", "target": "nonexistent_node", "type": "relates_to"},
        ],
    }
    physics_data = {
        "nodes": [
            {
                "id": "physics_8a_rjb_cpt1",
                "label": "Concept",
                "name": "长度",
                "properties": {"definition": "物理量", "unit": "m"},
            },
            {
                "id": "physics_8a_rjb_exp1",
                "label": "Experiment",
                "name": "用刻度尺测量长度",
                "properties": {
                    "instrument": ["刻度尺"],
                    "is_student": 1,
                    "process": "对齐零刻度并垂直读数。",
                    "phenomena": "得到读数。",
                    "conclusion": "正确方法提高精度。",
                },
            },
        ],
        "edges": [
            {"source": "physics_8a_rjb_exp1", "target": "physics_8a_rjb_cpt1", "type": "verifies"},
            # 重复边测试
            {"source": "physics_8a_rjb_exp1", "target": "physics_8a_rjb_cpt1", "type": "verifies"},
        ],
    }
    (root / "math.json").write_text(json.dumps(math_data, ensure_ascii=False), encoding="utf-8")
    (root / "physics.json").write_text(json.dumps(physics_data, ensure_ascii=False), encoding="utf-8")
    (root / "chemistry.json").write_text(json.dumps({"nodes": [], "edges": []}), encoding="utf-8")
    (root / "biology.json").write_text(json.dumps({"nodes": [], "edges": []}), encoding="utf-8")


@pytest.mark.asyncio
async def test_import_alignment_cycle_prevention_and_idempotency(tmp_path: Path) -> None:
    db_file = tmp_path / "import_test.db"
    sync_url = f"sqlite:///{db_file.as_posix()}"
    async_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    command.upgrade(_alembic_cfg(sync_url), "head")

    fixture_dir = tmp_path / "kgraph"
    _write_fixture_kgraph(fixture_dir)

    # 预置老图谱节点与先修边：
    # 1) "有理数(基础)" 将与 JSON 的 "有理数（基础）" 对齐合并（不重复新建）
    # 2) "相反数" -> "绝对值" 将使 JSON 中的 "绝对值" -> "相反数" 触发防环丢弃
    engine = create_async_engine(async_url, future=True)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    tax_rational_id = uuid.uuid4()
    tax_abs_id = uuid.uuid4()
    tax_opp_id = uuid.uuid4()

    async with sf() as session:
        session.add_all(
            [
                KnowledgeNode(
                    id=tax_rational_id,
                    code="tax_math_rational",
                    name="有理数(基础)",
                    subject="math",
                    grade_level="junior_high",
                    grade_detail="7年级上",
                    node_type="concept",
                    source_ref={"sources": ["cn-math-taxonomy"]},
                    node_level=3,
                ),
                KnowledgeNode(
                    id=tax_abs_id,
                    code="tax_math_abs",
                    name="绝对值",
                    subject="math",
                    grade_level="junior_high",
                    grade_detail="7年级上",
                    node_type="concept",
                    source_ref={"sources": ["cn-math-taxonomy"]},
                    node_level=3,
                ),
                KnowledgeNode(
                    id=tax_opp_id,
                    code="tax_math_opp",
                    name="相反数",
                    subject="math",
                    grade_level="junior_high",
                    grade_detail="7年级上",
                    node_type="concept",
                    source_ref={"sources": ["cn-math-taxonomy"]},
                    node_level=3,
                ),
                KnowledgeEdge(
                    source_id=tax_opp_id,
                    target_id=tax_abs_id,
                    relation_type="PREREQUISITE",
                    weight=1.0,
                ),
            ]
        )
        await session.commit()

    # 1. dry-run 不写库
    dry_report = await run_import(fixture_dir, async_url, dry_run=True)
    assert dry_report["dry_run"] is True
    assert dry_report["aligned"]["concept_matched_existing_taxonomy"] == 3
    assert dry_report["total_planned_new_nodes"] == 3  # skill + physics concept + physics experiment
    assert dry_report["filtered_out"]["node_exercise_excluded"] == 1
    assert dry_report["filtered_out"]["node_structure_excluded"] == 3
    assert dry_report["filtered_out"]["edge_cycle_prevented"] == 2
    assert dry_report["filtered_out"]["edge_skipped:tests_concept"] == 1
    assert dry_report["filtered_out"]["edge_skipped:tests_skill"] == 1
    assert dry_report["filtered_out"]["edge_self_loop"] == 1
    assert dry_report["filtered_out"]["edge_dangling_endpoint"] == 1
    assert dry_report["deduped"]["edge_duplicate_in_batch"] == 1

    async with sf() as session:
        assert len((await session.execute(select(KnowledgeNode))).scalars().all()) == 3
        assert len((await session.execute(select(KnowledgeEdge))).scalars().all()) == 1

    # 2. 首次正式导入（不含结构节点）
    rep1 = await run_import(fixture_dir, async_url, dry_run=False, include_structure=False)
    assert rep1["total_planned_new_nodes"] == 3
    assert rep1["inserted_edges_by_type"] == {
        "PREREQUISITE": 1,
        "RELATED": 1,
        "IS_A": 1,
        "LEADS_TO": 1,
        "VERIFIES": 1,
    }

    async with sf() as session:
        nodes = (await session.execute(select(KnowledgeNode))).scalars().all()
        edges = (await session.execute(select(KnowledgeEdge))).scalars().all()
        assert len(nodes) == 6
        assert len(edges) == 6  # 1 existing + 5 new

        rational = next(n for n in nodes if n.id == tax_rational_id)
        assert rational.code == "tax_math_rational"
        assert set(rational.source_ref["sources"]) == {"cn-math-taxonomy", "k12-kgraph"}
        assert "math_7a_rjb_cpt1" in rational.source_ref["kgraph_ids"]
        assert rational.source_ref["definition"] == "整数和分数统称为有理数。"
        assert rational.source_ref["importance"] == "核心"
        assert rational.source_ref["examples"] == ["1/2", "-3"]
        assert rational.source_ref["aliases"] == ["Rational number"]

        exp = next(n for n in nodes if n.node_type == "experiment")
        assert exp.code == "k12kg_physics_8a_rjb_exp1"
        assert exp.node_level == 4
        assert exp.source_ref["is_student"] is True
        assert exp.source_ref["instrument"] == ["刻度尺"]

    # 3. 幂等重跑：零新增节点、零新增边、零重复更新
    rep2 = await run_import(fixture_dir, async_url, dry_run=False, include_structure=False)
    assert rep2["total_planned_new_nodes"] == 0
    assert rep2["total_planned_new_edges"] == 0
    assert rep2["total_updated_existing_nodes"] == 0

    # 4. 开启 --include-structure 增量补充 Book/Chapter/Section 和 PART_OF 边
    rep3 = await run_import(fixture_dir, async_url, dry_run=False, include_structure=True)
    assert rep3["total_planned_new_nodes"] == 3
    assert rep3["inserted_edges_by_type"] == {"PART_OF": 2}

    async with sf() as session:
        assert len((await session.execute(select(KnowledgeNode))).scalars().all()) == 9
        assert len((await session.execute(select(KnowledgeEdge))).scalars().all()) == 8

    await engine.dispose()


def test_merge_source_ref_idempotent() -> None:
    base = {
        "sources": ["cn-math-taxonomy"],
        "definition": "已有定义",
        "examples": ["a"],
    }
    incoming = {
        "sources": ["k12-kgraph"],
        "kgraph_ids": ["math_7a_rjb_cpt1"],
        "definition": "新定义不应覆盖已有非空值",
        "examples": ["a", "b"],
        "unit": "m",
    }
    merged, changed = merge_source_ref(base, incoming)
    assert changed is True
    assert merged["sources"] == ["cn-math-taxonomy", "k12-kgraph"]
    assert merged["definition"] == "已有定义"
    assert merged["examples"] == ["a", "b"]
    assert merged["unit"] == "m"

    merged2, changed2 = merge_source_ref(merged, incoming)
    assert changed2 is False
    assert merged2 == merged
