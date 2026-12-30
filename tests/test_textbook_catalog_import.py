"""China-Textbook-New 教材目录迁移、TOC 解析、保守挂载与幂等导入隔离单测。"""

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

from app.db.models import KnowledgeNode, KnowledgeTextbookRef, TextbookCatalog  # noqa: E402
from scripts.import_textbook_catalog import (  # noqa: E402
    match_knowledge_to_textbooks,
    parse_toc_html,
    run_import,
    strip_chapter_prefix,
)


def _alembic_cfg(sync_url: str) -> Config:
    cfg = Config(str(_API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_API_ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", sync_url)
    return cfg


def test_parse_toc_html_and_prefix_stripping() -> None:
    sample_html = """
    <section><h2>目录</h2><ul>
      <li><a href="/textbook-units/tcu_01">绪论 化学使世界变得更加绚丽多彩</a> <span class="kbp-note">第 1 页</span></li>
      <li><a href="/textbook-units/tcu_02">第一单元 走进化学世界</a> <span class="kbp-note">第 7 页</span></li>
      <li><a href="/textbook-units/tcu_03">课题1 物质的变化和性质</a> <span class="kbp-note">第 8 页</span></li>
      <li><a href="/textbook-units/tcu_04">1.1 正数和负数</a> <span class="kbp-note">第 2 页</span></li>
      <li><a href="/textbook-units/tcu_05">复习与提高</a> <span class="kbp-note">第 27 页</span></li>
    </ul></section>
    """
    toc = parse_toc_html(sample_html, "https://www.kebiao.org/textbooks/ed_demo")
    assert len(toc) == 5
    assert toc[0] == {
        "title": "绪论 化学使世界变得更加绚丽多彩",
        "page": 1,
        "level": 1,
        "unit_url": "https://www.kebiao.org/textbook-units/tcu_01",
    }
    assert toc[1]["level"] == 1
    assert toc[2]["level"] == 2 and toc[2]["page"] == 8
    assert toc[3]["level"] == 2 and toc[3]["page"] == 2
    assert strip_chapter_prefix("课题1 物质的变化和性质") == "物质的变化和性质"
    assert strip_chapter_prefix("1.1 正数和负数") == "正数和负数"
    assert strip_chapter_prefix("二 6～10的认识和加、减法") == "6～10的认识和加、减法"


def test_alembic_0003_upgrade_constraints_and_downgrade(tmp_path: Path) -> None:
    db_file = tmp_path / "tb_mig.db"
    sync_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _alembic_cfg(sync_url)

    command.upgrade(cfg, "20261222_0002")
    command.upgrade(cfg, "20261222_0003")

    engine = create_engine(sync_url, future=True)
    tables = set(inspect(engine).get_table_names())
    assert "textbook_catalog" in tables
    assert "knowledge_textbook_refs" in tables

    tb_id = uuid.uuid4().hex
    kn_id = uuid.uuid4().hex
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO knowledge_nodes (id, code, name, subject, grade_level, node_type, source_ref, node_level, graph_version) "
                "VALUES (:id, 'kn_1', '正数和负数', 'math', 'junior_high', 'concept', '{}', 3, 1)"
            ),
            {"id": kn_id},
        )
        conn.execute(
            text(
                "INSERT INTO textbook_catalog (id, sha256, stage, subject, subject_label, grade, volume, edition, status_label, repo_path) "
                "VALUES (:id, 'abc123', 'junior_high', 'math', '数学', 7, '上册', '人教版', '2022 课标修订版', '初中/数学/rjb.pdf')"
            ),
            {"id": tb_id},
        )
        conn.execute(
            text(
                "INSERT INTO knowledge_textbook_refs (knowledge_id, textbook_id, chapter_title, page_no, match_method, match_score) "
                "VALUES (:kid, :tid, '1.1 正数和负数', 2, 'exact', 1.0)"
            ),
            {"kid": kn_id, "tid": tb_id},
        )

    # 非法 stage 与 match_method 应被约束拦截
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO textbook_catalog (id, sha256, stage, subject, subject_label, grade, volume, edition, status_label, repo_path) "
                    "VALUES (:id, 'bad_stage', 'university', 'math', '数学', 7, '上册', '人教版', '2022 课标修订版', 'x.pdf')"
                ),
                {"id": uuid.uuid4().hex},
            )

    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO knowledge_textbook_refs (knowledge_id, textbook_id, chapter_title, page_no, match_method, match_score) "
                    "VALUES (:kid, :tid, 'bad', 1, 'fuzzy_guess', 0.5)"
                ),
                {"kid": kn_id, "tid": tb_id},
            )

    # downgrade -> upgrade
    command.downgrade(cfg, "20261222_0002")
    tables_after_down = set(inspect(engine).get_table_names())
    assert "textbook_catalog" not in tables_after_down
    assert "knowledge_textbook_refs" not in tables_after_down

    command.upgrade(cfg, "20261222_0003")
    assert "textbook_catalog" in set(inspect(engine).get_table_names())
    engine.dispose()


