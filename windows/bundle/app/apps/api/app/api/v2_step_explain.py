"""四级步骤理解反馈与单步原地子流讲解路由（对齐架构文档第 8.1、8.2、9.3、9.4 节）。

端点：
- POST /api/v2/telemetry/step-feedback：
  校验归属权与步骤已冻结（step_id in frozen_steps），按 (owner_id, request_id) 幂等写入
  step_feedback_logs，返回 {feedback_id, deduplicated, triggers_explain}；
  understood / mastered 到此结束，零模型调用。
- POST /api/v2/solve/step-explain/stream：
  仅接受 completely_lost / slightly_confused；校验 solve_id 归属权、revision 匹配、
  step_id 已冻结、feedback_id 存在；先查 step_explanations 同归属短期缓存（命中则标记
  from_cache=true 直接流式回放），未命中则调用 PromptCompilerService + ModelRegistryService
  输出独立子 SSE（explain_started / explain_chunk / explain_done / explain_error），绝不阻塞主流。
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.sse_hub import cancellation_registry, format_sse_frame
from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import AuthPrincipal, get_current_user
from app.db.models import SolveRun, SolveSnapshot, StepExplanation, StepFeedbackLog
from app.db.session import get_db_session, get_session_factory
from app.schemas.step_explain import (
    StepExplainStreamRequest,
    StepFeedbackRequest,
    StepFeedbackResponse,
)
from app.services.media_cleaner import MediaCleanerService
from app.services.model_registry import ModelRegistryService
from app.services.prompt_compiler import PromptCompilerService

logger = get_logger(__name__)

router = APIRouter(tags=["step_explain"])

_SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}

_NEGATIVE_LEVELS = frozenset({"completely_lost", "slightly_confused"})
# 记录每个 (solve_id, step_id) 槽位当前活跃子流的独立取消键，避免跨子流误删与 Redis 键残留
_ACTIVE_EXPLAIN_RUNS: dict[str, str] = {}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _compute_explain_cache_key(
    *,
    owner_scope: str,
    solve_id: uuid.UUID,
    revision: int,
    step_id: str,
    level: str,
    step_body_hash: str,
    template_version: str,
) -> str:
    """对齐架构文档第 8.2 节缓存键规范：
    sha256(owner_scope, solve_id, revision, step_id, level, step_body_hash, explain_template_version)
    """
    raw = "|".join(
        [
            owner_scope,
            str(solve_id),
            str(revision),
            step_id,
            level,
            step_body_hash,
            template_version,
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _extract_frozen_step(run: SolveRun, step_id: str) -> tuple[str, str] | None:
    """从 solve_runs.frozen_steps 读取已冻结步骤正文与哈希。"""
    frozen = run.frozen_steps or {}
    entry = frozen.get(step_id)
    if entry is None:
        return None
    if isinstance(entry, dict):
        text = str(entry.get("text") or "")
        body_hash = str(entry.get("body_hash") or hashlib.sha256(text.encode("utf-8")).hexdigest())
        return text, body_hash
    text = str(entry)
    return text, hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# POST /api/v2/telemetry/step-feedback
# ---------------------------------------------------------------------------


@router.post("/api/v2/telemetry/step-feedback", response_model=StepFeedbackResponse)
async def submit_step_feedback(
    body: StepFeedbackRequest,
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> StepFeedbackResponse:
    """记录四级步骤理解反馈；understood / mastered 仅幂等落库，零模型调用。"""
    # 1. 幂等检查 (owner_id, request_id)
    existing_stmt = select(StepFeedbackLog).where(
        StepFeedbackLog.owner_id == user.user_id,
        StepFeedbackLog.request_id == body.request_id,
    )
    existing = (await session.execute(existing_stmt)).scalar_one_or_none()
    if existing is not None:
        return StepFeedbackResponse(
            feedback_id=existing.feedback_id,
            solve_id=existing.solve_id,
            revision=existing.revision,
            step_id=existing.step_id,
            level=existing.level,  # type: ignore[arg-type]
            triggers_explain=existing.level in _NEGATIVE_LEVELS,
            deduplicated=True,
        )

    # 2. 校验 solve_id 归属权、revision 匹配与步骤已冻结
    run = await session.get(SolveRun, body.solve_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="解题记录不存在")
    if (run.owner_id != user.user_id or run.tenant_id != user.tenant_id) and not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权对该解题记录提交反馈")
    if run.revision != body.revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "REVISION_MISMATCH",
                "message": f"步骤版本已失效（当前最新 revision={run.revision}）",
            },
        )

    frozen_info = _extract_frozen_step(run, body.step_id)
    if frozen_info is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "EXPLAIN_STEP_NOT_READY",
                "message": f"步骤 {body.step_id} 尚未冻结完成，请等待该步输出完毕后再反馈",
            },
        )
    _step_text, step_body_hash = frozen_info

    # 3. 写入 step_feedback_logs（与 whole_feedback_tickets 彻底隔离）
    fb = StepFeedbackLog(
        owner_id=user.user_id,
        solve_id=run.solve_id,
        revision=body.revision,
        step_id=body.step_id,
        step_body_hash=step_body_hash,
        level=body.level,
        exam_point_code=body.exam_point_code,
        request_id=body.request_id,
    )
    session.add(fb)
    await session.commit()
    await session.refresh(fb)

    return StepFeedbackResponse(
        feedback_id=fb.feedback_id,
        solve_id=fb.solve_id,
        revision=fb.revision,
        step_id=fb.step_id,
        level=fb.level,  # type: ignore[arg-type]
        triggers_explain=fb.level in _NEGATIVE_LEVELS,
        deduplicated=False,
    )


# ---------------------------------------------------------------------------
# POST /api/v2/solve/step-explain/stream
# ---------------------------------------------------------------------------


@router.post("/api/v2/solve/step-explain/stream")
async def step_explain_stream(
    body: StepExplainStreamRequest,
    request: Request,
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> StreamingResponse:
    """单步原地子流讲解 POST SSE（绝不阻塞主流，正常 solve_done 不打断本子流）。"""
    settings = get_settings()

    # 1. 强校验归属权、revision、步骤已冻结、feedback_id 存在且归属一致
    run = await session.get(SolveRun, body.solve_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="解题记录不存在")
    if (run.owner_id != user.user_id or run.tenant_id != user.tenant_id) and not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权请求该解题记录的单步讲解")
    if run.revision != body.revision:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "REVISION_MISMATCH",
                "message": f"解题版本已更新（当前 revision={run.revision}），请刷新后重试",
            },
        )

    frozen_info = _extract_frozen_step(run, body.step_id)
    if frozen_info is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "EXPLAIN_STEP_NOT_READY",
                "message": f"步骤 {body.step_id} 尚未冻结完成，暂不可发起单步讲解",
            },
        )
    step_body, step_body_hash = frozen_info

    fb = await session.get(StepFeedbackLog, body.feedback_id)
    if fb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="关联的步骤反馈记录 feedback_id 不存在")
    if fb.owner_id != user.user_id and not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权使用该 feedback_id")
    if (fb.solve_id != body.solve_id or fb.step_id != body.step_id
            or fb.revision != body.revision or fb.level != body.level):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="反馈与当前步骤、版本或理解程度不匹配",
        )

    # 2. 提取最小必要上下文（原题、学科、学段、必要原图）
    snap_stmt = select(SolveSnapshot).where(
        SolveSnapshot.solve_id == run.solve_id,
        SolveSnapshot.revision == run.revision,
    )
    snap = (await session.execute(snap_stmt)).scalar_one_or_none()
    perception_json: dict[str, Any] = snap.perception_json if snap else {}
    stem_md = str(perception_json.get("stem_md") or "")
    subject = str(perception_json.get("subject") or "math")
    grade_level = str(perception_json.get("grade") or "junior_high")

    # 3. 编译单步模板以获取当前 template_version 与完整 cache_key
    compiler = PromptCompilerService()
    messages, template_version = await compiler.compile_step_explain_messages(
        session,
        stem_md=stem_md,
        step_id=body.step_id,
        step_body=step_body,
        level=body.level,
        subject=subject,
        grade_level=grade_level,
    )

    owner_scope = f"{user.tenant_id}:{user.user_id}"
    cache_key = _compute_explain_cache_key(
        owner_scope=owner_scope,
        solve_id=body.solve_id,
        revision=body.revision,
        step_id=body.step_id,
        level=body.level,
        step_body_hash=step_body_hash,
        template_version=template_version,
    )

    # 4. 同一步切换等级时，仅取消同 (solve_id, step_id) 上旧子流的独立取消键，不污染新子流
    step_slot_key = f"explain:{body.solve_id}:{body.step_id}"
    sub_cancel_key = f"explain_run:{body.solve_id}:{body.step_id}:{body.request_id}"
    prev_sub_key = _ACTIVE_EXPLAIN_RUNS.get(step_slot_key)
    if prev_sub_key and prev_sub_key != sub_cancel_key:
        await cancellation_registry.cancel(prev_sub_key)
    _ACTIVE_EXPLAIN_RUNS[step_slot_key] = sub_cancel_key
    cancel_ev = cancellation_registry.register(sub_cancel_key)

    # 5. 查询同归属短期缓存（仅命中正常 completed 且未过期记录）
    now = _utcnow()
    cache_stmt = (
        select(StepExplanation)
        .where(
            StepExplanation.owner_id == user.user_id,
            StepExplanation.cache_key == cache_key,
            StepExplanation.status == "completed",
            StepExplanation.expires_at > now,
        )
        .order_by(desc(StepExplanation.created_at))
        .limit(1)
    )
    cached_row = (await session.execute(cache_stmt)).scalar_one_or_none()

    # 若依赖原图则读取私有原图字节
    image_bytes: bytes | None = None
    role = "coach"
    if run.modality == "multimodal" and run.asset_id is not None:
        cleaner = MediaCleanerService()
        try:
            _asset, image_bytes = await cleaner.read_asset_bytes(
                session,
                asset_id=run.asset_id,
                owner_id=run.owner_id,
                tenant_id=run.tenant_id,
            )
            role = "diagram"
        except Exception:
            image_bytes = None
            role = "coach"

    base_meta = {
        "solve_id": str(body.solve_id),
        "revision": body.revision,
        "step_id": body.step_id,
        "feedback_id": str(body.feedback_id),
        "explain_request_id": body.request_id,
        "level": body.level,
    }

    async def _explain_generator():
        seq = 0

        def _make_frame(event: str, extra: dict[str, Any]) -> str:
            nonlocal seq
            seq += 1
            payload = {**base_meta, "seq": seq, **extra}
            eid = f"{body.request_id}:{body.revision}:{seq}"
            return format_sse_frame(event, payload, event_id=eid)

        # 命中缓存：标记 from_cache=true 直接流式回放
        if cached_row is not None and cached_row.content_md:
            yield _make_frame("explain_started", {"from_cache": True})
            yield _make_frame("explain_chunk", {"delta": cached_row.content_md})
            yield _make_frame("explain_done", {"status": "completed", "from_cache": True})
            return

        # 未命中缓存：流式调用模型，完成后仅将正常结束的完整内容写入缓存
        yield _make_frame("explain_started", {"from_cache": False})
        chunks: list[str] = []
        registry = ModelRegistryService()
        factory = get_session_factory()
        try:
            async with factory() as db:
                stream_iter = registry.stream_step_explain(
                    db,
                    role=role,
                    messages=messages,
                    level=body.level,
                    step_id=body.step_id,
                    step_body=step_body,
                    image_bytes=image_bytes,
                )
                async for delta in stream_iter:
                    if (
                        cancel_ev.is_set()
                        or await cancellation_registry.is_cancelled(sub_cancel_key)
                        or await request.is_disconnected()
                    ):
                        yield _make_frame("explain_done", {"status": "cancelled", "from_cache": False})
                        return
                    text_piece = delta if isinstance(delta, str) else str(delta.get("delta") or "")
                    if not text_piece:
                        continue
                    chunks.append(text_piece)
                    yield _make_frame("explain_chunk", {"delta": text_piece})

            full_content = "".join(chunks).strip()
            if full_content:
                async with factory() as db:
                    rec = StepExplanation(
                        owner_id=user.user_id,
                        feedback_id=body.feedback_id,
                        solve_id=body.solve_id,
                        revision=body.revision,
                        step_id=body.step_id,
                        level=body.level,
                        template_version=template_version,
                        cache_key=cache_key,
                        status="completed",
                        content_md=full_content,
                        expires_at=settings.compute_media_expires_at(),
                    )
                    db.add(rec)
                    await db.commit()

            yield _make_frame("explain_done", {"status": "completed", "from_cache": False})
        except asyncio.CancelledError:
            yield _make_frame("explain_done", {"status": "cancelled", "from_cache": False})
        except Exception as exc:
            logger.error(
                "单步子流讲解异常",
                extra={
                    "extra_fields": {
                        "stage": "step_explain",
                        "solve_id": str(body.solve_id),
                        "step_id": body.step_id,
                        "error": type(exc).__name__,
                    }
                },
            )
            yield _make_frame(
                "explain_error",
                {"code": "UPSTREAM_ERROR", "message": "单步讲解生成失败，请点击重试"},
            )
        finally:
            if _ACTIVE_EXPLAIN_RUNS.get(step_slot_key) == sub_cancel_key:
                _ACTIVE_EXPLAIN_RUNS.pop(step_slot_key, None)
            cancellation_registry.cleanup(sub_cancel_key, event=cancel_ev)
            await cancellation_registry.clear_cancel(sub_cancel_key)

    return StreamingResponse(_explain_generator(), media_type="text/event-stream", headers=_SSE_HEADERS)
