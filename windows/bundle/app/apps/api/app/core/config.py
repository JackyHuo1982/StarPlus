"""应用配置管理（基于 Pydantic Settings，严禁硬编码密钥）。"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_env_files() -> tuple[str, ...]:
    """按优先级查找外部指定 .env（桌面安装版）或仓库根目录 / apps/api 目录下的 .env 文件。"""
    api_dir = Path(__file__).resolve().parents[2]
    repo_root = api_dir.parent.parent
    files: list[str] = [str(repo_root / ".env"), str(api_dir / ".env")]
    override = os.environ.get("STARPLUS_ENV_FILE", "").strip()
    if override:
        # pydantic-settings 后列文件优先级更高，放到末尾覆盖仓库默认 .env
        files.append(override)
    return tuple(files)


APP_VERSION = (Path(__file__).resolve().parents[5] / "VERSION").read_text(encoding="ascii").strip()


class Settings(BaseSettings):
    """StarPlus 1.0 统一运行时配置。"""

    model_config = SettingsConfigDict(
        env_prefix="STARPLUS_",
        env_file=_default_env_files(),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # 基础服务配置
    env: Literal["development", "staging", "production", "test"] = "development"
    app_name: str = f"StarPlus {APP_VERSION}"
    app_version: str = APP_VERSION
    protocol_version: str = "v2"
    host: str = "127.0.0.1"
    port: int = 8765
    log_level: str = "INFO"

    # Mock 模式（无真实上游模型或离线验收时按需启用）
    mock_mode: bool = False

    # 数据库配置（生产强制 PostgreSQL 16 + pgvector；单测支持 SQLite 隔离库）
    database_url: str = Field(
        default="postgresql+asyncpg://starplus:starplus_dev_change_me@127.0.0.1:55435/starplus",
        description="SQLAlchemy 异步数据库连接串",
    )
    database_sync_url: str = Field(
        default="postgresql+psycopg://starplus:starplus_dev_change_me@127.0.0.1:55435/starplus",
        description="Alembic / 同步脚本数据库连接串",
    )
    require_postgres: bool = False
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_echo: bool = False

    # Redis 配置（单测或本机无 Redis 时支持内存降级，降级后按冷却间隔自动尝试重连真实 Redis）
    redis_url: str = "redis://127.0.0.1:56385/0"
    redis_fallback_memory: bool = True
    redis_reconnect_cooldown_sec: float = 15.0

    # 数学验算沙箱并发与内存限制
    sandbox_max_concurrency: int = 4
    sandbox_memory_limit_mb: int = 512

    # 私有媒体存储与安全限制（media_ttl_hours <= 0 表示永不过期；合规部署可设为 24）
    media_root: str = "./data/media"
    media_ttl_hours: int = 0
    max_upload_bytes: int = 10 * 1024 * 1024  # 10 MiB
    max_image_pixels: int = 16_000_000  # 16MP，防解压炸弹

    # 在线超时与并发预算（秒，对应架构文档 3.5 节；视觉超时需不低于上游 VLM 32s 客户端超时）
    perception_timeout_sec: float = 35.0
    retrieval_timeout_sec: float = 1.5
    solve_timeout_sec: float = 180.0
    solve_idle_timeout_sec: float = 60.0
    total_budget_sec: float = 45.0
    sse_heartbeat_sec: float = 10.0
    reconnect_grace_sec: float = 10.0

    # 上游模型并发削峰闸门与同图识图缓存（防 10+ 并发触发 429 雪崩）
    vision_max_concurrency: int = 5
    solve_max_concurrency: int = 5
    embedding_max_concurrency: int = 8
    vision_cache_ttl_sec: int = 3600

    # 向量索引与防幻觉打标基线
    embedding_dim: int = 768
    tagger_confidence_threshold: float = 0.75

    # 合规与教学模式预留开关（第 13.3 节）
    default_tutoring_mode: Literal["direct", "socratic"] = "direct"
    export_enabled: bool = True
    ai_watermark_enabled: bool = True

    # 密钥与鉴权配置（默认空，绝不硬编码真实密钥）
    secret_key: str = ""
    admin_token: str = ""
    user_token_ttl_sec: int = 7 * 24 * 3600
    # 是否允许模型 base_url 指向私网/本机地址（None 时仅开发/测试环境允许，生产默认禁止防 SSRF）
    allow_private_model_base_url: bool | None = None
    cors_origins: str = (
        "http://127.0.0.1:8765,http://localhost:8765,"
        "http://127.0.0.1:8080,http://localhost:8080"
    )

    @field_validator("log_level")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        return value.strip().upper() or "INFO"

    @property
    def can_use_private_model_base_url(self) -> bool:
        if self.allow_private_model_base_url is not None:
            return self.allow_private_model_base_url
        return self.env in ("development", "test")

    @property
    def is_postgres(self) -> bool:
        return self.database_url.lower().startswith("postgresql")

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    def compute_media_expires_at(self, now: datetime | None = None) -> datetime:
        """计算媒体/解题快照过期时间；当 media_ttl_hours <= 0 时返回远期时间（永不过期）。"""
        if int(self.media_ttl_hours) <= 0:
            return datetime(2099, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
        base = now or datetime.now(timezone.utc)
        return base + timedelta(hours=int(self.media_ttl_hours))

    @property
    def resolved_media_root(self) -> Path:
        path = Path(self.media_root)
        if not path.is_absolute():
            api_dir = Path(__file__).resolve().parents[2]
            path = (api_dir / path).resolve()
        return path


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取进程级缓存配置实例。测试可调用 get_settings.cache_clear() 重载。"""
    return Settings()
