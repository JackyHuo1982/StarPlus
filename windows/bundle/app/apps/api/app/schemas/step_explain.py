"""四级步骤理解反馈与单步原地子流讲解 Schema（对齐第 8.1–8.2、9.3–9.4 节）。"""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import StepExplainLevel, StepFeedbackLevel


class StepFeedbackRequest(BaseModel):
    """POST /api/v2/telemetry/step-feedback 请求体。"""

    solve_id: uuid.UUID
    revision: int = Field(default=1, ge=1)
    step_id: str = Field(min_length=1, max_length=32, description="如 s1, s2")
    level: StepFeedbackLevel
    request_id: str = Field(min_length=1, max_length=128, description="客户端幂等请求号")
    exam_point_code: str | None = Field(
        default=None,
        max_length=64,
        description="仅当该步骤精确绑定某一考点时填充",
    )


class StepFeedbackResponse(BaseModel):
    """POST /api/v2/telemetry/step-feedback 响应体。"""

    feedback_id: uuid.UUID
    solve_id: uuid.UUID
    revision: int
    step_id: str
    level: StepFeedbackLevel
    triggers_explain: bool = Field(
        description="completely_lost / slightly_confused 为 true；understood / mastered 为 false（零模型调用）"
    )
    deduplicated: bool = False


class StepExplainStreamRequest(BaseModel):
    """POST /api/v2/solve/step-explain/stream 请求体（仅接受负向两级）。"""

    solve_id: uuid.UUID
    revision: int = Field(default=1, ge=1)
    step_id: str = Field(min_length=1, max_length=32)
    feedback_id: uuid.UUID
    request_id: str = Field(min_length=1, max_length=128)
    level: StepExplainLevel


class BaseExplainEvent(BaseModel):
    """单步子流 SSE 公共字段。"""

    solve_id: str
    revision: int = Field(ge=1)
    step_id: str
    feedback_id: str
    explain_request_id: str
    level: StepExplainLevel
    seq: int = Field(ge=1)


class ExplainStartedEvent(BaseExplainEvent):
    """event: explain_started"""

    from_cache: bool = False


class ExplainChunkEvent(BaseExplainEvent):
    """event: explain_chunk"""

    delta: str = ""


class ExplainDoneEvent(BaseExplainEvent):
    """event: explain_done"""

    status: Literal["completed", "cancelled"] = "completed"
    from_cache: bool = False


class ExplainErrorEvent(BaseExplainEvent):
    """event: explain_error"""

    code: str
    message: str
