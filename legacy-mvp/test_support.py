"""Temporary database fixture for explicit isolated tests only."""
from contextlib import contextmanager
from collections import OrderedDict
import threading
import os
from pathlib import Path
import sqlite3
import tempfile


def validate_directory(directory):
    temp=Path(tempfile.gettempdir()).resolve()
    if (os.getenv("STARPLUS_TEST_SQLITE")!="1" or os.getenv("STARPLUS_PUBLIC")=="1" or
            os.getenv("REDIS_URL") or not directory.resolve().is_relative_to(temp) or directory.resolve()==temp):
        raise RuntimeError("Tests require a private temporary directory without Redis.")


@contextmanager
def connection(directory,write):
    validate_directory(directory)
    con = sqlite3.connect(directory / "starplus.db", timeout=5)
    con.row_factory = sqlite3.Row
    # SQLite's REPLACE deletes the original row before inserting the new one.
    con.execute("PRAGMA recursive_triggers=ON")
    try:
        if write:
            con.execute("BEGIN IMMEDIATE")
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def initialize(c,ddl):
    schema=ddl.replace("SERIAL PRIMARY KEY","INTEGER PRIMARY KEY AUTOINCREMENT").replace("BYTEA","BLOB")
    c.executescript("BEGIN IMMEDIATE;" + schema + """
        CREATE TRIGGER IF NOT EXISTS points_keep_live BEFORE UPDATE ON points
          WHEN OLD.live IS NOT NULL AND (NEW.live IS NULL OR NEW.code != OLD.code)
          BEGIN SELECT RAISE(ABORT, 'Published point must stay available'); END;
        CREATE TRIGGER IF NOT EXISTS points_no_delete BEFORE DELETE ON points
          WHEN OLD.live IS NOT NULL
          BEGIN SELECT RAISE(ABORT, 'Published point cannot be removed'); END;
        CREATE TRIGGER IF NOT EXISTS points_valid_live BEFORE UPDATE OF live ON points
          WHEN OLD.live IS NOT NULL AND
            CASE WHEN json_valid(NEW.live) THEN json_extract(NEW.live,'$.code') IS NOT OLD.code ELSE 1 END
          BEGIN SELECT RAISE(ABORT, 'Published point needs a valid snapshot'); END;
        """)


def catalog_columns(c):
    existing = {row["name"] for row in c.execute("PRAGMA table_info(question_exam_points)")}
    if "confidence" not in existing:
        c.execute("""ALTER TABLE question_exam_points ADD COLUMN confidence REAL DEFAULT 1
                     NOT NULL CHECK(confidence BETWEEN 0 AND 1)""")
    if "tagged_by" not in existing:
        c.execute("ALTER TABLE question_exam_points ADD COLUMN tagged_by TEXT DEFAULT 'editor' NOT NULL")

SAMPLE_FILTER="""json_extract(live,'$.difficulty') IN (4,5)
                 AND trim(json_extract(live,'$.answer'))<>''
                 AND trim(json_extract(live,'$.solution'))<>''"""

# No production search path uses this in-memory embedding fixture.
fixture_vectors = OrderedDict()
_vector_lock = threading.Lock()


def fixture_search(stem, subject, grade, topic, allowed_model):
    """Search a small published catalog without holding a SQLite transaction over HTTP."""
    import hashlib
    import math
    from concurrent.futures import ThreadPoolExecutor
    from store import DATA, db, model, using_postgres
    from retrieval import _mapping, _KINDS, _published, _features, _cosine, _embeddings
    if using_postgres():
        raise RuntimeError("Fixture search can only run against isolated temporary tests.")
    validate_directory(DATA)
    with db() as c:
        bound=c.execute("SELECT model_id FROM settings WHERE kind='embedding'").fetchone()
        if not bound or not bound[0] or (allowed_model is not True and bound[0]!=allowed_model):
            return {}, "", "lexical"
        cfg=model(c,bound[0])
        encoder=hashlib.sha256(f"fixture-v1:{cfg.url}:{cfg.model}".encode()).hexdigest()
        mapped=_mapping(c)
        docs=[(kind,d) for kind in _KINDS for d in
              _published(c,kind,encoder,(subject,grade),mapped=mapped)]
    if not docs:
        return {}, "", "lexical"
    query=(stem+" "+topic).strip()
    # Bound cold-start work on a larger bank. All items still participate in lexical ranking.
    features=_features(query)
    docs.sort(key=lambda pair: _cosine(features,_features(pair[1]["text"])),reverse=True)
    pool=docs[:40]
    with _vector_lock:
        vectors={rev:fixture_vectors[rev] for _,d in pool
                 if (rev:=d["meta"]["revision"]) in fixture_vectors}
    pending=[d for _,d in pool if d["meta"]["revision"] not in vectors]
    def extra_batch(items):
        return _embeddings([d["text"] for d in items],cfg,query=True)
    def cache(items,rows):
        with _vector_lock:
            for doc,vector in zip(items,rows,strict=True):
                rev=doc["meta"]["revision"]
                vectors[rev]=fixture_vectors[rev]=vector
                if len(fixture_vectors)>1024:
                    fixture_vectors.popitem(last=False)
    # The first batch includes the query. Other batches contain published material only.
    with ThreadPoolExecutor(max_workers=2,thread_name_prefix="published-vectors") as pool_worker:
        batches=[pending[i:i+10] for i in range(9,len(pending),10)]
        futures=[pool_worker.submit(extra_batch,chunk) for chunk in batches]
        batch=_embeddings([query]+[d["text"] for d in pending[:9]],cfg,query=True)
        query_vector=batch[0]
        cache(pending[:9],batch[1:])
        for chunk,job in zip(batches,futures):
            cache(chunk,job.result())
    hits={kind:{} for kind in _KINDS}
    qnorm=math.hypot(*query_vector)
    for kind,d in pool:
        rev=d["meta"]["revision"]
        vec=vectors[rev]
        score=math.fsum(a*b for a,b in zip(query_vector,vec))/(qnorm*math.hypot(*vec))
        hits[kind][d["id"]]=(rev,score)
    return hits,encoder,"sqlite-embedding"