def test_conservative_matching_prevents_cross_volume_pollution() -> None:
    tb_7a = {
        "id": uuid.uuid4(),
        "subject": "math",
        "stage": "junior_high",
        "grade": 7,
        "volume": "上册",
        "edition": "人教版",
        "toc_json": [
            {"title": "1.1 正数和负数", "page": 2, "level": 2, "unit_url": ""},
            {"title": "1.2 有理数", "page": 7, "level": 2, "unit_url": ""},
            {"title": "1.3 有理数的加减法", "page": 16, "level": 2, "unit_url": ""},
            {"title": "小结", "page": 50, "level": 1, "unit_url": ""},
        ],
    }
    tb_7b = {
        "id": uuid.uuid4(),
        "subject": "math",
        "stage": "junior_high",
        "grade": 7,
        "volume": "下册",
        "edition": "人教版",
        "toc_json": [
            {"title": "1.1 正数和负数", "page": 2, "level": 2, "unit_url": ""},
            {"title": "小结", "page": 50, "level": 1, "unit_url": ""},
        ],
    }
    kn_7a = {
        "id": uuid.uuid4(),
        "name": "正数和负数",
        "subject": "math",
        "grade_level": "junior_high",
        "grade_detail": "7年级上 · 人教版",
        "source_ref": {"kgraph_ids": ["math_7a_rjb_cpt1"]},
    }
    kn_generic = {
        "id": uuid.uuid4(),
        "name": "小结",
        "subject": "math",
        "grade_level": "junior_high",
        "grade_detail": "7年级上 · 人教版",
        "source_ref": {"kgraph_ids": ["math_7a_rjb_cpt99"]},
    }
    kn_wrong_grade = {
        "id": uuid.uuid4(),
        "name": "正数和负数",
        "subject": "math",
        "grade_level": "junior_high",
        "grade_detail": "8年级上 · 人教版",
        "source_ref": {"kgraph_ids": ["math_8a_rjb_cpt1"]},
    }

    refs = match_knowledge_to_textbooks([kn_7a, kn_generic, kn_wrong_grade], [tb_7a, tb_7b])
    assert len(refs) == 1
    assert refs[0]["knowledge_id"] == kn_7a["id"]
    assert refs[0]["textbook_id"] == tb_7a["id"]
    assert refs[0]["match_method"] == "exact"
    assert refs[0]["page_no"] == 2

    # 数字冲突防误配：7的乘法口诀 不得通过 token 相似度挂到 5的乘法口诀
    tb_2a = {
        "id": uuid.uuid4(),
        "subject": "math",
        "stage": "primary",
        "grade": 2,
        "volume": "上册",
        "edition": "人教版",
        "toc_json": [{"title": "5的乘法口诀", "page": 16, "level": 2, "unit_url": ""}],
    }
    kn_7_mult = {
        "id": uuid.uuid4(),
        "name": "7的乘法口诀",
        "subject": "math",
        "grade_level": "primary",
        "grade_detail": "2年级上 · 人教版",
        "source_ref": {"kgraph_ids": ["math_2a_rjb_cpt7"]},
    }
    assert match_knowledge_to_textbooks([kn_7_mult], [tb_2a]) == []


