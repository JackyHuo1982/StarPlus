"""管理后台全量路由（全部挂 require_admin 强鉴权，对齐架构文档第 12 章）。

覆盖六大模块：
1. /api/admin/models            四角色模型与加密密钥配置 CRUD + 连通测试
2. /api/admin/prompts           五层 Prompt 插件管理 + 预览 + 发布 + 回滚
3. /api/admin/step-templates    单步原地讲解双模板配置
4. /api/admin/exam-points       公共考点管理（严格禁止停用/删除接口，无 DELETE 路由）
5. /api/admin/questions         题库 CRUD + 审核发布（同事务写 index_outbox）
   /api/admin/graph/nodes       知识点节点 CRUD
   /api/admin/graph/edges       知识点有向边 CRUD（调 add_knowledge_edge_safe 防环）
6. /api/admin/feedback          整题纠错工单查询 + 关闭（closed=True，不自动改公共题库）
   /api/admin/overview          系统健康态、模型绑定、index_outbox 积压、运行统计
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import (
    AuthPrincipal,
    SecretCipher,
    decrypt_secret,
    encrypt_secret,
    require_admin,
    validate_model_base_url,
)
from app.db.dag import KnowledgeCycleError, add_knowledge_edge_safe
from app.db.models import (
    ExamPoint,
    IndexOutbox,
    KnowledgeEdge,
    KnowledgeNode,
    ModelConfig,
    PromptPlugin,
    Question,
    QuestionImportBatch,
    QuestionVersion,
    RetrievalState,
    SolveRun,
    StepExplainTemplate,
    WholeFeedbackTicket,
)
from app.db.session import get_db_session
from app.schemas.catalog import (
    ExamPointCreate,
    ExamPointResponse,
    ExamPointUpdate,
    KnowledgeEdgeCreate,
    KnowledgeNodeCreate,
    KnowledgeNodeResponse,
    QuestionCreate,
    QuestionResponse,
    QuestionUpdate,
)
from app.schemas.common import ModelRoleKey, PromptLayer, StepExplainLevel
from app.services.model_registry import ModelRegistryService
from app.services.question_ingestor import (
    build_csv_template_bytes,
    build_xlsx_template_bytes,
    cancel_ai_ingest_job,
    run_tabular_batch_import,
    start_ai_ingest_job,
)

logger = get_logger(__name__)

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _strip_md_plain(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[`$*_#>\[\]()]", " ", text)).strip()


def _serialize_model_config(row: ModelConfig) -> dict[str, Any]:
    """序列化模型配置，严禁返回明文或密文 API Key，仅返回脱敏掩码。"""
    has_key = bool(row.api_key_encrypted)
    masked = ""
    if has_key:
        try:
            plain = decrypt_secret(row.api_key_encrypted)
            masked = SecretCipher.mask_secret(plain)
        except Exception:
            masked = "********"
    provider_mode = "real" if (row.enabled and row.model_name and row.base_url and has_key) else "mock"
    if isinstance(row.extra_params, dict) and row.extra_params.get("provider_mode") in ("mock", "real"):
        provider_mode = str(row.extra_params["provider_mode"])

    return {
        "id": str(row.id),
        "role": row.role_key,
        "role_key": row.role_key,
        "provider": row.provider,
        "provider_mode": provider_mode,
        "mode": provider_mode,
        "model_name": row.model_name,
        "base_url": row.base_url,
        "has_api_key": has_key,
        "api_key_masked": masked,
        "supports_vision": row.supports_vision,
        "supports_structured_output": row.supports_structured_output,
        "embedding_dim": row.embedding_dim,
        "temperature": row.temperature,
        "timeout_sec": row.timeout_sec,
        "extra_params": row.extra_params or {},
        "enabled": row.enabled,
        "version": row.version,
        "updated_at": row.updated_at,
    }


# ---------------------------------------------------------------------------
# 1. 模型与密钥管理（/api/admin/models）
# ---------------------------------------------------------------------------


class _ModelConfigBody(BaseModel):
    role_key: ModelRoleKey | None = None
    role: ModelRoleKey | None = None
    provider: str = Field(default="openai_compatible", max_length=64)
    provider_mode: Literal["mock", "real"] | None = None
    mode: Literal["mock", "real"] | None = None
    model_name: str = Field(default="", max_length=128)
    base_url: str = Field(default="", max_length=512)
    api_key: str | None = None
    supports_vision: bool | None = None
    supports_structured_output: bool | None = None
    embedding_dim: int | None = Field(default=None, ge=64, le=4096)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    timeout_sec: float | None = Field(default=None, ge=1.0, le=120.0)
    extra_params: dict[str, Any] | None = None
    enabled: bool | None = None


async def _upsert_model_role(
    session: AsyncSession,
    role_key: ModelRoleKey,
    body: _ModelConfigBody,
) -> dict[str, Any]:
    try:
        validated_base_url = validate_model_base_url(body.base_url)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"模型 base_url 校验失败: {exc}",
        ) from exc

    stmt = select(ModelConfig).where(ModelConfig.role_key == role_key)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        row = ModelConfig(
            role_key=role_key,
            provider=body.provider,
            model_name=body.model_name,
            base_url=validated_base_url,
            api_key_encrypted="",
            supports_vision=bool(body.supports_vision) if body.supports_vision is not None else role_key in ("vision", "diagram"),
            supports_structured_output=True if body.supports_structured_output is None else body.supports_structured_output,
            embedding_dim=body.embedding_dim if role_key == "embedding" else None,
            temperature=body.temperature if body.temperature is not None else (0.0 if role_key == "vision" else 0.1),
            timeout_sec=body.timeout_sec if body.timeout_sec is not None else 30.0,
            extra_params={},
            enabled=True if body.enabled is None else body.enabled,
            version=1,
        )
        session.add(row)
    else:
        row.provider = body.provider or row.provider
        row.model_name = body.model_name
        row.base_url = validated_base_url
        if body.supports_vision is not None:
            row.supports_vision = body.supports_vision
        if body.supports_structured_output is not None:
            row.supports_structured_output = body.supports_structured_output
        if body.embedding_dim is not None:
            row.embedding_dim = body.embedding_dim
        if body.temperature is not None:
            row.temperature = body.temperature
        if body.timeout_sec is not None:
            row.timeout_sec = body.timeout_sec
        if body.enabled is not None:
            row.enabled = body.enabled
        row.version += 1

    # 加密存储新密钥（传 None 或空串保持原密钥不变）
    if body.api_key is not None and body.api_key.strip():
        row.api_key_encrypted = encrypt_secret(body.api_key.strip())

    extra = dict(row.extra_params or {})
    if body.extra_params:
        extra.update(body.extra_params)
    mode = body.provider_mode or body.mode
    if mode in ("mock", "real"):
        extra["provider_mode"] = mode
        if body.enabled is None:
            row.enabled = mode == "real"
    row.extra_params = extra

    await session.commit()
    await session.refresh(row)
    return _serialize_model_config(row)


@router.get("/models")
async def list_admin_models(
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    rows = (await session.execute(select(ModelConfig).order_by(ModelConfig.role_key))).scalars().all()
    return [_serialize_model_config(r) for r in rows]


@router.put("/models")
@router.post("/models")
async def upsert_admin_model(
    body: _ModelConfigBody,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    role_key = body.role_key or body.role
    if role_key is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="缺少 role_key / role 字段")
    return await _upsert_model_role(session, role_key, body)


@router.put("/models/{role}")
async def upsert_admin_model_by_role(
    role: ModelRoleKey,
    body: _ModelConfigBody,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    return await _upsert_model_role(session, role, body)


@router.post("/models/{role}/test")
async def test_admin_model_connection(
    role: ModelRoleKey,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    registry = ModelRegistryService()
    return await registry.test_connection(session, role)


# ---------------------------------------------------------------------------
# 2. 五层 Prompt 插件管理（/api/admin/prompts）
# ---------------------------------------------------------------------------


class _PromptUpsertBody(BaseModel):
    layer: PromptLayer
    plugin_key: str | None = Field(default=None, max_length=64)
    key: str | None = Field(default=None, max_length=64)
    title: str = Field(default="", max_length=128)
    content_md: str | None = None
    content: str | None = None
    status: Literal["draft", "published", "archived"] | None = None
    publish: bool = False
    is_active: bool | None = None


class _PromptPreviewBody(BaseModel):
    layer: PromptLayer = "L1"
    key: str = ""
    content: str = ""
    subject: str = "math"
    grade: str = "junior_high"
    question_type: str = "equation"


def _serialize_prompt(p: PromptPlugin) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "layer": p.layer,
        "plugin_key": p.plugin_key,
        "key": p.plugin_key,
        "title": p.title,
        "content_md": p.content_md,
        "content": p.content_md,
        "version": p.version,
        "status": p.status,
        "is_active": p.is_active,
        "updated_at": p.updated_at,
    }


@router.get("/prompts")
async def list_admin_prompts(
    layer: PromptLayer | None = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    stmt = select(PromptPlugin)
    if layer is not None:
        stmt = stmt.where(PromptPlugin.layer == layer)
    stmt = stmt.order_by(PromptPlugin.layer, PromptPlugin.plugin_key, desc(PromptPlugin.version))
    rows = (await session.execute(stmt)).scalars().all()
    return [_serialize_prompt(r) for r in rows]


@router.post("/prompts", status_code=status.HTTP_201_CREATED)
@router.put("/prompts")
async def upsert_admin_prompt(
    body: _PromptUpsertBody,
    admin: AuthPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    plugin_key = (body.plugin_key or body.key or "").strip()
    if not plugin_key:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="缺少 plugin_key / key")
    content_md = body.content_md if body.content_md is not None else (body.content or "")

    # 查询当前最大版本号
    max_ver_stmt = select(func.max(PromptPlugin.version)).where(
        PromptPlugin.layer == body.layer,
        PromptPlugin.plugin_key == plugin_key,
    )
    max_ver = (await session.execute(max_ver_stmt)).scalar() or 0
    next_ver = int(max_ver) + 1

    effective_status = body.status or ("published" if body.publish else "draft")
    effective_active = body.is_active if body.is_active is not None else (effective_status == "published")

    if effective_active:
        prev_stmt = select(PromptPlugin).where(
            PromptPlugin.layer == body.layer,
            PromptPlugin.plugin_key == plugin_key,
            PromptPlugin.is_active.is_(True),
        )
        for prev in (await session.execute(prev_stmt)).scalars().all():
            prev.is_active = False

    plugin = PromptPlugin(
        layer=body.layer,
        plugin_key=plugin_key,
        title=body.title or f"{body.layer}:{plugin_key}",
        content_md=content_md,
        version=next_ver,
        status=effective_status,
        is_active=effective_active,
        updated_by=admin.user_id,
    )
    session.add(plugin)
    await session.commit()
    await session.refresh(plugin)
    return _serialize_prompt(plugin)


@router.post("/prompts/{plugin_id}/publish")
async def publish_admin_prompt(
    plugin_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    target = await session.get(PromptPlugin, plugin_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Prompt 插件版本不存在")

    siblings_stmt = select(PromptPlugin).where(
        PromptPlugin.layer == target.layer,
        PromptPlugin.plugin_key == target.plugin_key,
    )
    for sib in (await session.execute(siblings_stmt)).scalars().all():
        sib.is_active = sib.id == target.id
    target.status = "published"
    target.is_active = True
    await session.commit()
    await session.refresh(target)
    return _serialize_prompt(target)


@router.post("/prompts/{plugin_id}/rollback")
async def rollback_admin_prompt(
    plugin_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """回滚指定插件至上一个历史版本。"""
    current = await session.get(PromptPlugin, plugin_id)
    if current is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Prompt 插件不存在")

    prev_stmt = (
        select(PromptPlugin)
        .where(
            PromptPlugin.layer == current.layer,
            PromptPlugin.plugin_key == current.plugin_key,
            PromptPlugin.version < current.version,
        )
        .order_by(desc(PromptPlugin.version))
        .limit(1)
    )
    prev = (await session.execute(prev_stmt)).scalar_one_or_none()
    if prev is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="没有更早的历史版本可供回滚")

    siblings_stmt = select(PromptPlugin).where(
        PromptPlugin.layer == current.layer,
        PromptPlugin.plugin_key == current.plugin_key,
    )
    for sib in (await session.execute(siblings_stmt)).scalars().all():
        sib.is_active = sib.id == prev.id
    prev.status = "published"
    prev.is_active = True
    await session.commit()
    await session.refresh(prev)
    return _serialize_prompt(prev)


@router.post("/prompts/preview")
async def preview_admin_prompt(body: _PromptPreviewBody) -> dict[str, Any]:
    return {
        "layer": body.layer,
        "key": body.key,
        "sample_context": {
            "subject": body.subject,
            "grade": body.grade,
            "question_type": body.question_type,
        },
        "compiled_preview": f"[{body.layer}:{body.key}]\n\n{body.content}",
    }


# ---------------------------------------------------------------------------
# 3. 单步原地讲解双模板（/api/admin/step-templates）
# ---------------------------------------------------------------------------


class _StepTemplateBody(BaseModel):
    level: StepExplainLevel
    template_version: str | None = Field(default=None, max_length=64)
    system_prompt_md: str | None = None
    user_prompt_template: str | None = None
    prompt: str | None = None
    content: str | None = None
    max_chars: int = Field(default=250, ge=50, le=600)
    status: Literal["draft", "published", "archived"] = "published"
    is_active: bool = True


def _serialize_step_template(t: StepExplainTemplate) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "level": t.level,
        "template_version": t.template_version,
        "system_prompt_md": t.system_prompt_md,
        "user_prompt_template": t.user_prompt_template,
        "prompt": t.system_prompt_md,
        "content": t.system_prompt_md,
        "max_chars": t.max_chars,
        "status": t.status,
        "is_active": t.is_active,
        "updated_at": t.updated_at,
    }


@router.get("/step-templates")
async def list_step_templates(
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    stmt = select(StepExplainTemplate).order_by(
        StepExplainTemplate.level,
        desc(StepExplainTemplate.is_active),
        desc(StepExplainTemplate.updated_at),
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [_serialize_step_template(r) for r in rows]


@router.put("/step-templates")
@router.post("/step-templates")
async def upsert_step_template(
    body: _StepTemplateBody,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    sys_prompt = (body.system_prompt_md or body.prompt or body.content or "").strip()
    if not sys_prompt:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="模板正文不能为空")
    user_tpl = (
        body.user_prompt_template
        or "原题：{{stem_md}}\n目标步骤（{{step_id}}）：{{step_body}}\n请按要求仅针对该步骤给出通俗讲解。"
    )
    ver = body.template_version or f"{body.level}_{_utcnow().strftime('%Y%m%d%H%M%S')}"

    if body.is_active:
        prev_stmt = select(StepExplainTemplate).where(
            StepExplainTemplate.level == body.level,
            StepExplainTemplate.is_active.is_(True),
        )
        for prev in (await session.execute(prev_stmt)).scalars().all():
            prev.is_active = False

    existing_stmt = select(StepExplainTemplate).where(
        StepExplainTemplate.level == body.level,
        StepExplainTemplate.template_version == ver,
    )
    row = (await session.execute(existing_stmt)).scalar_one_or_none()
    if row is None:
        row = StepExplainTemplate(
            level=body.level,
            template_version=ver,
            system_prompt_md=sys_prompt,
            user_prompt_template=user_tpl,
            max_chars=body.max_chars,
            status=body.status,
            is_active=body.is_active,
        )
        session.add(row)
    else:
        row.system_prompt_md = sys_prompt
        row.user_prompt_template = user_tpl
        row.max_chars = body.max_chars
        row.status = body.status
        row.is_active = body.is_active

    await session.commit()
    await session.refresh(row)
    return _serialize_step_template(row)


# ---------------------------------------------------------------------------
# 4. 公共考点管理（/api/admin/exam-points — 严格禁止停用/删除接口）
# ---------------------------------------------------------------------------


@router.get("/exam-points", response_model=list[ExamPointResponse])
async def list_exam_points(
    response: Response,
    subject: str | None = Query(default=None),
    grade_level: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[ExamPointResponse]:
    stmt = select(ExamPoint)
    count_stmt = select(func.count(ExamPoint.id))
    if subject:
        stmt = stmt.where(ExamPoint.subject == subject)
        count_stmt = count_stmt.where(ExamPoint.subject == subject)
    if grade_level:
        stmt = stmt.where(ExamPoint.grade_level == grade_level)
        count_stmt = count_stmt.where(ExamPoint.grade_level == grade_level)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        cond = or_(ExamPoint.code.ilike(kw), ExamPoint.name.ilike(kw))
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    total = int((await session.execute(count_stmt)).scalar() or 0)
    response.headers["X-Total-Count"] = str(total)
    stmt = stmt.order_by(ExamPoint.subject, ExamPoint.code).offset(offset).limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [ExamPointResponse.model_validate(r) for r in rows]


@router.post("/exam-points", response_model=ExamPointResponse, status_code=status.HTTP_201_CREATED)
async def create_or_upgrade_exam_point(
    body: ExamPointCreate,
    session: AsyncSession = Depends(get_db_session),
) -> ExamPointResponse:
    """新增公共考点或按 (syllabus_version, code) 升级新版本（同事务写 index_outbox）。"""
    stmt = select(ExamPoint).where(
        ExamPoint.syllabus_version == body.syllabus_version,
        ExamPoint.code == body.code,
    )
    ep = (await session.execute(stmt)).scalar_one_or_none()
    if ep is None:
        ep = ExamPoint(
            code=body.code,
            name=body.name,
            subject=body.subject,
            grade_level=body.grade_level,
            syllabus_version=body.syllabus_version,
            definition_md=body.definition_md,
            distinguish_hint=body.distinguish_hint,
            common_pitfalls=list(body.common_pitfalls),
            general_tips=list(body.general_tips),
            content_version=1,
            status="published",
        )
        session.add(ep)
        await session.flush()
    else:
        ep.name = body.name
        ep.subject = body.subject
        ep.grade_level = body.grade_level
        ep.definition_md = body.definition_md
        ep.distinguish_hint = body.distinguish_hint
        ep.common_pitfalls = list(body.common_pitfalls)
        ep.general_tips = list(body.general_tips)
        ep.content_version += 1
        ep.status = "published"
        await session.flush()

    session.add(
        IndexOutbox(
            entity_type="exam_point",
            entity_id=ep.id,
            entity_version=ep.content_version,
            op_type="upsert",
            status="pending",
        )
    )
    await session.commit()
    await session.refresh(ep)
    return ExamPointResponse.model_validate(ep)


@router.put("/exam-points/{exam_point_id}", response_model=ExamPointResponse)
async def update_exam_point(
    exam_point_id: uuid.UUID,
    body: ExamPointUpdate,
    session: AsyncSession = Depends(get_db_session),
) -> ExamPointResponse:
    ep = await session.get(ExamPoint, exam_point_id)
    if ep is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="考点不存在")
    if body.name is not None:
        ep.name = body.name
    if body.definition_md is not None:
        ep.definition_md = body.definition_md
    if body.distinguish_hint is not None:
        ep.distinguish_hint = body.distinguish_hint
    if body.common_pitfalls is not None:
        ep.common_pitfalls = list(body.common_pitfalls)
    if body.general_tips is not None:
        ep.general_tips = list(body.general_tips)
    ep.content_version += 1
    ep.status = "published"  # 已发布考点持续有效，不可停用

    session.add(
        IndexOutbox(
            entity_type="exam_point",
            entity_id=ep.id,
            entity_version=ep.content_version,
            op_type="upsert",
            status="pending",
        )
    )
    await session.commit()
    await session.refresh(ep)
    return ExamPointResponse.model_validate(ep)


# ---------------------------------------------------------------------------
# 5. 题库管理与审核发布（/api/admin/questions）
# ---------------------------------------------------------------------------


@router.get("/questions", response_model=list[QuestionResponse])
async def list_questions(
    response: Response,
    publish_status: str | None = Query(default=None),
    subject: str | None = Query(default=None),
    import_batch_id: uuid.UUID | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[QuestionResponse]:
    stmt = select(Question)
    count_stmt = select(func.count(Question.id))
    if publish_status:
        stmt = stmt.where(Question.publish_status == publish_status)
        count_stmt = count_stmt.where(Question.publish_status == publish_status)
    if subject:
        stmt = stmt.where(Question.subject == subject)
        count_stmt = count_stmt.where(Question.subject == subject)
    if import_batch_id is not None:
        stmt = stmt.where(Question.import_batch_id == import_batch_id)
        count_stmt = count_stmt.where(Question.import_batch_id == import_batch_id)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        cond = or_(Question.stem_plain.ilike(kw), Question.stem_md.ilike(kw))
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    total = int((await session.execute(count_stmt)).scalar() or 0)
    response.headers["X-Total-Count"] = str(total)
    stmt = stmt.order_by(desc(Question.updated_at)).offset(offset).limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [QuestionResponse.model_validate(r) for r in rows]


@router.get("/questions/import-template")
async def download_question_import_template(
    format: Literal["xlsx", "csv"] = Query(default="xlsx"),
) -> Response:
    """下载标准公共题库批量导入模板（支持 Excel .xlsx 与 UTF-8-BOM .csv）。"""
    if format == "csv":
        data = build_csv_template_bytes()
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="starplus_questions_template.csv"'},
        )
    data = build_xlsx_template_bytes()
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="starplus_questions_template.xlsx"'},
    )


@router.post("/questions/batch-import")
async def batch_import_questions(
    file: UploadFile = File(...),
    dry_run: bool = Form(default=True),
    admin: AuthPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """上传 .xlsx / .csv / .jsonl 表格批量预检或导入草稿箱（自动去重与规范化公式）。"""
    content = await file.read()
    if len(content) > 20 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="上传文件不能超过 20MB")
    try:
        return await run_tabular_batch_import(
            session,
            filename=file.filename or "upload.csv",
            content=content,
            dry_run=dry_run,
            admin_user_id=admin.user_id,
        )
    except Exception as exc:
        logger.warning("batch_import_questions_failed", error=str(exc))
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"文件解析失败：{exc}") from exc


class BatchPublishQuestionsRequest(BaseModel):
    question_ids: list[uuid.UUID] = Field(default_factory=list)
    import_batch_id: uuid.UUID | None = None
    publish_all_drafts: bool = False
    subject: str | None = None


@router.post("/questions/batch-publish")
async def batch_publish_questions(
    body: BatchPublishQuestionsRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """批量审核发布草稿题目，同事务写入 index_outbox。"""
    stmt = select(Question).where(Question.publish_status != "published")
    if body.question_ids:
        stmt = stmt.where(Question.id.in_(body.question_ids))
    elif body.import_batch_id is not None:
        stmt = stmt.where(Question.import_batch_id == body.import_batch_id)
    elif body.publish_all_drafts:
        if body.subject:
            stmt = stmt.where(Question.subject == body.subject)
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="请指定 question_ids、import_batch_id 或设置 publish_all_drafts=true",
        )

    rows = (await session.execute(stmt)).scalars().all()
    if not rows:
        return {"published_count": 0}

    for q in rows:
        q.publish_status = "published"
        q.vector_sync_status = "pending"
        session.add(
            IndexOutbox(
                entity_type="question",
                entity_id=q.id,
                entity_version=q.current_version,
                op_type="upsert",
                status="pending",
            )
        )
    await session.commit()
    return {"published_count": len(rows)}


class BatchDeleteDraftsRequest(BaseModel):
    question_ids: list[uuid.UUID] = Field(default_factory=list)
    import_batch_id: uuid.UUID | None = None


@router.post("/questions/batch-delete-drafts")
async def batch_delete_draft_questions(
    body: BatchDeleteDraftsRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """仅删除未发布草稿（严禁批量删除已发布题目，保护线上错题本引用）。"""
    stmt = delete(Question).where(Question.publish_status == "draft")
    if body.question_ids:
        stmt = stmt.where(Question.id.in_(body.question_ids))
    elif body.import_batch_id is not None:
        stmt = stmt.where(Question.import_batch_id == body.import_batch_id)
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请指定 question_ids 或 import_batch_id")

    res = await session.execute(stmt)
    await session.commit()
    return {"deleted_count": int(res.rowcount or 0)}


@router.get("/questions/import-batches")
async def list_question_import_batches(
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    """查询最近公共题库导入/采集批次列表。"""
    rows = (
        await session.execute(
            select(QuestionImportBatch).order_by(desc(QuestionImportBatch.created_at)).limit(limit)
        )
    ).scalars().all()
    return [
        {
            "id": str(b.id),
            "source_type": b.source_type,
            "source_ref": b.source_ref,
            "status": b.status,
            "total_fetched": b.total_fetched,
            "imported_count": b.imported_count,
            "duplicate_exact_count": b.duplicate_exact_count,
            "duplicate_semantic_count": b.duplicate_semantic_count,
            "failed_count": b.failed_count,
            "error_samples": b.error_samples_json or [],
            "created_at": b.created_at.isoformat() if b.created_at else None,
            "finished_at": b.finished_at.isoformat() if b.finished_at else None,
        }
        for b in rows
    ]


class AiIngestQuestionsRequest(BaseModel):
    source_type: Literal["huggingface", "github_raw", "public_url"] = "huggingface"
    source_url: str = Field(..., min_length=3, max_length=2000)
    default_subject: str | None = "math"
    default_grade: str | None = "high_school"
    max_items: int = Field(default=50, ge=1, le=300)
    dedup_threshold: float = Field(default=0.94, ge=0.75, le=0.99)
    skip_semantic_dup: bool = True
    auto_fill_solution: bool = True
    use_ai_clean: bool = True


@router.post("/questions/ai-ingest")
async def trigger_ai_question_ingest(
    body: AiIngestQuestionsRequest,
    admin: AuthPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """启动公开题库 AI 自动采集、清洗、两级去重并异步写入草稿箱任务。"""
    try:
        return await start_ai_ingest_job(
            session,
            source_type=body.source_type,
            source_url=body.source_url,
            default_subject=body.default_subject,
            default_grade=body.default_grade,
            max_items=body.max_items,
            dedup_threshold=body.dedup_threshold,
            skip_semantic_dup=body.skip_semantic_dup,
            auto_fill_solution=body.auto_fill_solution,
            use_ai_clean=body.use_ai_clean,
            admin_user_id=admin.user_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/questions/import-batches/{batch_id}")
async def get_question_import_batch_detail(
    batch_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """查询单个导入/采集批次实时进度与错误样本。"""
    b = await session.get(QuestionImportBatch, batch_id)
    if b is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="批次不存在")
    return {
        "id": str(b.id),
        "source_type": b.source_type,
        "source_ref": b.source_ref,
        "status": b.status,
        "config": b.config_json or {},
        "total_fetched": b.total_fetched,
        "imported_count": b.imported_count,
        "duplicate_exact_count": b.duplicate_exact_count,
        "duplicate_semantic_count": b.duplicate_semantic_count,
        "failed_count": b.failed_count,
        "error_samples": b.error_samples_json or [],
        "created_at": b.created_at.isoformat() if b.created_at else None,
        "finished_at": b.finished_at.isoformat() if b.finished_at else None,
    }


@router.post("/questions/import-batches/{batch_id}/cancel")
async def cancel_question_import_batch(
    batch_id: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """优雅取消正在运行的公开题库 AI 采集任务（已入库的草稿保留）。"""
    try:
        return await cancel_ai_ingest_job(session, batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/questions", response_model=QuestionResponse, status_code=status.HTTP_201_CREATED)
async def create_question(
    body: QuestionCreate,
    admin: AuthPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> QuestionResponse:
    stem_plain = body.stem_plain or _strip_md_plain(body.stem_md)
    content_hash = hashlib.sha256(
        f"{body.subject}|{body.grade_level}|{stem_plain}".encode("utf-8")
    ).hexdigest()

    q = Question(
        subject=body.subject,
        grade_level=body.grade_level,
        grade_detail=body.grade_detail,
        question_type=body.question_type,
        difficulty=body.difficulty,
        stem_md=body.stem_md,
        stem_plain=stem_plain,
        answer_md=body.answer_md,
        solution_md=body.solution_md,
        media_keys=list(body.media_keys),
        content_hash=content_hash,
        license_scope=body.license_scope,
        publish_status="draft",
        current_version=1,
        vector_sync_status="pending",
    )
    session.add(q)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="相同学科、学段与题干的题目已存在（content_hash 冲突）",
        ) from exc

    session.add(
        QuestionVersion(
            question_id=q.id,
            version_no=1,
            stem_md=q.stem_md,
            stem_plain=q.stem_plain,
            answer_md=q.answer_md,
            solution_md=q.solution_md,
            media_keys=list(q.media_keys),
            content_hash=q.content_hash,
            change_note="initial_import",
            editor_id=admin.user_id,
        )
    )
    await session.commit()
    await session.refresh(q)
    return QuestionResponse.model_validate(q)


@router.put("/questions/{qid}", response_model=QuestionResponse)
async def update_question(
    qid: uuid.UUID,
    body: QuestionUpdate,
    admin: AuthPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> QuestionResponse:
    q = await session.get(Question, qid)
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="题目不存在")

    if body.grade_detail is not None:
        q.grade_detail = body.grade_detail
    if body.question_type is not None:
        q.question_type = body.question_type
    if body.difficulty is not None:
        q.difficulty = body.difficulty
    stem_changed = False
    if body.stem_md is not None:
        q.stem_md = body.stem_md
        q.stem_plain = body.stem_plain or _strip_md_plain(body.stem_md)
        stem_changed = True
    elif body.stem_plain is not None:
        q.stem_plain = body.stem_plain
        stem_changed = True
    if stem_changed:
        q.content_hash = hashlib.sha256(
            f"{q.subject}|{q.grade_level}|{q.stem_plain}".encode("utf-8")
        ).hexdigest()
    content_changed = stem_changed or (body.answer_md is not None) or (body.solution_md is not None)
    if body.answer_md is not None:
        q.answer_md = body.answer_md
    if body.solution_md is not None:
        q.solution_md = body.solution_md
    if body.media_keys is not None:
        q.media_keys = list(body.media_keys)

    q.current_version += 1
    q.vector_sync_status = "pending"

    if body.publish_status is not None:
        q.publish_status = body.publish_status
        op_type = "upsert" if body.publish_status == "published" else "delete"
        session.add(
            IndexOutbox(
                entity_type="question",
                entity_id=q.id,
                entity_version=q.current_version,
                op_type=op_type,
                status="pending",
            )
        )
    elif q.publish_status == "published" and content_changed:
        # 已发布题目修改题干/答案/解析时，同事务补写 upsert 发件箱保持向量同步
        session.add(
            IndexOutbox(
                entity_type="question",
                entity_id=q.id,
                entity_version=q.current_version,
                op_type="upsert",
                status="pending",
            )
        )

    session.add(
        QuestionVersion(
            question_id=q.id,
            version_no=q.current_version,
            stem_md=q.stem_md,
            stem_plain=q.stem_plain,
            answer_md=q.answer_md,
            solution_md=q.solution_md,
            media_keys=list(q.media_keys),
            content_hash=q.content_hash,
            change_note=body.change_note or "admin_update",
            editor_id=admin.user_id,
        )
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="更新后的题干与现有题目重复（content_hash 冲突）",
        ) from exc
    await session.refresh(q)
    return QuestionResponse.model_validate(q)


@router.post("/questions/{qid}/publish", response_model=QuestionResponse)
async def publish_question(
    qid: uuid.UUID,
    session: AsyncSession = Depends(get_db_session),
) -> QuestionResponse:
    """审核发布题目：同一事务内更新主表发布状态并写入 index_outbox。"""
    q = await session.get(Question, qid)
    if q is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="题目不存在")

    q.publish_status = "published"
    q.vector_sync_status = "pending"
    session.add(
        IndexOutbox(
            entity_type="question",
            entity_id=q.id,
            entity_version=q.current_version,
            op_type="upsert",
            status="pending",
        )
    )
    await session.commit()
    await session.refresh(q)
    return QuestionResponse.model_validate(q)


# ---------------------------------------------------------------------------
# 6. DAG 知识点图谱管理（/api/admin/graph/nodes & /edges）
# ---------------------------------------------------------------------------


@router.get("/graph/nodes", response_model=list[KnowledgeNodeResponse])
async def list_graph_nodes(
    response: Response,
    subject: str | None = Query(default=None),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[KnowledgeNodeResponse]:
    stmt = select(KnowledgeNode)
    count_stmt = select(func.count(KnowledgeNode.id))
    if subject:
        stmt = stmt.where(KnowledgeNode.subject == subject)
        count_stmt = count_stmt.where(KnowledgeNode.subject == subject)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        cond = or_(KnowledgeNode.code.ilike(kw), KnowledgeNode.name.ilike(kw))
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    total = int((await session.execute(count_stmt)).scalar() or 0)
    response.headers["X-Total-Count"] = str(total)
    stmt = stmt.order_by(KnowledgeNode.subject, KnowledgeNode.code).offset(offset).limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [KnowledgeNodeResponse.model_validate(r) for r in rows]


@router.post("/graph/nodes", response_model=KnowledgeNodeResponse, status_code=status.HTTP_201_CREATED)
async def create_graph_node(
    body: KnowledgeNodeCreate,
    session: AsyncSession = Depends(get_db_session),
) -> KnowledgeNodeResponse:
    existing = (
        await session.execute(select(KnowledgeNode).where(KnowledgeNode.code == body.code))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"知识点编码 {body.code} 已存在")

    node = KnowledgeNode(
        code=body.code,
        name=body.name,
        subject=body.subject,
        grade_level=body.grade_level,
        grade_detail=body.grade_detail,
        node_level=body.node_level,
    )
    session.add(node)
    await session.commit()
    await session.refresh(node)
    return KnowledgeNodeResponse.model_validate(node)


@router.get("/graph/edges")
async def list_graph_edges(
    response: Response,
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    stmt = select(KnowledgeEdge)
    count_stmt = select(func.count()).select_from(KnowledgeEdge)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        matched_ids = select(KnowledgeNode.id).where(
            or_(KnowledgeNode.code.ilike(kw), KnowledgeNode.name.ilike(kw))
        )
        cond = or_(
            KnowledgeEdge.source_id.in_(matched_ids),
            KnowledgeEdge.target_id.in_(matched_ids),
            KnowledgeEdge.relation_type.ilike(kw),
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = int((await session.execute(count_stmt)).scalar() or 0)
    response.headers["X-Total-Count"] = str(total)
    rows = (await session.execute(stmt.offset(offset).limit(limit))).scalars().all()

    node_ids = {r.source_id for r in rows} | {r.target_id for r in rows}
    node_map: dict[Any, KnowledgeNode] = {}
    if node_ids:
        n_rows = (
            await session.execute(select(KnowledgeNode).where(KnowledgeNode.id.in_(node_ids)))
        ).scalars().all()
        node_map = {n.id: n for n in n_rows}

    return [
        {
            "source_id": str(r.source_id),
            "source_code": node_map[r.source_id].code if r.source_id in node_map else "",
            "source_name": node_map[r.source_id].name if r.source_id in node_map else "",
            "target_id": str(r.target_id),
            "target_code": node_map[r.target_id].code if r.target_id in node_map else "",
            "target_name": node_map[r.target_id].name if r.target_id in node_map else "",
            "relation_type": r.relation_type,
            "weight": r.weight,
        }
        for r in rows
    ]


@router.post("/graph/edges", status_code=status.HTTP_201_CREATED)
async def create_graph_edge(
    body: KnowledgeEdgeCreate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """写入知识点有向边，调用 add_knowledge_edge_safe 执行事务级锁图版本与全路径防环校验。"""
    try:
        edge = await add_knowledge_edge_safe(
            session,
            body.source_id,
            body.target_id,
            relation_type=body.relation_type,
            weight=body.weight,
        )
        await session.commit()
    except KnowledgeCycleError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "DAG_CYCLE_DETECTED", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_EDGE", "message": str(exc)},
        ) from exc

    return {
        "source_id": str(edge.source_id),
        "target_id": str(edge.target_id),
        "relation_type": edge.relation_type,
        "weight": edge.weight,
    }


# ---------------------------------------------------------------------------
# 7. 整题纠错工单与运行观测（/api/admin/feedback & /api/admin/overview）
# ---------------------------------------------------------------------------


class _TicketCloseBody(BaseModel):
    closed: bool = True
    admin_note: str = Field(default="", max_length=2000)


def _serialize_ticket(t: WholeFeedbackTicket) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "ticket_id": str(t.id),
        "owner_id": str(t.owner_id),
        "solve_id": str(t.solve_id) if t.solve_id else None,
        "revision": t.revision,
        "category": t.category,
        "detail_text": t.detail_text,
        "detail": t.detail_text,
        "closed": t.closed,
        "status": "closed" if t.closed else "open",
        "admin_note": t.admin_note,
        "handled_at": t.handled_at,
        "created_at": t.created_at,
    }


@router.get("/feedback")
async def list_feedback_tickets(
    response: Response,
    closed: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    stmt = select(WholeFeedbackTicket)
    count_stmt = select(func.count(WholeFeedbackTicket.id))
    if closed is not None:
        stmt = stmt.where(WholeFeedbackTicket.closed.is_(closed))
        count_stmt = count_stmt.where(WholeFeedbackTicket.closed.is_(closed))
    total = int((await session.execute(count_stmt)).scalar() or 0)
    response.headers["X-Total-Count"] = str(total)
    stmt = (
        stmt.order_by(WholeFeedbackTicket.closed.asc(), desc(WholeFeedbackTicket.created_at))
        .offset(offset)
        .limit(limit)
    )
    rows = (await session.execute(stmt)).scalars().all()
    return [_serialize_ticket(r) for r in rows]


@router.post("/feedback/{ticket_id}/close")
async def close_feedback_ticket(
    ticket_id: uuid.UUID,
    body: _TicketCloseBody | None = None,
    admin: AuthPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """标记整题工单已处理（置 closed=True，不自动修改公共题库或 Prompt）。"""
    ticket = await session.get(WholeFeedbackTicket, ticket_id)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="工单不存在")

    ticket.closed = True if body is None else body.closed
    if body is not None and body.admin_note:
        ticket.admin_note = body.admin_note
    ticket.handled_by = admin.user_id
    ticket.handled_at = _utcnow()
    await session.commit()
    await session.refresh(ticket)
    return _serialize_ticket(ticket)


@router.get("/overview")
async def get_admin_overview(
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """汇总健康态、模型绑定、index_outbox 积压、运行统计与未关闭工单。"""
    settings = get_settings()
    model_rows = (await session.execute(select(ModelConfig).order_by(ModelConfig.role_key))).scalars().all()
    outbox_pending = (
        await session.execute(
            select(func.count()).select_from(IndexOutbox).where(IndexOutbox.status.in_(["pending", "processing"]))
        )
    ).scalar() or 0
    total_runs = (await session.execute(select(func.count()).select_from(SolveRun))).scalar() or 0
    open_tickets = (
        await session.execute(
            select(func.count()).select_from(WholeFeedbackTicket).where(WholeFeedbackTicket.closed.is_(False))
        )
    ).scalar() or 0
    question_count = (await session.execute(select(func.count()).select_from(Question))).scalar() or 0
    exam_point_count = (await session.execute(select(func.count()).select_from(ExamPoint))).scalar() or 0
    retrieval_states = (await session.execute(select(RetrievalState))).scalars().all()

    return {
        "status": "ok",
        "app_version": settings.app_version,
        "protocol_version": settings.protocol_version,
        "mock_mode": settings.mock_mode,
        "models": [_serialize_model_config(m) for m in model_rows],
        "index_outbox_pending": int(outbox_pending),
        "outbox_pending": int(outbox_pending),
        "total_runs": int(total_runs),
        "solve_runs_count": int(total_runs),
        "open_tickets": int(open_tickets),
        "question_count": int(question_count),
        "exam_point_count": int(exam_point_count),
        "clean_empty_db": question_count == 0 and exam_point_count == 0,
        "retrieval_states": [
            {
                "index_name": rs.index_name,
                "embedding_model": rs.embedding_model,
                "embedding_dim": rs.embedding_dim,
                "indexed_count": rs.indexed_count,
                "status": rs.status,
            }
            for rs in retrieval_states
        ],
    }


def _serialize_solve_trace_summary(run: SolveRun) -> dict[str, Any]:
    tm = run.trace_metrics if isinstance(run.trace_metrics, dict) else {}
    summary = tm.get("summary") if isinstance(tm.get("summary"), dict) else {}
    hit_plugins = summary.get("hit_plugins")
    if not hit_plugins and isinstance(run.prompt_versions, dict):
        hit_plugins = [
            {"layer": "", "plugin_key": str(k), "version": v}
            for k, v in run.prompt_versions.items()
        ]
    total_ms = summary.get("total_solve_ms") or tm.get("total_solve_ms")
    return {
        "solve_id": str(run.solve_id),
        "request_id": run.request_id,
        "action": run.action,
        "status": run.status,
        "modality": run.modality,
        "retrieval_status": run.retrieval_status,
        "verification_status": run.verification_status,
        "error_code": run.error_code,
        "has_trace": bool(tm),
        "total_solve_ms": total_ms,
        "first_visible_content_ms": summary.get("first_visible_content_ms"),
        "input_tokens": summary.get("input_tokens"),
        "reasoning_tokens": summary.get("reasoning_tokens"),
        "output_tokens": summary.get("output_tokens"),
        "retry_count": int(summary.get("retry_count") or 0),
        "hit_plugins_count": len(hit_plugins or []),
        "llm1_model": tm.get("llm1_model") or (run.model_snapshot or {}).get("vision", {}).get("model_name", ""),
        "llm2_model": tm.get("llm2_model") or "",
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


@router.get("/ops/traces")
async def list_ops_traces(
    limit: int = Query(default=20, ge=1, le=100),
    status_filter: str | None = Query(default=None, alias="status"),
    _admin: AuthPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """返回最近单题解题耗时瀑布图摘要列表（按时间倒序）。"""
    stmt = select(SolveRun).order_by(SolveRun.created_at.desc()).limit(limit)
    if status_filter and status_filter != "all":
        stmt = stmt.where(SolveRun.status == status_filter)
    rows = (await session.execute(stmt)).scalars().all()
    return {"items": [_serialize_solve_trace_summary(r) for r in rows]}


@router.get("/ops/traces/{solve_id}")
async def get_ops_trace_detail(
    solve_id: uuid.UUID,
    _admin: AuthPrincipal = Depends(require_admin),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """返回单题完整耗时瀑布图数据与 19 项监控指标明细。"""
    run = await session.get(SolveRun, solve_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "未找到该解题运行记录"},
        )
    tm = dict(run.trace_metrics) if isinstance(run.trace_metrics, dict) else {}
    summary = dict(tm.get("summary") or {}) if isinstance(tm.get("summary"), dict) else {}
    if not summary.get("hit_plugins") and isinstance(run.prompt_versions, dict):
        summary["hit_plugins"] = [
            {"layer": "", "plugin_key": str(k), "version": v}
            for k, v in run.prompt_versions.items()
        ]
    return {
        **_serialize_solve_trace_summary(run),
        "prompt_versions": run.prompt_versions or {},
        "model_snapshot": run.model_snapshot or {},
        "trace_metrics": {
            "version": tm.get("version", 1),
            "total_solve_ms": tm.get("total_solve_ms") or summary.get("total_solve_ms") or 0,
            "model_request_count": tm.get("model_request_count", summary.get("model_request_count", 0)),
            "llm1_model": tm.get("llm1_model") or "",
            "llm2_model": tm.get("llm2_model") or "",
            "llm2_role": tm.get("llm2_role") or "",
            "summary": summary,
            "milestones": tm.get("milestones") or [],
            "spans": tm.get("spans") or [],
            "stage_details": tm.get("stage_details") or [],
            "client_timing": tm.get("client_timing"),
        },
    }
