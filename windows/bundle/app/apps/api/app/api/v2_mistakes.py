"""学生私有错题本、练习作答追加与今日复习队列路由（对齐架构文档第 8.4、9.1 节）。

端点（全部强校验 owner_id 归属隔离）：
- GET  /api/v2/mistakes
- POST /api/v2/mistakes
- POST /api/v2/mistakes/{mistake_id}/attempts
- GET  /api/v2/reviews/today
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthPrincipal, get_current_user
from app.db.models import MediaAsset, MistakeAttempt, Question, SolveRun, SolveSnapshot, UserMistake
from app.db.session import get_db_session
from app.schemas.catalog import (
    MistakeAttemptCreate,
    MistakeAttemptResponse,
    UserMistakeCreate,
    UserMistakeResponse,
)

router = APIRouter(tags=["mistakes"])

# 起步试验艾宾浩斯间隔（天）：做对按档位递增，做错回到 1 天
_REVIEW_INTERVAL_DAYS: tuple[int, ...] = (1, 1, 3, 7, 14, 30)
# 收藏到私有错题本的媒体资产延长有效期（10 年），防止临时解题图到期裂开
_MISTAKE_ASSET_RETENTION_DAYS = 3650
_ASSET_ID_RE = re.compile(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")


def _extract_asset_uuid(raw: str | None) -> uuid.UUID | None:
    if not raw or not isinstance(raw, str):
        return None
    m = _ASSET_ID_RE.search(raw.strip())
    if not m:
        return None
    try:
        return uuid.UUID(m.group(1))
    except ValueError:
        return None


def _normalize_diagram_refs(raw_list: list[Any] | None) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_list or []:
        if isinstance(item, str):
            url = item.strip()
            bleached = True
            aid_obj = _extract_asset_uuid(url)
            aid = str(aid_obj) if aid_obj else ""
        elif isinstance(item, dict):
            url = str(item.get("url") or item.get("bleached_url") or item.get("raw_url") or "").strip()
            bleached = bool(item.get("bleached", True))
            aid_raw = str(item.get("asset_id") or "").strip()
            aid_obj = _extract_asset_uuid(aid_raw or url)
            aid = str(aid_obj) if aid_obj else ""
            if not url and aid:
                url = f"/api/v2/assets/{aid}"
        else:
            continue
        key = aid or url
        if not url or key in seen:
            continue
        seen.add(key)
        entry: dict[str, Any] = {"url": url, "bleached": bleached}
        if aid:
            entry["asset_id"] = aid
        refs.append(entry)
    return refs


async def _pin_owned_assets(
    session: AsyncSession,
    *,
    owner_id: uuid.UUID,
    tenant_id: str,
    candidate_ids: set[uuid.UUID],
) -> set[uuid.UUID]:
    """严格校验归属权后延长错题关联私有图片的 expires_at（绝不写入公共题库）。"""
    if not candidate_ids:
        return set()
    keep_until = _utcnow() + timedelta(days=_MISTAKE_ASSET_RETENTION_DAYS)
    stmt = select(MediaAsset).where(
        MediaAsset.id.in_(candidate_ids),
        MediaAsset.owner_id == owner_id,
        MediaAsset.tenant_id == tenant_id,
        MediaAsset.deleted_at.is_(None),
    )
    rows = list((await session.execute(stmt)).scalars().all())
    pinned: set[uuid.UUID] = set()
    for asset in rows:
        cur_exp = asset.expires_at
        if cur_exp.tzinfo is None:
            cur_exp = cur_exp.replace(tzinfo=timezone.utc)
        if cur_exp < keep_until:
            asset.expires_at = keep_until
        pinned.add(asset.id)
    return pinned


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _next_review_time(mastery_level: int) -> datetime:
    idx = max(0, min(mastery_level, len(_REVIEW_INTERVAL_DAYS) - 1))
    return _utcnow() + timedelta(days=_REVIEW_INTERVAL_DAYS[idx])


async def _serialize_mistakes_with_stem(
    session: AsyncSession,
    rows: list[UserMistake],
) -> list[UserMistakeResponse]:
    """批量回填引用公共题库错题的题干（避免前端显示无题干），零 N+1 查询。"""
    pub_ids = [r.published_qid for r in rows if r.published_qid is not None and not r.private_stem_md]
    pub_stem_map: dict[uuid.UUID, str] = {}
    if pub_ids:
        q_stmt = select(Question.id, Question.stem_md).where(Question.id.in_(pub_ids))
        for qid, stem_md in (await session.execute(q_stmt)).all():
            if stem_md:
                pub_stem_map[qid] = stem_md

    results: list[UserMistakeResponse] = []
    for r in rows:
        item = UserMistakeResponse.model_validate(r)
        if r.private_stem_md:
            item.display_stem_md = r.private_stem_md
        elif r.published_qid is not None:
            item.display_stem_md = pub_stem_map.get(r.published_qid)
        item.diagram_refs = _normalize_diagram_refs(r.diagram_refs_json)
        results.append(item)
    return results


@router.get("/api/v2/mistakes", response_model=list[UserMistakeResponse])
async def list_mistakes(
    response: Response,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[UserMistakeResponse]:
    """列出当前登录用户的私有错题本（严格按 owner_id 隔离，支持分页）。"""
    base_cond = (UserMistake.user_id == user.user_id, UserMistake.status == "active")
    total = int(
        (await session.execute(select(func.count(UserMistake.id)).where(*base_cond))).scalar() or 0
    )
    response.headers["X-Total-Count"] = str(total)
    stmt = (
        select(UserMistake)
        .where(*base_cond)
        .order_by(desc(UserMistake.created_at))
        .offset(offset)
        .limit(limit)
    )
    rows = list((await session.execute(stmt)).scalars().all())
    return await _serialize_mistakes_with_stem(session, rows)


@router.post("/api/v2/mistakes", response_model=UserMistakeResponse, status_code=status.HTTP_201_CREATED)
async def create_mistake(
    body: UserMistakeCreate,
    response: Response,
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> UserMistakeResponse:
    """主动收藏私有错题（published_qid 与 private_stem_md 严格二选一，绝不将私有图片写入公共题库）。"""
    if body.published_qid is not None:
        pub_q = await session.get(Question, body.published_qid)
        if pub_q is None or pub_q.publish_status != "published":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="引用的已发布公共题目不存在",
            )

    # 若前端传入 solve_id，校验归属后兜底读取原解题快照的插图与原图资产
    raw_media_key = body.original_media_key.strip() if body.original_media_key else None
    raw_diagrams = list(body.diagram_refs or [])
    owned_solve_id = None
    if body.solve_id is not None:
        srun = await session.get(SolveRun, body.solve_id)
        if srun is not None and srun.owner_id == user.user_id and srun.tenant_id == user.tenant_id:
            owned_solve_id = srun.solve_id
            if not raw_media_key and srun.asset_id is not None:
                raw_media_key = str(srun.asset_id)
            if not raw_diagrams:
                snap_stmt = (
                    select(SolveSnapshot)
                    .where(SolveSnapshot.solve_id == srun.solve_id)
                    .order_by(desc(SolveSnapshot.revision))
                    .limit(1)
                )
                snap = (await session.execute(snap_stmt)).scalars().first()
                if snap is not None and snap.cropped_diagrams_json:
                    raw_diagrams = list(snap.cropped_diagrams_json)

    norm_diagrams = _normalize_diagram_refs(raw_diagrams)
    candidate_ids: set[uuid.UUID] = set()
    orig_uuid = _extract_asset_uuid(raw_media_key)
    if orig_uuid is not None:
        candidate_ids.add(orig_uuid)
    for d in norm_diagrams:
        du = _extract_asset_uuid(d.get("asset_id") or d.get("url"))
        if du is not None:
            candidate_ids.add(du)

    pinned_ids = await _pin_owned_assets(
        session,
        owner_id=user.user_id,
        tenant_id=user.tenant_id,
        candidate_ids=candidate_ids,
    )
    # 仅保存校验通过且归属当前用户的私有资产，防止越权挂载他人图片
    safe_media_key = f"/api/v2/assets/{orig_uuid}" if orig_uuid in pinned_ids else None
    safe_diagrams = [
        d for d in norm_diagrams
        if (du := _extract_asset_uuid(d.get("asset_id") or d.get("url"))) is not None and du in pinned_ids
    ]

    from app.api.learning import duplicate, save_link
    previous, fingerprint = await duplicate(session, user.user_id, body, safe_media_key, safe_diagrams)
    if previous is not None:
        await save_link(session, previous, owned_solve_id, fingerprint)
        await session.commit()
        await session.refresh(previous)
        response.status_code = 200
        response.headers["X-Duplicate"] = "true"
        return (await _serialize_mistakes_with_stem(session, [previous]))[0]

    # 无学生作答提交时，若客户端未自报，则保留默认 self_reported 且不自动断言错因
    mistake = UserMistake(
        user_id=user.user_id,
        published_qid=body.published_qid,
        private_stem_md=body.private_stem_md.strip() if body.private_stem_md else None,
        original_media_key=safe_media_key,
        diagram_refs_json=safe_diagrams,
        user_wrong_answer=body.user_wrong_answer,
        error_type=body.error_type,
        error_source=body.error_source,
        mastery_level=0,
        next_review_at=_next_review_time(0),
        status="active",
    )
    session.add(mistake)
    await save_link(session, mistake, owned_solve_id, fingerprint)
    await session.commit()
    await session.refresh(mistake)
    return (await _serialize_mistakes_with_stem(session, [mistake]))[0]


@router.post(
    "/api/v2/mistakes/{mistake_id}/attempts",
    response_model=MistakeAttemptResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_mistake_attempt(
    mistake_id: uuid.UUID,
    body: MistakeAttemptCreate,
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MistakeAttemptResponse:
    """追加错题后续练习作答记录，并按作答结果动态调整掌握度与下次复习时间。"""
    mistake = await session.get(UserMistake, mistake_id)
    if mistake is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="错题记录不存在")
    if mistake.user_id != user.user_id and not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权操作该错题记录")

    if mistake.user_id == user.user_id and mistake.status == "active":
        from app.api.learning import record_exam_attempt
        attempt = await record_exam_attempt(
            session,user,mistake_id,body.is_correct,used_hint=body.used_hint,
            submitted_answer=body.submitted_answer,time_spent_sec=body.time_spent_sec,
        )
        await session.commit()
        await session.refresh(attempt)
        return MistakeAttemptResponse.model_validate(attempt)

    attempt = MistakeAttempt(
        mistake_id=mistake.id,
        user_id=user.user_id,
        submitted_answer=body.submitted_answer,
        is_correct=body.is_correct,
        used_hint=body.used_hint,
        time_spent_sec=body.time_spent_sec,
    )
    session.add(attempt)

    if body.is_correct and not body.used_hint:
        mistake.mastery_level = min(5, mistake.mastery_level + 1)
    elif not body.is_correct:
        mistake.mastery_level = max(0, mistake.mastery_level - 1)
    mistake.next_review_at = _next_review_time(mistake.mastery_level)

    await session.commit()
    await session.refresh(attempt)
    return MistakeAttemptResponse.model_validate(attempt)


@router.get("/api/v2/reviews/today")
async def get_today_reviews(
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """返回当前用户今日到期需要复习的错题列表（严格按 owner_id 隔离）。"""
    now = _utcnow()
    stmt = (
        select(UserMistake)
        .where(
            UserMistake.user_id == user.user_id,
            UserMistake.status == "active",
            (UserMistake.next_review_at.is_(None)) | (UserMistake.next_review_at <= now),
        )
        .order_by(UserMistake.next_review_at.asc(), desc(UserMistake.created_at))
    )
    rows = list((await session.execute(stmt)).scalars().all())
    serialized = await _serialize_mistakes_with_stem(session, rows)
    items = [item.model_dump(mode="json") for item in serialized]
    return {"items": items, "count": len(items)}
