"""数据库幂等初始化脚本。

严格遵循架构文档第 14.4 节“空库洁净启动原则”：
- 绝不向空库自动灌入任何样题（questions）或示例考点（exam_points）。
- 仅幂等初始化：
  1. 四个默认空模型配置槽位（vision / coach / diagram / embedding），不含任何硬编码密钥或模型 ID。
  2. 系统检索与教学策略默认配置（retrieval_config）。
  3. 两张向量索引的状态跟踪槽位（retrieval_state: haystack_exam_points_vec / haystack_questions_vec）。
"""

from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.db.models import Base, ModelConfig, RetrievalConfig, RetrievalState
from app.db.session import get_async_engine, get_session_factory

logger = get_logger(__name__)

_DEFAULT_MODEL_ROLES: tuple[dict[str, object], ...] = (
    {
        "role_key": "vision",
        "supports_vision": True,
        "supports_structured_output": True,
        "embedding_dim": None,
        "temperature": 0.0,
        "timeout_sec": 6.0,
    },
    {
        "role_key": "coach",
        "supports_vision": False,
        "supports_structured_output": True,
        "embedding_dim": None,
        "temperature": 0.1,
        "timeout_sec": 35.0,
    },
    {
        "role_key": "diagram",
        "supports_vision": True,
        "supports_structured_output": True,
        "embedding_dim": None,
        "temperature": 0.1,
        "timeout_sec": 35.0,
    },
    {
        "role_key": "embedding",
        "supports_vision": False,
        "supports_structured_output": False,
        "embedding_dim": 768,
        "temperature": 0.0,
        "timeout_sec": 10.0,
    },
)


async def ensure_schema(engine: AsyncEngine) -> None:
    """幂等创建尚未存在的表结构，并安全补齐增量列（兼容存量 PG16 / SQLite 库）。"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        dialect = engine.dialect.name
        try:
            if dialect == "postgresql":
                await conn.execute(
                    text("ALTER TABLE solve_runs ADD COLUMN IF NOT EXISTS trace_metrics JSONB")
                )
            elif dialect == "sqlite":
                cols = (await conn.execute(text("PRAGMA table_info(solve_runs)"))).fetchall()
                col_names = {row[1] for row in cols}
                if "trace_metrics" not in col_names:
                    await conn.execute(text("ALTER TABLE solve_runs ADD COLUMN trace_metrics JSON"))
        except Exception as exc:
            logger.warning(
                "ensure_schema_column_patch_skipped",
                extra={"extra_fields": {"stage": "init_db", "error": type(exc).__name__}},
            )


async def seed_clean_system_defaults(
    session: AsyncSession,
    settings: Settings | None = None,
) -> None:
    """幂等写入系统基础空配置槽位（严格不写入任何样题、考点或密钥）。"""
    cfg = settings or get_settings()

    # 1. 四角色空配置槽位
    existing_roles = set(
        (await session.execute(select(ModelConfig.role_key))).scalars().all()
    )
    for spec in _DEFAULT_MODEL_ROLES:
        role_key = str(spec["role_key"])
        if role_key not in existing_roles:
            session.add(
                ModelConfig(
                    role_key=role_key,
                    provider="openai_compatible",
                    model_name="",
                    base_url="",
                    api_key_encrypted="",
                    supports_vision=bool(spec["supports_vision"]),
                    supports_structured_output=bool(spec["supports_structured_output"]),
                    embedding_dim=cfg.embedding_dim if role_key == "embedding" else None,
                    temperature=float(spec["temperature"]),
                    timeout_sec=float(spec["timeout_sec"]),
                    enabled=False,
                    version=1,
                )
            )

    # 2. 系统检索与教学策略默认配置
    default_rc = await session.get(RetrievalConfig, "default")
    if default_rc is None:
        session.add(
            RetrievalConfig(
                config_key="default",
                retrieval_mode="concurrent",
                top_k_exam_points=10,
                top_k_questions=10,
                max_display_exam_points=3,
                confidence_threshold=cfg.tagger_confidence_threshold,
                retrieval_timeout_ms=int(cfg.retrieval_timeout_sec * 1000),
                allow_text_only_routing=True,
                tutoring_mode=cfg.default_tutoring_mode,
                export_enabled=cfg.export_enabled,
            )
        )

    # 3. 向量索引状态跟踪槽位（初始为空状态 empty）
    for idx_name in ("haystack_exam_points_vec", "haystack_questions_vec"):
        state = await session.get(RetrievalState, idx_name)
        if state is None:
            session.add(
                RetrievalState(
                    index_name=idx_name,
                    embedding_model="",
                    embedding_dim=cfg.embedding_dim,
                    active_table_name=idx_name,
                    indexed_count=0,
                    status="empty",
                )
            )

    await session.commit()


async def init_database(
    *,
    engine: AsyncEngine | None = None,
    create_tables: bool = True,
    settings: Settings | None = None,
) -> None:
    """应用启动或安装脚本调用的幂等初始化入口。"""
    cfg = settings or get_settings()
    target_engine = engine or get_async_engine(cfg)
    if create_tables:
        await ensure_schema(target_engine)

    factory = get_session_factory(cfg)
    async with factory() as session:
        await seed_clean_system_defaults(session, cfg)

    logger.info(
        "数据库洁净初始化完成（无样题/无示例考点）",
        extra={"extra_fields": {"stage": "init_db", "dialect": target_engine.dialect.name}},
    )
