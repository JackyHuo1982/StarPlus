"""数据访问层：SQLAlchemy AsyncEngine、Redis 降级客户端、ORM 模型、DAG 防环与洁净初始化。"""

from app.db.dag import add_knowledge_edge_safe, get_prerequisite_ancestors
from app.db.init_db import init_database
from app.db.models import Base
from app.db.session import (
    InMemoryRedisFallback,
    close_db_and_redis,
    get_async_engine,
    get_db_session,
    get_redis_client,
    get_session_factory,
)

__all__ = [
    "Base",
    "InMemoryRedisFallback",
    "get_async_engine",
    "get_session_factory",
    "get_db_session",
    "get_redis_client",
    "close_db_and_redis",
    "add_knowledge_edge_safe",
    "get_prerequisite_ancestors",
    "init_database",
]
