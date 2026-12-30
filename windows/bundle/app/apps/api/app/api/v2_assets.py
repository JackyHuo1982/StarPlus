"""私有媒体资产上传、鉴权读取与彻底删除路由（对齐架构文档第 9.1、13.1、13.2 节）。

端点：
- POST /api/v2/assets：鉴权上传图片，校验签名/像素/纠偏/重编码去 EXIF，返回限时 asset_id 与 preview_url
- GET /api/v2/assets/{asset_id}：严格校验 owner_id + tenant_id（越权 403，不存在/过期 404），流式返回私有图片字节
- DELETE /api/v2/assets/{asset_id}：撤权并彻底删除，写 deletion_audit_log
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import AuthPrincipal, get_current_user
from app.db.models import MediaAsset
from app.db.session import get_db_session, get_redis_client
from app.schemas.perception import AssetUploadResponse
from app.services.media_cleaner import MediaCleanerService

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v2/assets", tags=["assets"])


@router.post("", response_model=AssetUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_asset(
    file: UploadFile = File(...),
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    temporary_page: bool = Form(False),
) -> AssetUploadResponse:
    """上传私有题图：校验真实签名、像素上限、方向校正与 EXIF 剥离。"""
    settings = get_settings()
    max_bytes = settings.max_upload_bytes
    chunks: list[bytes] = []
    total_size = 0
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total_size += len(chunk)
        if total_size > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail={
                    "code": "INVALID_MEDIA",
                    "message": f"图片体积超出上限（最大 {max_bytes // (1024 * 1024)} MB）",
                },
            )
        chunks.append(chunk)
    raw_bytes = b"".join(chunks)
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_MEDIA", "message": "上传文件为空"},
        )

    cleaner = MediaCleanerService()
    t_pre = time.perf_counter()
    try:
        asset = await cleaner.validate_and_store_upload(
            session,
            file_bytes=raw_bytes,
            filename=file.filename or "upload.jpg",
            content_type=file.content_type,
            owner_id=user.user_id,
            tenant_id=user.tenant_id,
        )
        await session.commit()
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_MEDIA", "message": str(exc)},
        ) from exc

    preprocess_ms = max(1, int(round((time.perf_counter() - t_pre) * 1000)))
    try:
        import json as _json

        redis = await get_redis_client(settings)
        if temporary_page is True:
            # Only a newly created upload can opt into short-lived page cleanup.
            await redis.set(f"starplus:temporary_page:{asset.id}", str(user.user_id), ex=900)
        await redis.set(f"starplus:asset_preprocess_ms:{asset.id}", str(preprocess_ms), ex=3600)
        await redis.set(
            f"starplus:asset_preprocess_meta:{asset.id}",
            _json.dumps(
                {
                    "preprocess_ms": preprocess_ms,
                    "width": asset.width,
                    "height": asset.height,
                    "jpeg_bytes": asset.byte_size,
                }
            ),
            ex=3600,
        )
    except Exception:
        pass

    logger.info(
        "私有图片上传成功",
        extra={
            "extra_fields": {
                "stage": "asset_upload",
                "asset_id": str(asset.id),
                "byte_size": asset.byte_size,
                "width": asset.width,
                "height": asset.height,
                "preprocess_ms": preprocess_ms,
            }
        },
    )

    return AssetUploadResponse(
        asset_id=asset.id,
        sha256_hash=asset.sha256_hash,
        mime_type=asset.mime_type,
        width=asset.width,
        height=asset.height,
        byte_size=asset.byte_size,
        expires_at=asset.expires_at,
        preview_url=f"/api/v2/assets/{asset.id}",
    )


@router.get("/{asset_id}")
async def get_asset_bytes(
    asset_id: uuid.UUID,
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    """严格校验 owner_id + tenant_id，返回私有图片字节（禁止未授权访问或跨账号读取）。"""
    asset = await session.get(MediaAsset, asset_id)
    if asset is None or asset.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "图片资源不存在或已删除"},
        )
    if (asset.owner_id != user.user_id or asset.tenant_id != user.tenant_id) and not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "无权访问该私有媒体资源"},
        )
    settings = get_settings()
    expires_at = asset.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if int(settings.media_ttl_hours) > 0 and expires_at <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "图片资源已过期，请重新上传"},
        )

    cleaner = MediaCleanerService()
    try:
        loaded_asset, data = await cleaner.read_asset_bytes(
            session,
            asset_id=asset_id,
            owner_id=asset.owner_id,
            tenant_id=asset.tenant_id,
        )
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": str(exc)},
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "图片文件已清理或不存在"},
        ) from exc

    return Response(
        content=data,
        media_type=loaded_asset.mime_type or "image/jpeg",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete("/{asset_id}")
async def delete_asset(
    asset_id: uuid.UUID,
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, object]:
    """撤权并彻底删除私有图片资产，写入 deletion_audit_log。"""
    asset = await session.get(MediaAsset, asset_id)
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "NOT_FOUND", "message": "图片资源不存在"},
        )
    if (asset.owner_id != user.user_id or asset.tenant_id != user.tenant_id) and not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "FORBIDDEN", "message": "无权删除该私有媒体资源"},
        )

    cleaner = MediaCleanerService()
    deleted = await cleaner.delete_asset(
        session,
        asset_id=asset_id,
        owner_id=asset.owner_id,
        tenant_id=asset.tenant_id,
    )
    await session.commit()
    return {"deleted": bool(deleted), "asset_id": str(asset_id)}
