"""事务发件箱（index_outbox）异步消费者与 pgvector 向量同步服务。

职责：
1. 幂等确保 PostgreSQL + pgvector 环境下的 `haystack_questions_vec` 表存在。
2. 批量消费 `index_outbox` 中的 `pending` 记录（支持 `question` / `exam_point` 的 `upsert` 与 `delete`）。
3. 同步更新主表 `vector_sync_status` 与 `retrieval_state.indexed_count`（按真实向量表行数）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import ExamPoint, IndexOutbox, Question, RetrievalState
from app.services.model_registry import ModelRegistryService

logger = get_logger(__name__)

_MAX_RETRY_COUNT = 5


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _format_vector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{float(v):.6f}" for v in vec) + "]"


async def ensure_question_vector_table(session: AsyncSession) -> bool:
    """在 PostgreSQL + pgvector 环境下幂等创建 haystack_questions_vec 表。"""
    bind = session.get_bind()
    if bind is None or bind.dialect.name != "postgresql":
        return False

    has_vec = bool(
        (
            await session.execute(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
            )
        ).scalar()
    )
    if not has_vec:
        return False

    await session.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS haystack_questions_vec (
                id UUID PRIMARY KEY,
                subject VARCHAR(64) NOT NULL DEFAULT '',
                grade_level VARCHAR(32) NOT NULL DEFAULT '',
                question_type VARCHAR(64) NOT NULL DEFAULT '',
                content_version INTEGER NOT NULL DEFAULT 1,
                content TEXT NOT NULL DEFAULT '',
                embedding vector(768) NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
    )
    await session.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_hqv_subject_grade ON haystack_questions_vec (subject, grade_level)"
        )
    )
    return True


async def count_vector_table_rows(session: AsyncSession, table_name: str) -> int:
    """真实统计 pgvector 向量表的行数（非 PG 或表不存在返回 0）。"""
    if table_name not in ("haystack_exam_points_vec", "haystack_questions_vec"):
        return 0
    bind = session.get_bind()
    if bind is None or bind.dialect.name != "postgresql":
        return 0
    exists = (await session.execute(text(f"SELECT to_regclass('public.{table_name}')"))).scalar()
    if not exists:
        return 0
    cnt = (await session.execute(text(f"SELECT COUNT(*) FROM {table_name}"))).scalar()
    return int(cnt or 0)


async def consume_index_outbox_batch(
    session: AsyncSession,
    *,
    limit: int = 20,
) -> dict[str, int]:
    """消费一批 pending 状态的 index_outbox 记录并同步到 pgvector 向量表。"""
    bind = session.get_bind()
    is_pg = bind is not None and bind.dialect.name == "postgresql"

    stmt = (
        select(IndexOutbox)
        .where(IndexOutbox.status == "pending")
        .order_by(IndexOutbox.created_at.asc())
        .limit(max(1, int(limit)))
    )
    if is_pg:
        stmt = stmt.with_for_update(skip_locked=True)

    items = list((await session.execute(stmt)).scalars().all())
    if not items:
        return {"fetched": 0, "done": 0, "failed": 0, "dead_letter": 0}

    qvec_ready = await ensure_question_vector_table(session) if is_pg else False
    epvec_ready = False
    if is_pg:
        epvec_ready = bool(
            (await session.execute(text("SELECT to_regclass('public.haystack_exam_points_vec')"))).scalar()
        )

    registry = ModelRegistryService()
    done_cnt = 0
    failed_cnt = 0
    dead_cnt = 0
    now = _utcnow()

    for job in items:
        try:
            if job.entity_type == "question":
                q = await session.get(Question, job.entity_id)
                if job.op_type == "delete" or q is None or q.publish_status != "published":
                    if qvec_ready:
                        await session.execute(
                            text("DELETE FROM haystack_questions_vec WHERE id = :id"),
                            {"id": job.entity_id},
                        )
                    if q is not None:
                        q.vector_sync_status = "synced"
                else:
                    content = f"{q.stem_plain or q.stem_md} {q.question_type}".strip()[:2000]
                    if qvec_ready:
                        emb = await registry.embed_text(session, content)
                        await session.execute(
                            text(
                                """
                                INSERT INTO haystack_questions_vec
                                    (id, subject, grade_level, question_type, content_version, content, embedding, updated_at)
                                VALUES
                                    (:id, :subject, :grade_level, :question_type, :ver, :content, CAST(:emb AS vector), :now)
                                ON CONFLICT (id) DO UPDATE SET
                                    subject = EXCLUDED.subject,
                                    grade_level = EXCLUDED.grade_level,
                                    question_type = EXCLUDED.question_type,
                                    content_version = EXCLUDED.content_version,
                                    content = EXCLUDED.content,
                                    embedding = EXCLUDED.embedding,
                                    updated_at = EXCLUDED.updated_at
                                """
                            ),
                            {
                                "id": q.id,
                                "subject": q.subject or "",
                                "grade_level": q.grade_level or "",
                                "question_type": q.question_type or "",
                                "ver": int(q.current_version or 1),
                                "content": content,
                                "emb": _format_vector_literal(emb),
                                "now": now,
                            },
                        )
                    q.vector_sync_status = "synced"
            elif job.entity_type == "exam_point":
                ep = await session.get(ExamPoint, job.entity_id)
                if job.op_type == "delete" or ep is None or ep.status != "published":
                    if epvec_ready:
                        await session.execute(
                            text("DELETE FROM haystack_exam_points_vec WHERE id = :id"),
                            {"id": job.entity_id},
                        )
                else:
                    content = " ".join(
                        [
                            ep.code or "",
                            ep.name or "",
                            ep.definition_md or "",
                            ep.distinguish_hint or "",
                        ]
                    ).strip()[:2000]
                    if epvec_ready:
                        emb = await registry.embed_text(session, content)
                        await session.execute(
                            text(
                                """
                                INSERT INTO haystack_exam_points_vec
                                    (id, code, subject, grade_level, content_version, content, embedding, updated_at)
                                VALUES
                                    (:id, :code, :subject, :grade_level, :ver, :content, CAST(:emb AS vector), :now)
                                ON CONFLICT (id) DO UPDATE SET
                                    code = EXCLUDED.code,
                                    subject = EXCLUDED.subject,
                                    grade_level = EXCLUDED.grade_level,
                                    content_version = EXCLUDED.content_version,
                                    content = EXCLUDED.content,
                                    embedding = EXCLUDED.embedding,
                                    updated_at = EXCLUDED.updated_at
                                """
                            ),
                            {
                                "id": ep.id,
                                "code": ep.code or "",
                                "subject": ep.subject or "",
                                "grade_level": ep.grade_level or "",
                                "ver": int(ep.content_version or 1),
                                "content": content,
                                "emb": _format_vector_literal(emb),
                                "now": now,
                            },
                        )

            job.status = "done"
            job.processed_at = now
            job.last_error = None
            done_cnt += 1
        except Exception as exc:
            job.retry_count = int(job.retry_count or 0) + 1
            job.last_error = f"{type(exc).__name__}: {str(exc)[:300]}"
            if job.retry_count >= _MAX_RETRY_COUNT:
                job.status = "dead_letter"
                dead_cnt += 1
            else:
                job.status = "pending"
                failed_cnt += 1

    # 同步刷新 retrieval_state 的真实向量计数
    if is_pg and done_cnt > 0:
        for idx_name in ("haystack_exam_points_vec", "haystack_questions_vec"):
            state = await session.get(RetrievalState, idx_name)
            if state is not None:
                real_cnt = await count_vector_table_rows(session, idx_name)
                state.indexed_count = real_cnt
                state.status = "ready" if real_cnt > 0 else "empty"
                state.last_reconciled_at = now

    await session.commit()
    return {
        "fetched": len(items),
        "done": done_cnt,
        "failed": failed_cnt,
        "dead_letter": dead_cnt,
    }
