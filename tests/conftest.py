"""StarPlus 1.0 自动化验收测试公共夹具（T01–T14）。

严格隔离原则（架构文档第 16.2 节）：
- 每个测试函数使用独立 tmp_path 下的 SQLite 临时数据库与独立媒体存储目录；
- 绝不触碰项目正式数据目录或 PostgreSQL 正式库；
- 自动重置 Settings 缓存、数据库引擎与内存 Redis 降级实例。
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from PIL import Image

# 确保 apps/api 在 sys.path 中
ROOT_DIR = Path(__file__).resolve().parents[1]
API_DIR = ROOT_DIR / "apps" / "api"
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))


def make_jpeg_bytes(
    *,
    width: int = 320,
    height: int = 200,
    color: tuple[int, int, int] = (245, 248, 255),
    with_exif_gps: bool = False,
) -> bytes:
    """生成有效 JPEG 测试图片字节，可选写入真实 EXIF 与 GPS 标签。"""
    img = Image.new("RGB", (width, height), color=color)
    buf = io.BytesIO()
    if with_exif_gps:
        exif = img.getexif()
        # 271=Make, 272=Model, 305=Software, 34853=GPSInfo
        exif[271] = "StarPlusTestCamera"
        exif[272] = "Phone-GPS-Model"
        exif[305] = "PrivateStudentApp 1.0"
        exif[34853] = {
            1: "N",
            2: (39.0, 54.0, 15.0),
            3: "E",
            4: (116.0, 24.0, 27.0),
        }
        img.save(buf, format="JPEG", quality=90, exif=exif)
    else:
        img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def parse_sse_events(raw_text: str) -> list[dict[str, Any]]:
    """严格按 SSE 双换行（空行）解析完整事件流，忽略注释心跳行。"""
    events: list[dict[str, Any]] = []
    normalized = raw_text.replace("\r\n", "\n")
    for block in normalized.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        event_name = "message"
        event_id: str | None = None
        data_lines: list[str] = []
        for line in block.split("\n"):
            if not line or line.startswith(":"):
                continue
            if ":" in line:
                field, value = line.split(":", 1)
                if value.startswith(" "):
                    value = value[1:]
            else:
                field, value = line, ""
            if field == "event":
                event_name = value
            elif field == "id":
                event_id = value
            elif field == "data":
                data_lines.append(value)
        if not data_lines:
            continue
        raw_data = "\n".join(data_lines)
        try:
            data: Any = json.loads(raw_data)
        except json.JSONDecodeError:
            data = raw_data
        events.append({"event": event_name, "id": event_id, "data": data})
    return events


@pytest_asyncio.fixture()
async def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """隔离临时目录 + 隔离 SQLite 异步库 + 内存 Redis 降级。"""
    data_dir = tmp_path / "data"
    media_dir = tmp_path / "media"
    db_file = tmp_path / "test_starplus.db"
    data_dir.mkdir(parents=True, exist_ok=True)
    media_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("STARPLUS_ENV", "test")
    monkeypatch.setenv("STARPLUS_DATABASE_URL", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("STARPLUS_REQUIRE_POSTGRES", "false")
    monkeypatch.setenv("STARPLUS_REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.setenv("STARPLUS_REDIS_FALLBACK_MEMORY", "true")
    monkeypatch.setenv("STARPLUS_MOCK_MODE", "true")
    monkeypatch.setenv("STARPLUS_ADMIN_TOKEN", "test-admin-secret")
    monkeypatch.setenv("STARPLUS_SECRET_KEY", "test-signing-secret-key-32bytes!!")
    monkeypatch.setenv("STARPLUS_DATA_DIR", str(data_dir))
    monkeypatch.setenv("STARPLUS_MEDIA_ROOT", str(media_dir))
    monkeypatch.setenv("STARPLUS_SOLVE_TIMEOUT_SEC", "20.0")
    monkeypatch.setenv("STARPLUS_RETRIEVAL_TIMEOUT_SEC", "2.0")

    from app.core.config import get_settings
    from app.db.init_db import init_database
    from app.db.session import close_db_and_redis, reset_db_state

    get_settings.cache_clear()
    await close_db_and_redis()
    reset_db_state()

    settings = get_settings()
    await init_database(create_tables=True, settings=settings)

    yield {
        "tmp_path": tmp_path,
        "data_dir": data_dir,
        "media_dir": media_dir,
        "db_file": db_file,
        "settings": settings,
        "admin_headers": {"X-Admin-Token": "test-admin-secret"},
    }

    await close_db_and_redis()
    reset_db_state()
    get_settings.cache_clear()


@pytest_asyncio.fixture()
async def client(isolated_env):
    """基于隔离库的异步 ASGI 测试客户端。"""
    from app.main import create_app

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
