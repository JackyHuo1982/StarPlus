"""考点体系、题库、DAG 知识点图谱与错题本/复习 Schema。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import GradeLevel


# ---------------------------------------------------------------------------
# 知识点图谱（DAG）
# ---------------------------------------------------------------------------


class KnowledgeNodeCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    subject: str = Field(min_length=1, max_length=32)
    grade_level: GradeLevel
    grade_detail: str | None = Field(default=None, max_length=32)
    node_level: int = Field(default=3, ge=1, le=6)


class KnowledgeNodeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    subject: str
    grade_level: GradeLevel
    grade_detail: str | None = None
    node_level: int
    graph_version: int
    created_at: datetime


class KnowledgeEdgeCreate(BaseModel):
    source_id: uuid.UUID
    target_id: uuid.UUID
    relation_type: Literal["PREREQUISITE", "RELATED"] = "PREREQUISITE"
    weight: float = Field(default=1.0, gt=0.0, le=10.0)


# ---------------------------------------------------------------------------
# 标准公共考点（已发布持续有效，无停用删除操作）
# ---------------------------------------------------------------------------


class ExamPointCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    subject: str = Field(min_length=1, max_length=32)
    grade_level: GradeLevel
    syllabus_version: str = Field(default="通用版", max_length=64)
    definition_md: str = ""
    distinguish_hint: str = ""
    common_pitfalls: list[str] = Field(default_factory=list)
    general_tips: list[str] = Field(default_factory=list)


class ExamPointUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    definition_md: str | None = None
    distinguish_hint: str | None = None
    common_pitfalls: list[str] | None = None
    general_tips: list[str] | None = None


class ExamPointResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    name: str
    subject: str
    grade_level: GradeLevel
    syllabus_version: str
    definition_md: str
    distinguish_hint: str
    common_pitfalls: list[str]
    general_tips: list[str]
    content_version: int
    status: str


# ---------------------------------------------------------------------------
# 公共题库与版本
# ---------------------------------------------------------------------------


class QuestionCreate(BaseModel):
    subject: str = Field(min_length=1, max_length=32)
    grade_level: GradeLevel
    grade_detail: str | None = Field(default=None, max_length=32)
    question_type: str = Field(min_length=1, max_length=32)
    difficulty: int = Field(default=3, ge=1, le=5)
    stem_md: str = Field(min_length=1)
    stem_plain: str | None = None
    answer_md: str = Field(min_length=1)
    solution_md: str = Field(min_length=1)
    media_keys: list[str] = Field(default_factory=list)
    license_scope: str = Field(default="internal_only", max_length=32)


class QuestionUpdate(BaseModel):
    grade_detail: str | None = None
    question_type: str | None = None
    difficulty: int | None = Field(default=None, ge=1, le=5)
    stem_md: str | None = None
    stem_plain: str | None = None
    answer_md: str | None = None
    solution_md: str | None = None
    media_keys: list[str] | None = None
    publish_status: Literal["draft", "published", "withdrawn"] | None = None
    change_note: str = ""


class QuestionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    subject: str
    grade_level: GradeLevel
    grade_detail: str | None = None
    question_type: str
    difficulty: int
    stem_md: str
    stem_plain: str
    answer_md: str
    solution_md: str
    media_keys: list[str]
    license_scope: str
    publish_status: str
    current_version: int
    vector_sync_status: str
    import_batch_id: uuid.UUID | None = None
    source_note: str | None = None
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# 私有错题本与练习作答
# ---------------------------------------------------------------------------


class UserMistakeCreate(BaseModel):
    """POST /api/v2/mistakes（published_qid 与 private_stem_md 必须二选一）。"""

    published_qid: uuid.UUID | None = None
    private_stem_md: str | None = None
    solve_id: uuid.UUID | None = None
    original_media_key: str | None = None
    diagram_refs: list[dict[str, Any]] = Field(default_factory=list)
    user_wrong_answer: str | None = None
    error_type: str | None = Field(default=None, max_length=32)
    error_source: Literal["self_reported", "ai_suggested", "confirmed"] = "self_reported"

    @model_validator(mode="after")
    def _validate_exclusive_source(self) -> UserMistakeCreate:
        has_pub = self.published_qid is not None
        has_priv = bool(self.private_stem_md and self.private_stem_md.strip())
        if has_pub == has_priv:
            raise ValueError("published_qid 与 private_stem_md 必须且只能提供一个")
        return self


class UserMistakeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    published_qid: uuid.UUID | None = None
    private_stem_md: str | None = None
    display_stem_md: str | None = None
    original_media_key: str | None = None
    diagram_refs: list[dict[str, Any]] = Field(default_factory=list)
    user_wrong_answer: str | None = None
    error_type: str | None = None
    error_source: str
    mastery_level: int
    next_review_at: datetime | None = None
    status: str
    created_at: datetime


class MistakeAttemptCreate(BaseModel):
    """POST /api/v2/mistakes/{id}/attempts"""

    submitted_answer: str = Field(min_length=1, max_length=4000)
    is_correct: bool
    used_hint: bool = False
    time_spent_sec: int = Field(default=0, ge=0)


class MistakeAttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    mistake_id: uuid.UUID
    submitted_answer: str
    is_correct: bool
    used_hint: bool
    time_spent_sec: int
    created_at: datetime
