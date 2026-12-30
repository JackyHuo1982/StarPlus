"""按讲解句子独立合成。主解题流和考点召回不依赖本路由。"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import time
import uuid
import wave
from collections import OrderedDict
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    AuthPrincipal, decrypt_secret, encrypt_secret, get_current_user, require_admin,
)
from app.db.models import ModelConfig, SolveRun, SpeechConfig, StepFeedbackLog
from app.db.session import get_db_session

router = APIRouter(tags=["speech"])
MODEL = "qwen-audio-3.1-tts-flash"
URL = "https://cn-beijing.maas.qianwenaiapi.com/api/v1/services/audio/tts/SpeechSynthesizer"
_NO_STORE = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
_FIELDS = ("enabled", "voice", "autoplay", "rate", "cache_enabled")


class SettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    model: str = MODEL
    base_url: str = URL
    enabled: bool
    voice: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,128}$")
    rate: float = Field(ge=0.5, le=2, allow_inf_nan=False)
    autoplay: bool
    cache_enabled: bool
    api_key: SecretStr | None = None
    version: int | None = None


class PreviewInput(SettingsInput):
    text: str = Field(min_length=1, max_length=500)


class Sentence(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    feedback_id: uuid.UUID
    text: str = Field(min_length=1, max_length=500)


async def _parse(request: Request, schema):
    # Do not include user-supplied secrets in validation errors.
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "请使用 JSON 提交语音参数。")
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 16384:
            raise HTTPException(413, "语音参数过长。")
    try:
        value = schema.model_validate_json(data)
    except ValidationError:
        raise HTTPException(422, "请检查音色、语速和文本长度（每段 1 至 500 字）。") from None
    if isinstance(value, SettingsInput) and (value.model != MODEL or value.base_url != URL):
        raise HTTPException(422, "仅支持千问 AI 北京地域的指定语音模型。")
    return value


async def _settings(db: AsyncSession, *, lock=False) -> SpeechConfig:
    row = await db.get(SpeechConfig, 1, with_for_update=lock)
    if row is None:
        raise HTTPException(503, "尚未初始化语音配置。")
    return row


async def _credential(db: AsyncSession, row: SpeechConfig, incoming=None):
    if incoming is not None and incoming.api_key is not None:
        key = incoming.api_key.get_secret_value().strip()
        if key:
            if not (8 <= len(key) <= 1024 and key.isascii() and key.isprintable() and
                    " " not in key and "*" not in key):
                raise HTTPException(422, "请填写有效的千问 API 密钥。")
            return key, "custom"
    encrypted = row.api_key_encrypted
    source = "custom"
    if not encrypted:
        source = "qianwen"
        rows = await db.execute(select(ModelConfig.base_url, ModelConfig.api_key_encrypted)
                                .where(ModelConfig.enabled.is_(True))
                                .order_by((ModelConfig.role_key == "vision").desc(), ModelConfig.role_key))
        for address, token in rows:
            try:
                origin = urlsplit(address)
                if (token and origin.scheme == "https" and origin.hostname == urlsplit(URL).hostname
                        and origin.port in (None, 443) and not origin.username and not origin.password):
                    encrypted = token
                    break
            except ValueError:
                continue
    if encrypted:
        try:
            return decrypt_secret(encrypted), source
        except Exception:
            return "", source
    return "", "none"


def _public(row, key):
    return {**{f: getattr(row, f) for f in _FIELDS}, "version": row.version,
            "enabled": bool(row.enabled and key)}


def _admin(row, key, source):
    return {**_public(row, key), "model": MODEL, "base_url": URL,
            "has_api_key": bool(key), "api_key_masked": "********" if key else "",
            "key_source": source}


@router.get("/api/admin/speech", dependencies=[Depends(require_admin)])
async def admin_settings(response: Response, db: AsyncSession = Depends(get_db_session)):
    response.headers.update(_NO_STORE)
    row = await _settings(db)
    return _admin(row, *await _credential(db, row))


@router.put("/api/admin/speech", dependencies=[Depends(require_admin)])
async def save_settings(request: Request, response: Response, db: AsyncSession = Depends(get_db_session)):
    response.headers.update(_NO_STORE)
    data = await _parse(request, SettingsInput)
    row = await _settings(db, lock=True)
    if data.version is not None and data.version != row.version:
        raise HTTPException(409, "语音配置已更新，请刷新后重试。")
    key, source = await _credential(db, row, data)
    if data.enabled and not key:
        raise HTTPException(422, "请先填写有效的千问 API 密钥。")
    if data.api_key and data.api_key.get_secret_value().strip():
        row.api_key_encrypted = encrypt_secret(key)
    for f in _FIELDS:
        setattr(row, f, getattr(data, f))
    row.version += 1
    result = _admin(row, key, source)
    await db.commit()
    _cache.clear()
    return result


@router.get("/api/v2/speech/config", dependencies=[Depends(get_current_user)])
async def speech_settings(response: Response, db: AsyncSession = Depends(get_db_session)):
    response.headers.update(_NO_STORE)
    row = await _settings(db)
    key, _ = await _credential(db, row)
    return _public(row, key)


# Keep decoded samples separate from WAV framing: upstream PCM events can split a sample.
async def _synthesize(key: str, voice: str, text: str) -> bytes:
    body = {"model": MODEL, "input": {"text": text, "voice": voice,
                                     "format": "pcm", "sample_rate": 24000}}
    headers = {"Authorization": f"Bearer {key}", "X-DashScope-SSE": "enable"}
    samples = bytearray()
    complete = False
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=8)) as client:
            async with client.stream("POST", URL, json=body, headers=headers) as response:
                if response.status_code in (401, 403):
                    raise HTTPException(502, "千问语音鉴权失败，请检查密钥及模型权限。")
                if response.status_code == 429:
                    raise HTTPException(429, "千问语音请求较多，请稍后再试。")
                if response.status_code != 200:
                    raise HTTPException(502, "千问合成失败，请检查音色、账户额度和模型权限。")
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if not payload or payload == "[DONE]":
                        continue
                    event = json.loads(payload)
                    if event.get("code"):
                        raise HTTPException(502, "千问合成失败，请检查音色和语音配置。")
                    output = event.get("output") or {}
                    chunk = (output.get("audio") or {}).get("data")
                    if chunk:
                        samples.extend(base64.b64decode(chunk, validate=True))
                    if len(samples) > 12 * 1024**2:
                        raise HTTPException(502, "单段语音过长，请分段播放。")
                    if output.get("finish_reason") == "stop":
                        complete = True
                        break
    except httpx.TimeoutException:
        raise HTTPException(504, "语音合成超时，请稍后重试。") from None
    except httpx.HTTPError:
        raise HTTPException(502, "暂时无法连接千问语音服务。") from None
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(502, "语音数据格式异常，请重试。") from None
    if not complete or not samples or len(samples) % 2:
        raise HTTPException(502, "语音未能完整生成，请重试。")
    stream = io.BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        wav.writeframes(samples)
    return stream.getvalue()


# Bounded, per-process queues for the installation. No audio is stored on disk.
_cache = OrderedDict()
_usage = OrderedDict()
_locks = {}
_slots = asyncio.Semaphore(12)


def _charge(owner, length):
    now = time.monotonic()
    start, count, chars = _usage.get(owner, (now, 0, 0))
    if now - start >= 60:
        start, count, chars = now, 0, 0
    if count >= 90 or chars + length > 6000:
        raise HTTPException(429, "讲解请求过于频繁，请稍后再试。")
    _usage[owner] = start, count + 1, chars + length
    _usage.move_to_end(owner)
    while len(_usage) > 4096:
        _usage.popitem(last=False)


async def _audio(owner, key, voice, text, version, use_cache):
    if not key:
        raise HTTPException(503, "请在管理后台配置千问语音密钥。")
    token = (owner, version, voice, hashlib.sha256(text.encode()).digest())
    if len(_locks) >= 100 and token not in _locks:
        raise HTTPException(429, "语音合成繁忙，请稍后再试。")
    slot = _locks.setdefault(token, [asyncio.Lock(), 0])
    slot[1] += 1
    try:
        async with slot[0]:
            item = _cache.get(token) if use_cache else None
            if item and item[0] > time.monotonic():
                _cache.move_to_end(token)
                return Response(item[1], media_type="audio/wav", headers=_NO_STORE)
            _charge(owner, len(text))
            async with _slots:
                audio = await _synthesize(key, voice, text)
            if use_cache:
                _cache[token] = time.monotonic() + 900, audio
                _cache.move_to_end(token)
                total = sum(len(v[1]) for v in _cache.values())
                while len(_cache) > 256 or total > 32 * 1024**2:
                    total -= len(_cache.popitem(last=False)[1][1])
            return Response(audio, media_type="audio/wav", headers=_NO_STORE)
    finally:
        slot[1] -= 1
        if not slot[1]:
            del _locks[token]


async def _bounded(request: Request, *args):
    # Stop the upstream request after the student dismisses the floating explanation.
    task = asyncio.create_task(_audio(*args))
    try:
        deadline = time.monotonic() + 60
        while not task.done():
            if await request.is_disconnected():
                raise HTTPException(499, "已停止播放。")
            if time.monotonic() >= deadline:
                raise HTTPException(504, "语音合成超时，请稍后重试。")
            await asyncio.wait({task}, timeout=0.25)
        return task.result()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@router.post("/api/admin/speech/preview")
async def preview(request: Request, admin: AuthPrincipal = Depends(require_admin),
                  db: AsyncSession = Depends(get_db_session)):
    data = await _parse(request, PreviewInput)
    row = await _settings(db)
    key, _ = await _credential(db, row, data)
    # Release the PostgreSQL connection before contacting the provider.
    await db.rollback()
    return await _bounded(request, admin.user_id, key, data.voice, data.text, 0, False)


@router.post("/api/v2/speech")
async def speak(request: Request, user: AuthPrincipal = Depends(get_current_user),
                db: AsyncSession = Depends(get_db_session)):
    sentence = await _parse(request, Sentence)
    valid = await db.scalar(
        select(StepFeedbackLog.feedback_id)
        .join(SolveRun, SolveRun.solve_id == StepFeedbackLog.solve_id)
        .where(
            StepFeedbackLog.feedback_id == sentence.feedback_id,
            StepFeedbackLog.level.in_(("completely_lost", "slightly_confused")),
            StepFeedbackLog.owner_id == user.user_id,
            StepFeedbackLog.revision == SolveRun.revision,
            SolveRun.owner_id == user.user_id,
        )
    )
    if not valid:
        raise HTTPException(404, "未找到当前步骤的讲解反馈。")
    row = await _settings(db)
    if not row.enabled:
        raise HTTPException(409, "语音讲解未开启。")
    key, _ = await _credential(db, row)
    args = (user.user_id, key, row.voice, sentence.text, row.version, row.cache_enabled)
    await db.rollback()
    return await _bounded(request, *args)
