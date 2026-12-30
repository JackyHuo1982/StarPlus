"""主解题流 POST SSE、修订题干/一题多解/追问、快照、取消与整题纠错工单路由。

严格遵循架构文档第 3、4、5、6、8、9、13 章：
- GET  /api/options                 返回四角色模型编号（绝不含密钥与地址）
- GET  /api/read                    手动校对模式：按 asset_id 返回识别文字与图片引用
- POST /api/v2/solve/stream         主解题流 POST SSE（含幂等 409、视觉感知、零等待三路扇出、步骤冻结、数学验算与 llm_reset）
- POST /api/v2/solve/text/stream    修订题干重解 / 一题多解（retry_method） / 整题追问（followup），有图题自动继承原 asset_id
- GET  /api/v2/solves/{sid}         归属权校验 + 返回状态、可见快照、frozen_steps 与 last_seq
- POST /api/v2/solves/{sid}/cancel  幂等取消并广播停止信号
- POST /api/v2/solves/{sid}/feedback 提交整题纠错工单，写入 whole_feedback_tickets
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import Text, cast, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import continuity
from app.api.solve_limits import get_limits
from app.api.sse_hub import (
    SolveSseHub,
    cancellation_registry,
    clear_cached_sse_events,
    replay_sse_from_cache_or_snapshot,
)
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import AuthPrincipal, get_current_user
from app.db.models import (
    MediaAsset,
    ModelConfig,
    Question,
    QuestionVersion,
    RetrievalConfig,
    SolveRun,
    SolveSnapshot,
    UserMistake,
    WholeFeedbackTicket,
)
from app.db.session import get_db_session, get_redis_client, get_session_factory
from app.haystack_pipes.rag_pipeline import KnowledgeRagService
from app.haystack_pipes.sandbox_verify import verify_math_solution
from app.schemas.common import GradeLevel, SolveAction
from app.schemas.perception import PerceptionResult
from app.schemas.solve import SolveSnapshotResponse
from app.services.formula_normalizer import normalize_formula_text
from app.services.media_cleaner import MediaCleanerService
from app.services.model_registry import ModelRegistryService
from app.services.paper import PaperMode, parse_paper
from app.services.prompt_compiler import PromptCompilerService
from app.services.solve_trace import SolveTraceCollector

logger = get_logger(__name__)

router = APIRouter(tags=["solve"])

_SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}

_TERMINAL_STATUSES = frozenset({"completed", "needs_confirmation", "failed", "cancelled", "non_question"})
_BACKGROUND_GRACE_TASKS: set[asyncio.Task[Any]] = set()


def _schedule_disconnect_grace_cancel(
    solve_id_str: str,
    hub: SolveSseHub,
    producer_task: asyncio.Task[Any],
    grace_sec: float,
) -> None:
    """客户端断连后进入 reconnect_grace_sec 宽限期：
    1. 后台继续排空 hub 队列，保证宽限期内产出的 SSE 帧继续写入 Redis 缓存与快照供 Last-Event-ID 重连补发。
    2. 宽限期内若解题完成或检测到客户端已重连，则不取消生产者；仅当宽限期满仍无人重连且未完成时才触发取消。
    """

    async def _drain_hub() -> None:
        try:
            async for _ in hub.iter_sse_frames():
                pass
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    async def _monitor() -> None:
        drain_task = asyncio.create_task(_drain_hub())
        try:
            wait_sec = max(0.5, float(grace_sec))
            try:
                await asyncio.wait_for(asyncio.shield(producer_task), timeout=wait_sec)
                return
            except asyncio.TimeoutError:
                pass

            if not producer_task.done():
                reconnected = await cancellation_registry.consume_reconnected(solve_id_str)
                if not reconnected:
                    logger.info(
                        "客户端断连宽限期满且未重连，取消在途解题任务",
                        extra={
                            "extra_fields": {
                                "stage": "disconnect_grace_cancel",
                                "solve_id": solve_id_str,
                                "grace_sec": wait_sec,
                            }
                        },
                    )
                    await cancellation_registry.cancel(solve_id_str)
                try:
                    await producer_task
                except (asyncio.CancelledError, Exception):
                    pass
        finally:
            try:
                await asyncio.wait_for(drain_task, timeout=2.0)
            except Exception:
                drain_task.cancel()

    task = asyncio.create_task(_monitor())
    _BACKGROUND_GRACE_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_GRACE_TASKS.discard)


# ---------------------------------------------------------------------------
# 请求体（兼容 Schema 规范与前端字段别名）
# ---------------------------------------------------------------------------


class _SolveStreamBody(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    paper_mode: PaperMode = "auto"
    asset_id: uuid.UUID | None = None
    question_id: uuid.UUID | None = None
    parent_solve_id: uuid.UUID | None = None
    action: SolveAction = "solve"
    followup_text: str | None = Field(default=None, max_length=2000)
    retrieval_mode: Literal["concurrent", "textbook_grounded"] | None = None
    mode: Literal["concurrent", "textbook_grounded"] | None = None
    bypass_fast_hit: bool = False


class _SolveTextStreamBody(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    parent_solve_id: uuid.UUID | None = None
    source_revision: int = Field(default=1, ge=1)
    stem_md: str = Field(min_length=1, max_length=8000)
    grade: GradeLevel | None = None
    subject: str | None = Field(default=None, max_length=32)
    question_type: str | None = Field(default=None, max_length=32)
    action: SolveAction = "text_re_solve"
    followup_text: str | None = Field(default=None, max_length=2000)
    followup_question: str | None = Field(default=None, max_length=2000)
    retrieval_mode: Literal["concurrent", "textbook_grounded"] | None = None
    mode: Literal["concurrent", "textbook_grounded"] | None = None


class _WholeFeedbackBody(BaseModel):
    revision: int = Field(default=1, ge=1)
    category: Literal[
        "stem_error",
        "reasoning_error",
        "out_of_grade",
        "exam_point_error",
        "other",
    ] = "other"
    detail_text: str = Field(default="", max_length=2000)
    detail: str | None = Field(default=None, max_length=2000)


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------


def _compute_fingerprint(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _needs_confirmation_check(perception: PerceptionResult) -> tuple[bool, str, list[str]]:
    """判断感知结果是否需要暂停求解并引导用户确认。"""
    if perception.is_question is False:
        return True, "non_question", ["未检测到有效试题，请重新拍摄清晰题面"]
    if perception.is_question is None:
        return True, "unclear_image", perception.quality_flags or ["图片模糊或遮挡，无法识别完整题干"]
    if not (perception.stem_md and perception.stem_md.strip()):
        return True, "empty_stem", ["未能提取有效题干文本，请补拍或手动输入"]
    blocking_flags = {"missing_condition", "severely_blurry", "incomplete_question"}
    hit_flags = [f for f in perception.quality_flags if f in blocking_flags]
    if hit_flags:
        return True, "missing_condition", hit_flags
    if perception.uncertain_spans and any("缺失" in s or "模糊" in s for s in perception.uncertain_spans):
        return True, "uncertain_condition", list(perception.uncertain_spans)
    return False, "", []


async def _load_active_model_snapshot(session: AsyncSession) -> dict[str, Any]:
    rows = (await session.execute(select(ModelConfig))).scalars().all()
    return {
        row.role_key: {
            "provider": row.provider,
            "model_name": row.model_name,
            "version": row.version,
            "enabled": row.enabled,
        }
        for row in rows
    }


async def _load_retrieval_policy(session: AsyncSession) -> RetrievalConfig | None:
    return await session.get(RetrievalConfig, "default")


async def _freeze_step_in_db(
    solve_id: uuid.UUID,
    *,
    revision: int,
    step_id: str,
    step_text: str,
    index: int,
) -> None:
    """当步骤 phase=done 时立即写入 solve_runs.frozen_steps 供并发单步子流使用。"""
    body_hash = hashlib.sha256(step_text.encode("utf-8")).hexdigest()
    factory = get_session_factory()
    try:
        async with factory() as db:
            run = await db.get(SolveRun, solve_id)
            if run is None or run.revision != revision:
                return
            frozen = dict(run.frozen_steps or {})
            frozen[step_id] = {
                "step_id": step_id,
                "index": index,
                "text": step_text,
                "body_hash": body_hash,
                "revision": revision,
                "frozen_at": _utcnow().isoformat(),
            }
            run.frozen_steps = frozen
            await db.commit()
    except Exception as exc:
        logger.warning(
            "冻结步骤写入失败",
            extra={"extra_fields": {"stage": "freeze_step", "solve_id": str(solve_id), "step_id": step_id, "error": type(exc).__name__}},
        )


async def _update_run_fields(solve_id: uuid.UUID, **fields: Any) -> None:
    factory = get_session_factory()
    try:
        async with factory() as db:
            run = await db.get(SolveRun, solve_id)
            if run is None:
                return
            for k, v in fields.items():
                setattr(run, k, v)
            await db.commit()
    except Exception as exc:
        logger.warning(
            "更新解题运行记录失败",
            extra={"extra_fields": {"stage": "update_run", "solve_id": str(solve_id), "error": type(exc).__name__}},
        )


async def _discard_temporary_page(asset: MediaAsset, solve_id: uuid.UUID, user: AuthPrincipal) -> bool:
    """Never remove historical assets, selected crops, or assets shared with another operation."""
    try:
        redis = await get_redis_client()
        key = f"starplus:temporary_page:{asset.id}"
        if await redis.get(key) != str(user.user_id):
            return False
        async with get_session_factory()() as db:
            current = await db.get(MediaAsset, asset.id, with_for_update=True)
            if (current is None or current.deleted_at or current.purpose != "upload_raw"
                    or current.owner_id != user.user_id or current.tenant_id != user.tenant_id):
                return False
            owners = (await db.execute(select(SolveRun.solve_id).where(
                SolveRun.asset_id == current.id
            ).limit(2))).scalars().all()
            if owners != [solve_id]:
                return False
            for field in (UserMistake.original_media_key, UserMistake.diagram_refs_json,
                          Question.media_keys, QuestionVersion.media_keys, SolveSnapshot.cropped_diagrams_json):
                value = cast(field, Text)
                if (await db.execute(select(field).where(
                    value.contains(current.object_key, autoescape=True) |
                    value.contains(str(current.id))
                ).limit(1))).first():
                    return False
            await MediaCleanerService().delete_asset(
                db, asset_id=current.id, owner_id=user.user_id, tenant_id=user.tenant_id
            )
            await db.commit()
        await redis.delete(key)
        return True
    except Exception as exc:
        logger.warning("临时试卷清理未完成", extra={"extra_fields": {"error": type(exc).__name__}})
        return False


async def _collect_previous_methods(session: AsyncSession, parent_run: SolveRun) -> list[str]:
    """收集同一题目链路中已经使用过的解法摘要（供一题多解 L5 exclude_methods）。"""
    methods: list[str] = []
    if parent_run.method_summary:
        name = parent_run.method_summary.get("method_name") or ""
        theorems = ", ".join(parent_run.method_summary.get("key_theorems") or [])
        transform = parent_run.method_summary.get("key_transform") or ""
        summary = " | ".join(part for part in (name, theorems, transform) if part)
        if summary:
            methods.append(summary)

    # 同时检查同父题的其他兄弟一题多解版本
    root_id = parent_run.parent_solve_id or parent_run.solve_id
    stmt = select(SolveRun).where(
        SolveRun.owner_id == parent_run.owner_id,
        SolveRun.parent_solve_id == root_id,
    )
    siblings = (await session.execute(stmt)).scalars().all()
    for sib in siblings:
        if sib.method_summary:
            name = sib.method_summary.get("method_name") or ""
            theorems = ", ".join(sib.method_summary.get("key_theorems") or [])
            summary = " | ".join(part for part in (name, theorems) if part)
            if summary and summary not in methods:
                methods.append(summary)
    return methods


# ---------------------------------------------------------------------------
# 公开辅助端点：GET /api/options 与 GET /api/read
# ---------------------------------------------------------------------------


@router.get("/api/options")
async def get_public_options(
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """返回学生端可见的四角色模型编号（严禁返回密钥与服务地址）。"""
    settings = get_settings()
    registry = ModelRegistryService()
    opts = await registry.get_public_options(session)
    policy = await _load_retrieval_policy(session)

    roles = opts.get("roles") or opts.get("models") or {}
    return {
        "roles": roles,
        "models": roles,
        "tutoring_mode": policy.tutoring_mode if policy else settings.default_tutoring_mode,
        "export_enabled": policy.export_enabled if policy else settings.export_enabled,
        "mock_mode": bool(opts.get("mock_mode", settings.mock_mode)),
    }


@router.get("/api/read")
async def read_asset_perception(
    asset_id: uuid.UUID = Query(..., description="经 /api/v2/assets 上传的私有图片 ID"),
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """手动校对模式：按 asset_id 返回识别文字与私有图片引用（零身份信息入模型）。"""
    cleaner = MediaCleanerService()
    try:
        asset, image_bytes = await cleaner.read_asset_bytes(
            session,
            asset_id=asset_id,
            owner_id=user.user_id,
            tenant_id=user.tenant_id,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="图片资源不存在或已过期") from exc

    registry = ModelRegistryService()
    perception, _meta = await registry.call_vision_perception(
        session,
        image_bytes=image_bytes,
        filename=asset.object_key,
        mime_type=asset.mime_type,
    )
    return {
        "asset_id": str(asset.id),
        "preview_url": f"/api/v2/assets/{asset.id}",
        "perception": perception.model_dump(),
    }


# ---------------------------------------------------------------------------
# 核心双路并发编排执行器（供 /solve/stream 与 /solve/text/stream 共用）
# ---------------------------------------------------------------------------


async def _run_fanout_and_solve(
    hub: SolveSseHub,
    *,
    solve_id: uuid.UUID,
    owner_id: uuid.UUID,
    tenant_id: str,
    perception: PerceptionResult,
    asset: MediaAsset | None,
    image_bytes: bytes | None,
    action: SolveAction,
    retrieval_mode: str,
    previous_methods: list[str],
    followup_question: str | None,
    exclude_question_id: uuid.UUID | None,
    trace: SolveTraceCollector | None = None,
) -> None:
    """阶段二：感知/题干就绪后零等待三路并发扇出：
    1) 异步裁图漂白任务（boxes 非空且有原图时）→ diagram_ready
    2) A 路动态求解（PromptCompiler -> stream_solve -> 步冻结 -> 数学沙箱验算 -> 冲突时 llm_reset 重算 1 次）
    3) B 路考点与相似题检索（KnowledgeRagService.retrieve_for_solve → exam_points_ready / related_questions）
    """
    settings = get_settings()
    factory = get_session_factory()
    trace = trace or SolveTraceCollector()
    registry = ModelRegistryService()
    registry.set_trace_collector(trace)
    compiler = PromptCompilerService()
    cleaner = MediaCleanerService()
    rag = KnowledgeRagService(model_registry=registry)

    retrieval_status = "empty"
    verification_status = "unsupported"
    modality: str | None = None
    final_status = "completed"
    error_code: str | None = None
    reference_exam_points: list[dict[str, Any]] | None = None

    await _update_run_fields(solve_id, status="fanning_out")

    # 1. 异步裁图漂白旁路任务（零阻塞）
    async def _crop_task() -> None:
        if asset is None or not perception.has_diagram or not perception.boxes:
            return
        if await hub.check_cancelled():
            return
        try:
            t_crop_start = trace.now_ms()
            async with factory() as db:
                diagrams = await cleaner.crop_and_bleach_diagrams(
                    db,
                    asset=asset,
                    boxes=perception.boxes,
                    owner_id=owner_id,
                    tenant_id=tenant_id,
                )
                await db.commit()
            trace.add_span(
                "diagram_crop",
                "题图裁剪与漂白 (并发)",
                category="preprocess",
                start_ms=t_crop_start,
                end_ms=trace.now_ms(),
                detail=f"{len(diagrams or [])} 张配图",
                parent="solve_branch",
                depth=1,
            )
            if diagrams and not await hub.check_cancelled():
                await hub.emit("diagram_ready", {"cropped_diagrams": diagrams})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "异步裁图漂白降级",
                extra={"extra_fields": {"stage": "crop_bleach", "solve_id": str(solve_id), "error": type(exc).__name__}},
            )
            await hub.emit(
                "warning",
                {"code": "CROP_DEGRADED", "stage": "diagram", "message": "原题配图裁剪降级，已保留原图显示"},
            )

    # 2. B 路考点与相似题检索任务
    async def _rag_task() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        nonlocal retrieval_status
        if await hub.check_cancelled():
            retrieval_status = "skipped"
            return [], []
        t_rag_start_ms = trace.now_ms()
        t_rag_perf = time.perf_counter()
        try:
            async with factory() as db:
                policy = await _load_retrieval_policy(db)
                timeout_sec = (
                    (policy.retrieval_timeout_ms / 1000.0)
                    if policy is not None
                    else settings.retrieval_timeout_sec
                )
                result = await rag.retrieve_for_solve(
                    db,
                    stem_md=perception.stem_md,
                    subject=perception.subject or "math",
                    grade_level=perception.grade or "junior_high",
                    exclude_question_id=exclude_question_id,
                    timeout_sec=timeout_sec,
                )
            rag_ms = int((time.perf_counter() - t_rag_perf) * 1000)
            trace.retrieval_ms = rag_ms
            emb_ms = trace.embedding_ms or 0
            trace.vector_search_ms = max(0, rag_ms - emb_ms)
            trace.add_span(
                "vector_retrieval",
                "考点召回与相似题检索 (B 路并发)",
                category="rag",
                start_ms=t_rag_start_ms,
                end_ms=trace.now_ms(),
                detail=f"status={result.get('retrieval_status')} emb={emb_ms}ms vec={trace.vector_search_ms}ms",
                parent="solve_branch",
                depth=1,
            )
            trace.add_stage_detail(
                "vector_retrieval",
                "考点召回与相似题检索 (B 路)",
                start_ms=t_rag_start_ms,
                duration_ms=rag_ms,
                meta={
                    "retrieval_status": str(result.get("retrieval_status") or "empty"),
                    "embedding_ms": emb_ms,
                    "vector_search_ms": trace.vector_search_ms,
                    "exam_points_count": len(result.get("exam_points") or []),
                    "related_questions_count": len(result.get("related_questions") or []),
                },
            )
            retrieval_status = str(result.get("retrieval_status") or "empty")
            exam_points = list(result.get("exam_points") or [])
            related_questions = list(result.get("related_questions") or [])
            reference_questions = list(result.get("reference_questions") or [])
            source_version = str(result.get("source_version") or "")

            if not await hub.check_cancelled():
                await hub.emit(
                    "exam_points_ready",
                    {
                        "source_version": source_version,
                        "retrieval_status": retrieval_status,
                        "exam_points": exam_points,
                    },
                )
                await hub.emit(
                    "related_questions",
                    {"items": related_questions},
                )
            return exam_points, reference_questions
        except asyncio.CancelledError:
            retrieval_status = "timeout"
            raise
        except Exception as exc:
            retrieval_status = "error"
            logger.warning(
                "B 路检索异常降级（不影响 A 路）",
                extra={"extra_fields": {"stage": "rag_b", "solve_id": str(solve_id), "error": type(exc).__name__}},
            )
            await hub.emit(
                "warning",
                {"code": "RETRIEVAL_DEGRADED", "stage": "retrieval", "message": "考点检索暂时不可用，不影响本题解答"},
            )
            return [], []

    limits = await get_limits()
    timeout_kind = None
    retry_used = False
    overall = asyncio.timeout(None)

    async def _timed_solve(*args):
        nonlocal timeout_kind
        loop = asyncio.get_running_loop()
        async with overall:
            overall.reschedule(loop.time() + max(limits.diagram_sec, limits.text_sec))
            await _solve_a_task(loop.time(), *args)

    # 3. A 路动态求解 + 沙箱验算（冲突时发 llm_reset 重算最多 1 次）
    async def _solve_a_task(
        started: float,
        ref_points: list[dict[str, Any]] | None = None,
        ref_questions: list[dict[str, Any]] | None = None,
    ) -> None:
        nonlocal modality, verification_status, final_status, error_code, timeout_kind, retry_used

        max_attempts = 2  # 首解 + 验算冲突自愈最多 1 次
        correction_hint: str | None = None
        # 维护生产者本地 revision，避免 llm_reset 入队后消费者尚未消费导致回读旧 hub.revision
        current_rev = hub.revision

        for attempt in range(max_attempts):
            if await hub.check_cancelled():
                final_status = "cancelled"
                return

            async with factory() as db:
                policy = await _load_retrieval_policy(db)
                tutoring_mode = policy.tutoring_mode if policy else settings.default_tutoring_mode

                compile_followup = followup_question
                if correction_hint:
                    compile_followup = (
                        f"{followup_question}\n\n{correction_hint}"
                        if followup_question
                        else correction_hint
                    )

                t_compile_start_ms = trace.now_ms()
                t_compile_perf = time.perf_counter()
                messages, computed_modality, prompt_versions = await compiler.compile_solve_messages(
                    db,
                    perception=perception,
                    mode=tutoring_mode,
                    action=action,
                    previous_methods=previous_methods or None,
                    followup_question=compile_followup,
                    reference_exam_points=ref_points,
                    reference_questions=ref_questions,
                    has_image=image_bytes is not None,
                    allow_text_only=policy.allow_text_only_routing if policy else True,
                )
                compile_ms = int((time.perf_counter() - t_compile_perf) * 1000)
                trace.prompt_compile_ms = (trace.prompt_compile_ms or 0) + compile_ms
                trace.set_plugins(prompt_versions)
                trace.add_span(
                    f"prompt_compile_{attempt + 1}",
                    "提示词五层编排",
                    category="compile",
                    start_ms=t_compile_start_ms,
                    end_ms=trace.now_ms(),
                    detail=f"命中 {len(prompt_versions)} 个插件",
                    parent="solve_branch",
                    depth=1,
                )
                compiled_prompts: list[dict[str, str]] = []
                for msg in messages:
                    role_name = str(msg.get("role") or "")
                    content_val = msg.get("content")
                    if isinstance(content_val, str):
                        text_content = content_val
                    else:
                        text_content = json.dumps(content_val, ensure_ascii=False)
                    if role_name == "user" and computed_modality == "multimodal" and image_bytes is not None:
                        text_content += f"\n[附带题目原图: {len(image_bytes)} bytes]"
                    compiled_prompts.append({"role": role_name, "content": text_content})

                trace.add_stage_detail(
                    f"prompt_compile_{attempt + 1}",
                    f"提示词编排 · {'图文求解' if computed_modality == 'multimodal' else '纯文求解'}",
                    start_ms=t_compile_start_ms,
                    duration_ms=compile_ms,
                    meta={
                        "compile_id": f"{str(solve_id)[:8]}-compile-{attempt + 1}",
                        "modality": computed_modality,
                        "action": action,
                        "plugin_versions": prompt_versions,
                    },
                    prompts=compiled_prompts,
                )

            modality = computed_modality
            seconds = limits.diagram_sec if modality == "multimodal" else limits.text_sec
            end_at = started + seconds
            overall.reschedule(end_at)
            await hub.emit("solve_progress", {"message":"正在分析题目并推理…","stage":"reasoning"}, revision=current_rev)
            role = "diagram" if modality == "multimodal" else "coach"

            # 防呆规则：需图文路径但无图时，严禁静默降级瞎猜
            if modality == "multimodal" and image_bytes is None:
                await hub.emit(
                    "warning",
                    {
                        "code": "DIAGRAM_MISSING",
                        "stage": "solve",
                        "message": "本题依赖原图，但未获取到有效原图，请重新上传完整题图",
                    },
                    revision=current_rev,
                )
                final_status = "failed"
                error_code = "DIAGRAM_MISSING"
                return

            await _update_run_fields(
                solve_id,
                modality=modality,
                prompt_versions=prompt_versions,
                revision=current_rev,
            )

            step_buffers: dict[str, str] = {}
            answer_buf: list[str] = []
            steps_all_text: list[str] = []
            captured_method_summary: dict[str, Any] | None = None

            emitted_any_chunk = False
            if role == "diagram" and registry.is_role_rate_limited("diagram"):
                role_candidates = ["vision"]
                logger.warning(
                    "diagram 角色处于限流短熔断窗口，直接切换 vision 多模态通道",
                    extra={
                        "extra_fields": {
                            "stage": "solve_a_fallback",
                            "solve_id": str(solve_id),
                            "from_role": "diagram",
                            "to_role": "vision",
                            "remaining_sec": registry.get_role_rate_limit_remaining("diagram"),
                        }
                    },
                )
                await hub.emit(
                    "warning",
                    {
                        "code": "MODEL_FALLBACK",
                        "stage": "solve",
                        "message": "主图文模型处于限流保护窗口，已快速切换备用多模态通道继续解答",
                    },
                    revision=current_rev,
                )
            else:
                role_candidates = [role]
                if role == "diagram":
                    role_candidates.append("vision")

            last_exc: Exception | None = None
            stream_succeeded = False

            for cand_idx, active_role in enumerate(role_candidates):
                stream_state = {"has_content":False, "idle":limits.idle_sec,
                                "limits":limits,"end_at":end_at,"retry":retry_used}

                t_cand_start_ms = trace.now_ms()
                try:
                    async with factory() as db:
                        stream_iter = registry.stream_solve(
                            db,
                            role=active_role,
                            stream_state=stream_state,
                            messages=messages,
                            image_bytes=image_bytes if modality == "multimodal" else None,
                            perception=perception,
                            action=action,
                            previous_methods=previous_methods or None,
                        )
                        async for chunk in stream_iter:
                            if await hub.check_cancelled():
                                final_status = "cancelled"
                                return

                            if not emitted_any_chunk:
                                await hub.emit("solve_progress", {"message":"正在生成解答…","stage":"writing"}, revision=current_rev)
                            emitted_any_chunk = True
                            section = str(chunk.get("section") or "steps")
                            index = int(chunk.get("index") or 0)
                            phase = str(chunk.get("phase") or "delta")
                            delta = str(chunk.get("delta") or "")
                            if delta and trace.first_visible_content_ms is None:
                                trace.first_visible_content_ms = trace.now_ms()
                            step_id = chunk.get("step_id")
                            if section == "steps" and not step_id:
                                step_id = f"s{index + 1}"

                            if chunk.get("method_summary"):
                                captured_method_summary = dict(chunk["method_summary"])

                            if section == "steps" and step_id:
                                step_buffers[step_id] = step_buffers.get(step_id, "") + delta
                            elif section == "answer":
                                answer_buf.append(delta)

                            await hub.emit(
                                "llm_chunk",
                                {
                                    "section": section,
                                    "index": index,
                                    "step_id": step_id,
                                    "phase": phase,
                                    "delta": delta,
                                },
                                revision=current_rev,
                            )

                            # 每步 phase=done 时立即冻结写入 solve_runs.frozen_steps
                            if section == "steps" and step_id and phase == "done":
                                full_step = normalize_formula_text(
                                    step_buffers.get(step_id, ""),
                                    streaming=False,
                                )
                                steps_all_text.append(full_step)
                                await _freeze_step_in_db(
                                    solve_id,
                                    revision=current_rev,
                                    step_id=step_id,
                                    step_text=full_step,
                                    index=index,
                                )
                    stream_succeeded = True
                    break
                except asyncio.CancelledError:
                    final_status = "cancelled"
                    raise
                except Exception as exc:
                    last_exc = exc
                    exc_name = type(exc).__name__
                    if active_role == "diagram" and exc_name == "RateLimitError":
                        registry.mark_role_rate_limited("diagram", cooldown_sec=60.0)
                    timed_out = isinstance(exc, TimeoutError) or exc_name in ("APITimeoutError","ReadTimeout","TimeoutException")
                    if timed_out:
                        remaining = end_at - asyncio.get_running_loop().time()
                        if not (retry_used or attempt or emitted_any_chunk or stream_state["has_content"]) and remaining >= max(20, min(60, seconds * .2)):
                            retry_used = True
                            role_candidates[cand_idx+1:] = [active_role]
                            trace.add_retry(stage="timeout_retry",attempt=1,
                                reason="first_answer_deadline" if stream_state.get("first_limit") else "idle_before_answer",
                                duration_ms=trace.now_ms()-t_cand_start_ms,start_ms=t_cand_start_ms,end_ms=trace.now_ms())
                            await hub.emit("solve_progress",{"message":"尚未收到解答，正在限时重试一次…","stage":"retry"},revision=current_rev)
                            continue
                        timeout_kind = "idle"
                        break
                    can_fallback = (
                        cand_idx + 1 < len(role_candidates)
                        and not emitted_any_chunk and not stream_state["has_content"]
                    )
                    if can_fallback:
                        t_fb_end_ms = trace.now_ms()
                        trace.add_retry(
                            stage="model_fallback",
                            attempt=cand_idx + 1,
                            reason=f"{active_role} -> {role_candidates[cand_idx + 1]} ({exc_name})",
                            duration_ms=t_fb_end_ms - t_cand_start_ms,
                            start_ms=t_cand_start_ms,
                            end_ms=t_fb_end_ms,
                        )
                        logger.warning(
                            "diagram 角色上游异常，自动降级切换至 vision 多模态求解",
                            extra={
                                "extra_fields": {
                                    "stage": "solve_a_fallback",
                                    "solve_id": str(solve_id),
                                    "from_role": active_role,
                                    "to_role": role_candidates[cand_idx + 1],
                                    "error": exc_name,
                                }
                            },
                        )
                        await hub.emit(
                            "warning",
                            {
                                "code": "MODEL_FALLBACK",
                                "stage": "solve",
                                "message": "主图文模型繁忙或超时，已自动切换备用多模态通道继续解答",
                            },
                            revision=current_rev,
                        )
                        continue
                    break

            if not stream_succeeded:
                exc_name = type(last_exc).__name__ if last_exc else "UnknownError"
                if isinstance(last_exc, asyncio.TimeoutError) or exc_name in ("APITimeoutError", "ReadTimeout", "TimeoutException"):
                    final_status = "failed"
                    error_code = "UPSTREAM_TIMEOUT"
                    warn_msg = "解题生成超时，请稍后重试"
                elif exc_name == "RateLimitError":
                    final_status = "failed"
                    error_code = "UPSTREAM_RATE_LIMIT"
                    warn_msg = "模型服务当前繁忙（限流），请稍后重试"
                else:
                    final_status = "failed"
                    error_code = "UPSTREAM_ERROR"
                    warn_msg = "求解服务暂时异常，请重试"
                logger.error(
                    "A 路流式求解异常",
                    extra={"extra_fields": {"stage": "solve_a", "solve_id": str(solve_id), "error": exc_name, "error_code": error_code}},
                )
                await hub.emit(
                    "warning",
                    {"code": error_code, "stage": "solve", "message": warn_msg},
                    revision=current_rev,
                )
                return

            if captured_method_summary:
                await _update_run_fields(solve_id, method_summary=captured_method_summary)

            # 适用理科题独立沙箱与确定性常识/守恒核验（非阻塞事件循环，放线程执行子进程）
            answer_str = normalize_formula_text("".join(answer_buf), streaming=False).strip()
            subj_lower = (perception.subject or "").lower()
            is_verifiable_science = subj_lower in ("math", "mathematics", "数学", "physics", "物理", "chemistry", "化学", "")
            if is_verifiable_science and answer_str and action != "followup":
                await _update_run_fields(solve_id, status="verifying")
                t_ver_start_ms = trace.now_ms()
                t_ver_perf = time.perf_counter()
                try:
                    verify_res = await asyncio.to_thread(
                        verify_math_solution,
                        perception.stem_md,
                        answer_str,
                        "\n".join(steps_all_text),
                        subject=subj_lower or "math",
                    )
                except Exception:
                    verify_res = {
                        "scope": "math_ast_sandbox",
                        "verification_status": "error",
                        "summary": "沙箱验算执行异常",
                    }
                verify_ms = int((time.perf_counter() - t_ver_perf) * 1000)
                trace.math_verify_ms = (trace.math_verify_ms or 0) + verify_ms
                verification_status = str(verify_res.get("verification_status") or "unsupported")
                trace.add_span(
                    f"math_verify_{attempt + 1}",
                    "数学沙箱与常识核验",
                    category="verify",
                    start_ms=t_ver_start_ms,
                    end_ms=trace.now_ms(),
                    detail=verification_status,
                    parent="solve_branch",
                    depth=1,
                )
                trace.add_stage_detail(
                    f"math_verify_{attempt + 1}",
                    "数学沙箱与常识核验",
                    start_ms=t_ver_start_ms,
                    duration_ms=verify_ms,
                    meta={
                        "scope": str(verify_res.get("scope") or "math_ast_sandbox"),
                        "verification_status": verification_status,
                        "summary": str(verify_res.get("summary") or ""),
                    },
                )
                await hub.emit(
                    "verify_done",
                    {
                        "scope": str(verify_res.get("scope") or "math_ast_sandbox"),
                        "verification_status": verification_status,
                        "summary": str(verify_res.get("summary") or ""),
                    },
                    revision=current_rev,
                )

                # 若验算冲突且尚有 1 次自愈机会 → 发 llm_reset 递增 revision 并清空旧冻结步骤重算
                if verification_status == "verified_conflict" and attempt == 0:
                    new_rev = current_rev + 1
                    trace.add_retry(
                        stage="llm_reset",
                        attempt=1,
                        reason=f"verification_conflict ({verify_res.get('summary', '')})",
                        duration_ms=0,
                    )
                    await _update_run_fields(solve_id, revision=new_rev, frozen_steps={})
                    await hub.emit(
                        "llm_reset",
                        {
                            "reason": "verification_conflict",
                            "old_revision": current_rev,
                            "new_revision": new_rev,
                        },
                        revision=new_rev,
                    )
                    current_rev = new_rev
                    correction_hint = (
                        f"上一版答案（{answer_str}）未通过独立验算（{verify_res.get('summary', '')}），"
                        "请重新仔细检查代数变形并给出完全正确的解答。"
                    )
                    continue

                if verification_status == "verified_conflict" and attempt >= 1:
                    verification_status = "needs_review"
            else:
                verification_status = "unsupported"
                await hub.emit(
                    "verify_done",
                    {
                        "scope": "math_ast_sandbox",
                        "verification_status": "unsupported",
                        "summary": "当前题型暂不支持自动符号验算",
                    },
                    revision=current_rev,
                )

            break

    # 调度执行：区分默认并发模式 vs 可选教材依据模式
    crop_t = asyncio.create_task(_crop_task())
    cancellation_registry.track_task(str(solve_id), crop_t)

    if retrieval_mode == "textbook_grounded":
        rag_t = asyncio.create_task(_rag_task())
        cancellation_registry.track_task(str(solve_id), rag_t)
        try:
            reference_exam_points, reference_questions = await rag_t
        except asyncio.CancelledError:
            reference_exam_points, reference_questions = [], []
        solve_t = asyncio.create_task(_timed_solve(reference_exam_points, reference_questions))
        cancellation_registry.track_task(str(solve_id), solve_t)
        try:
            await solve_t
        except asyncio.TimeoutError:
            solve_t.cancel()
            timeout_kind = "overall"
            final_status = "failed"
            error_code = "UPSTREAM_TIMEOUT"
        except asyncio.CancelledError:
            final_status = "cancelled"
    else:
        # 默认并发模式：零等待立即扇出 A 路与 B 路，互不阻塞
        rag_t = asyncio.create_task(_rag_task())
        solve_t = asyncio.create_task(_timed_solve(None))
        cancellation_registry.track_task(str(solve_id), rag_t)
        cancellation_registry.track_task(str(solve_id), solve_t)

        try:
            await solve_t
        except asyncio.TimeoutError:
            solve_t.cancel()
            timeout_kind = "overall"
            final_status = "failed"
            error_code = "UPSTREAM_TIMEOUT"
        except asyncio.CancelledError:
            final_status = "cancelled"

        # A 路结束后，给 B 路 1.5s 短暂宽限收尾，避免差半秒拿到考点却被误杀
        if not rag_t.done():
            try:
                await asyncio.wait_for(rag_t, timeout=1.5)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                if not rag_t.done():
                    rag_t.cancel()
                    try:
                        await rag_t
                    except asyncio.CancelledError:
                        pass
                if retrieval_status in ("empty", ""):
                    retrieval_status = "timeout"

    # 等待裁图旁路短时收尾（最多再等 0.5s，不拖慢终态）
    if not crop_t.done():
        try:
            await asyncio.wait_for(crop_t, timeout=0.5)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            pass

    if await hub.check_cancelled():
        final_status = "cancelled"

    trace_payload = trace.finalize(status=final_status, error_code=error_code)
    trace_payload["summary"]["timeout_kind"] = timeout_kind
    trace_payload["summary"]["limits"] = limits.model_dump()
    await _update_run_fields(
        solve_id,
        status=final_status,
        retrieval_status=retrieval_status,
        verification_status=verification_status,
        modality=modality,
        error_code=error_code,
        trace_metrics=trace_payload,
    )
    await hub.emit(
        "solve_done",
        {
            "status": final_status,
            "retrieval_status": retrieval_status,
            "verification_status": verification_status,
            "modality": modality,
            "error_code": error_code,
            "timeout_kind": timeout_kind,
            "usage_summary": {
                "input_tokens": trace_payload["summary"]["input_tokens"],
                "reasoning_tokens": trace_payload["summary"]["reasoning_tokens"],
                "output_tokens": trace_payload["summary"]["output_tokens"],
                "total_solve_ms": trace_payload["total_solve_ms"],
            },
        },
        allow_after_cancel=True,
    )


# ---------------------------------------------------------------------------
# POST /api/v2/solve/stream — 主解题流 POST SSE
# ---------------------------------------------------------------------------


@router.post("/api/v2/solve/stream")
async def solve_stream(
    body: _SolveStreamBody,
    request: Request,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> StreamingResponse:
    """主解题流 POST SSE：幂等校验(409) -> 视觉感知 -> 零等待三路并发扇出 -> 唯一 solve_done。"""
    settings = get_settings()
    effective_mode = body.retrieval_mode or body.mode
    if effective_mode is None:
        policy = await _load_retrieval_policy(session)
        effective_mode = policy.retrieval_mode if policy else "concurrent"

    fingerprint = _compute_fingerprint(
        {
            "endpoint": "solve_stream",
            **({"paper_mode": body.paper_mode} if body.paper_mode != "auto" else {}),
            "asset_id": str(body.asset_id) if body.asset_id else None,
            "question_id": str(body.question_id) if body.question_id else None,
            "parent_solve_id": str(body.parent_solve_id) if body.parent_solve_id else None,
            "action": body.action,
            "followup_text": body.followup_text or "",
            "retrieval_mode": effective_mode,
        }
    )

    # 1. 唯一幂等范围 (tenant_id, owner_id, request_id)
    existing_stmt = select(SolveRun).where(
        SolveRun.tenant_id == user.tenant_id,
        SolveRun.owner_id == user.user_id,
        SolveRun.request_id == body.request_id,
    )
    existing_run = (await session.execute(existing_stmt)).scalar_one_or_none()
    if existing_run is not None:
        if existing_run.input_fingerprint != fingerprint:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "IDEMPOTENCY_CONFLICT",
                    "message": "相同的 request_id 对应了不同的请求参数，已拒绝执行",
                },
            )
        # 相同指纹：按 Last-Event-ID 续传/重放
        live = continuity.active.get(str(existing_run.solve_id))
        if live:
            return StreamingResponse(live.read(last_event_id), media_type="text/event-stream", headers=_SSE_HEADERS)
        async def _replay_gen():
            factory = get_session_factory()
            async with factory() as db:
                run_fresh = await db.get(SolveRun, existing_run.solve_id)
                if run_fresh is not None:
                    async for frame in replay_sse_from_cache_or_snapshot(
                        db, run_fresh, last_event_id=last_event_id
                    ):
                        yield frame

        return StreamingResponse(_replay_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)

    # 2. 开流前校验输入合法性与资源归属权
    asset: MediaAsset | None = None
    image_bytes: bytes | None = None
    parent_run: SolveRun | None = None
    published_question: Question | None = None

    if body.parent_solve_id is not None:
        parent_run = await session.get(SolveRun, body.parent_solve_id)
        if parent_run is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="父解题记录不存在")
        if (parent_run.owner_id != user.user_id or parent_run.tenant_id != user.tenant_id) and not user.is_admin:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问父解题记录")

    target_asset_id = body.asset_id or (parent_run.asset_id if parent_run else None)
    if target_asset_id is not None:
        cleaner = MediaCleanerService()
        asset_owner_id = (
            parent_run.owner_id
            if (parent_run is not None and body.asset_id is None and user.is_admin)
            else user.user_id
        )
        asset_tenant_id = (
            parent_run.tenant_id
            if (parent_run is not None and body.asset_id is None and user.is_admin)
            else user.tenant_id
        )
        try:
            asset, image_bytes = await cleaner.read_asset_bytes(
                session,
                asset_id=target_asset_id,
                owner_id=asset_owner_id,
                tenant_id=asset_tenant_id,
                lock_for_run=True,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="图片资源不存在或已过期") from exc
    elif body.question_id is not None:
        published_question = await session.get(Question, body.question_id)
        if published_question is None or published_question.publish_status != "published":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="指定公共题目不存在或未发布")
        # 若公共题带 media_keys，尝试加载首张本地配图，避免后续误报 DIAGRAM_MISSING
        if published_question.media_keys:
            from pathlib import Path

            media_root = Path(settings.media_root).resolve()
            for mk in published_question.media_keys:
                cand_path = (media_root / str(mk).lstrip("/\\")).resolve()
                if cand_path.is_file() and str(cand_path).startswith(str(media_root)):
                    try:
                        image_bytes = cand_path.read_bytes()
                        break
                    except OSError:
                        continue
    elif parent_run is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_MEDIA", "message": "请提供有效的 asset_id 或 question_id"},
        )

    # 3. 建档 solve_runs
    model_snapshot = await _load_active_model_snapshot(session)
    run = SolveRun(
        tenant_id=user.tenant_id,
        owner_id=user.user_id,
        request_id=body.request_id,
        input_fingerprint=fingerprint,
        parent_solve_id=parent_run.solve_id if parent_run else None,
        revision=1,
        action=body.action,
        asset_id=asset.id if asset else None,
        published_qid=published_question.id if published_question else None,
        status="pending",
        model_snapshot=model_snapshot,
        expires_at=settings.compute_media_expires_at(),
    )
    session.add(run)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing_run = (await session.execute(existing_stmt)).scalar_one_or_none()
        if existing_run is not None:
            if existing_run.input_fingerprint != fingerprint:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "IDEMPOTENCY_CONFLICT",
                        "message": "相同的 request_id 对应了不同的请求参数，已拒绝执行",
                    },
                )

            async def _race_replay_gen():
                factory = get_session_factory()
                async with factory() as db:
                    run_fresh = await db.get(SolveRun, existing_run.solve_id)
                    if run_fresh is not None:
                        async for frame in replay_sse_from_cache_or_snapshot(
                            db, run_fresh, last_event_id=last_event_id
                        ):
                            yield frame

            return StreamingResponse(_race_replay_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)
        raise
    await session.refresh(run)

    previous_methods = await _collect_previous_methods(session, parent_run) if parent_run else []
    parent_perception_dict: dict[str, Any] = {}
    if parent_run is not None:
        snap_stmt = select(SolveSnapshot).where(
            SolveSnapshot.solve_id == parent_run.solve_id,
            SolveSnapshot.revision == parent_run.revision,
        )
        parent_snap = (await session.execute(snap_stmt)).scalar_one_or_none()
        if parent_snap and parent_snap.perception_json:
            parent_perception_dict = dict(parent_snap.perception_json)

    hub = SolveSseHub(run.solve_id, revision=1)
    solve_id = run.solve_id
    trace = SolveTraceCollector()

    async def _producer() -> None:
        try:
            t_rq_start = trace.now_ms()
            await hub.emit("solve_started", {"mode": effective_mode, "action": body.action})
            # 读取上传阶段记录的图片预处理耗时与尺寸元信息
            if asset is not None:
                try:
                    redis = await get_redis_client(settings)
                    raw_pre = await redis.get(f"starplus:asset_preprocess_ms:{asset.id}")
                    if raw_pre:
                        pre_ms = max(0, int(raw_pre))
                        trace.image_preprocess_ms = pre_ms
                        trace.add_span(
                            "image_preprocess",
                            "图片预处理（去 EXIF / 缩放）",
                            category="preprocess",
                            start_ms=0,
                            end_ms=pre_ms,
                            detail=f"{asset.width}x{asset.height}",
                            parent="perception_root",
                            depth=1,
                        )
                        trace.add_stage_detail(
                            "image_preprocess",
                            "图片预处理",
                            start_ms=0,
                            duration_ms=pre_ms,
                            meta={
                                "width": asset.width,
                                "height": asset.height,
                                "jpeg_bytes": asset.byte_size,
                            },
                        )
                except Exception:
                    pass
            t_rq_end = trace.now_ms()
            trace.redis_queue_ms = max(0, t_rq_end - t_rq_start)
            trace.add_span(
                "redis_queue",
                "Redis 调度与排队",
                category="queue",
                start_ms=t_rq_start,
                end_ms=t_rq_end,
                detail="SSE 通道建立与状态同步",
            )

            # 获取或执行阶段一视觉感知
            perception: PerceptionResult
            paper = None
            if published_question is not None:
                has_loaded_diagram = bool(published_question.media_keys and image_bytes is not None)
                perception = PerceptionResult(
                    is_question=True,
                    grade=published_question.grade_level,  # type: ignore[arg-type]
                    subject=published_question.subject,
                    question_type=published_question.question_type,
                    stem_md=published_question.stem_md,
                    has_diagram=has_loaded_diagram,
                    diagram_required="yes" if has_loaded_diagram else "no",
                )
            elif parent_perception_dict and body.action in ("retry_method", "followup"):
                perception = PerceptionResult.model_validate(parent_perception_dict)
            else:
                await _update_run_fields(solve_id, status="perceiving")
                registry = ModelRegistryService()
                registry.set_trace_collector(trace)
                factory = get_session_factory()
                try:
                    async def _notify_vision_queue() -> None:
                        await hub.emit(
                            "warning",
                            {
                                "stage": "perception",
                                "message": "当前拍照辅导人数较多，正在为您排队识别...",
                            },
                        )

                    registry.set_vision_queue_callback(_notify_vision_queue)
                    async with factory() as db:
                        perception, _pmeta = await asyncio.wait_for(
                            registry.call_vision_perception(
                                db,
                                image_bytes=image_bytes or b"",
                                filename=asset.object_key if asset else "",
                                mime_type=asset.mime_type if asset else "image/jpeg",
                                paper_mode=body.paper_mode if body.action == "solve" else "single",
                            ),
                            timeout=settings.perception_timeout_sec,
                        )
                        paper = _pmeta.get("paper")
                        if body.action == "solve" and body.paper_mode == "page" and paper is None:
                            paper = parse_paper({}, "page")
                except asyncio.TimeoutError:
                    await _update_run_fields(
                        solve_id,
                        status="failed",
                        error_code="PERCEPTION_TIMEOUT",
                        trace_metrics=trace.finalize(status="failed", error_code="PERCEPTION_TIMEOUT"),
                    )
                    await hub.emit(
                        "solve_done",
                        {
                            "status": "failed",
                            "retrieval_status": "skipped",
                            "verification_status": "unsupported",
                            "modality": None,
                            "error_code": "PERCEPTION_TIMEOUT",
                            "usage_summary": {},
                        },
                        allow_after_cancel=True,
                    )
                    return
                except Exception as exc:
                    logger.error(
                        "视觉感知异常",
                        extra={"extra_fields": {"stage": "perception", "solve_id": str(solve_id), "error": type(exc).__name__}},
                    )
                    await _update_run_fields(
                        solve_id,
                        status="failed",
                        error_code="UPSTREAM_ERROR",
                        trace_metrics=trace.finalize(status="failed", error_code="UPSTREAM_ERROR"),
                    )
                    await hub.emit(
                        "solve_done",
                        {
                            "status": "failed",
                            "retrieval_status": "skipped",
                            "verification_status": "unsupported",
                            "modality": None,
                            "error_code": "UPSTREAM_ERROR",
                            "usage_summary": {},
                        },
                        allow_after_cancel=True,
                    )
                    return

            if await hub.check_cancelled():
                await _update_run_fields(solve_id, status="cancelled")
                await hub.emit(
                    "solve_done",
                    {
                        "status": "cancelled",
                        "retrieval_status": "skipped",
                        "verification_status": "unsupported",
                        "modality": None,
                        "error_code": None,
                        "usage_summary": {},
                    },
                    allow_after_cancel=True,
                )
                return

            if paper is not None:
                # Selecting a question is a terminal layout outcome, never an LLM 2 request.
                if asset is not None and body.asset_id and not body.parent_solve_id:
                    # A disconnect between file removal and the audit commit must not interrupt cleanup.
                    cleanup = asyncio.create_task(_discard_temporary_page(asset, solve_id, user))
                    _BACKGROUND_GRACE_TASKS.add(cleanup)
                    cleanup.add_done_callback(_BACKGROUND_GRACE_TASKS.discard)
                    paper["temporary_asset_removed"] = await asyncio.shield(cleanup)
                await _update_run_fields(
                    solve_id, status="needs_confirmation", retrieval_status="skipped",
                    verification_status="unsupported",
                    trace_metrics=trace.finalize(status="needs_confirmation"),
                )
                await hub.emit("paper", paper)
                await hub.emit("solve_done", {
                    "status": "needs_confirmation", "retrieval_status": "skipped",
                    "verification_status": "unsupported", "modality": None,
                    "error_code": None, "usage_summary": {},
                }, allow_after_cancel=True)
                return

            await hub.emit(
                "perception_done",
                {
                    **perception.model_dump(),
                    "cropped_diagrams": [],
                },
            )

            # 判定非试题 / 模糊 / 缺关键条件 → needs_confirmation + solve_done
            need_confirm, reason, missing = _needs_confirmation_check(perception)
            if need_confirm:
                await hub.emit(
                    "needs_confirmation",
                    {
                        "reason": reason,
                        "uncertain_spans": perception.uncertain_spans,
                        "missing_details": missing,
                    },
                )
                await _update_run_fields(
                    solve_id,
                    status="needs_confirmation",
                    trace_metrics=trace.finalize(status="needs_confirmation"),
                )
                await hub.emit(
                    "solve_done",
                    {
                        "status": "needs_confirmation",
                        "retrieval_status": "skipped",
                        "verification_status": "unsupported",
                        "modality": None,
                        "error_code": None,
                        "usage_summary": {},
                    },
                    allow_after_cancel=True,
                )
                return

            # 阶段二：零等待三路并发扇出
            await _run_fanout_and_solve(
                hub,
                solve_id=solve_id,
                owner_id=user.user_id,
                tenant_id=user.tenant_id,
                perception=perception,
                asset=asset,
                image_bytes=image_bytes,
                action=body.action,
                retrieval_mode=effective_mode,
                previous_methods=previous_methods,
                followup_question=body.followup_text,
                exclude_question_id=published_question.id if published_question else None,
                trace=trace,
            )
        finally:
            await hub.close()
            cancellation_registry.cleanup(str(solve_id))

    async def _stream_response():
        producer_task = asyncio.create_task(_producer())
        cancellation_registry.track_task(str(solve_id), producer_task)
        disconnected = False
        try:
            async for frame in hub.iter_sse_frames():
                if await request.is_disconnected():
                    disconnected = True
                    break
                yield frame
        except asyncio.CancelledError:
            disconnected = True
        finally:
            if disconnected and not producer_task.done():
                _schedule_disconnect_grace_cancel(
                    str(solve_id), hub, producer_task, settings.reconnect_grace_sec
                )
            elif not producer_task.done():
                try:
                    await producer_task
                except asyncio.CancelledError:
                    pass

    if request.headers.get("x-keep-solve") == "1":
        live = continuity.Live(str(solve_id), hub, _producer, cancellation_registry)
        return StreamingResponse(live.read(), media_type="text/event-stream", headers=_SSE_HEADERS)
    return StreamingResponse(_stream_response(), media_type="text/event-stream", headers=_SSE_HEADERS)


# ---------------------------------------------------------------------------
# POST /api/v2/solve/text/stream — 修订题干 / 一题多解 / 整题追问
# ---------------------------------------------------------------------------


@router.post("/api/v2/solve/text/stream")
async def solve_text_stream(
    body: _SolveTextStreamBody,
    request: Request,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> StreamingResponse:
    """修订题干重解 / 一题多解（retry_method） / 整题追问（followup）。

    铁律：
    - 校验 parent_solve_id 归属权；
    - 跳过 LLM 1 视觉感知；
    - 有图题修订必须由服务端自动继承原 asset_id 走图文路径，纯文字题才走纯文本重解；
    - 递增 revision 并按同协议发 SSE。
    """
    settings = get_settings()
    effective_mode = body.retrieval_mode or body.mode
    if effective_mode is None:
        policy = await _load_retrieval_policy(session)
        effective_mode = policy.retrieval_mode if policy else "concurrent"

    effective_followup = body.followup_text or body.followup_question
    fingerprint = _compute_fingerprint(
        {
            "endpoint": "solve_text_stream",
            "parent_solve_id": str(body.parent_solve_id) if body.parent_solve_id else None,
            "source_revision": body.source_revision,
            "stem_md": body.stem_md,
            "action": body.action,
            "followup_text": effective_followup or "",
            "retrieval_mode": effective_mode,
        }
    )

    existing_stmt = select(SolveRun).where(
        SolveRun.tenant_id == user.tenant_id,
        SolveRun.owner_id == user.user_id,
        SolveRun.request_id == body.request_id,
    )
    existing_run = (await session.execute(existing_stmt)).scalar_one_or_none()
    if existing_run is not None:
        if existing_run.input_fingerprint != fingerprint:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "IDEMPOTENCY_CONFLICT",
                    "message": "相同的 request_id 对应了不同的请求参数",
                },
            )

        live = continuity.active.get(str(existing_run.solve_id))
        if live:
            return StreamingResponse(live.read(last_event_id), media_type="text/event-stream", headers=_SSE_HEADERS)
        async def _replay_gen():
            factory = get_session_factory()
            async with factory() as db:
                run_fresh = await db.get(SolveRun, existing_run.solve_id)
                if run_fresh is not None:
                    async for frame in replay_sse_from_cache_or_snapshot(
                        db, run_fresh, last_event_id=last_event_id
                    ):
                        yield frame

        return StreamingResponse(_replay_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)

    parent_run: SolveRun | None = None
    parent_perception: dict[str, Any] = {}
    asset: MediaAsset | None = None
    image_bytes: bytes | None = None
    previous_methods: list[str] = []
    new_revision = 1

    if body.parent_solve_id is not None:
        parent_run = await session.get(SolveRun, body.parent_solve_id)
        if parent_run is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="父解题记录不存在")
        if (parent_run.owner_id != user.user_id or parent_run.tenant_id != user.tenant_id) and not user.is_admin:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问父解题记录")

        new_revision = max(body.source_revision, parent_run.revision) + 1

        # 修订题干时，如旧轮仍在运行则取消旧轮
        if body.action == "text_re_solve" and parent_run.status not in _TERMINAL_STATUSES:
            await cancellation_registry.cancel(str(parent_run.solve_id))

        snap_stmt = select(SolveSnapshot).where(
            SolveSnapshot.solve_id == parent_run.solve_id,
            SolveSnapshot.revision == parent_run.revision,
        )
        parent_snap = (await session.execute(snap_stmt)).scalar_one_or_none()
        if parent_snap and parent_snap.perception_json:
            parent_perception = dict(parent_snap.perception_json)

        # 一题多解时收集已用方法摘要；修订题干时清空旧方法排除
        if body.action == "retry_method":
            previous_methods = await _collect_previous_methods(session, parent_run)

        # 关键防呆：有图题修订/重解/追问必须由服务端自动继承原 asset_id 走图文路径
        parent_has_diagram = bool(
            parent_perception.get("has_diagram")
            or parent_perception.get("diagram_required") in ("yes", "unknown")
            and parent_run.asset_id is not None
        )
        if parent_run.asset_id is not None and (parent_has_diagram or parent_run.modality == "multimodal"):
            cleaner = MediaCleanerService()
            asset_owner_id = parent_run.owner_id if user.is_admin else user.user_id
            asset_tenant_id = parent_run.tenant_id if user.is_admin else user.tenant_id
            try:
                asset, image_bytes = await cleaner.read_asset_bytes(
                    session,
                    asset_id=parent_run.asset_id,
                    owner_id=asset_owner_id,
                    tenant_id=asset_tenant_id,
                )
            except PermissionError as exc:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
            except FileNotFoundError:
                asset, image_bytes = None, None

    inherited_has_diagram = bool(asset is not None and (parent_perception.get("has_diagram", True)))
    inherited_diagram_required = (
        "yes"
        if inherited_has_diagram
        else ("no" if asset is None else str(parent_perception.get("diagram_required") or "no"))
    )

    perception = PerceptionResult(
        is_question=True,
        grade=body.grade or parent_perception.get("grade"),
        subject=body.subject or parent_perception.get("subject") or "math",
        question_type=body.question_type or parent_perception.get("question_type") or "general",
        stem_md=body.stem_md.strip(),
        student_work_detected=bool(asset and parent_perception.get("student_work_detected")),
        has_diagram=inherited_has_diagram,
        diagram_required=inherited_diagram_required,  # type: ignore[arg-type]
        boxes=list(parent_perception.get("boxes") or []) if inherited_has_diagram else [],
        features=[],
        uncertain_spans=[],
    )

    model_snapshot = await _load_active_model_snapshot(session)
    run = SolveRun(
        tenant_id=user.tenant_id,
        owner_id=user.user_id,
        request_id=body.request_id,
        input_fingerprint=fingerprint,
        parent_solve_id=parent_run.solve_id if parent_run else None,
        revision=new_revision,
        action=body.action,
        asset_id=asset.id if asset else None,
        status="pending",
        model_snapshot=model_snapshot,
        expires_at=settings.compute_media_expires_at(),
    )
    session.add(run)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing_run = (await session.execute(existing_stmt)).scalar_one_or_none()
        if existing_run is not None:
            if existing_run.input_fingerprint != fingerprint:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "IDEMPOTENCY_CONFLICT",
                        "message": "相同的 request_id 对应了不同的请求参数，已拒绝执行",
                    },
                )

            async def _text_race_replay_gen():
                factory = get_session_factory()
                async with factory() as db:
                    run_fresh = await db.get(SolveRun, existing_run.solve_id)
                    if run_fresh is not None:
                        async for frame in replay_sse_from_cache_or_snapshot(
                            db, run_fresh, last_event_id=last_event_id
                        ):
                            yield frame

            return StreamingResponse(_text_race_replay_gen(), media_type="text/event-stream", headers=_SSE_HEADERS)
        raise
    await session.refresh(run)

    hub = SolveSseHub(run.solve_id, revision=new_revision)
    solve_id = run.solve_id

    async def _producer() -> None:
        trace = SolveTraceCollector()
        try:
            t_rq_start = trace.now_ms()
            await hub.emit("solve_started", {"mode": effective_mode, "action": body.action})
            trace.redis_queue_ms = max(0, trace.now_ms() - t_rq_start)
            await hub.emit(
                "perception_done",
                {
                    **perception.model_dump(),
                    "cropped_diagrams": [],
                },
            )
            await _run_fanout_and_solve(
                hub,
                solve_id=solve_id,
                owner_id=user.user_id,
                tenant_id=user.tenant_id,
                perception=perception,
                asset=asset,
                image_bytes=image_bytes,
                action=body.action,
                retrieval_mode=effective_mode,
                previous_methods=previous_methods,
                followup_question=effective_followup,
                exclude_question_id=None,
                trace=trace,
            )
        finally:
            await hub.close()
            cancellation_registry.cleanup(str(solve_id))

    async def _stream_response():
        producer_task = asyncio.create_task(_producer())
        cancellation_registry.track_task(str(solve_id), producer_task)
        disconnected = False
        try:
            async for frame in hub.iter_sse_frames():
                if await request.is_disconnected():
                    disconnected = True
                    break
                yield frame
        except asyncio.CancelledError:
            disconnected = True
        finally:
            if disconnected and not producer_task.done():
                _schedule_disconnect_grace_cancel(
                    str(solve_id), hub, producer_task, settings.reconnect_grace_sec
                )
            elif not producer_task.done():
                try:
                    await producer_task
                except asyncio.CancelledError:
                    pass

    if request.headers.get("x-keep-solve") == "1":
        live = continuity.Live(str(solve_id), hub, _producer, cancellation_registry)
        return StreamingResponse(live.read(), media_type="text/event-stream", headers=_SSE_HEADERS)
    return StreamingResponse(_stream_response(), media_type="text/event-stream", headers=_SSE_HEADERS)


# ---------------------------------------------------------------------------
# GET /api/v2/solves/{sid} — 查询快照与冻结步骤
# ---------------------------------------------------------------------------


@router.get("/api/v2/solves/{sid}", response_model=SolveSnapshotResponse)
async def get_solve_snapshot(
    sid: uuid.UUID,
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> SolveSnapshotResponse:
    """校验归属权，返回解题运行状态、可见快照、frozen_steps 与 last_seq。"""
    run = await session.get(SolveRun, sid)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="解题记录不存在")
    if (run.owner_id != user.user_id or run.tenant_id != user.tenant_id) and not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权访问该解题记录")

    snap_stmt = select(SolveSnapshot).where(
        SolveSnapshot.solve_id == run.solve_id,
        SolveSnapshot.revision == run.revision,
    )
    snap = (await session.execute(snap_stmt)).scalar_one_or_none()

    return SolveSnapshotResponse(
        solve_id=run.solve_id,
        revision=run.revision,
        status=run.status,  # type: ignore[arg-type]
        modality=run.modality,  # type: ignore[arg-type]
        retrieval_status=run.retrieval_status,  # type: ignore[arg-type]
        verification_status=run.verification_status,  # type: ignore[arg-type]
        last_seq=run.last_seq,
        perception=snap.perception_json if snap else {},
        idea_md=snap.idea_md if snap else "",
        steps=snap.steps_json if snap else [],
        answer_md=snap.answer_md if snap else "",
        pitfalls=snap.pitfalls_json if snap else [],
        exam_points=snap.exam_points_json if snap else [],
        related_questions=snap.related_questions_json if snap else [],
        cropped_diagrams=snap.cropped_diagrams_json if snap else [],
        frozen_steps=run.frozen_steps or {},
        method_summary=run.method_summary,
        updated_at=snap.updated_at if snap else run.updated_at,
    )


# ---------------------------------------------------------------------------
# POST /api/v2/solves/{sid}/cancel — 幂等取消
# ---------------------------------------------------------------------------


@router.post("/api/v2/solves/{sid}/cancel")
async def cancel_solve(
    sid: uuid.UUID,
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """幂等取消本轮解题：广播取消信号并置终态 cancelled。"""
    run = await session.get(SolveRun, sid)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="解题记录不存在")
    if (run.owner_id != user.user_id or run.tenant_id != user.tenant_id) and not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权取消该解题记录")

    await cancellation_registry.cancel(str(sid))
    already_terminal = run.status in _TERMINAL_STATUSES
    if not already_terminal:
        run.status = "cancelled"
        await session.commit()
    await clear_cached_sse_events(str(sid))
    return {
        "solve_id": str(sid),
        "status": run.status,
        "cancelled": True,
        "already_terminal": already_terminal,
    }


# ---------------------------------------------------------------------------
# POST /api/v2/solves/{sid}/feedback — 整题纠错工单
# ---------------------------------------------------------------------------


@router.post("/api/v2/solves/{sid}/feedback", status_code=status.HTTP_201_CREATED)
async def create_whole_feedback_ticket(
    sid: uuid.UUID,
    body: _WholeFeedbackBody,
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """提交整题纠错工单，写入 whole_feedback_tickets（与四级步骤自评彻底分表）。"""
    run = await session.get(SolveRun, sid)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="解题记录不存在")
    if (run.owner_id != user.user_id or run.tenant_id != user.tenant_id) and not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权提交该题目的纠错工单")

    detail = (body.detail_text or body.detail or "").strip()
    ticket = WholeFeedbackTicket(
        owner_id=user.user_id,
        solve_id=run.solve_id,
        revision=body.revision,
        category=body.category,
        detail_text=detail,
        closed=False,
    )
    session.add(ticket)
    await session.commit()
    await session.refresh(ticket)

    return {
        "ticket_id": str(ticket.id),
        "id": str(ticket.id),
        "solve_id": str(run.solve_id),
        "revision": ticket.revision,
        "category": ticket.category,
        "detail_text": ticket.detail_text,
        "closed": ticket.closed,
        "created_at": ticket.created_at,
    }


# ---------------------------------------------------------------------------
# POST /api/v2/solves/{sid}/client-timing — 学生端浏览器体感计时静默上报
# ---------------------------------------------------------------------------


class _ClientTimingBody(BaseModel):
    image_process_ms: float | None = Field(default=None, ge=0, le=600000)
    first_event_ms: float | None = Field(default=None, ge=0, le=600000)
    stem_received_ms: float | None = Field(default=None, ge=0, le=600000)
    first_visible_ms: float | None = Field(default=None, ge=0, le=600000)
    full_answer_ms: float | None = Field(default=None, ge=0, le=600000)
    stream_end_ms: float | None = Field(default=None, ge=0, le=600000)


@router.post("/api/v2/solves/{sid}/client-timing")
async def report_client_timing(
    sid: uuid.UUID,
    body: _ClientTimingBody,
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """接收学生端浏览器上报的 6 项真实体感计时，合并写入 trace_metrics['client_timing']。"""
    run = await session.get(SolveRun, sid)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="解题记录不存在")
    if (run.owner_id != user.user_id or run.tenant_id != user.tenant_id) and not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权上报该解题记录的客户端计时")

    timing_dict = {
        k: round(float(v), 1)
        for k, v in body.model_dump().items()
        if v is not None
    }
    tm = dict(run.trace_metrics or {})
    tm["client_timing"] = timing_dict
    run.trace_metrics = tm
    await session.commit()
    return {"solve_id": str(run.solve_id), "ok": True, "client_timing": timing_dict}
