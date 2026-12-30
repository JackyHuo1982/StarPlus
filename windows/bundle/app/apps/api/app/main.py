"""StarPlus FastAPI 主入口。

职责：
1. lifespan：初始化结构化脱敏日志、幂等建表与空库洁净种子（0 样题 / 0 示例考点）、优雅关闭连接池。
2. CORS 中间件配置。
3. GET /healthz：探测数据库方言、pgvector 扩展状态、Redis 状态、空库洁净状态与 index_outbox 积压。
4. 注册全量在线 API 与管理后台路由。
5. 挂载 apps/web 静态资源（/ -> index.html，/admin -> admin.html，/css、/js 静态目录）。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.pair import router as pair_router, DesktopBoundary, cleanup_pairs
from app.api.admin import router as admin_router
from app.api.speech import router as speech_router
from app.core.security import parent_router
from app.api.v2_assets import router as assets_router
from app.api.v2_atlas import router as atlas_router
from app.api.v2_mistakes import router as mistakes_router
from app.api.v2_solve import router as solve_router
from app.api.v2_step_explain import router as step_explain_router
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.core.security import validate_startup_security
from app.db.init_db import init_database
from app.db.models import ExamPoint, IndexOutbox, Question
from app.db.session import (
    InMemoryRedisFallback,
    close_db_and_redis,
    get_db_session,
    get_redis_client,
)

logger = get_logger(__name__)

# apps/web 目录解析（apps/api/app/main.py -> parents[0]=app, parents[1]=api, parents[2]=apps -> web）
_WEB_DIR = Path(__file__).resolve().parents[2] / "web"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    validate_startup_security(settings)
    logger.info(
        "StarPlus API 正在启动",
        extra={
            "extra_fields": {
                "stage": "startup",
                "env": settings.env,
                "version": settings.app_version,
                "mock_mode": settings.mock_mode,
            }
        },
    )
    try:
        await init_database(create_tables=True, settings=settings)
        from app.api.learning import init_learning
        from app.api.exampaper import init_exam
        await init_learning()
        await init_exam()
        from app.api.solve_limits import init_limits
        await init_limits()
    except Exception as exc:
        logger.warning(
            "启动期数据库初始化出现异常（将在请求期继续重试）",
            extra={"extra_fields": {"stage": "startup_init_db", "error": type(exc).__name__}},
        )
    bg_maint_task: asyncio.Task[None] | None = None
    if settings.env != "test":
        async def _background_maintenance_loop() -> None:
            from app.db.session import get_session_factory
            from app.services.media_cleaner import MediaCleanerService
            from app.services.vector_outbox import consume_index_outbox_batch

            tick = 0
            while True:
                try:
                    await asyncio.sleep(60.0)
                    tick += 1
                    factory = get_session_factory(settings)
                    async with factory() as db:
                        await consume_index_outbox_batch(db, limit=10)
                    if tick % 10 == 0:
                        async with factory() as db:
                            cleaner = MediaCleanerService(settings)
                            res = await cleaner.purge_expired_assets(db, batch_size=100)
                            if res["scanned"] > 0:
                                await db.commit()
                except asyncio.CancelledError:
                    break
                except Exception as exc:
                    logger.warning(
                        "后台维护任务执行异常",
                        extra={"extra_fields": {"stage": "bg_maintenance", "error": type(exc).__name__}},
                    )

        bg_maint_task = asyncio.create_task(_background_maintenance_loop())

    pair_task = asyncio.create_task(cleanup_pairs())
    try:
        yield
    finally:
        pair_task.cancel()
        await asyncio.gather(pair_task, return_exceptions=True)
        if bg_maint_task is not None and not bg_maint_task.done():
            bg_maint_task.cancel()
            try:
                await bg_maint_task
            except asyncio.CancelledError:
                pass
        from app.services.model_registry import close_cached_openai_clients

        await close_cached_openai_clients()
        await close_db_and_redis()
        logger.info("StarPlus API 已优雅关闭", extra={"extra_fields": {"stage": "shutdown"}})


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def no_cache_web_assets(request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path in ("/", "/admin") or path.startswith("/js/") or path.startswith("/css/"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
        return response

    # 注册全量业务与管理路由
    application.include_router(assets_router)
    application.include_router(atlas_router)
    application.include_router(solve_router)
    application.include_router(step_explain_router)
    application.include_router(mistakes_router)
    application.include_router(admin_router)
    application.include_router(speech_router)
    application.include_router(parent_router)
    application.include_router(pair_router)
    from app.api import learning, exampaper, archives, solve_limits
    for feature in (learning, exampaper, archives, solve_limits):
        application.include_router(feature.router)

    @application.get("/healthz")
    async def healthz(
        session: AsyncSession = Depends(get_db_session),
    ) -> dict[str, Any]:
        """系统探针：核对数据库方言、pgvector 状态、Redis 状态与空库洁净状态。"""
        cfg = get_settings()
        db_ok = connection_ok = schema_ok = business_ok = False
        db_dialect = "unknown"
        pgvector_enabled = False
        outbox_pending_count = 0
        question_count = 0
        exam_point_count = 0

        try:
            bind = session.get_bind()
            db_dialect = bind.dialect.name if bind is not None else "unknown"
            await session.execute(text("SELECT 1"))
            connection_ok = True

            if db_dialect == "postgresql":
                ext_res = await session.execute(
                    text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
                )
                pgvector_enabled = bool(ext_res.scalar())
                schema_ok = bool((await session.execute(text("""
                    SELECT EXISTS (SELECT 1 FROM alembic_version WHERE version_num = '20261230_0008')
                       AND to_regclass('public.model_configs') IS NOT NULL
                       AND to_regclass('public.speech_config') IS NOT NULL
                       AND to_regclass('public.knowledge_nodes') IS NOT NULL
                       AND to_regclass('public.haystack_questions_vec') IS NOT NULL
                       AND to_regclass('public.learning_notes') IS NOT NULL
                       AND to_regclass('public.practice_papers') IS NOT NULL
                       AND to_regclass('public.solve_limits') IS NOT NULL
                """))).scalar())
            else:
                schema_ok = not cfg.require_postgres

            outbox_pending_count = int(
                (
                    await session.execute(
                        select(func.count())
                        .select_from(IndexOutbox)
                        .where(IndexOutbox.status.in_(["pending", "processing"]))
                    )
                ).scalar()
                or 0
            )
            question_count = int(
                (await session.execute(select(func.count()).select_from(Question))).scalar() or 0
            )
            exam_point_count = int(
                (await session.execute(select(func.count()).select_from(ExamPoint))).scalar() or 0
            )
            business_ok = db_dialect != "postgresql" or bool((await session.execute(text("""
                SELECT (SELECT count(*) FROM model_configs
                         WHERE role_key IN ('vision','coach','diagram','embedding')) = 4
                   AND EXISTS (SELECT 1 FROM speech_config WHERE id=1)
            """))).scalar())
            db_ok = business_ok and schema_ok and (pgvector_enabled or db_dialect != "postgresql")
        except Exception as exc:
            logger.warning(
                "健康检查数据库探测失败",
                extra={"extra_fields": {"stage": "healthz_db", "error": type(exc).__name__}},
            )

        redis_ok = False
        redis_mode = "unavailable"
        try:
            redis = await get_redis_client(cfg)
            await redis.ping()
            if isinstance(redis, InMemoryRedisFallback):
                # 内存降级时诚实上报 redis_ok=False，触发整体 degraded 状态
                redis_ok = False
                redis_mode = "memory_fallback"
            else:
                redis_ok = True
                redis_mode = "redis"
        except Exception:
            redis_ok = False
            redis_mode = "unavailable"

        overall_status = "ok"
        if not db_ok:
            overall_status = "error"
        elif not redis_ok or (db_dialect == "postgresql" and not pgvector_enabled):
            overall_status = "degraded"

        return {
            "status": overall_status,
            "app_version": cfg.app_version,
            "protocol_version": cfg.protocol_version,
            "db_dialect": db_dialect,
            "db_backend": db_dialect,
            "db_ok": db_ok,
            "connection_ok": connection_ok,
            "schema_ok": schema_ok,
            "business_ok": business_ok,
            "pgvector_enabled": pgvector_enabled,
            "pgvector": pgvector_enabled,
            "redis_ok": redis_ok,
            "redis": redis_mode,
            "redis_mode": redis_mode,
            "mock_mode": cfg.mock_mode,
            "outbox_pending_count": outbox_pending_count,
            "clean_empty_db": db_ok and question_count == 0 and exam_point_count == 0,
            "question_count": question_count,
            "exam_point_count": exam_point_count,
        }

    # 挂载 apps/web 静态资源（/css、/js、/assets、/ -> index.html、/admin -> admin.html）
    css_dir = _WEB_DIR / "css"
    js_dir = _WEB_DIR / "js"
    assets_dir = _WEB_DIR / "assets"
    if css_dir.is_dir():
        application.mount("/css", StaticFiles(directory=str(css_dir)), name="web_css")
    if js_dir.is_dir():
        application.mount("/js", StaticFiles(directory=str(js_dir)), name="web_js")
    if assets_dir.is_dir():
        application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="web_assets")

    @application.get("/favicon.ico", include_in_schema=False)
    async def serve_favicon():
        svg_icon = assets_dir / "starplus-logo.svg"
        if svg_icon.is_file():
            return FileResponse(str(svg_icon), media_type="image/svg+xml")
        return JSONResponse({"detail": "not found"}, status_code=404)

    @application.get("/", include_in_schema=False)
    async def serve_student_index():
        index_file = _WEB_DIR / "index.html"
        if index_file.is_file():
            return FileResponse(str(index_file), media_type="text/html; charset=utf-8")
        return JSONResponse({"service": settings.app_name, "status": "ok"})

    @application.get("/admin", include_in_schema=False)
    async def serve_admin_index():
        admin_file = _WEB_DIR / "admin.html"
        if admin_file.is_file():
            return FileResponse(str(admin_file), media_type="text/html; charset=utf-8")
        return JSONResponse({"service": f"{settings.app_name} Admin", "status": "ok"})

    application.add_middleware(DesktopBoundary)
    return application


app = create_app()
