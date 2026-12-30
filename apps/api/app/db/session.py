"""数据库与 Redis 异步连接管理。

- PostgreSQL 16 (asyncpg) 为生产与 Windows 验收主库。
- 支持 SQLite (aiosqlite) 隔离库以便单元测试。
- Redis 7 异步客户端在无 Redis 环境下可按配置降级为线程安全内存实现（仅限开发/测试）。
"""

from __future__ import annotations

import asyncio
import fnmatch
import time
from collections.abc import AsyncGenerator
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_redis_client: Redis | None = None
_redis_fallback: InMemoryRedisFallback | None = None
_redis_retry_after: float = 0.0


class InMemoryRedisFallback:
    """无 Redis 时的异步内存降级兜底实现（支持基础 KV、过期、自增与模式删除）。"""

    def __init__(self) -> None:
        self._store: dict[str, tuple[Any, float | None]] = {}
        self._lock = asyncio.Lock()

    def _purge_if_expired(self, key: str) -> None:
        item = self._store.get(key)
        if item is not None:
            _, exp = item
            if exp is not None and time.monotonic() >= exp:
                self._store.pop(key, None)

    async def ping(self) -> bool:
        return True

    async def get(self, key: str) -> str | None:
        async with self._lock:
            self._purge_if_expired(key)
            item = self._store.get(key)
            return None if item is None else str(item[0])

    async def set(
        self,
        key: str,
        value: Any,
        ex: int | float | None = None,
        nx: bool = False,
    ) -> bool:
        async with self._lock:
            self._purge_if_expired(key)
            if nx and key in self._store:
                return False
            exp = (time.monotonic() + float(ex)) if ex is not None else None
            self._store[key] = (str(value), exp)
            return True

    async def setex(self, key: str, time_sec: int | float, value: Any) -> bool:
        return await self.set(key, value, ex=time_sec)

    async def delete(self, *keys: str) -> int:
        async with self._lock:
            removed = 0
            for k in keys:
                if k in self._store:
                    self._store.pop(k, None)
                    removed += 1
            return removed

    async def exists(self, key: str) -> int:
        async with self._lock:
            self._purge_if_expired(key)
            return 1 if key in self._store else 0

    async def incr(self, key: str, amount: int = 1) -> int:
        async with self._lock:
            self._purge_if_expired(key)
            item = self._store.get(key)
            current = int(item[0]) if item is not None else 0
            exp = item[1] if item is not None else None
            new_val = current + amount
            self._store[key] = (str(new_val), exp)
            return new_val

    async def rpush(self, key: str, *values: str) -> int:
        async with self._lock:
            self._purge_if_expired(key)
            item = self._store.get(key)
            exp = item[1] if item is not None else None
            if item is not None and isinstance(item[0], list):
                lst = item[0]
            else:
                lst = []
            lst.extend(str(v) for v in values)
            self._store[key] = (lst, exp)
            return len(lst)

    async def ltrim(self, key: str, start: int, end: int) -> bool:
        async with self._lock:
            self._purge_if_expired(key)
            item = self._store.get(key)
            if item is None or not isinstance(item[0], list):
                return True
            lst = item[0]
            n = len(lst)
            s = start if start >= 0 else max(0, n + start)
            e = end if end >= 0 else n + end
            trimmed = lst[s : e + 1] if s <= e and e >= 0 else []
            self._store[key] = (trimmed, item[1])
            return True

    async def lrange(self, key: str, start: int, end: int) -> list[str]:
        async with self._lock:
            self._purge_if_expired(key)
            item = self._store.get(key)
            if item is None or not isinstance(item[0], list):
                return []
            lst = item[0]
            n = len(lst)
            s = start if start >= 0 else max(0, n + start)
            e = end if end >= 0 else n + end
            if s > e or e < 0:
                return []
            return list(lst[s : e + 1])

    async def expire(self, key: str, time_sec: int | float) -> bool:
        async with self._lock:
            self._purge_if_expired(key)
            item = self._store.get(key)
            if item is None:
                return False
            self._store[key] = (item[0], time.monotonic() + float(time_sec))
            return True

    async def keys(self, pattern: str = "*") -> list[str]:
        async with self._lock:
            now = time.monotonic()
            expired = [k for k, (_, exp) in self._store.items() if exp is not None and now >= exp]
            for k in expired:
                self._store.pop(k, None)
            return [k for k in self._store if fnmatch.fnmatch(k, pattern)]

    async def aclose(self) -> None:
        async with self._lock:
            self._store.clear()


