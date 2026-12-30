"""私有媒体上传清洗、EXIF 彻底剥离与 OpenCV 光照除法漂白服务。

严格遵循架构文档第 3.3、11.3、13.1、13.2 节：
1. 仅允许 JPEG / PNG / WEBP，严格校验真实 magic bytes（不信任扩展名与 Content-Type）。
2. 校验文件体积上限与解码像素上限，防止解压炸弹。
3. 自动 EXIF 方向校正并重编码为干净像素图像，彻底剥离 EXIF / GPS / 相机元数据。
4. 归一化坐标外扩留边裁剪 + OpenCV 膨胀/大核中值滤波光照除法漂白，双图保存（crop_raw + crop_bleached），
   质检对比度或线条受损时自动回落原裁图。
5. 读取逐次校验 owner_id / tenant_id / deleted_at / expires_at；删除先撤权标记 + 审计日志 + 删盘。
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.db.models import DeletionAuditLog, MediaAsset

logger = get_logger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def detect_image_magic(file_bytes: bytes) -> tuple[str, str]:
    """根据文件头真实 magic bytes 识别允许的图片格式，返回 (mime_type, ext)。"""
    if len(file_bytes) < 12:
        raise ValueError("图片文件内容过短或已损坏")
    if file_bytes[:3] == b"\xff\xd8\xff":
        return "image/jpeg", "jpg"
    if file_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", "png"
    if file_bytes[:4] == b"RIFF" and file_bytes[8:12] == b"WEBP":
        return "image/webp", "webp"
    raise ValueError("不支持的图片格式：仅允许 JPEG / PNG / WEBP")


def sanitize_and_reencode_image(
    file_bytes: bytes,
    *,
    max_pixels: int = 16_000_000,
) -> tuple[bytes, str, str, int, int]:
    """校验像素上限、方向校正、彻底剥离 EXIF/GPS 并重编码。

    返回 (clean_bytes, mime_type, ext, width, height)。
    """
    mime_type, ext = detect_image_magic(file_bytes)

    prev_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = max_pixels
    try:
        with Image.open(io.BytesIO(file_bytes)) as raw_img:
            width, height = raw_img.size
            if width <= 0 or height <= 0:
                raise ValueError("无效的图片尺寸")
            if width * height > max_pixels:
                raise ValueError(f"图片像素总数超限（最大允许 {max_pixels} 像素）")

            # 按 EXIF Orientation 自动旋转校正
            transposed = ImageOps.exif_transpose(raw_img)
            # 通过 numpy 数组重建干净像素缓冲区，彻底剥离所有 EXIF / GPS / XMP / ICC 元数据
            has_alpha = transposed.mode in ("RGBA", "LA") or (
                transposed.mode == "P" and "transparency" in transposed.info
            )
            if has_alpha:
                clean_img = Image.fromarray(np.array(transposed.convert("RGBA")), mode="RGBA")
                out_mime, out_ext, save_fmt = "image/png", "png", "PNG"
            else:
                clean_img = Image.fromarray(np.array(transposed.convert("RGB")), mode="RGB")
                if mime_type == "image/png":
                    out_mime, out_ext, save_fmt = "image/png", "png", "PNG"
                elif mime_type == "image/webp":
                    out_mime, out_ext, save_fmt = "image/webp", "webp", "WEBP"
                else:
                    out_mime, out_ext, save_fmt = "image/jpeg", "jpg", "JPEG"

            final_w, final_h = clean_img.size
            buf = io.BytesIO()
            if save_fmt == "JPEG":
                clean_img.save(buf, format="JPEG", quality=92, optimize=True)
            elif save_fmt == "WEBP":
                clean_img.save(buf, format="WEBP", quality=90)
            else:
                clean_img.save(buf, format="PNG", optimize=True)
            return buf.getvalue(), out_mime, out_ext, final_w, final_h
    except Image.DecompressionBombError as exc:
        raise ValueError("检测到疑似解压炸弹图片，已拒绝上传") from exc
    finally:
        Image.MAX_IMAGE_PIXELS = prev_limit


def bleach_diagram_bgr(crop_bgr: np.ndarray) -> tuple[np.ndarray, bool]:
    """OpenCV 光照除法漂白（膨胀 + 大核中值滤波估算光照背景 + cv2.divide 归一化）。

    返回 (bleached_bgr, quality_ok)。若漂白后线条或对比度严重受损，quality_ok 为 False。
    """
    h, w = crop_bgr.shape[:2]
    if h < 8 or w < 8:
        return crop_bgr.copy(), False

    # 自适应大核尺寸（保证为奇数且不超过图像短边）
    min_dim = min(h, w)
    k_dilate = 7 if min_dim >= 32 else max(3, (min_dim // 5) | 1)
    k_median = min(21, max(5, (min_dim // 3) | 1))
    if k_median % 2 == 0:
        k_median += 1

    kernel = np.ones((k_dilate, k_dilate), np.uint8)
    channels = cv2.split(crop_bgr)
    out_channels: list[np.ndarray] = []

    for ch in channels:
        dilated = cv2.dilate(ch, kernel)
        bg = cv2.medianBlur(dilated, k_median)
        bg_safe = np.maximum(bg, 1)
        norm = cv2.divide(ch, bg_safe, scale=255)
        # 软白点截断：接近纯白的纸张背景拉至 #FFFFFF，保留几何斜线与虚线的抗锯齿边缘
        norm = np.where(norm >= 242, 255, norm).astype(np.uint8)
        out_channels.append(norm)

    bleached = cv2.merge(out_channels)

    # 漂白质检：对比漂白前后前景线条保留率与局部对比度
    raw_gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    bleached_gray = cv2.cvtColor(bleached, cv2.COLOR_BGR2GRAY)

    raw_edges = int(np.count_nonzero(cv2.Canny(raw_gray, 50, 150)))
    bleached_edges = int(np.count_nonzero(cv2.Canny(bleached_gray, 50, 150)))

    quality_ok = True
    if raw_edges >= 20:
        retention = bleached_edges / max(raw_edges, 1)
        if retention < 0.45:
            quality_ok = False
    if float(bleached_gray.std()) < 3.0 and float(raw_gray.std()) >= 6.0:
        quality_ok = False

    return bleached, quality_ok


class MediaCleanerService:
    """私有媒体清洗、裁图漂白、鉴权读取与彻底删除服务。"""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    @property
    def media_root(self) -> Path:
        root = self._settings.resolved_media_root
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _build_object_key(
        self,
        *,
        tenant_id: str,
        owner_id: uuid.UUID,
        asset_id: uuid.UUID,
        purpose: str,
        ext: str,
    ) -> str:
        safe_tenant = "".join(c for c in tenant_id if c.isalnum() or c in ("-", "_")) or "default"
        return f"{safe_tenant}/{owner_id}/{purpose}_{asset_id}.{ext}"

    def _resolve_path(self, object_key: str) -> Path:
        root = self.media_root.resolve()
        target = (root / object_key).resolve()
        # 防止目录穿越
        if root not in target.parents and target != root:
            raise PermissionError("非法的媒体对象路径")
        return target

    async def validate_and_store_upload(
        self,
        session: AsyncSession,
        *,
        file_bytes: bytes,
        filename: str,
        content_type: str | None,
        owner_id: uuid.UUID,
        tenant_id: str = "default",
    ) -> MediaAsset:
        """校验图片 magic bytes、尺寸上限、纠偏去 EXIF、算 SHA-256、存私有目录并写 media_assets。"""
        if not file_bytes:
            raise ValueError("上传文件不能为空")
        if len(file_bytes) > self._settings.max_upload_bytes:
            raise ValueError(
                f"文件大小超过上限（最大 {self._settings.max_upload_bytes // (1024 * 1024)} MiB）"
            )

        clean_bytes, out_mime, out_ext, width, height = await asyncio.to_thread(
            sanitize_and_reencode_image,
            file_bytes,
            max_pixels=self._settings.max_image_pixels,
        )
        sha256_hex = hashlib.sha256(clean_bytes).hexdigest()
        asset_id = uuid.uuid4()
        object_key = self._build_object_key(
            tenant_id=tenant_id,
            owner_id=owner_id,
            asset_id=asset_id,
            purpose="upload_raw",
            ext=out_ext,
        )

        target_path = self._resolve_path(object_key)
        await asyncio.to_thread(self._write_bytes_sync, target_path, clean_bytes)

        expires_at = self._settings.compute_media_expires_at()
        asset = MediaAsset(
            id=asset_id,
            tenant_id=tenant_id,
            owner_id=owner_id,
            object_key=object_key,
            purpose="upload_raw",
            mime_type=out_mime,
            byte_size=len(clean_bytes),
            width=width,
            height=height,
            sha256_hash=sha256_hex,
            expires_at=expires_at,
        )
        session.add(asset)
        await session.flush()

        logger.info(
            "media_uploaded",
            extra={
                "extra_fields": {
                    "asset_id": str(asset.id),
                    "mime_type": out_mime,
                    "byte_size": len(clean_bytes),
                    "width": width,
                    "height": height,
                }
            },
        )
        return asset

    @staticmethod
    def _write_bytes_sync(target_path: Path, data: bytes) -> None:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(data)

    @staticmethod
    def _encode_png_sync(img_bgr: np.ndarray, purpose: str) -> bytes:
        ok, encoded = cv2.imencode(".png", img_bgr)
        if not ok:
            raise RuntimeError(f"编码派生图片失败: {purpose}")
        return encoded.tobytes()

    async def _save_derived_image(
        self,
        session: AsyncSession,
        *,
        img_bgr: np.ndarray,
        purpose: str,
        owner_id: uuid.UUID,
        tenant_id: str,
        expires_at: datetime,
    ) -> MediaAsset:
        data = await asyncio.to_thread(self._encode_png_sync, img_bgr, purpose)
        h, w = img_bgr.shape[:2]
        asset_id = uuid.uuid4()
        object_key = self._build_object_key(
            tenant_id=tenant_id,
            owner_id=owner_id,
            asset_id=asset_id,
            purpose=purpose,
            ext="png",
        )
        target_path = self._resolve_path(object_key)
        await asyncio.to_thread(self._write_bytes_sync, target_path, data)

        derived = MediaAsset(
            id=asset_id,
            tenant_id=tenant_id,
            owner_id=owner_id,
            object_key=object_key,
            purpose=purpose,
            mime_type="image/png",
            byte_size=len(data),
            width=w,
            height=h,
            sha256_hash=hashlib.sha256(data).hexdigest(),
            expires_at=expires_at,
        )
        session.add(derived)
        await session.flush()
        return derived

    async def crop_and_bleach_diagrams(
        self,
        session: AsyncSession,
        *,
        asset: MediaAsset,
        boxes: list[list[float]],
        owner_id: uuid.UUID,
        tenant_id: str = "default",
    ) -> list[dict[str, Any]]:
        """按归一化 [x1,y1,x2,y2] 外扩留边裁剪并执行 OpenCV 光照除法漂白，双图保存并支持自动回落。"""
        if not boxes:
            return []

        _, raw_bytes = await self.read_asset_bytes(
            session,
            asset_id=asset.id,
            owner_id=owner_id,
            tenant_id=tenant_id,
        )
        def _decode_bgr(buf: bytes) -> np.ndarray | None:
            arr = np.frombuffer(buf, dtype=np.uint8)
            return cv2.imdecode(arr, cv2.IMREAD_COLOR)

        img_bgr = await asyncio.to_thread(_decode_bgr, raw_bytes)
        if img_bgr is None:
            raise ValueError("无法解码原图以执行配图裁剪")

        img_h, img_w = img_bgr.shape[:2]
        expires_at = _ensure_aware(asset.expires_at)
        results: list[dict[str, Any]] = []

        for box in boxes:
            if len(box) != 4:
                continue
            x1, y1, x2, y2 = (float(c) for c in box)
            x1, y1 = max(0.0, min(1.0, x1)), max(0.0, min(1.0, y1))
            x2, y2 = max(0.0, min(1.0, x2)), max(0.0, min(1.0, y2))
            if x2 <= x1 or y2 <= y1 or (x2 - x1) * (y2 - y1) < 0.002:
                continue

            # 向四周外扩 4% 留边，避免裁掉顶点字母、箭头与单位
            bw = (x2 - x1) * img_w
            bh = (y2 - y1) * img_h
            pad_x = max(8, int(bw * 0.04))
            pad_y = max(8, int(bh * 0.04))

            px1 = max(0, int(x1 * img_w) - pad_x)
            py1 = max(0, int(y1 * img_h) - pad_y)
            px2 = min(img_w, int(x2 * img_w) + pad_x)
            py2 = min(img_h, int(y2 * img_h) + pad_y)
            if px2 - px1 < 8 or py2 - py1 < 8:
                continue

            crop_raw_bgr = img_bgr[py1:py2, px1:px2]
            crop_bleached_bgr, quality_ok = await asyncio.to_thread(bleach_diagram_bgr, crop_raw_bgr)

            # 双图保存：crop_raw 与 crop_bleached
            raw_asset = await self._save_derived_image(
                session,
                img_bgr=crop_raw_bgr,
                purpose="crop_raw",
                owner_id=owner_id,
                tenant_id=tenant_id,
                expires_at=expires_at,
            )
            bleached_asset = await self._save_derived_image(
                session,
                img_bgr=crop_bleached_bgr,
                purpose="crop_bleached",
                owner_id=owner_id,
                tenant_id=tenant_id,
                expires_at=expires_at,
            )

            chosen = bleached_asset if quality_ok else raw_asset
            results.append(
                {
                    "asset_id": str(chosen.id),
                    "purpose": chosen.purpose,
                    "bbox": [round(x1, 4), round(y1, 4), round(x2, 4), round(y2, 4)],
                    "url": f"/api/v2/assets/{chosen.id}",
                    "bleached": quality_ok,
                    "raw_asset_id": str(raw_asset.id),
                    "bleached_asset_id": str(bleached_asset.id),
                }
            )

        return results

    async def read_asset_bytes(
        self,
        session: AsyncSession,
        *,
        asset_id: uuid.UUID,
        owner_id: uuid.UUID,
        tenant_id: str = "default",
        lock_for_run: bool = False,
    ) -> tuple[MediaAsset, bytes]:
        """严格校验 owner_id、tenant_id、deleted_at is None、未过期后读取私有图片字节。"""
        stmt = select(MediaAsset).where(MediaAsset.id == asset_id)
        if lock_for_run:
            # Hold a shared row lock only until SolveRun creation commits, never during inference.
            # A concurrent page cleanup must then see this run or finish before our read.
            stmt = stmt.with_for_update(read=True)
        asset = (await session.execute(stmt)).scalar_one_or_none()
        if asset is None:
            raise FileNotFoundError("媒体资产不存在")
        if asset.owner_id != owner_id or asset.tenant_id != tenant_id:
            raise PermissionError("无权访问该媒体资产")
        if asset.deleted_at is not None:
            raise FileNotFoundError("媒体资产已被删除")
        if int(self._settings.media_ttl_hours) > 0 and _ensure_aware(asset.expires_at) <= _utcnow():
            raise FileNotFoundError("媒体资产已超过留存期，请重新上传")

        path = self._resolve_path(asset.object_key)
        if not path.exists():
            raise FileNotFoundError("媒体存储文件缺失")
        return asset, await asyncio.to_thread(path.read_bytes)

    async def delete_asset(
        self,
        session: AsyncSession,
        *,
        asset_id: uuid.UUID,
        owner_id: uuid.UUID,
        tenant_id: str = "default",
    ) -> bool:
        """先撤权标记 deleted_at + 写 deletion_audit_log + 删除磁盘文件。"""
        stmt = select(MediaAsset).where(MediaAsset.id == asset_id)
        asset = (await session.execute(stmt)).scalar_one_or_none()
        if asset is None:
            raise FileNotFoundError("媒体资产不存在")
        if asset.owner_id != owner_id or asset.tenant_id != tenant_id:
            raise PermissionError("无权删除该媒体资产")

        now = _utcnow()
        asset.deleted_at = now
        audit = DeletionAuditLog(
            tenant_id=tenant_id,
            owner_id=owner_id,
            resource_type="media_asset",
            resource_id=asset.id,
            reason="user_request",
            status="revoked",
            requested_at=now,
        )
        session.add(audit)
        await session.flush()

        # 删除物理文件
        try:
            path = self._resolve_path(asset.object_key)
            if path.exists():
                path.unlink()
            audit.status = "purged"
            audit.purged_at = _utcnow()
            await session.flush()
        except Exception:
            logger.warning(
                "media_purge_deferred",
                extra={"extra_fields": {"asset_id": str(asset.id)}},
            )
        return True

    async def purge_expired_assets(
        self,
        session: AsyncSession,
        *,
        batch_size: int = 100,
    ) -> dict[str, int]:
        """物理清理已超过留存期（expires_at <= now）的私有媒体资产并写入删除审计日志。
        当 media_ttl_hours <= 0（永不过期模式）时直接跳过，不删除任何磁盘文件。
        """
        if int(self._settings.media_ttl_hours) <= 0:
            return {"scanned": 0, "purged": 0, "deferred": 0}
        now = _utcnow()
        stmt = (
            select(MediaAsset)
            .where(
                MediaAsset.deleted_at.is_(None),
                MediaAsset.expires_at <= now,
            )
            .order_by(MediaAsset.expires_at.asc())
            .limit(max(1, int(batch_size)))
        )
        rows = list((await session.execute(stmt)).scalars().all())
        if not rows:
            return {"scanned": 0, "purged": 0, "deferred": 0}

        purged = 0
        deferred = 0
        for asset in rows:
            asset.deleted_at = now
            audit = DeletionAuditLog(
                tenant_id=asset.tenant_id,
                owner_id=asset.owner_id,
                resource_type="media_asset",
                resource_id=asset.id,
                reason="ttl_expired",
                status="revoked",
                requested_at=now,
            )
            session.add(audit)
            try:
                path = self._resolve_path(asset.object_key)
                if path.exists():
                    await asyncio.to_thread(path.unlink)
                audit.status = "purged"
                audit.purged_at = _utcnow()
                purged += 1
            except Exception:
                deferred += 1

        await session.flush()
        return {"scanned": len(rows), "purged": purged, "deferred": deferred}
