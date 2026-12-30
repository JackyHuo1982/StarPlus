"""扩展知识图谱节点与边模型以支持 K12-KGraph 理科图谱融合。

Revision ID: 20261222_0002
Revises: 20261220_0001
Create Date: 2026-12-22 15:25:00

变更内容（严格向后兼容）：
1. knowledge_nodes 新增：
   - node_type VARCHAR(32) NOT NULL DEFAULT 'concept'（含索引与检查约束）
   - source_ref JSONB/JSON NOT NULL DEFAULT '{}'
2. knowledge_edges 放宽检查约束 chk_knowledge_edges_relation_type，新增：
   IS_A / VERIFIES / TESTS_SKILL / PART_OF / LEADS_TO
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261222_0002"
down_revision: str | Sequence[str] | None = "20261220_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NODE_TYPE_CHECK_EXPR = (
    "node_type IN ('concept', 'skill', 'experiment', 'chapter', 'section', 'book')"
)
_RELATION_TYPE_CHECK_NEW = (
    "relation_type IN ("
    "'PREREQUISITE', 'RELATED', 'IS_A', 'VERIFIES', 'TESTS_SKILL', 'PART_OF', 'LEADS_TO'"
    ")"
)
_RELATION_TYPE_CHECK_OLD = "relation_type IN ('PREREQUISITE', 'RELATED')"


def upgrade() -> None:
    dialect = op.get_bind().dialect.name

    if dialect == "postgresql":
        op.add_column(
            "knowledge_nodes",
            sa.Column(
                "node_type",
                sa.String(32),
                nullable=False,
                server_default="concept",
            ),
        )
        op.add_column(
            "knowledge_nodes",
            sa.Column(
                "source_ref",
                postgresql.JSONB(astext_type=sa.Text()),
                nullable=False,
                server_default=sa.text("'{}'::jsonb"),
            ),
        )
        op.create_index("ix_knowledge_nodes_node_type", "knowledge_nodes", ["node_type"])
        op.create_check_constraint(
            "chk_knowledge_nodes_node_type",
            "knowledge_nodes",
            _NODE_TYPE_CHECK_EXPR,
        )

        op.drop_constraint(
            "chk_knowledge_edges_relation_type",
            "knowledge_edges",
            type_="check",
        )
        op.create_check_constraint(
            "chk_knowledge_edges_relation_type",
            "knowledge_edges",
            _RELATION_TYPE_CHECK_NEW,
        )
    else:
        with op.batch_alter_table("knowledge_nodes", schema=None) as batch_op:
            batch_op.add_column(
                sa.Column(
                    "node_type",
                    sa.String(32),
                    nullable=False,
                    server_default="concept",
                )
            )
            batch_op.add_column(
                sa.Column(
                    "source_ref",
                    sa.JSON(),
                    nullable=False,
                    server_default="{}",
                )
            )
            batch_op.create_index("ix_knowledge_nodes_node_type", ["node_type"])
            batch_op.create_check_constraint(
                "chk_knowledge_nodes_node_type",
                _NODE_TYPE_CHECK_EXPR,
            )

        with op.batch_alter_table("knowledge_edges", schema=None) as batch_op:
            batch_op.drop_constraint("chk_knowledge_edges_relation_type", type_="check")
            batch_op.create_check_constraint(
                "chk_knowledge_edges_relation_type",
                _RELATION_TYPE_CHECK_NEW,
            )


def downgrade() -> None:
    dialect = op.get_bind().dialect.name

    if dialect == "postgresql":
        op.drop_constraint(
            "chk_knowledge_edges_relation_type",
            "knowledge_edges",
            type_="check",
        )
        op.create_check_constraint(
            "chk_knowledge_edges_relation_type",
            "knowledge_edges",
            _RELATION_TYPE_CHECK_OLD,
        )

        op.drop_constraint(
            "chk_knowledge_nodes_node_type",
            "knowledge_nodes",
            type_="check",
        )
        op.drop_index("ix_knowledge_nodes_node_type", table_name="knowledge_nodes")
        op.drop_column("knowledge_nodes", "source_ref")
        op.drop_column("knowledge_nodes", "node_type")
    else:
        with op.batch_alter_table("knowledge_edges", schema=None) as batch_op:
            batch_op.drop_constraint("chk_knowledge_edges_relation_type", type_="check")
            batch_op.create_check_constraint(
                "chk_knowledge_edges_relation_type",
                _RELATION_TYPE_CHECK_OLD,
            )

        with op.batch_alter_table("knowledge_nodes", schema=None) as batch_op:
            batch_op.drop_constraint("chk_knowledge_nodes_node_type", type_="check")
            batch_op.drop_index("ix_knowledge_nodes_node_type")
            batch_op.drop_column("source_ref")
            batch_op.drop_column("node_type")