@pytest.mark.asyncio
async def test_import_dry_run_and_idempotency(tmp_path: Path) -> None:
    db_file = tmp_path / "tb_import.db"
    sync_url = f"sqlite:///{db_file.as_posix()}"
    async_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    command.upgrade(_alembic_cfg(sync_url), "head")

    catalog_path = tmp_path / "catalog.json"
    cache_path = tmp_path / "toc_cache.json"
    kebiao_url = "https://www.kebiao.org/textbooks/ed_chem_9a"

    catalog_path.write_text(
        json.dumps(
            {
                "snapshot_date": "2026-12-22",
                "books": [
                    {
                        "path": "初中/化学/人教版/化学九年级上册·人教版.pdf",
                        "stage": "初中",
                        "subject": "化学",
                        "grade": 9,
                        "volume": "上册",
                        "edition": "人教版",
                        "status": "2022 课标修订版",
                        "pages": 150,
                        "bytes": 123456,
                        "sha256": "deadbeef" * 8,
                        "platform_url": "https://basic.smartedu.cn/demo",
                        "kebiao_url": kebiao_url,
                        "source": "国家中小学智慧教育平台",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    cache_path.write_text(
        json.dumps(
            {
                kebiao_url: {
                    "toc": [
                        {"title": "课题1 物质的变化和性质", "page": 8, "level": 2, "unit_url": "https://www.kebiao.org/textbook-units/t1"},
                        {"title": "课题2 氧气", "page": 38, "level": 2, "unit_url": "https://www.kebiao.org/textbook-units/t2"},
                        {"title": "整理与提升", "page": 50, "level": 2, "unit_url": "https://www.kebiao.org/textbook-units/t3"},
                    ],
                    "synced_at": "2026-12-22T12:00:00+00:00",
                    "error": None,
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    engine = create_async_engine(async_url, future=True)
    sf = async_sessionmaker(engine, expire_on_commit=False)
    async with sf() as session:
        session.add_all(
            [
                KnowledgeNode(
                    id=uuid.uuid4(),
                    code="k12kg_chemistry_9a_rjb_cpt1",
                    name="氧气",
                    subject="chemistry",
                    grade_level="junior_high",
                    grade_detail="9年级上 · 人教版",
                    node_type="concept",
                    source_ref={"kgraph_ids": ["chemistry_9a_rjb_cpt1"]},
                ),
                KnowledgeNode(
                    id=uuid.uuid4(),
                    code="k12kg_chemistry_9a_rjb_cpt2",
                    name="物质的变化和性质",
                    subject="chemistry",
                    grade_level="junior_high",
                    grade_detail="9年级上 · 人教版",
                    node_type="concept",
                    source_ref={"kgraph_ids": ["chemistry_9a_rjb_cpt2"]},
                ),
            ]
        )
        await session.commit()

    # dry-run 不写库
    dry = await run_import(catalog_path, cache_path, async_url, dry_run=True)
    assert dry["dry_run"] is True
    assert dry["planned_new_textbooks"] == 1
    assert dry["planned_new_refs"] == 2
    async with sf() as session:
        assert len((await session.execute(select(TextbookCatalog))).scalars().all()) == 0
        assert len((await session.execute(select(KnowledgeTextbookRef))).scalars().all()) == 0

    # 首次正式导入
    r1 = await run_import(catalog_path, cache_path, async_url, dry_run=False)
    assert r1["planned_new_textbooks"] == 1
    assert r1["planned_new_refs"] == 2
    assert r1["refs_by_method"] == {"exact": 2}

    # 幂等重跑
    r2 = await run_import(catalog_path, cache_path, async_url, dry_run=False)
    assert r2["planned_new_textbooks"] == 0
    assert r2["planned_updated_textbooks"] == 1
    assert r2["planned_new_refs"] == 0
    assert r2["planned_updated_refs"] == 2

    async with sf() as session:
        tbs = (await session.execute(select(TextbookCatalog))).scalars().all()
        refs = (await session.execute(select(KnowledgeTextbookRef))).scalars().all()
        assert len(tbs) == 1
        assert tbs[0].is_revised_2022 is True
        assert tbs[0].subject == "chemistry"
        assert len(tbs[0].toc_json) == 3
        assert len(refs) == 2

    await engine.dispose()
