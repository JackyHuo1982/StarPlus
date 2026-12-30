"""PostgreSQL connection and transaction adapter for StarPlus."""
import atexit
from contextlib import contextmanager
from functools import lru_cache
from threading import Lock
import os
from pathlib import Path
import re


class IntegrityError(ValueError):
    """A database integrity constraint was violated."""


def dsn():
    url = os.environ.get("STARPLUS_DATABASE_URL", "").strip()
    secret = os.environ.get("STARPLUS_DATABASE_PASSWORD_FILE")
    if url and secret:
        from psycopg.conninfo import make_conninfo
        return make_conninfo(url, password=Path(secret).read_text(encoding="ascii").strip())
    return url


@lru_cache(maxsize=1)
def pool(url):
    from psycopg_pool import ConnectionPool
    connections = ConnectionPool(url, min_size=0, max_size=12, timeout=8, open=True,
                                 kwargs={"connect_timeout": 5, "row_factory": _rows})
    atexit.register(connections.close)
    return connections


def warmup():
    if dsn():
        connections = pool(dsn())
        connections.resize(min_size=2, max_size=12)
        connections.wait(timeout=8)


def shutdown():
    if dsn() and pool.cache_info().currsize:
        pool(dsn()).close()
        pool.cache_clear()


_migration_lock = Lock()


def migrate_catalog():
    """Run after bootstrap DDL. Never expose the credential-bearing DSN to logs."""
    if not dsn():
        return
    import psycopg
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).with_name("migrations")).replace("%", "%%"))
    engine = create_engine("postgresql+psycopg://", poolclass=NullPool, hide_parameters=True,
                           creator=lambda: psycopg.connect(dsn(), connect_timeout=5))
    # Alembic maintains module-level state. The transaction lock also protects
    # parallel Uvicorn workers during the first launch after an upgrade.
    with _migration_lock, engine.begin() as connection:
        connection.exec_driver_sql("SELECT pg_advisory_xact_lock(178091,1)")
        connection.exec_driver_sql("SELECT pg_advisory_xact_lock(178091,2)")
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "head")


def migrate_reviews():
    if not dsn():
        return
    with postgres(False) as c:
        ready = c.execute("SELECT to_regclass('user_mistakes')").fetchone()[0]
    if not ready:
        migrate_catalog()


class Row(tuple):
    def keys(self):
        return self.columns

    def __getitem__(self, key):
        if isinstance(key, str):
            key = self.columns.index(key)
        return super().__getitem__(key)


def _rows(cursor):
    columns = tuple(field.name for field in cursor.description or ())

    def make(values):
        row = Row(values)
        row.columns = columns
        return row
    return make


class Result:
    def __init__(self, cursor, auto_id=False):
        self.cursor = cursor
        self.lastrowid = cursor.fetchone()[0] if auto_id and cursor.rowcount else None

    def __iter__(self):
        return iter(self.cursor)

    def __getattr__(self, name):
        return getattr(self.cursor, name)


# Parameters only replace '?' outside quoted strings. Keep parameter values
# separate from SQL, including user-supplied stems containing % or ?.
_TOKEN = re.compile(r"""'(?:[^']|'')*'|"(?:[^"]|"")*"|\?""")
_AUTO_ID = re.compile(r"\binsert\s+into\s+(models|prompts|attempts)\s*\(", re.I)


class Postgres:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=()):
        import psycopg
        sql = sql.strip().rstrip(";")
        if re.match(r"INSERT\s+OR\s+IGNORE\s+INTO\b", sql, re.I):
            sql = re.sub(r"INSERT\s+OR\s+IGNORE", "INSERT", sql, count=1, flags=re.I)
            sql += " ON CONFLICT DO NOTHING"
        sql = re.sub(r"([\w.]+)\s*=\s*\?\s+COLLATE NOCASE\b", r"LOWER(\1)=LOWER(?)", sql, flags=re.I)
        auto_id = _AUTO_ID.match(sql) and not re.search(r"\bRETURNING\b", sql, re.I)
        if auto_id:
            sql += " RETURNING id"
        if params:
            sql = _TOKEN.sub(lambda m: "%s" if m[0] == "?" else m[0], sql.replace("%", "%%"))
            params = tuple(int(p) if isinstance(p, bool) else p for p in params)
        try:
            return Result(self.connection.execute(sql, params or None), auto_id)
        except psycopg.IntegrityError as exc:
            raise IntegrityError("写入违反数据约束。") from exc

    def executescript(self, sql):
        # Callers supply only fixed DDL. Keep it in the current transaction.
        return self.connection.execute(sql)

    def executemany(self, sql, rows):
        for params in rows:
            self.execute(sql, params)


@contextmanager
def postgres(write):
    with pool(dsn()).connection() as connection:
        if write:
            # Serialize writes for check-then-write,
            # especially recursive graph cycle checks and first-run migrations.
            connection.execute("SELECT pg_advisory_xact_lock(178091,1)")
        yield Postgres(connection)


PROTECT_POINTS = """
CREATE OR REPLACE FUNCTION starplus_keep_live() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.live IS NOT NULL AND
       (TG_OP = 'DELETE' OR NEW.live IS NULL OR NEW.code IS DISTINCT FROM OLD.code)
    THEN
        RAISE EXCEPTION 'Published point must stay available' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    IF OLD.live IS NOT NULL AND NEW.live::jsonb->>'code' IS DISTINCT FROM OLD.code THEN
        RAISE EXCEPTION 'Invalid published snapshot' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER points_keep_live BEFORE UPDATE OR DELETE ON points
FOR EACH ROW EXECUTE FUNCTION starplus_keep_live();
CREATE UNIQUE INDEX IF NOT EXISTS point_code_nocase ON points(LOWER(code));
"""
