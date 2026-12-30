"""补齐 solve_runs.trace_metrics 列并确保 haystack_questions_vec 向量表存在。

Revision ID: 20261222_0006
Revises: 20261222_0005
Create Date: 2026-12-22 23:45:00+00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261222_0006"
down_revision = "20261222_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("solve_runs")}
    if "trace_metrics" not in cols:
        if bind.dialect.name == "postgresql":
            op.add_column(
                "solve_runs",
                sa.Column("trace_metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            )
        else:
            op.add_column("solve_runs", sa.Column("trace_metrics", sa.JSON(), nullable=True))

    if bind.dialect.name == "postgresql":
        has_vec = bool(
            bind.execute(
                sa.text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
            ).scalar()
        )
        if has_vec:
            bind.execute(
                sa.text(
                    """
                    CREATE TABLE IF NOT EXISTS haystack_questions_vec (
                        id UUID PRIMARY KEY,
                        subject VARCHAR(64) NOT NULL DEFAULT '',
                        grade_level VARCHAR(32) NOT NULL DEFAULT '',
                        question_type VARCHAR(64) NOT NULL DEFAULT '',
                        content_version INTEGER NOT NULL DEFAULT 1,
                        content TEXT NOT NULL DEFAULT '',
                        embedding vector(768) NOT NULL,
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )
            )
            bind.execute(
                sa.text(
                    "CREATE INDEX IF NOT EXISTS ix_hqv_subject_grade ON haystack_questions_vec (subject, grade_level)"
                )
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        bind.execute(sa.text("DROP TABLE IF EXISTS haystack_questions_vec"))
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("solve_runs")}
    if "trace_metrics" in cols:
        op.drop_column("solve_runs", "trace_metrics")
