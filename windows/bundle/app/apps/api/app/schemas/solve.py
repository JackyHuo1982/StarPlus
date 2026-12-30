"""主解题流请求、结构化四段解答与全部主流 SSE 事件载荷 Schema（对齐第 5.4、9.1–9.4 节）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import (
    DiagramRequired,
    GradeLevel,
    Modality,
    RetrievalStatus,
    SolveAction,
    SolveStatus,
    VerificationStatus,
)
from app.schemas.perception import CroppedDiagramRef


# ---------------------------------------------------------------------------
# 请求体 Schema
# ---------------------------------------------------------------------------


class SolveStreamRequest(BaseModel):
    """POST /api/v2/solve/stream 请求体。

    注意：严禁接收前端传入的账号年级或默认学科用于模型推理；
    如为换种解法（retry_method）或追问（followup），通过 parent_solve_id 继承服务端题面。
    """

    request_id: str = Field(min_length=1, max_length=128, description="客户端幂等请求号")
    asset_id: uuid.UUID | None = Field(default=None, description="经 POST /api/v2/assets 上传的私有图片 ID")
    question_id: uuid.UUID | None = Field(default=None, description="可选：直接指定已发布公共题 ID")
    parent_solve_id: uuid.UUID | None = Field(default=None, description="换解法或追问时的父解题 ID")
    action: SolveAction = Field(default="solve")
    followup_text: str | None = Field(default=None, max_length=2000, description="整题追问文本")
    retrieval_mode: Literal["concurrent", "textbook_grounded"] | None = Field(
        default=None,
        description="默认走后台配置 concurrent；可选 textbook_grounded",
    )
    bypass_fast_hit: bool = Field(
        default=False,
        description="专项模型验收/回归测试时显式绕过原图指纹快速命中短路",
    )


class SolveTextStreamRequest(BaseModel):
    """POST /api/v2/solve/text/stream 修订题干重解请求体。"""

    request_id: str = Field(min_length=1, max_length=128)
    parent_solve_id: uuid.UUID | None = Field(default=None)
    source_revision: int = Field(default=1, ge=1)
    stem_md: str = Field(min_length=1, max_length=8000, description="用户修订后的题干文本")
    grade: GradeLevel | None = Field(default=None, description="可选：试题适用学段")
    subject: str | None = Field(default=None, max_length=32)
    question_type: str | None = Field(default=None, max_length=32)
    retrieval_mode: Literal["concurrent", "textbook_grounded"] | None = Field(default=None)


class WholeFeedbackCreateRequest(BaseModel):
    """POST /api/v2/solves/{sid}/feedback 整题纠错工单请求体。"""

    revision: int = Field(default=1, ge=1)
    category: Literal[
        "stem_error",
        "reasoning_error",
        "out_of_grade",
        "exam_point_error",
        "other",
    ]
    detail_text: str = Field(default="", max_length=2000)


# ---------------------------------------------------------------------------
# 结构化四段解答与一题多解方法摘要
# ---------------------------------------------------------------------------


class StructuredSolution(BaseModel):
    """LLM 2 统一四段式解答输出结构（架构文档 5.4 节）。"""

    idea: str = Field(default="", description="解题思路")
    steps: list[str] = Field(default_factory=list, description="详细分步解答")
    answer: str = Field(default="", description="最终答案")
    pitfalls: list[str] = Field(default_factory=list, description="本题专属易错点")


class MethodSummary(BaseModel):
    """一题多解实质方法摘要（架构文档 8.3 节）。"""

    method_name: str = Field(min_length=1, max_length=128, description="简短方法名")
    key_theorems: list[str] = Field(default_factory=list, description="关键依据定理/公式")
    key_transform: str = Field(default="", max_length=500, description="关键变换或辅助线构造")


# ---------------------------------------------------------------------------
# 主流 SSE 事件载荷 Schema（严格对齐第 9.3、9.4 节）
# ---------------------------------------------------------------------------


class BaseSolveEvent(BaseModel):
    """主流 SSE 事件公共头。"""

    solve_id: str
    revision: int = Field(default=1, ge=1)
    seq: int = Field(ge=1)


class SolveStartedEvent(BaseSolveEvent):
    """event: solve_started"""

    mode: Literal["concurrent", "textbook_grounded", "fast_hit"] = "concurrent"
    action: SolveAction = "solve"


class PerceptionDoneEvent(BaseSolveEvent):
    """event: perception_done"""

    is_question: bool | None = True
    grade: GradeLevel | None = None
    subject: str | None = None
    question_type: str | None = None
    stem_md: str = ""
    has_diagram: bool = False
    diagram_required: DiagramRequired = "unknown"
    boxes: list[list[float]] = Field(default_factory=list)
    features: list[str] = Field(default_factory=list)
    uncertain_spans: list[str] = Field(default_factory=list)
    student_work_detected: bool = False
    quality_flags: list[str] = Field(default_factory=list)
    cropped_diagrams: list[CroppedDiagramRef] = Field(default_factory=list)


class DiagramReadyEvent(BaseSolveEvent):
    """event: diagram_ready"""

    cropped_diagrams: list[CroppedDiagramRef] = Field(default_factory=list)


class NeedsConfirmationEvent(BaseSolveEvent):
    """event: needs_confirmation"""

    reason: str
    uncertain_spans: list[str] = Field(default_factory=list)
    missing_details: list[str] = Field(default_factory=list)


class ExamPointCard(BaseModel):
    """独立标准考点卡片（通用易错点与策略来自 PG 考点库，不由 LLM 1 生成）。"""

    code: str
    name: str
    subject: str | None = None
    grade_level: GradeLevel | None = None
    common_pitfalls: list[str] = Field(default_factory=list)
    general_tips: list[str] = Field(default_factory=list)
    source_version: str = ""


class ExamPointsReadyEvent(BaseSolveEvent):
    """event: exam_points_ready"""

    source_version: str = ""
    exam_points: list[ExamPointCard] = Field(default_factory=list)


class RelatedQuestionItem(BaseModel):
    """相似练习题推荐项（仅已发布公共题，且排除原题）。"""

    question_id: uuid.UUID
    subject: str
    grade_level: GradeLevel
    question_type: str
    difficulty: int = Field(ge=1, le=5)
    stem_md: str
    score: float = Field(default=0.0, ge=0.0, le=1.0)


class RelatedQuestionsEvent(BaseSolveEvent):
    """event: related_questions"""

    items: list[RelatedQuestionItem] = Field(default_factory=list)


class LlmChunkEvent(BaseSolveEvent):
    """event: llm_chunk"""

    section: Literal["idea", "steps", "answer", "pitfalls"]
    index: int = Field(default=0, ge=0)
    step_id: str | None = Field(default=None, description="steps 栏目对应 s1, s2, ...")
    phase: Literal["start", "delta", "done"] = "delta"
    delta: str = ""


class VerifyDoneEvent(BaseSolveEvent):
    """event: verify_done"""

    scope: str = "math_ast_sandbox"
    verification_status: VerificationStatus = "unsupported"
    summary: str = ""


class LlmResetEvent(BaseSolveEvent):
    """event: llm_reset（验算推翻前文或重建版本时撤回旧版与子解释）"""

    reason: str
    old_revision: int = Field(ge=1)
    new_revision: int = Field(ge=2)


class WarningEvent(BaseSolveEvent):
    """event: warning（局部可恢复降级提示）"""

    code: str
    stage: str
    message: str


class SolveDoneEvent(BaseSolveEvent):
    """event: solve_done（本轮计算唯一终态；绝不打断运行中的单步子流）"""

    status: Literal["completed", "needs_confirmation", "failed", "cancelled"]
    retrieval_status: RetrievalStatus = "empty"
    verification_status: VerificationStatus = "unsupported"
    modality: Modality | None = None
    error_code: str | None = None
    usage_summary: dict[str, Any] = Field(
        default_factory=dict,
        description="脱敏摘要（不含模型费用明细与供应商密钥）",
    )


# ---------------------------------------------------------------------------
# 快照查询与取消响应
# ---------------------------------------------------------------------------


class SolveSnapshotResponse(BaseModel):
    """GET /api/v2/solves/{sid} 断线重连与状态快照响应。"""

    solve_id: uuid.UUID
    revision: int
    status: SolveStatus
    modality: Modality | None = None
    retrieval_status: RetrievalStatus | None = None
    verification_status: VerificationStatus | None = None
    last_seq: int
    perception: dict[str, Any] = Field(default_factory=dict)
    idea_md: str = ""
    steps: list[dict[str, Any]] = Field(default_factory=list)
    answer_md: str = ""
    pitfalls: list[str] = Field(default_factory=list)
    exam_points: list[dict[str, Any]] = Field(default_factory=list)
    related_questions: list[dict[str, Any]] = Field(default_factory=list)
    cropped_diagrams: list[dict[str, Any]] = Field(default_factory=list)
    frozen_steps: dict[str, Any] = Field(default_factory=dict)
    method_summary: dict[str, Any] | None = None
    updated_at: datetime | None = None
