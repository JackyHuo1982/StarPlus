"""管理后台 Schema：四角色模型/密钥配置、Prompt 插件、单步讲解模板、检索策略与工单管理。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import ModelRoleKey, PromptLayer, StepExplainLevel


# ---------------------------------------------------------------------------
# 四角色模型与密钥管理（响应绝不返回明文或密文 API Key，仅返回 has_api_key）
# ---------------------------------------------------------------------------


class AdminModelConfigUpsert(BaseModel):
    role_key: ModelRoleKey
    provider: str = Field(default="openai_compatible", max_length=64)
    model_name: str = Field(default="", max_length=128)
    base_url: str = Field(default="", max_length=512)
    api_key: str | None = Field(
        default=None,
        description="仅写入时提交，服务端立即加密存储；传 None 表示保持原密钥不变",
    )
    supports_vision: bool = False
    supports_structured_output: bool = True
    embedding_dim: int | None = Field(default=None, ge=64, le=4096)
    temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    timeout_sec: float = Field(default=30.0, ge=1.0, le=120.0)
    extra_params: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True


class AdminModelConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    role_key: ModelRoleKey
    provider: str
    model_name: str
    base_url: str
    has_api_key: bool = False
    api_key_masked: str = ""
    supports_vision: bool
    supports_structured_output: bool
    embedding_dim: int | None = None
    temperature: float
    timeout_sec: float
    extra_params: dict[str, Any] = Field(default_factory=dict)
    enabled: bool
    version: int
    updated_at: datetime


class AdminOptionsResponse(BaseModel):
    """GET /api/options 面向学生端返回四角色模型编号（绝不含密钥与服务地址）。"""

    roles: dict[ModelRoleKey, str]
    tutoring_mode: Literal["direct", "socratic"] = "direct"
    export_enabled: bool = True
    mock_mode: bool = False


# ---------------------------------------------------------------------------
# 五层 Prompt 插件管理
# ---------------------------------------------------------------------------


class PromptPluginUpsert(BaseModel):
    layer: PromptLayer
    plugin_key: str = Field(min_length=1, max_length=64)
    title: str = Field(default="", max_length=128)
    content_md: str = Field(default="")
    status: Literal["draft", "published", "archived"] = "draft"
    is_active: bool = False


class PromptPluginResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    layer: PromptLayer
    plugin_key: str
    title: str
    content_md: str
    version: int
    status: str
    is_active: bool
    updated_at: datetime


# ---------------------------------------------------------------------------
# 单步原地讲解模板管理
# ---------------------------------------------------------------------------


class StepExplainTemplateUpsert(BaseModel):
    level: StepExplainLevel
    template_version: str = Field(min_length=1, max_length=64)
    system_prompt_md: str = Field(min_length=1)
    user_prompt_template: str = Field(min_length=1)
    max_chars: int = Field(default=250, ge=50, le=600)
    status: Literal["draft", "published", "archived"] = "published"
    is_active: bool = True


class StepExplainTemplateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    level: StepExplainLevel
    template_version: str
    system_prompt_md: str
    user_prompt_template: str
    max_chars: int
    status: str
    is_active: bool
    updated_at: datetime


# ---------------------------------------------------------------------------
# 检索策略与索引状态
# ---------------------------------------------------------------------------


class RetrievalConfigUpdate(BaseModel):
    retrieval_mode: Literal["concurrent", "textbook_grounded"] | None = None
    top_k_exam_points: int | None = Field(default=None, ge=1, le=50)
    top_k_questions: int | None = Field(default=None, ge=1, le=50)
    max_display_exam_points: int | None = Field(default=None, ge=1, le=5)
    confidence_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    retrieval_timeout_ms: int | None = Field(default=None, ge=200, le=10000)
    allow_text_only_routing: bool | None = None
    tutoring_mode: Literal["direct", "socratic"] | None = None
    export_enabled: bool | None = None


class RetrievalConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    config_key: str
    retrieval_mode: str
    top_k_exam_points: int
    top_k_questions: int
    max_display_exam_points: int
    confidence_threshold: float
    retrieval_timeout_ms: int
    allow_text_only_routing: bool
    tutoring_mode: str
    export_enabled: bool
    updated_at: datetime


class RetrievalStateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    index_name: str
    embedding_model: str
    embedding_dim: int
    active_table_name: str
    indexed_count: int
    status: str
    last_synced_at: datetime | None = None
    last_reconciled_at: datetime | None = None
    updated_at: datetime


# ---------------------------------------------------------------------------
# 整题报错工单处理（closed=True 不自动修改公共题库）
# ---------------------------------------------------------------------------


class WholeFeedbackTicketResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    owner_id: uuid.UUID
    solve_id: uuid.UUID | None = None
    revision: int
    category: str
    detail_text: str
    closed: bool
    admin_note: str
    handled_at: datetime | None = None
    created_at: datetime


class WholeFeedbackTicketCloseRequest(BaseModel):
    closed: bool = True
    admin_note: str = Field(default="", max_length=2000)
