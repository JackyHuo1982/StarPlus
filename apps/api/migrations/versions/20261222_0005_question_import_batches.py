"""新增 question_import_batches 导入/采集批次表，并为 questions 增加 import_batch_id 与 source_note 列。

Revision ID: 20261222_0005
Revises: 20261222_0004
Create Date: 2026-12-22 22:36:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261222_0005"
down_revision: str | Sequence[str] | None = "20261222_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        uuid_t = postgresql.UUID(as_uuid=True)
        json_t = postgresql.JSONB(astext_type=sa.Text())
        empty_obj = sa.text("'{}'::jsonb")
        empty_arr = sa.text("'[]'::jsonb")
    else:
        uuid_t = sa.Uuid(as_uuid=True)
        json_t = sa.JSON()
        empty_obj = "{}"
        empty_arr = "[]"

    op.create_table(
        "question_import_batches",
        sa.Column("id", uuid_t, primary_key=True, nullable=False),
        sa.Column("source_type", sa.String(24), nullable=False),
        sa.Column("source_ref", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("config_json", json_t, nullable=False, server_default=empty_obj),
        sa.Column("total_fetched", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("imported_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicate_exact_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicate_semantic_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_samples_json", json_t, nullable=False, server_default=empty_arr),
        sa.Column("created_by", uuid_t, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'cancelled')",
            name="chk_q_import_batches_status",
        ),
    )
    op.create_index("ix_question_import_batches_status", "question_import_batches", ["status"])
    op.create_index("ix_question_import_batches_created_at", "question_import_batches", ["created_at"])

    if dialect == "sqlite":
        with op.batch_alter_table("questions") as batch_op:
            batch_op.add_column(sa.Column("import_batch_id", uuid_t, nullable=True))
            batch_op.create_foreign_key(
                "fk_questions_import_batch_id",
                "question_import_batches",
                ["import_batch_id"],
                ["id"],
                ondelete="SET NULL",
            )
            batch_op.add_column(sa.Column("source_note", sa.String(256), nullable=True))
            batch_op.create_index("ix_questions_import_batch_id", ["import_batch_id"])
    else:
        op.add_column(
            "questions",
            sa.Column(
                "import_batch_id",
                uuid_t,
                sa.ForeignKey("question_import_batches.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
        op.add_column(
            "questions",
            sa.Column("source_note", sa.String(256), nullable=True),
        )
        op.create_index("ix_questions_import_batch_id", "questions", ["import_batch_id"])


def downgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "sqlite":
        with op.batch_alter_table("questions") as batch_op:
            batch_op.drop_index("ix_questions_import_batch_id")
            batch_op.drop_constraint("fk_questions_import_batch_id", type_="foreignkey")
            batch_op.drop_column("source_note")
            batch_op.drop_column("import_batch_id")
    else:
        op.drop_index("ix_questions_import_batch_id", table_name="questions")
        op.drop_column("questions", "source_note")
        op.drop_column("questions", "import_batch_id")
    op.drop_index("ix_question_import_batches_created_at", table_name="question_import_batches")
    op.drop_index("ix_question_import_batches_status", table_name="question_import_batches")
    op.drop_table("question_import_batches")
