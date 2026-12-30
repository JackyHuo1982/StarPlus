"""StarPlus 1.0 全量 SQLAlchemy 2.0 ORM 模型。

覆盖架构文档第 10.4 节全部核心表 + 第 10.3 节辅助表（共 24 张表）：
1. users
2. knowledge_nodes
3. knowledge_edges
4. exam_points
5. exam_point_knowledge_map
6. questions
7. question_versions
8. question_exam_points
9. media_assets
10. solve_runs
11. solve_snapshots
12. model_calls
13. step_feedback_logs
14. step_explanations
15. user_mistakes
16. mistake_attempts
17. whole_feedback_tickets
18. index_outbox
19. model_configs
20. prompt_plugins
21. step_explain_templates
22. retrieval_config
23. retrieval_state
24. deletion_audit_log
25. textbook_catalog
26. knowledge_textbook_refs
27. speech_config
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# PostgreSQL 使用原生 JSONB，SQLite 隔离测试库自动回落为 JSON
JSONType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    """全量业务表声明式基类。"""

    type_annotation_map = {
        dict[str, Any]: JSONType,
        list[Any]: JSONType,
    }


# ---------------------------------------------------------------------------
# 1. 身份与账号表
# ---------------------------------------------------------------------------


class User(Base):
    """用户与管理员账号表（身份仅用于鉴权与归属，严禁拼入 LLM 解题输入）。"""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default", index=True)
    external_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="student")  # student | guest | admin
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")  # active | disabled | deleted
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "external_key", name="uq_users_tenant_external_key"),
        UniqueConstraint("tenant_id", "username", name="uq_users_tenant_username"),
    )


# ---------------------------------------------------------------------------
# 2. 知识点图谱（DAG）
# ---------------------------------------------------------------------------


class KnowledgeNode(Base):
    """知识点节点表。"""

    __tablename__ = "knowledge_nodes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    subject: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    grade_level: Mapped[str] = mapped_column(
        String(32), nullable=False, index=True
    )  # primary | junior_high | high_school
    grade_detail: Mapped[str | None] = mapped_column(String(32), nullable=True)
    node_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="concept",
        server_default="concept",
        index=True,
    )  # concept | skill | experiment | chapter | section | book
    source_ref: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict, server_default="{}"
    )
    node_level: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=3)
    graph_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "grade_level IN ('primary', 'junior_high', 'high_school')",
            name="chk_knowledge_nodes_grade_level",
        ),
        CheckConstraint(
            "node_type IN ('concept', 'skill', 'experiment', 'chapter', 'section', 'book')",
            name="chk_knowledge_nodes_node_type",
        ),
    )


class KnowledgeEdge(Base):
    """知识点有向边表（PREREQUISITE 强制无环 DAG，RELATED 允许双向）。"""

    __tablename__ = "knowledge_edges"

    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("knowledge_nodes.id", ondelete="CASCADE"),
        primary_key=True,
    )
    target_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("knowledge_nodes.id", ondelete="CASCADE"),
        primary_key=True,
    )
    relation_type: Mapped[str] = mapped_column(
        String(32), primary_key=True, default="PREREQUISITE"
    )  # PREREQUISITE | RELATED | IS_A | VERIFIES | TESTS_SKILL | PART_OF | LEADS_TO
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)

    __table_args__ = (
        CheckConstraint("source_id <> target_id", name="chk_no_self_loop"),
        CheckConstraint(
            "relation_type IN ('PREREQUISITE', 'RELATED', 'IS_A', 'VERIFIES', 'TESTS_SKILL', 'PART_OF', 'LEADS_TO')",
            name="chk_knowledge_edges_relation_type",
        ),
        Index("idx_knowledge_edges_target", "target_id", "relation_type"),
    )


# ---------------------------------------------------------------------------
# 3. 标准考点体系（已发布考点持续有效，保留版本历史）
# ---------------------------------------------------------------------------


class ExamPoint(Base):
    """标准公共考点表。"""

    __tablename__ = "exam_points"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    subject: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    grade_level: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    syllabus_version: Mapped[str] = mapped_column(String(64), nullable=False, default="通用版")
    definition_md: Mapped[str] = mapped_column(Text, nullable=False, default="")
    distinguish_hint: Mapped[str] = mapped_column(Text, nullable=False, default="")
    common_pitfalls: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    general_tips: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    content_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="published")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("syllabus_version", "code", name="uq_exam_points_syllabus_code"),
        CheckConstraint(
            "grade_level IN ('primary', 'junior_high', 'high_school')",
            name="chk_exam_points_grade_level",
        ),
    )


class ExamPointKnowledgeMap(Base):
    """考点与知识点多对多映射表。"""

    __tablename__ = "exam_point_knowledge_map"

    exam_point_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("exam_points.id", ondelete="CASCADE"),
        primary_key=True,
    )
    knowledge_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("knowledge_nodes.id", ondelete="CASCADE"),
        primary_key=True,
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


# ---------------------------------------------------------------------------
# 4. 题库主表、历史版本与题目-考点关联
# ---------------------------------------------------------------------------


class Question(Base):
    """公共题库主表（SSOT）。"""

    __tablename__ = "questions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    subject: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    grade_level: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    grade_detail: Mapped[str | None] = mapped_column(String(32), nullable=True)
    question_type: Mapped[str] = mapped_column(String(32), nullable=False)
    difficulty: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=3)
    stem_md: Mapped[str] = mapped_column(Text, nullable=False)
    stem_plain: Mapped[str] = mapped_column(Text, nullable=False)
    answer_md: Mapped[str] = mapped_column(Text, nullable=False)
    solution_md: Mapped[str] = mapped_column(Text, nullable=False)
    media_keys: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    content_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    license_scope: Mapped[str] = mapped_column(String(32), nullable=False, default="internal_only")
    publish_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="draft", index=True
    )  # draft | published | withdrawn
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    vector_sync_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("question_import_batches.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source_note: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("difficulty BETWEEN 1 AND 5", name="chk_questions_difficulty"),
        CheckConstraint(
            "grade_level IN ('primary', 'junior_high', 'high_school')",
            name="chk_questions_grade_level",
        ),
        CheckConstraint(
            "publish_status IN ('draft', 'published', 'withdrawn')",
            name="chk_questions_publish_status",
        ),
    )


class QuestionVersion(Base):
    """题库内容版本历史表（支持发布回滚与审校追溯）。"""

    __tablename__ = "question_versions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    question_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("questions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    stem_md: Mapped[str] = mapped_column(Text, nullable=False)
    stem_plain: Mapped[str] = mapped_column(Text, nullable=False)
    answer_md: Mapped[str] = mapped_column(Text, nullable=False)
    solution_md: Mapped[str] = mapped_column(Text, nullable=False)
    media_keys: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    change_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    editor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("question_id", "version_no", name="uq_question_versions_qid_ver"),
    )


class QuestionExamPoint(Base):
    """题目-考点关联表（支持人工保护、置信度与版本对齐）。"""

    __tablename__ = "question_exam_points"

    question_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("questions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    question_ver: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    exam_point_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("exam_points.id", ondelete="CASCADE"),
        primary_key=True,
    )
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    tagged_by: Mapped[str] = mapped_column(String(32), nullable=False, default="haystack_ai")  # haystack_ai | human
    reviewer_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)

    __table_args__ = (
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="chk_qep_confidence"),
    )


class QuestionImportBatch(Base):
    """公共题库批量导入与 AI 采集批次追踪表。"""

    __tablename__ = "question_import_batches"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_type: Mapped[str] = mapped_column(String(24), nullable=False)
    source_ref: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", index=True)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    total_fetched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    imported_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicate_exact_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicate_semantic_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_samples_json: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    created_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now(), index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'cancelled')",
            name="chk_q_import_batches_status",
        ),
    )


# ---------------------------------------------------------------------------
# 5. 私有媒体、解题运行、快照与模型用量明细
# ---------------------------------------------------------------------------


class MediaAsset(Base):
    """私有媒体资产表（仅存对象键、归属与到期时间，不存长期公开 URL）。"""

    __tablename__ = "media_assets"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default", index=True)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    object_key: Mapped[str] = mapped_column(Text, nullable=False)
    purpose: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # upload_raw | crop_raw | crop_bleached
    mime_type: Mapped[str] = mapped_column(String(64), nullable=False, default="image/jpeg")
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    width: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    height: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )


class SolveRun(Base):
    """解题运行主表（含幂等键、版本、方法摘要与冻结步骤）。"""

    __tablename__ = "solve_runs"

    solve_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    input_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    parent_solve_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("solve_runs.solve_id", ondelete="SET NULL"),
        nullable=True,
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    action: Mapped[str] = mapped_column(
        String(32), nullable=False, default="solve"
    )  # solve | text_re_solve | retry_method | followup
    asset_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("media_assets.id", ondelete="SET NULL"),
        nullable=True,
    )
    published_qid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("questions.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    modality: Mapped[str | None] = mapped_column(String(16), nullable=True)
    retrieval_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    verification_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    prompt_versions: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    method_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    frozen_steps: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    trace_metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    last_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "owner_id", "request_id", name="uq_solve_runs_idempotency"),
    )


class SolveSnapshot(Base):
    """解题可见快照表（用于断线重连恢复与一题多解历史回看）。"""

    __tablename__ = "solve_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    solve_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("solve_runs.solve_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    perception_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    idea_md: Mapped[str] = mapped_column(Text, nullable=False, default="")
    steps_json: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    answer_md: Mapped[str] = mapped_column(Text, nullable=False, default="")
    pitfalls_json: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    exam_points_json: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    related_questions_json: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    cropped_diagrams_json: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    last_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("solve_id", "revision", name="uq_solve_snapshots_sid_rev"),
    )


class ModelCall(Base):
    """上游模型调用明细与成本记账表（含失败、超时与重试，严格按第 4.4 节核算）。"""

    __tablename__ = "model_calls"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    solve_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("solve_runs.solve_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    owner_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    role_key: Mapped[str] = mapped_column(String(32), nullable=False)  # vision | coach | diagram | embedding
    stage: Mapped[str] = mapped_column(String(32), nullable=False)  # perception | solve | step_explain | embedding | tagger
    provider: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    model_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="ok")  # ok | timeout | error | cancelled
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now(), index=True
    )


# ---------------------------------------------------------------------------
# 6. 四级步骤理解反馈与单步子流讲解缓存
# ---------------------------------------------------------------------------


class StepFeedbackLog(Base):
    """四级步骤理解反馈表（与 whole_feedback_tickets 整题工单彻底分离）。"""

    __tablename__ = "step_feedback_logs"

    feedback_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    solve_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("solve_runs.solve_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    step_id: Mapped[str] = mapped_column(String(32), nullable=False)
    step_body_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    level: Mapped[str] = mapped_column(String(32), nullable=False)
    exam_point_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("owner_id", "request_id", name="uq_step_feedback_owner_req"),
        CheckConstraint(
            "level IN ('completely_lost', 'slightly_confused', 'understood', 'mastered')",
            name="chk_step_feedback_level",
        ),
    )


class StepExplanation(Base):
    """单步子流原地讲解记录与缓存表。"""

    __tablename__ = "step_explanations"

    explain_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    feedback_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("step_feedback_logs.feedback_id", ondelete="CASCADE"),
        nullable=False,
    )
    solve_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("solve_runs.solve_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    step_id: Mapped[str] = mapped_column(String(32), nullable=False)
    level: Mapped[str] = mapped_column(String(32), nullable=False)
    template_version: Mapped[str] = mapped_column(String(64), nullable=False)
    cache_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    content_md: Mapped[str | None] = mapped_column(Text, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "level IN ('completely_lost', 'slightly_confused')",
            name="chk_step_explanations_level",
        ),
    )


# ---------------------------------------------------------------------------
# 7. 错题本、作答记录与整题报错工单
# ---------------------------------------------------------------------------


class UserMistake(Base):
    """学生私有错题本（published_qid 与 private_stem_md 严格二选一）。"""

    __tablename__ = "user_mistakes"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    published_qid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("questions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    private_stem_md: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_media_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    diagram_refs_json: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list)
    user_wrong_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    error_source: Mapped[str] = mapped_column(
        String(16), nullable=False, default="self_reported"
    )  # self_reported | ai_suggested | confirmed
    mastery_level: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    next_review_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("mastery_level BETWEEN 0 AND 5", name="chk_user_mistakes_mastery"),
        CheckConstraint(
            "(published_qid IS NOT NULL) <> (private_stem_md IS NOT NULL)",
            name="chk_mistake_source",
        ),
        CheckConstraint(
            "error_source IN ('self_reported', 'ai_suggested', 'confirmed')",
            name="chk_user_mistakes_error_source",
        ),
    )


class MistakeAttempt(Base):
    """错题后续练习作答追加记录表。"""

    __tablename__ = "mistake_attempts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    mistake_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_mistakes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    submitted_answer: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    used_hint: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    time_spent_sec: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )


class WholeFeedbackTicket(Base):
    """整题报错工单表（对应 mvp/ 的 sp_feedback，管理员处理置 closed=True）。"""

    __tablename__ = "whole_feedback_tickets"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    solve_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("solve_runs.solve_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    category: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # stem_error | reasoning_error | out_of_grade | exam_point_error | other
    detail_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    closed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    admin_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    handled_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )


# ---------------------------------------------------------------------------
# 8. 事务发件箱、后台配置槽位、检索状态与删除审计清单
# ---------------------------------------------------------------------------


class IndexOutbox(Base):
    """事务发件箱表（与业务发布同事务提交，确保 pgvector 索引最终一致）。"""

    __tablename__ = "index_outbox"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)  # question | exam_point
    entity_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    entity_version: Mapped[int] = mapped_column(Integer, nullable=False)
    op_type: Mapped[str] = mapped_column(String(16), nullable=False)  # upsert | delete
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending"
    )  # pending | processing | done | dead_letter
    retry_count: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_retry_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint("entity_type IN ('question', 'exam_point')", name="chk_outbox_entity_type"),
        CheckConstraint("op_type IN ('upsert', 'delete')", name="chk_outbox_op_type"),
        CheckConstraint(
            "status IN ('pending', 'processing', 'done', 'dead_letter')",
            name="chk_outbox_status",
        ),
        Index(
            "idx_outbox_pending",
            "status",
            "next_retry_at",
            postgresql_where=text("status IN ('pending', 'processing')"),
        ),
    )


class ModelConfig(Base):
    """四角色模型与加密密钥配置表（严禁明文存储 API Key）。"""

    __tablename__ = "model_configs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    role_key: Mapped[str] = mapped_column(
        String(32), nullable=False, unique=True
    )  # vision | coach | diagram | embedding
    provider: Mapped[str] = mapped_column(String(64), nullable=False, default="openai_compatible")
    model_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    base_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    api_key_encrypted: Mapped[str] = mapped_column(Text, nullable=False, default="")
    supports_vision: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    supports_structured_output: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    embedding_dim: Mapped[int | None] = mapped_column(Integer, nullable=True)
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.1)
    timeout_sec: Mapped[float] = mapped_column(Float, nullable=False, default=30.0)
    extra_params: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "role_key IN ('vision', 'coach', 'diagram', 'embedding')",
            name="chk_model_configs_role_key",
        ),
    )


class SpeechConfig(Base):
    """语音设置单独存储，复用的千问凭据只在请求时解析。"""
    __tablename__ = "speech_config"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    voice: Mapped[str] = mapped_column(String(128), nullable=False)
    rate: Mapped[float] = mapped_column(Float, nullable=False)
    autoplay: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cache_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    api_key_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    __table_args__ = (CheckConstraint("id = 1", name="chk_speech_singleton"),)


class PromptPlugin(Base):
    """五层 Prompt 编译器插件表（L1–L5 声明式规则与版本发布）。"""

    __tablename__ = "prompt_plugins"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    layer: Mapped[str] = mapped_column(String(8), nullable=False)  # L1 | L2 | L3 | L4 | L5
    plugin_key: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    content_md: Mapped[str] = mapped_column(Text, nullable=False, default="")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="draft"
    )  # draft | published | archived
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("layer", "plugin_key", "version", name="uq_prompt_plugins_layer_key_ver"),
        CheckConstraint("layer IN ('L1', 'L2', 'L3', 'L4', 'L5')", name="chk_prompt_plugins_layer"),
        CheckConstraint(
            "status IN ('draft', 'published', 'archived')",
            name="chk_prompt_plugins_status",
        ),
    )


class StepExplainTemplate(Base):
    """单步原地讲解独立模板表（深度拆解 <=250 字 / 关键点拨 <=150 字）。"""

    __tablename__ = "step_explain_templates"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    level: Mapped[str] = mapped_column(String(32), nullable=False)  # completely_lost | slightly_confused
    template_version: Mapped[str] = mapped_column(String(64), nullable=False)
    system_prompt_md: Mapped[str] = mapped_column(Text, nullable=False)
    user_prompt_template: Mapped[str] = mapped_column(Text, nullable=False)
    max_chars: Mapped[int] = mapped_column(Integer, nullable=False, default=250)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="published")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("level", "template_version", name="uq_step_explain_templates_level_ver"),
        CheckConstraint(
            "level IN ('completely_lost', 'slightly_confused')",
            name="chk_step_explain_templates_level",
        ),
    )


class RetrievalConfig(Base):
    """检索与路由全局策略表（单行或命名配置）。"""

    __tablename__ = "retrieval_config"

    config_key: Mapped[str] = mapped_column(String(64), primary_key=True, default="default")
    retrieval_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="concurrent"
    )  # concurrent | textbook_grounded
    top_k_exam_points: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=10)
    top_k_questions: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=10)
    max_display_exam_points: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=3)
    confidence_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=0.75)
    retrieval_timeout_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=1500)
    allow_text_only_routing: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    tutoring_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="direct")  # direct | socratic
    export_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )


class RetrievalState(Base):
    """向量索引运行状态表（记录当前活跃向量模型、维度与上次对账时间）。"""

    __tablename__ = "retrieval_state"

    index_name: Mapped[str] = mapped_column(
        String(64), primary_key=True
    )  # haystack_exam_points_vec | haystack_questions_vec
    embedding_model: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    embedding_dim: Mapped[int] = mapped_column(Integer, nullable=False, default=768)
    active_table_name: Mapped[str] = mapped_column(String(64), nullable=False)
    indexed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="empty")  # empty | ready | rebuilding
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_reconciled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )


class DeletionAuditLog(Base):
    """个人数据删除审计与备份恢复重放清单表（第 13.2 节）。"""

    __tablename__ = "deletion_audit_log"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False, default="default")
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    resource_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # media_asset | solve_run | user_mistake | user_account
    resource_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(String(64), nullable=False, default="user_request")
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="revoked"
    )  # revoked | purged | replayed
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ---------------------------------------------------------------------------
# 9. 教材目录与知识点教材坐标挂载表（China-Textbook-New）
# ---------------------------------------------------------------------------


class TextbookCatalog(Base):
    """官方教材目录与课标 TOC 缓存表。"""

    __tablename__ = "textbook_catalog"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    stage: Mapped[str] = mapped_column(String(16), nullable=False)  # primary | junior_high
    subject: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    subject_label: Mapped[str] = mapped_column(String(32), nullable=False)
    grade: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    volume: Mapped[str] = mapped_column(String(32), nullable=False)
    edition: Mapped[str] = mapped_column(String(64), nullable=False)
    status_label: Mapped[str] = mapped_column(String(64), nullable=False)
    is_revised_2022: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    pages: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    bytes: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer(), "sqlite"),
        nullable=False,
        default=0,
        server_default="0",
    )
    repo_path: Mapped[str] = mapped_column(String(256), nullable=False)
    platform_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    kebiao_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_name: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    toc_json: Mapped[list[Any]] = mapped_column(JSONType, nullable=False, default=list, server_default="[]")
    toc_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow, server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "stage IN ('primary', 'junior_high') OR (stage = 'high_school' AND grade = 0 AND pages = 0 AND status_label = 'K12-KGraph 章节索引')",
            name="chk_textbook_catalog_stage",
        ),
        CheckConstraint(
            "grade BETWEEN 1 AND 12 OR (stage = 'high_school' AND grade = 0 AND pages = 0 AND status_label = 'K12-KGraph 章节索引')",
            name="chk_textbook_catalog_grade",
        ),
    )


class KnowledgeTextbookRef(Base):
    """知识点与教材章节页码坐标关联表。"""

    __tablename__ = "knowledge_textbook_refs"

    knowledge_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("knowledge_nodes.id", ondelete="CASCADE"),
        primary_key=True,
    )
    textbook_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("textbook_catalog.id", ondelete="CASCADE"),
        primary_key=True,
    )
    chapter_title: Mapped[str] = mapped_column(String(200), primary_key=True)
    page_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    match_method: Mapped[str] = mapped_column(
        String(32), nullable=False
    )  # exact | contains | token | chapter_prefix
    match_score: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)

    __table_args__ = (
        CheckConstraint(
            "match_method IN ('exact', 'contains', 'token', 'chapter_prefix')",
            name="chk_knowledge_textbook_refs_match_method",
        ),
        Index("idx_knowledge_textbook_refs_textbook", "textbook_id"),
    )
