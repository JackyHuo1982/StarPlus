"""One-off migration of a stopped StarPlus Windows installation to a fresh local PG.

Bootstrap the target with 'python -c "import server"' before migration. Use the
same Windows user and STARPLUS_DATA directory for the DPAPI keys and images.
The SQLite backup is opened read-only. No model or network API is called.
"""
import argparse
from collections import Counter
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import struct
import sys
import tempfile
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid5

import psycopg
from psycopg.conninfo import conninfo_to_dict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import backend
import store


# Parents precede children. Retrieval status and vectors belong to the new
# encoder and are deliberately rebuilt separately after the transaction.
TABLES = (
    "models", "prompts", "settings", "points", "book", "attempts",
    "catalog_guard", "catalog_history", "catalog_recommendations",
    "knowledge_nodes", "knowledge_edges", "exam_point_knowledge_map",
    "questions", "question_exam_points", "sp_accounts", "sp_sessions",
    "sp_illustrations", "sp_photo_index", "sp_media", "sp_book", "sp_attempts",
    "sp_runs", "sp_feedback", "sp_migrations",
)
DERIVED = ("retrieval_config", "retrieval_state")
PG_ONLY = ("catalog_preprocessing","catalog_tag_reviews","sp_prompt_changes",
           "step_feedback_logs","step_explanations","sp_step_requests","retrieval_pending","retrieval_previous")
SERIAL = ("models", "prompts", "attempts")


class MigrationError(Exception):
    pass


def require(ok, message):
    if not ok:
        raise MigrationError(message)


def columns(db, table):
    names = [r[1] for r in db.execute(f'PRAGMA table_info("{table}")')]
    require(names and all(re.fullmatch("[a-z_]+", n) for n in names), "Unexpected schema: "+table)
    return names


def comparable(table, fields, rows, seed=False):
    """Canonicalize volatile bootstrap IDs and clocks only for the empty-target check."""
    for row in rows:
        obj = dict(zip(fields, row, strict=True))
        if table == "questions":
            obj.pop("vector_sync_status")
        if obj.get("confidence") is not None:
            # Both PG confidence columns are REAL, i.e. 32-bit, unlike SQLite.
            obj["confidence"] = struct.unpack("f", struct.pack("f", obj["confidence"]))[0]
        if seed:
            obj.pop("created", None)
            if table == "questions":
                obj.pop("id")
                for k in ("live", "draft"):
                    obj[k] = without_id(obj[k])
            elif table == "catalog_history" and obj["kind"] == "question":
                obj.pop("code")
                obj["body"] = without_id(obj["body"])
            elif table == "question_exam_points":
                obj.pop("question_id")
        yield tuple(obj.values())


def without_id(raw):
    data = json.loads(raw)
    data.pop("id")
    return json.dumps(data, sort_keys=True)


def check_empty_target(pg):
    """Allow only factory data. Build an isolated reference with the stock seeders."""
    import catalog
    import sessions
    with patch.dict(os.environ,STARPLUS_TEST_SQLITE="1",REDIS_URL="",STARPLUS_PUBLIC="0"), \
            tempfile.TemporaryDirectory() as directory, patch.object(store, "DATA", Path(directory)), \
            patch.object(backend, "dsn", return_value=""), patch.object(store,"use_fixtures",return_value=False):
        store.initialize()
        catalog.init_catalog()
        sessions.initialize()
        with store.db() as seed:
            for table in TABLES + DERIVED:
                if table in {"sp_accounts", "sp_sessions", "sp_illustrations", "sp_photo_index", "sp_media"}:
                    require(not pg.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone(), "Nonempty target: "+table)
                    continue
                names = columns(seed, table)
                query = f"SELECT {','.join(names)} FROM {table}"
                expected = Counter(comparable(table, names, seed.execute(query), True))
                actual = Counter(comparable(table, names, pg.execute(query), True))
                require(expected == actual, "Target differs from a fresh installation: "+table)


def load_table(db, pg, table):
    names = columns(db, table)
    rows = db.execute(f"SELECT {','.join(names)} FROM {table}")
    fields = [*names, "id"] if table == "points" else names
    sql = f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join(['%s']*len(fields))})"
    with pg.cursor() as cursor:
        while batch := rows.fetchmany(128):
            if table == "points":
                batch = [(*row, uuid5(NAMESPACE_URL, "starplus:point:"+row[names.index("code")])) for row in batch]
            cursor.executemany(sql, batch)


