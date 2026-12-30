"""为 user_mistakes 表新增 diagram_refs_json 列以持久化错题配图列表。

Revision ID: 20261222_0004
Revises: 20261222_0003
Create Date: 2026-12-22 19:16:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261222_0004"
down_revision: str | Sequence[str] | None = "20261222_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    dialect = op.get_bind().dialect.name
    if dialect == "postgresql":
        json_t = postgresql.JSONB(astext_type=sa.Text())
        server_default = sa.text("'[]'::jsonb")
    else:
        json_t = sa.JSON()
        server_default = "[]"

    op.add_column(
        "user_mistakes",
        sa.Column(
            "diagram_refs_json",
            json_t,
            nullable=False,
            server_default=server_default,
        ),
    )


def downgrade() -> None:
    op.drop_column("user_mistakes", "diagram_refs_json")
