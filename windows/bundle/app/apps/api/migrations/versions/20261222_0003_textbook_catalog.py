"""新增 China-Textbook-New 教材目录与知识点教材坐标挂载表。

Revision ID: 20261222_0003
Revises: 20261222_0002
Create Date: 2026-12-22 16:05:00

新增表：
1. textbook_catalog：239 本官方教材元信息与课标目录（TOC）缓存。
2. knowledge_textbook_refs：知识点与教材章节/页码的精准挂载关系。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261222_0003"
down_revision: str | Sequence[str] | None = "20261222_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        json_t = postgresql.JSONB(astext_type=sa.Text())
        toc_default = sa.text("'[]'::jsonb")
        big_int_t = sa.BigInteger()
        bool_false_default = sa.text("false")
    else:
        json_t = sa.JSON()
        toc_default = "[]"
        big_int_t = sa.Integer()
        bool_false_default = sa.text("0")

    op.create_table(
        "textbook_catalog",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False, unique=True),
        sa.Column("stage", sa.String(16), nullable=False),
        sa.Column("subject", sa.String(32), nullable=False),
        sa.Column("subject_label", sa.String(32), nullable=False),
        sa.Column("grade", sa.SmallInteger(), nullable=False),
        sa.Column("volume", sa.String(32), nullable=False),
        sa.Column("edition", sa.String(64), nullable=False),
        sa.Column("status_label", sa.String(64), nullable=False),
        sa.Column("is_revised_2022", sa.Boolean(), nullable=False, server_default=bool_false_default),
        sa.Column("pages", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("bytes", big_int_t, nullable=False, server_default="0"),
        sa.Column("repo_path", sa.String(256), nullable=False),
        sa.Column("platform_url", sa.Text(), nullable=True),
        sa.Column("kebiao_url", sa.Text(), nullable=True),
        sa.Column("source_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("toc_json", json_t, nullable=False, server_default=toc_default),
        sa.Column("toc_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("stage IN ('primary', 'junior_high')", name="chk_textbook_catalog_stage"),
        sa.CheckConstraint("grade BETWEEN 1 AND 12", name="chk_textbook_catalog_grade"),
    )
    op.create_index("ix_textbook_catalog_subject", "textbook_catalog", ["subject"])

    op.create_table(
        "knowledge_textbook_refs",
        sa.Column(
            "knowledge_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("knowledge_nodes.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "textbook_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("textbook_catalog.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("chapter_title", sa.String(200), primary_key=True, nullable=False),
        sa.Column("page_no", sa.Integer(), nullable=True),
        sa.Column("match_method", sa.String(32), nullable=False),
        sa.Column("match_score", sa.Float(), nullable=False, server_default="1.0"),
        sa.CheckConstraint(
            "match_method IN ('exact', 'contains', 'token', 'chapter_prefix')",
            name="chk_knowledge_textbook_refs_match_method",
        ),
    )
    op.create_index("idx_knowledge_textbook_refs_textbook", "knowledge_textbook_refs", ["textbook_id"])


def downgrade() -> None:
    op.drop_index("idx_knowledge_textbook_refs_textbook", table_name="knowledge_textbook_refs")
    op.drop_table("knowledge_textbook_refs")
    op.drop_index("ix_textbook_catalog_subject", table_name="textbook_catalog")
    op.drop_table("textbook_catalog")
