"""每日向量索引对账与孤立/陈旧向量清理脚本（遵循架构文档第 7.2、14.1 节）。

核对范围：
1. exam_points (status='published') <-> haystack_exam_points_vec
2. questions (publish_status='published') <-> haystack_questions_vec
3. index_outbox 积压与死信统计，将缺失项重新补入发件箱，更新 retrieval_state.last_reconciled_at。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

_API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
if str(_API_DIR) not in sys.path:
    sys.path.insert(0, str(_API_DIR))

from sqlalchemy import func, select  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging, get_logger  # noqa: E402
from app.db.models import ExamPoint, IndexOutbox, Question, RetrievalState  # noqa: E402
from app.db.session import close_db_and_redis, get_session_factory  # noqa: E402
from app.services.vector_outbox import (  # noqa: E402
    consume_index_outbox_batch,
    count_vector_table_rows,
)

logger = get_logger("scripts.reconcile_vectors")


async def reconcile_vectors(
    *,
    enqueue_missing: bool = True,
    consume_batch_limit: int = 0,
) -> dict[str, int]:
    """执行主表与真实向量表的对账，去重补写发件箱并按真实向量行数刷新 retrieval_state。"""
    settings = get_settings()
    factory = get_session_factory(settings)
    now = datetime.now(timezone.utc)

    async with factory() as session:
        pub_exam_points = int(
            (
                await session.execute(
                    select(func.count()).select_from(ExamPoint).where(ExamPoint.status == "published")
                )
            ).scalar()
            or 0
        )
        pub_questions = int(
            (
                await session.execute(
                    select(func.count()).select_from(Question).where(Question.publish_status == "published")
                )
            ).scalar()
            or 0
        )

        requeued = 0
        if enqueue_missing:
            # 查出已在发件箱中待处理的实体 ID，避免重复堆积 pending 记录
            existing_pending_ids = set(
                (
                    await session.execute(
                        select(IndexOutbox.entity_id).where(
                            IndexOutbox.entity_type == "question",
                            IndexOutbox.status.in_(["pending", "processing"]),
                        )
                    )
                )
                .scalars()
                .all()
            )
            pending_questions = (
                await session.execute(
                    select(Question).where(
                        Question.publish_status == "published",
                        Question.vector_sync_status != "synced",
                    )
                )
            ).scalars().all()
            for q in pending_questions:
                if q.id in existing_pending_ids:
                    continue
                session.add(
                    IndexOutbox(
                        entity_type="question",
                        entity_id=q.id,
                        entity_version=q.current_version,
                        op_type="upsert",
                        status="pending",
                    )
                )
                requeued += 1

        await session.flush()

        consumed_done = 0
        if consume_batch_limit > 0:
            res = await consume_index_outbox_batch(session, limit=consume_batch_limit)
            consumed_done = res["done"]

        # 真实核对 pgvector 向量表行数，不再将主表计数虚假写入 retrieval_state
        real_ep_vec_count = await count_vector_table_rows(session, "haystack_exam_points_vec")
        real_q_vec_count = await count_vector_table_rows(session, "haystack_questions_vec")

        pending_outbox = int(
            (
                await session.execute(
                    select(func.count()).select_from(IndexOutbox).where(IndexOutbox.status == "pending")
                )
            ).scalar()
            or 0
        )
        dead_letter_outbox = int(
            (
                await session.execute(
                    select(func.count()).select_from(IndexOutbox).where(IndexOutbox.status == "dead_letter")
                )
            ).scalar()
            or 0
        )

        for idx_name, real_cnt, expected_cnt in (
            ("haystack_exam_points_vec", real_ep_vec_count, pub_exam_points),
            ("haystack_questions_vec", real_q_vec_count, pub_questions),
        ):
            state = await session.get(RetrievalState, idx_name)
            if state is not None:
                state.indexed_count = real_cnt
                if real_cnt <= 0:
                    state.status = "empty"
                elif expected_cnt > 0 and real_cnt < expected_cnt:
                    state.status = "degraded"
                else:
                    state.status = "ready"
                state.last_reconciled_at = now

        await session.commit()

    report = {
        "published_exam_points": pub_exam_points,
        "indexed_exam_points": real_ep_vec_count,
        "published_questions": pub_questions,
        "indexed_questions": real_q_vec_count,
        "requeued_questions": requeued,
        "consumed_done": consumed_done,
        "pending_outbox": pending_outbox,
        "dead_letter_outbox": dead_letter_outbox,
    }
    logger.info("向量索引每日对账完成", extra={"extra_fields": report})
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="StarPlus 1.0 向量索引对账脚本")
    parser.add_argument("--no-enqueue", action="store_true", help="仅巡检报告，不补写发件箱")
    parser.add_argument("--consume", type=int, default=0, help="顺便消费指定数量的 index_outbox 任务")
    args = parser.parse_args()

    configure_logging()

    async def _run() -> None:
        try:
            report = await reconcile_vectors(
                enqueue_missing=not args.no_enqueue,
                consume_batch_limit=max(0, args.consume),
            )
            print(f"reconcile_vectors done: {report}")
        finally:
            await close_db_and_redis()

    asyncio.run(_run())


if __name__ == "__main__":
    main()