def verify(db, pg):
    counts = {}
    for table in TABLES:
        names = columns(db, table)
        query = f"SELECT {','.join(names)} FROM {table}"
        expected = Counter(comparable(table, names, db.execute(query)))
        actual = Counter(comparable(table, names, pg.execute(query)))
        require(expected == actual, "Data mismatch: "+table)
        counts[table] = sum(actual.values())
    for mid, in pg.execute("SELECT id FROM models"):
        store.model(backend.Postgres(pg), mid)  # validate DPAPI in memory only
    require(not pg.execute("""SELECT 1 FROM settings s LEFT JOIN models m ON m.id=s.model_id
        LEFT JOIN prompts p ON p.id=s.active AND p.kind=s.kind
        WHERE (s.model_id IS NOT NULL AND m.id IS NULL)
        OR (s.active IS NOT NULL AND p.id IS NULL) LIMIT 1""").fetchone(), "Invalid model or prompt binding")
    require(not pg.execute("""SELECT 1 FROM sp_photo_index i LEFT JOIN sp_illustrations a
        ON i.illustration=a.id WHERE a.id IS NULL LIMIT 1""").fetchone(), "Dangling photo index")
    for view, table, where in (("exam_points", "points", " WHERE live IS NOT NULL"),("user_mistakes","sp_book","")):
        require(pg.execute(f"SELECT count(*) FROM {view}").fetchone() ==
                db.execute(f"SELECT count(*) FROM {table}{where}").fetchone(), "Derived view mismatch: "+view)
    return counts


def migrate(source, target_db, *, apply=False, verify_only=False):
    dsn = backend.dsn()
    require(dsn and not (apply and verify_only), "PG connection or mode missing")
    opts = conninfo_to_dict(dsn)
    require(opts.get("host") in ("localhost","127.0.0.1","::1") and opts.get("dbname") == target_db
            and not opts.get("service") and opts.get("hostaddr","127.0.0.1") in ("127.0.0.1","::1"),
            "Target must match the requested local database")
    uri = Path(source).resolve(strict=True).as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db, psycopg.connect(dsn, connect_timeout=5,
            row_factory=backend._rows) as pg:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        require(db.execute("PRAGMA integrity_check").fetchall()==[("ok",)], "SQLite integrity error")
        require(not db.execute("PRAGMA foreign_key_check").fetchone(), "SQLite foreign-key error")
        tables = {t for t, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        require(tables == set(TABLES + DERIVED + ("sqlite_sequence",)), "Unexpected SQLite tables")
        if verify_only:
            pg.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        pg.execute("SET LOCAL search_path=public,pg_catalog")
        pg.execute("SET LOCAL lock_timeout='8s'")
        require(pg.execute("SELECT current_database()").fetchone()[0] == target_db, "Database mismatch")
        require(pg.execute("SELECT 1 FROM pg_extension WHERE extname='vector'").fetchone(), "pgvector unavailable")
        if not verify_only:
            pg.execute("SELECT pg_advisory_xact_lock(178091,1)")
            pg.execute("LOCK TABLE "+",".join(TABLES+DERIVED+PG_ONLY)+" IN ACCESS EXCLUSIVE MODE")
            check_empty_target(pg)
            for name in PG_ONLY:
                require(not pg.execute(f"SELECT 1 FROM {name} LIMIT 1").fetchone(),"Nonempty target: "+name)
            # No CASCADE, no disabled triggers, no non-transactional setval().
            pg.execute("TRUNCATE TABLE "+",".join(TABLES+DERIVED+("catalog_preprocessing",)))
            for table in TABLES:
                load_table(db, pg, table)
            pg.execute("UPDATE questions SET vector_sync_status='pending' WHERE live IS NOT NULL")
            counters = dict(db.execute("SELECT name,seq FROM sqlite_sequence"))
            for table in SERIAL:
                start = 1+max(counters.get(table,0),pg.execute(f"SELECT coalesce(max(id),0) FROM {table}").fetchone()[0])
                pg.execute(f"ALTER SEQUENCE {table}_id_seq RESTART WITH {int(start)}")
        counts = verify(db, pg)
        if not apply:
            pg.rollback()
    return dict(mode="applied" if apply else "verified" if verify_only else "dry-run", tables=counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--target-db", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(migrate(args.source, args.target_db, apply=args.apply, verify_only=args.verify)))
    except MigrationError as exc:
        sys.exit(str(exc))
    except Exception as exc:
        # Do not print PostgreSQL row details, connection strings or validation inputs.
        sys.exit(f"Migration failed: {type(exc).__name__} {getattr(exc, 'sqlstate', '')}")
