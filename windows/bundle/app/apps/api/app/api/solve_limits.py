"""Parent-managed solve limits. One immutable snapshot per solve, no per-token queries."""
import asyncio
import logging
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text

from app.core.security import require_admin
from app.db.session import get_session_factory


router = APIRouter(prefix="/api/admin/solve-limits", dependencies=[Depends(require_admin)])
logger = logging.getLogger(__name__)


class SolveLimits(BaseModel):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    text_sec: int = Field(default=180, ge=30, le=900)
    diagram_sec: int = Field(default=300, ge=30, le=900)
    idle_sec: int = Field(default=60, ge=10, le=300)
    thinking_budget: int | None = Field(default=None, ge=1024, le=32768)

    @model_validator(mode="after")
    def coherent(self):
        if self.idle_sec > min(self.text_sec, self.diagram_sec):
            raise ValueError("连续无数据时间不能超过任一求解时限")
        return self


_DDL = """
CREATE TABLE IF NOT EXISTS solve_limits (
    id smallint PRIMARY KEY CHECK (id = 1),
    text_sec integer NOT NULL CHECK (text_sec BETWEEN 30 AND 900),
    diagram_sec integer NOT NULL CHECK (diagram_sec BETWEEN 30 AND 900),
    idle_sec integer NOT NULL CHECK (idle_sec BETWEEN 10 AND 300 AND idle_sec <= LEAST(text_sec, diagram_sec)),
    thinking_budget integer CHECK (thinking_budget BETWEEN 1024 AND 32768)
)
"""
_SELECT = "SELECT text_sec,diagram_sec,idle_sec,thinking_budget FROM solve_limits WHERE id=1"
_UPSERT = """
INSERT INTO solve_limits(id,text_sec,diagram_sec,idle_sec,thinking_budget)
VALUES (1,:text_sec,:diagram_sec,:idle_sec,:thinking_budget)
ON CONFLICT (id) DO UPDATE SET text_sec=excluded.text_sec,
    diagram_sec=excluded.diagram_sec, idle_sec=excluded.idle_sec,
    thinking_budget=excluded.thinking_budget
"""
_current = SolveLimits()
_refresh_at = 0.0
_lock = asyncio.Lock()


def invalidate_limits():
    global _refresh_at
    _refresh_at = 0.0


def _cache(value):
    global _current, _refresh_at
    _current = value
    _refresh_at = time.monotonic() + 30
    return value


async def _read(session):
    row = (await session.execute(text(_SELECT))).mappings().first()
    return SolveLimits(**dict(row)) if row else SolveLimits()


async def init_limits():
    try:
        async with get_session_factory()() as session:
            await session.execute(text(_DDL))
            value = await _read(session)
            await session.commit()
            _cache(value)
    except Exception as exc:
        logger.warning("solve_limits startup fallback (%s)", type(exc).__name__)


async def get_limits() -> SolveLimits:
    """Keep the last known good limits on database failure or contention."""
    global _refresh_at
    if time.monotonic() < _refresh_at or _lock.locked():
        return _current
    async with _lock:
        try:
            async with asyncio.timeout(0.25):
                async with get_session_factory()() as session:
                    return _cache(await _read(session))
        except Exception as exc:
            _refresh_at = time.monotonic() + 5
            logger.warning("solve_limits cached fallback (%s)", type(exc).__name__)
            return _current


@router.get("")
async def current_limits():
    async with _lock:
        try:
            async with get_session_factory()() as session:
                limits = _cache(await _read(session))
        except Exception:
            raise HTTPException(503, "读取失败，当前沿用上次生效的时限") from None
    return {"limits": limits, "defaults": SolveLimits()}


@router.put("")
async def update_limits(value: SolveLimits):
    if not set(SolveLimits.model_fields).issubset(value.model_fields_set):
        raise HTTPException(422, "请提交完整的求解时限配置")
    async with _lock:
        try:
            async with get_session_factory()() as session:
                await session.execute(text(_UPSERT), value.model_dump())
                await session.commit()
        except Exception:
            raise HTTPException(503, "保存失败，原时限保持不变") from None
        return _cache(value)
