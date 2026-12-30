"""通用枚举类型、错误模型与健康检查响应 Schema。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# 试题适用学段枚举（严禁用账号年级填充）
GradeLevel = Literal["primary", "junior_high", "high_school"]

# 是否必须依赖原图
DiagramRequired = Literal["yes", "no", "unknown"]

# 四级步骤理解反馈枚举（架构文档 8.1 节）
StepFeedbackLevel = Literal[
    "completely_lost",
    "slightly_confused",
    "understood",
    "mastered",
]

# 允许触发单步子流的两种负向理解等级
StepExplainLevel = Literal["completely_lost", "slightly_confused"]

# 解题运行状态与终态
SolveStatus = Literal[
    "pending",
    "fast_hit",
    "perceiving",
    "fanning_out",
    "verifying",
    "non_question",
    "needs_confirmation",
    "completed",
    "cancelled",
    "failed",
]

# 解题动作类型
SolveAction = Literal["solve", "text_re_solve", "retry_method", "followup"]

# 沙箱验算状态
VerificationStatus = Literal[
    "verified_pass",
    "verified_conflict",
    "unsupported",
    "timeout",
    "needs_review",
    "error",
]

# B 路检索状态
RetrievalStatus = Literal["ok", "empty", "fallback_text", "timeout", "error", "skipped"]

# 模态路由结果
Modality = Literal["text_only", "multimodal"]

# 四大独立模型角色键
ModelRoleKey = Literal["vision", "coach", "diagram", "embedding"]

# 五层 Prompt 插槽枚举
PromptLayer = Literal["L1", "L2", "L3", "L4", "L5"]

# 内部标准错误码（架构文档 9.5 节）
ErrorCode = Literal[
    "PERCEPTION_TIMEOUT",
    "UPSTREAM_TIMEOUT",
    "UPSTREAM_ERROR",
    "DIAGRAM_MISSING",
    "VERIFICATION_CONFLICT",
    "EXPLAIN_STEP_NOT_READY",
    "IDEMPOTENCY_CONFLICT",
    "RATE_LIMITED",
    "INVALID_MEDIA",
    "FORBIDDEN",
    "NOT_FOUND",
]


class ErrorResponse(BaseModel):
    """标准 HTTP 错误响应体。"""

    code: str
    message: str
    detail: str | None = None


class HealthzResponse(BaseModel):
    """GET /healthz 探针响应。"""

    status: Literal["ok", "degraded", "error"]
    app_version: str
    protocol_version: str
    db_dialect: str
    db_ok: bool
    pgvector_enabled: bool = False
    redis_ok: bool
    redis_mode: Literal["redis", "memory_fallback", "unavailable"]
    mock_mode: bool = False
    outbox_pending_count: int = Field(default=0, ge=0)
