"""Optional PG integration. Import only when using PostgreSQL."""
import asyncio
import atexit
from concurrent.futures import ThreadPoolExecutor
import os
import threading

os.environ["HAYSTACK_TELEMETRY_ENABLED"] = "false"

from haystack import Document, Pipeline, component
from haystack.components.writers import DocumentWriter
from haystack.document_stores.types import DuplicatePolicy
from haystack.utils import Secret
from haystack_integrations.components.retrievers.pgvector import PgvectorEmbeddingRetriever
from haystack_integrations.document_stores.pgvector import PgvectorDocumentStore
from psycopg.conninfo import make_conninfo

import backend


TABLES = {"points": "haystack_exam_points_vec", "questions": "haystack_questions_vec"}
DIMENSIONS = 768


def _store(kind, setup=False, *, staged=False):
    table = TABLES[kind] + ("_next" if staged else "")
    url = make_conninfo(backend.dsn(), connect_timeout=3, application_name="starplus-vector")
    return PgvectorDocumentStore(
        connection_string=Secret.from_token(url), table_name=table,
        embedding_dimension=DIMENSIONS, vector_function="cosine_similarity",
        # The DB planner uses HNSW for cosine ORDER BY regardless of whether
        # the client also attempts DDL. Only the synchronizer should run DDL.
        search_strategy="hnsw" if setup else "exact_nearest_neighbor",
        hnsw_index_name=table + "_hnsw",
        keyword_index_name=table + "_keyword", language="simple",
        create_extension=False,
    )


def inventory(c, kind, *, staged=False, created=False):
    table = TABLES[kind] + ("_next" if staged else "")
    if not created and not c.execute("SELECT to_regclass(?)", (table,)).fetchone()[0]:
        return {}
    return dict(c.execute(f"""SELECT id, CASE WHEN vector_dims(embedding)={DIMENSIONS}
                           AND meta->>'school_stage' IS NOT NULL THEN meta->>'revision' END FROM {table}"""))


def activate(c, previous_encoder):
    """Swap validated embeddings for both corpora in the caller's transaction.

    Keep table OIDs and indexes stable for existing Haystack connections.
    The previous complete pair remains available until the next switch.
    """
    columns = "id,embedding,content,blob_data,blob_meta,blob_mime_type,meta"
    for table in TABLES.values():
        c.execute(f"CREATE TABLE IF NOT EXISTS {table}_previous (LIKE {table} INCLUDING ALL)")
        c.execute(f"DELETE FROM {table}_previous")
        c.execute(f"INSERT INTO {table}_previous ({columns}) SELECT {columns} FROM {table}")
        c.execute(f"DELETE FROM {table}")
        c.execute(f"INSERT INTO {table} ({columns}) SELECT {columns} FROM {table}_next")
        c.execute(f"DELETE FROM {table}_next")
    c.execute("DELETE FROM retrieval_previous")
    c.execute("INSERT INTO retrieval_previous(encoder) VALUES(?)", (previous_encoder,))


@component
class SnapshotEmbedder:
    """Only explicitly public text and metadata cross this indexing boundary."""

    def __init__(self, embed):
        self.embed = embed

    @component.output_types(documents=list[Document])
    def run(self, snapshots: list[dict]):
        vectors = self.embed([d["text"] for d in snapshots])
        return {"documents": [
            Document(id=d["id"], content=d["text"], meta=d["meta"], embedding=vector)
            for d, vector in zip(snapshots, vectors, strict=True)
        ]}


def update(kind, changed, removed, embed, setup, *, staged=False):
    store = _store(kind, setup, staged=staged)
    try:
        store.count_documents()  # creates the table and indexes even when the corpus is empty
        pipeline = Pipeline()
        pipeline.add_component("embedder", SnapshotEmbedder(embed))
        pipeline.add_component("writer", DocumentWriter(document_store=store, policy=DuplicatePolicy.OVERWRITE))
        pipeline.connect("embedder.documents", "writer.documents")
        for offset in range(0, len(changed), 10):
            batch = changed[offset:offset + 10]
            snapshots = [{k:d[k] for k in ("id","text","meta")} for d in batch]
            result = pipeline.run({"embedder":{"snapshots":snapshots}})
            if result["writer"]["documents_written"] != len(batch):
                raise RuntimeError("向量条数与待同步文档数不一致。")
        if removed:
            store.delete_documents(removed)
    finally:
        store.close()


class Reader:
    """One pair of async connections per worker, never sharing live cursors."""

    def __init__(self):
        self.url = backend.dsn()
        self.runner = asyncio.Runner(loop_factory=asyncio.SelectorEventLoop)
        self.pipeline = Pipeline()
        self.stores = {kind: _store(kind) for kind in TABLES}
        for kind, store in self.stores.items():
            self.pipeline.add_component(kind, PgvectorEmbeddingRetriever(document_store=store))

    async def run(self, inputs):
        async with asyncio.timeout(3):
            if inputs is None:
                await asyncio.gather(*(s.count_documents_async() for s in self.stores.values()))
                return
            result = await self.pipeline.run_async(inputs)
            return {kind: {d.id: (d.meta["revision"], d.score) for d in result[kind]["documents"]}
                    for kind in TABLES}

    def close(self):
        for store in self.stores.values():
            self.runner.run(store.close_async())
            store.close()
        self.runner.close()


_guard = threading.Lock()
_local = threading.local()
_readers = set()
_executor = None


def _run(inputs):
    reader = getattr(_local, "reader", None)
    if reader and reader.url != backend.dsn():
        reader.close()
        _readers.discard(reader)
        reader = None
    if reader is None:
        reader = _local.reader = Reader()
        _readers.add(reader)
    try:
        return reader.runner.run(reader.run(inputs))
    except Exception:
        _local.reader = None
        _readers.discard(reader)
        reader.close()
        raise


def _submit(inputs):
    global _executor
    with _guard:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="pgvector")
        future = _executor.submit(_run, inputs)
    try:
        return future.result(timeout=3.5)
    except TimeoutError:
        future.cancel()
        raise


def warmup():
    _submit(None)


@atexit.register
def shutdown():
    global _executor
    with _guard:
        if _executor:
            _executor.shutdown(wait=True, cancel_futures=True)
            _executor = None
        while _readers:
            _readers.pop().close()


def retrieve(vector, subject, grade, limit):
    subject_filter = {"field": "meta.subject", "operator": "==", "value": subject}
    filters = subject_filter
    if grade is not None:
        field = "meta.grade_level" if type(grade) is int else "meta.school_stage"
        filters = {"operator": "AND", "conditions": [
            subject_filter, {"field": field, "operator": "==", "value": grade},
        ]}
    return _submit({kind: {"filters": filters, "query_embedding": vector, "top_k": min(limit,10)}
                    for kind in TABLES})
