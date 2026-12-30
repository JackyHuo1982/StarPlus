"""StarPlus 1.0 初始化全量 24 张核心与辅助业务表。

Revision ID: 20261220_0001
Revises: None
Create Date: 2026-12-20 20:50:00

迁移顺序遵循架构文档第 10.5 节：
1. 身份、媒体与解题运行域
2. 版本化题库与标准考点域
3. 事务发件箱、后台配置槽位与删除审计域
4. 错题本、作答记录与知识点 DAG 图谱域

注：pgcrypto 与 vector 扩展由管理员通过 infra/postgres/init.sql 预先初始化，
应用运行账号严禁持有 CREATE EXTENSION / DROP TABLE 权限。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261220_0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _json_type() -> sa.JSON:
    return sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def _big_pk_type() -> sa.BigInteger:
    return sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    json_t = _json_type()

    # -----------------------------------------------------------------------
    # 1. 身份与媒体域
    # -----------------------------------------------------------------------
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("external_key", sa.String(128), nullable=True),
        sa.Column("username", sa.String(64), nullable=True),
        sa.Column("display_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("role", sa.String(32), nullable=False, server_default="student"),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "external_key", name="uq_users_tenant_external_key"),
        sa.UniqueConstraint("tenant_id", "username", name="uq_users_tenant_username"),
    )
    op.create_index("ix_users_tenant_id", "users", ["tenant_id"])

    op.create_table(
        "media_assets",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("owner_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("object_key", sa.Text(), nullable=False),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("mime_type", sa.String(64), nullable=False, server_default="image/jpeg"),
        sa.Column("byte_size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("width", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("height", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sha256_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_media_assets_tenant_id", "media_assets", ["tenant_id"])
    op.create_index("ix_media_assets_owner_id", "media_assets", ["owner_id"])
    op.create_index("ix_media_assets_sha256_hash", "media_assets", ["sha256_hash"])
    op.create_index("ix_media_assets_expires_at", "media_assets", ["expires_at"])

    # -----------------------------------------------------------------------
    # 2. 标准考点、版本化题库与知识图谱域
    # -----------------------------------------------------------------------
    op.create_table(
        "knowledge_nodes",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("subject", sa.String(32), nullable=False),
        sa.Column("grade_level", sa.String(32), nullable=False),
        sa.Column("grade_detail", sa.String(32), nullable=True),
        sa.Column("node_level", sa.SmallInteger(), nullable=False, server_default="3"),
        sa.Column("graph_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "grade_level IN ('primary', 'junior_high', 'high_school')",
            name="chk_knowledge_nodes_grade_level",
        ),
    )
    op.create_index("ix_knowledge_nodes_subject", "knowledge_nodes", ["subject"])
    op.create_index("ix_knowledge_nodes_grade_level", "knowledge_nodes", ["grade_level"])

    op.create_table(
        "knowledge_edges",
        sa.Column("source_id", sa.Uuid(as_uuid=True), sa.ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), primary_key=True, nullable=False),
        sa.Column("target_id", sa.Uuid(as_uuid=True), sa.ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), primary_key=True, nullable=False),
        sa.Column("relation_type", sa.String(32), primary_key=True, nullable=False, server_default="PREREQUISITE"),
        sa.Column("weight", sa.Float(), nullable=False, server_default="1.0"),
        sa.CheckConstraint("source_id <> target_id", name="chk_no_self_loop"),
        sa.CheckConstraint("relation_type IN ('PREREQUISITE', 'RELATED')", name="chk_knowledge_edges_relation_type"),
    )
    op.create_index("idx_knowledge_edges_target", "knowledge_edges", ["target_id", "relation_type"])

    op.create_table(
        "exam_points",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("subject", sa.String(32), nullable=False),
        sa.Column("grade_level", sa.String(32), nullable=False),
        sa.Column("syllabus_version", sa.String(64), nullable=False, server_default="通用版"),
        sa.Column("definition_md", sa.Text(), nullable=False, server_default=""),
        sa.Column("distinguish_hint", sa.Text(), nullable=False, server_default=""),
        sa.Column("common_pitfalls", json_t, nullable=False),
        sa.Column("general_tips", json_t, nullable=False),
        sa.Column("content_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(16), nullable=False, server_default="published"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("syllabus_version", "code", name="uq_exam_points_syllabus_code"),
        sa.CheckConstraint(
            "grade_level IN ('primary', 'junior_high', 'high_school')",
            name="chk_exam_points_grade_level",
        ),
    )
    op.create_index("ix_exam_points_subject", "exam_points", ["subject"])
    op.create_index("ix_exam_points_grade_level", "exam_points", ["grade_level"])

    op.create_table(
        "exam_point_knowledge_map",
        sa.Column("exam_point_id", sa.Uuid(as_uuid=True), sa.ForeignKey("exam_points.id", ondelete="CASCADE"), primary_key=True, nullable=False),
        sa.Column("knowledge_id", sa.Uuid(as_uuid=True), sa.ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), primary_key=True, nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    op.create_table(
        "questions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("subject", sa.String(32), nullable=False),
        sa.Column("grade_level", sa.String(32), nullable=False),
        sa.Column("grade_detail", sa.String(32), nullable=True),
        sa.Column("question_type", sa.String(32), nullable=False),
        sa.Column("difficulty", sa.SmallInteger(), nullable=False, server_default="3"),
        sa.Column("stem_md", sa.Text(), nullable=False),
        sa.Column("stem_plain", sa.Text(), nullable=False),
        sa.Column("answer_md", sa.Text(), nullable=False),
        sa.Column("solution_md", sa.Text(), nullable=False),
        sa.Column("media_keys", json_t, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=True, unique=True),
        sa.Column("license_scope", sa.String(32), nullable=False, server_default="internal_only"),
        sa.Column("publish_status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("current_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("vector_sync_status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("difficulty BETWEEN 1 AND 5", name="chk_questions_difficulty"),
        sa.CheckConstraint(
            "grade_level IN ('primary', 'junior_high', 'high_school')",
            name="chk_questions_grade_level",
        ),
        sa.CheckConstraint(
            "publish_status IN ('draft', 'published', 'withdrawn')",
            name="chk_questions_publish_status",
        ),
    )
    op.create_index("ix_questions_subject", "questions", ["subject"])
    op.create_index("ix_questions_grade_level", "questions", ["grade_level"])
    op.create_index("ix_questions_publish_status", "questions", ["publish_status"])

    op.create_table(
        "question_versions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("question_id", sa.Uuid(as_uuid=True), sa.ForeignKey("questions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("stem_md", sa.Text(), nullable=False),
        sa.Column("stem_plain", sa.Text(), nullable=False),
        sa.Column("answer_md", sa.Text(), nullable=False),
        sa.Column("solution_md", sa.Text(), nullable=False),
        sa.Column("media_keys", json_t, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=True),
        sa.Column("change_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("editor_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("question_id", "version_no", name="uq_question_versions_qid_ver"),
    )
    op.create_index("ix_question_versions_question_id", "question_versions", ["question_id"])

    op.create_table(
        "question_exam_points",
        sa.Column("question_id", sa.Uuid(as_uuid=True), sa.ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True, nullable=False),
        sa.Column("question_ver", sa.Integer(), primary_key=True, nullable=False, server_default="1"),
        sa.Column("exam_point_id", sa.Uuid(as_uuid=True), sa.ForeignKey("exam_points.id", ondelete="CASCADE"), primary_key=True, nullable=False),
        sa.Column("sort_order", sa.SmallInteger(), nullable=False, server_default="1"),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("tagged_by", sa.String(32), nullable=False, server_default="haystack_ai"),
        sa.Column("reviewer_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 1", name="chk_qep_confidence"),
    )

    # -----------------------------------------------------------------------
    # 3. 解题运行、快照、模型用量、四级步骤反馈与单步子流缓存
    # -----------------------------------------------------------------------
    op.create_table(
        "solve_runs",
        sa.Column("solve_id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("owner_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("request_id", sa.String(128), nullable=False),
        sa.Column("input_fingerprint", sa.String(64), nullable=False),
        sa.Column("parent_solve_id", sa.Uuid(as_uuid=True), sa.ForeignKey("solve_runs.solve_id", ondelete="SET NULL"), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("action", sa.String(32), nullable=False, server_default="solve"),
        sa.Column("asset_id", sa.Uuid(as_uuid=True), sa.ForeignKey("media_assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("published_qid", sa.Uuid(as_uuid=True), sa.ForeignKey("questions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("modality", sa.String(16), nullable=True),
        sa.Column("retrieval_status", sa.String(24), nullable=True),
        sa.Column("verification_status", sa.String(24), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("model_snapshot", json_t, nullable=False),
        sa.Column("prompt_versions", json_t, nullable=False),
        sa.Column("method_summary", json_t, nullable=True),
        sa.Column("frozen_steps", json_t, nullable=False),
        sa.Column("last_seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "owner_id", "request_id", name="uq_solve_runs_idempotency"),
    )
    op.create_index("ix_solve_runs_owner_id", "solve_runs", ["owner_id"])
    op.create_index("ix_solve_runs_status", "solve_runs", ["status"])
    op.create_index("ix_solve_runs_expires_at", "solve_runs", ["expires_at"])

    op.create_table(
        "solve_snapshots",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("solve_id", sa.Uuid(as_uuid=True), sa.ForeignKey("solve_runs.solve_id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("perception_json", json_t, nullable=False),
        sa.Column("idea_md", sa.Text(), nullable=False, server_default=""),
        sa.Column("steps_json", json_t, nullable=False),
        sa.Column("answer_md", sa.Text(), nullable=False, server_default=""),
        sa.Column("pitfalls_json", json_t, nullable=False),
        sa.Column("exam_points_json", json_t, nullable=False),
        sa.Column("related_questions_json", json_t, nullable=False),
        sa.Column("cropped_diagrams_json", json_t, nullable=False),
        sa.Column("last_seq", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("solve_id", "revision", name="uq_solve_snapshots_sid_rev"),
    )
    op.create_index("ix_solve_snapshots_solve_id", "solve_snapshots", ["solve_id"])

    op.create_table(
        "model_calls",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("solve_id", sa.Uuid(as_uuid=True), sa.ForeignKey("solve_runs.solve_id", ondelete="SET NULL"), nullable=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("owner_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("role_key", sa.String(32), nullable=False),
        sa.Column("stage", sa.String(32), nullable=False),
        sa.Column("provider", sa.String(64), nullable=False, server_default=""),
        sa.Column("model_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("status", sa.String(24), nullable=False, server_default="ok"),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("estimated_cost", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_model_calls_solve_id", "model_calls", ["solve_id"])
    op.create_index("ix_model_calls_created_at", "model_calls", ["created_at"])

    op.create_table(
        "step_feedback_logs",
        sa.Column("feedback_id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("owner_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("solve_id", sa.Uuid(as_uuid=True), sa.ForeignKey("solve_runs.solve_id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("step_id", sa.String(32), nullable=False),
        sa.Column("step_body_hash", sa.String(64), nullable=False),
        sa.Column("level", sa.String(32), nullable=False),
        sa.Column("exam_point_code", sa.String(64), nullable=True),
        sa.Column("request_id", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("owner_id", "request_id", name="uq_step_feedback_owner_req"),
        sa.CheckConstraint(
            "level IN ('completely_lost', 'slightly_confused', 'understood', 'mastered')",
            name="chk_step_feedback_level",
        ),
    )
    op.create_index("ix_step_feedback_logs_owner_id", "step_feedback_logs", ["owner_id"])
    op.create_index("ix_step_feedback_logs_solve_id", "step_feedback_logs", ["solve_id"])

    op.create_table(
        "step_explanations",
        sa.Column("explain_id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("owner_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("feedback_id", sa.Uuid(as_uuid=True), sa.ForeignKey("step_feedback_logs.feedback_id", ondelete="CASCADE"), nullable=False),
        sa.Column("solve_id", sa.Uuid(as_uuid=True), sa.ForeignKey("solve_runs.solve_id", ondelete="CASCADE"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("step_id", sa.String(32), nullable=False),
        sa.Column("level", sa.String(32), nullable=False),
        sa.Column("template_version", sa.String(64), nullable=False),
        sa.Column("cache_key", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("content_md", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "level IN ('completely_lost', 'slightly_confused')",
            name="chk_step_explanations_level",
        ),
    )
    op.create_index("ix_step_explanations_owner_id", "step_explanations", ["owner_id"])
    op.create_index("ix_step_explanations_solve_id", "step_explanations", ["solve_id"])
    op.create_index("ix_step_explanations_cache_key", "step_explanations", ["cache_key"])
    op.create_index("ix_step_explanations_expires_at", "step_explanations", ["expires_at"])

    # -----------------------------------------------------------------------
    # 4. 错题本、作答记录与整题报错工单
    # -----------------------------------------------------------------------
    op.create_table(
        "user_mistakes",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("published_qid", sa.Uuid(as_uuid=True), sa.ForeignKey("questions.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("private_stem_md", sa.Text(), nullable=True),
        sa.Column("original_media_key", sa.Text(), nullable=True),
        sa.Column("user_wrong_answer", sa.Text(), nullable=True),
        sa.Column("error_type", sa.String(32), nullable=True),
        sa.Column("error_source", sa.String(16), nullable=False, server_default="self_reported"),
        sa.Column("mastery_level", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("next_review_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("mastery_level BETWEEN 0 AND 5", name="chk_user_mistakes_mastery"),
        sa.CheckConstraint(
            "(published_qid IS NOT NULL) <> (private_stem_md IS NOT NULL)",
            name="chk_mistake_source",
        ),
        sa.CheckConstraint(
            "error_source IN ('self_reported', 'ai_suggested', 'confirmed')",
            name="chk_user_mistakes_error_source",
        ),
    )
    op.create_index("ix_user_mistakes_user_id", "user_mistakes", ["user_id"])
    op.create_index("ix_user_mistakes_next_review_at", "user_mistakes", ["next_review_at"])

    op.create_table(
        "mistake_attempts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("mistake_id", sa.Uuid(as_uuid=True), sa.ForeignKey("user_mistakes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("submitted_answer", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_correct", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("used_hint", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("time_spent_sec", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_mistake_attempts_mistake_id", "mistake_attempts", ["mistake_id"])
    op.create_index("ix_mistake_attempts_user_id", "mistake_attempts", ["user_id"])

    op.create_table(
        "whole_feedback_tickets",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("owner_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("solve_id", sa.Uuid(as_uuid=True), sa.ForeignKey("solve_runs.solve_id", ondelete="SET NULL"), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("detail_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("closed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("admin_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("handled_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_whole_feedback_tickets_owner_id", "whole_feedback_tickets", ["owner_id"])
    op.create_index("ix_whole_feedback_tickets_solve_id", "whole_feedback_tickets", ["solve_id"])
    op.create_index("ix_whole_feedback_tickets_closed", "whole_feedback_tickets", ["closed"])

    # -----------------------------------------------------------------------
    # 5. 事务发件箱、后台配置、检索状态与删除审计清单
    # -----------------------------------------------------------------------
    op.create_table(
        "index_outbox",
        sa.Column("id", _big_pk_type(), primary_key=True, autoincrement=True, nullable=False),
        sa.Column("entity_type", sa.String(32), nullable=False),
        sa.Column("entity_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("entity_version", sa.Integer(), nullable=False),
        sa.Column("op_type", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("retry_count", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("entity_type IN ('question', 'exam_point')", name="chk_outbox_entity_type"),
        sa.CheckConstraint("op_type IN ('upsert', 'delete')", name="chk_outbox_op_type"),
        sa.CheckConstraint("status IN ('pending', 'processing', 'done', 'dead_letter')", name="chk_outbox_status"),
    )
    op.create_index("ix_index_outbox_entity_id", "index_outbox", ["entity_id"])
    op.create_index(
        "idx_outbox_pending",
        "index_outbox",
        ["status", "next_retry_at"],
        postgresql_where=sa.text("status IN ('pending', 'processing')"),
    )

    op.create_table(
        "model_configs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("role_key", sa.String(32), nullable=False, unique=True),
        sa.Column("provider", sa.String(64), nullable=False, server_default="openai_compatible"),
        sa.Column("model_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("base_url", sa.Text(), nullable=False, server_default=""),
        sa.Column("api_key_encrypted", sa.Text(), nullable=False, server_default=""),
        sa.Column("supports_vision", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("supports_structured_output", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("embedding_dim", sa.Integer(), nullable=True),
        sa.Column("temperature", sa.Float(), nullable=False, server_default="0.1"),
        sa.Column("timeout_sec", sa.Float(), nullable=False, server_default="30.0"),
        sa.Column("extra_params", json_t, nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "role_key IN ('vision', 'coach', 'diagram', 'embedding')",
            name="chk_model_configs_role_key",
        ),
    )

    op.create_table(
        "prompt_plugins",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("layer", sa.String(8), nullable=False),
        sa.Column("plugin_key", sa.String(64), nullable=False),
        sa.Column("title", sa.String(128), nullable=False, server_default=""),
        sa.Column("content_md", sa.Text(), nullable=False, server_default=""),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("layer", "plugin_key", "version", name="uq_prompt_plugins_layer_key_ver"),
        sa.CheckConstraint("layer IN ('L1', 'L2', 'L3', 'L4', 'L5')", name="chk_prompt_plugins_layer"),
        sa.CheckConstraint("status IN ('draft', 'published', 'archived')", name="chk_prompt_plugins_status"),
    )

    op.create_table(
        "step_explain_templates",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("level", sa.String(32), nullable=False),
        sa.Column("template_version", sa.String(64), nullable=False),
        sa.Column("system_prompt_md", sa.Text(), nullable=False),
        sa.Column("user_prompt_template", sa.Text(), nullable=False),
        sa.Column("max_chars", sa.Integer(), nullable=False, server_default="250"),
        sa.Column("status", sa.String(16), nullable=False, server_default="published"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("level", "template_version", name="uq_step_explain_templates_level_ver"),
        sa.CheckConstraint(
            "level IN ('completely_lost', 'slightly_confused')",
            name="chk_step_explain_templates_level",
        ),
    )

    op.create_table(
        "retrieval_config",
        sa.Column("config_key", sa.String(64), primary_key=True, nullable=False, server_default="default"),
        sa.Column("retrieval_mode", sa.String(32), nullable=False, server_default="concurrent"),
        sa.Column("top_k_exam_points", sa.SmallInteger(), nullable=False, server_default="10"),
        sa.Column("top_k_questions", sa.SmallInteger(), nullable=False, server_default="10"),
        sa.Column("max_display_exam_points", sa.SmallInteger(), nullable=False, server_default="3"),
        sa.Column("confidence_threshold", sa.Float(), nullable=False, server_default="0.75"),
        sa.Column("retrieval_timeout_ms", sa.Integer(), nullable=False, server_default="1500"),
        sa.Column("allow_text_only_routing", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("tutoring_mode", sa.String(16), nullable=False, server_default="direct"),
        sa.Column("export_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "retrieval_state",
        sa.Column("index_name", sa.String(64), primary_key=True, nullable=False),
        sa.Column("embedding_model", sa.String(128), nullable=False, server_default=""),
        sa.Column("embedding_dim", sa.Integer(), nullable=False, server_default="768"),
        sa.Column("active_table_name", sa.String(64), nullable=False),
        sa.Column("indexed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(24), nullable=False, server_default="empty"),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_reconciled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "deletion_audit_log",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("tenant_id", sa.String(64), nullable=False, server_default="default"),
        sa.Column("owner_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("resource_type", sa.String(32), nullable=False),
        sa.Column("resource_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("reason", sa.String(64), nullable=False, server_default="user_request"),
        sa.Column("status", sa.String(24), nullable=False, server_default="revoked"),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("purged_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_deletion_audit_log_owner_id", "deletion_audit_log", ["owner_id"])
    op.create_index("ix_deletion_audit_log_resource_id", "deletion_audit_log", ["resource_id"])


def downgrade() -> None:
    for table_name in (
        "deletion_audit_log",
        "retrieval_state",
        "retrieval_config",
        "step_explain_templates",
        "prompt_plugins",
        "model_configs",
        "index_outbox",
        "whole_feedback_tickets",
        "mistake_attempts",
        "user_mistakes",
        "step_explanations",
        "step_feedback_logs",
        "model_calls",
        "solve_snapshots",
        "solve_runs",
        "question_exam_points",
        "question_versions",
        "questions",
        "exam_point_knowledge_map",
        "exam_points",
        "knowledge_edges",
        "knowledge_nodes",
        "media_assets",
        "users",
    ):
        op.drop_table(table_name)