def build_async_engine(database_url: str, settings: Settings | None = None) -> AsyncEngine:
    """根据连接串构造 SQLAlchemy 异步引擎（支持 PostgreSQL 与测试用 SQLite）。"""
    cfg = settings or get_settings()
    if cfg.require_postgres and not database_url.lower().startswith("postgresql"):
        raise RuntimeError("当前配置强制要求使用 PostgreSQL 数据库（STARPLUS_REQUIRE_POSTGRES=true）")

    kwargs: dict[str, Any] = {
        "echo": cfg.db_echo,
        "pool_pre_ping": True,
    }
    if database_url.lower().startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in database_url:
            kwargs["poolclass"] = StaticPool
    else:
        kwargs["pool_size"] = cfg.db_pool_size
        kwargs["max_overflow"] = cfg.db_max_overflow

    return create_async_engine(database_url, **kwargs)


def get_async_engine(settings: Settings | None = None) -> AsyncEngine:
    """获取或延迟初始化全局 AsyncEngine。"""
    global _engine
    if _engine is None:
        cfg = settings or get_settings()
        _engine = build_async_engine(cfg.database_url, cfg)
    return _engine


def get_session_factory(settings: Settings | None = None) -> async_sessionmaker[AsyncSession]:
    """获取全局 async_sessionmaker。"""
    global _session_factory
    if _session_factory is None:
        engine = get_async_engine(settings)
        _session_factory = async_sessionmaker(
            bind=engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 依赖注入：提供请求作用域的 AsyncSession。"""
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def get_redis_client(settings: Settings | None = None) -> Redis | InMemoryRedisFallback:
    """获取异步 Redis 客户端；连接不可用且允许降级时回落至内存实现，并在冷却期满后自动尝试重连真实 Redis。"""
    global _redis_client, _redis_fallback, _redis_retry_after
    if _redis_client is not None:
        return _redis_client

    cfg = settings or get_settings()
    redis_url = (cfg.redis_url or "").strip()
    if (not redis_url or redis_url.lower() == "memory://") and cfg.redis_fallback_memory:
        if _redis_fallback is None:
            _redis_fallback = InMemoryRedisFallback()
        return _redis_fallback

    now = time.monotonic()
    if _redis_fallback is not None and now < _redis_retry_after:
        return _redis_fallback

    candidate: Redis = Redis.from_url(
        redis_url,
        encoding="utf-8",
        decode_responses=True,
        socket_connect_timeout=1.5,
        socket_timeout=2.0,
    )
    try:
        await candidate.ping()
        was_fallback = _redis_fallback is not None
        _redis_client = candidate
        _redis_retry_after = 0.0
        if was_fallback:
            logger.info(
                "真实 Redis 重连成功，已退出内存降级模式",
                extra={"extra_fields": {"stage": "redis_reconnect"}},
            )
        return _redis_client
    except Exception as exc:
        await candidate.aclose()
        if cfg.redis_fallback_memory:
            _redis_retry_after = now + max(3.0, float(cfg.redis_reconnect_cooldown_sec))
            if _redis_fallback is None:
                logger.warning(
                    "Redis 不可达，已降级为本地内存缓存（冷却后将自动重试连接真实 Redis）",
                    extra={
                        "extra_fields": {
                            "stage": "redis_init",
                            "error": type(exc).__name__,
                            "retry_cooldown_sec": cfg.redis_reconnect_cooldown_sec,
                        }
                    },
                )
                _redis_fallback = InMemoryRedisFallback()
            return _redis_fallback
        raise


def reset_db_state() -> None:
    """仅用于测试切换隔离库时重置全局句柄引用。"""
    global _engine, _session_factory, _redis_client, _redis_fallback, _redis_retry_after
    _engine = None
    _session_factory = None
    _redis_client = None
    _redis_fallback = None
    _redis_retry_after = 0.0


async def close_db_and_redis() -> None:
    """应用退出时优雅释放数据库与 Redis 连接池。"""
    global _engine, _session_factory, _redis_client, _redis_fallback, _redis_retry_after
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None
    if _redis_fallback is not None:
        await _redis_fallback.aclose()
        _redis_fallback = None
    _redis_retry_after = 0.0
    if _engine is not None:
        await _engine.dispose()
        _engine = None
    _session_factory = None
