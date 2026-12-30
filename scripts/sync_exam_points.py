"""标准考点批量向量同步脚本（消费 index_outbox 或全量同步已发布考点）。

遵循架构文档第 7.2、10.4 节：
- 业务主表 exam_points 为唯一可信源（SSOT）。
- 仅同步 status='published' 的标准考点；已发布考点持续有效。
- 向量副本表 haystack_exam_points_vec 的 Document.id 强制对齐 str(exam_point.id)。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

# 允许直接从仓库根目录运行
_API_DIR = Path(__file__).resolve().parents[1] / "apps" / "api"
if str(_API_DIR) not in sys.path:
    sys.path.insert(0, str(_API_DIR))

from sqlalchemy import select, text  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.logging import configure_logging, get_logger  # noqa: E402
from app.db.models import ExamPoint, IndexOutbox, RetrievalState  # noqa: E402
from app.db.session import close_db_and_redis, get_session_factory  # noqa: E402
from app.services.model_registry import ModelRegistryService  # noqa: E402

logger = get_logger("scripts.sync_exam_points")


def _build_exam_point_embedding_text(ep: ExamPoint) -> str:
    """组装标准考点语义编码文本，突出学科、学段、名称、定义与易错点。"""
    parts = [
        f"考点编码: {ep.code}",
        f"考点名称: {ep.name}",
        f"学科: {ep.subject} 学段: {ep.grade_level}",
    ]
    if ep.definition_md:
        parts.append(f"定义: {ep.definition_md}")
    if ep.distinguish_hint:
        parts.append(f"辨析: {ep.distinguish_hint}")
    if ep.general_tips:
        parts.append("解题策略: " + "；".join(str(x) for x in ep.general_tips[:4]))
    if ep.common_pitfalls:
        parts.append("易错点: " + "；".join(str(x) for x in ep.common_pitfalls[:4]))
    return "\n".join(parts)[:1400]


def _format_pgvector(vec: list[float]) -> str:
    return "[" + ",".join(f"{v:.6f}" for v in vec) + "]"


async def _ensure_pgvector_exam_point_table(session, dim: int = 768) -> bool:
    """在 PostgreSQL 环境下幂等创建 haystack_exam_points_vec 物理向量表与 HNSW 索引。"""
    bind = session.get_bind()
    if bind is None or bind.dialect.name != "postgresql":
        return False

    await session.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    await session.execute(
        text(
            f"""
            CREATE TABLE IF NOT EXISTS haystack_exam_points_vec (
                id UUID PRIMARY KEY,
                code VARCHAR(64) NOT NULL,
                subject VARCHAR(32) NOT NULL,
                grade_level VARCHAR(32) NOT NULL,
                content_version INTEGER NOT NULL DEFAULT 1,
                content TEXT NOT NULL,
                embedding vector({int(dim)}) NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_haystack_ep_vec_sg
            ON haystack_exam_points_vec (subject, grade_level)
            """
        )
    )
    await session.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_haystack_ep_vec_hnsw
            ON haystack_exam_points_vec
            USING hnsw (embedding vector_cosine_ops)
            """
        )
    )
    await session.commit()
    return True


async def _upsert_exam_point_vectors(
    session,
    points: list[ExamPoint],
    *,
    registry: ModelRegistryService,
    batch_size: int = 25,
    concurrency: int = 4,
) -> tuple[int, str]:
    """批量调用 Embedding 模型生成 768 维向量并并发 UPSERT 到 haystack_exam_points_vec。"""
    if not points:
        return 0, ""

    chunks = [points[i : i + batch_size] for i in range(0, len(points), batch_size)]
    sem = asyncio.Semaphore(max(1, concurrency))
    cfg = await registry.get_config(session, "embedding")
    model_name_used = ""
    total_written = 0

    async def _encode_chunk(idx: int, chunk: list[ExamPoint]) -> tuple[int, list[ExamPoint], list[str], list[list[float]], str]:
        texts = [_build_exam_point_embedding_text(ep) for ep in chunk]
        async with sem:
            for attempt in range(3):
                try:
                    vecs, mname = await registry.embed_texts_batch(
                        None,
                        texts,
                        batch_size=len(texts),
                        cfg_override=cfg,
                    )
                    return idx, chunk, texts, vecs, mname
                except Exception as exc:
                    if attempt == 2:
                        raise
                    logger.warning(
                        "批量嵌入重试",
                        extra={"extra_fields": {"batch": idx, "attempt": attempt + 1, "error": type(exc).__name__}},
                    )
                    await asyncio.sleep(1.5 * (attempt + 1))
        raise RuntimeError("unreachable")

    # 按窗口并发编码并串行安全落库（单 AsyncSession 不可并发 execute）
    window = max(1, concurrency) * 2
    upsert_sql = text(
        """
        INSERT INTO haystack_exam_points_vec
            (id, code, subject, grade_level, content_version, content, embedding, updated_at)
        VALUES
            (:id, :code, :subject, :grade_level, :content_version, :content, CAST(:embedding AS vector), NOW())
        ON CONFLICT (id) DO UPDATE SET
            code = EXCLUDED.code,
            subject = EXCLUDED.subject,
            grade_level = EXCLUDED.grade_level,
            content_version = EXCLUDED.content_version,
            content = EXCLUDED.content,
            embedding = EXCLUDED.embedding,
            updated_at = NOW()
        """
    )

    for w_start in range(0, len(chunks), window):
        w_chunks = chunks[w_start : w_start + window]
        # 每个并发协程仅使用自己的文本请求远端 API；先读取一次 cfg 避免共享 session 并发读
        results = await asyncio.gather(
            *[_encode_chunk(w_start + offset, ch) for offset, ch in enumerate(w_chunks)]
        )
        for _idx, chunk, texts, vecs, mname in sorted(results, key=lambda x: x[0]):
            if mname:
                model_name_used = mname
            params = [
                {
                    "id": ep.id,
                    "code": ep.code,
                    "subject": ep.subject,
                    "grade_level": ep.grade_level,
                    "content_version": ep.content_version,
                    "content": txt,
                    "embedding": _format_pgvector(vec),
                }
                for ep, txt, vec in zip(chunk, texts, vecs)
            ]
            await session.execute(upsert_sql, params)
            total_written += len(params)
        await session.commit()
        print(f"vector sync progress: {total_written}/{len(points)} ({model_name_used})", flush=True)

    return total_written, model_name_used


async def sync_exam_points(
    *,
    full_rebuild: bool = False,
    rebuild_vectors: bool = False,
    skip_existing: bool = False,
    dry_run: bool = False,
    batch_size: int = 16,
    concurrency: int = 4,
) -> dict[str, int | str]:
    """扫描已发布考点与 index_outbox 待同步任务，写入真实 pgvector 向量并更新审计状态。"""
    settings = get_settings()
    factory = get_session_factory(settings)
    registry = ModelRegistryService(settings)
    processed = 0
    skipped = 0
    vectors_written = 0
    embedding_model_used = ""

    async with factory() as session:
        is_pg = await _ensure_pgvector_exam_point_table(session, dim=settings.embedding_dim) if not dry_run else False

        if rebuild_vectors:
            points = (
                await session.execute(
                    select(ExamPoint)
                    .where(ExamPoint.status == "published")
                    .order_by(ExamPoint.subject, ExamPoint.grade_level, ExamPoint.code)
                )
            ).scalars().all()
            if dry_run:
                processed = len(points)
            else:
                if is_pg:
                    state = await session.get(RetrievalState, "haystack_exam_points_vec")
                    if state is not None:
                        state.status = "rebuilding"
                        await session.commit()
                    target_points = list(points)
                    if skip_existing:
                        existing_rows = (
                            await session.execute(
                                text("SELECT id, content_version FROM haystack_exam_points_vec")
                            )
                        ).all()
                        existing_map = {str(r[0]): int(r[1]) for r in existing_rows}
                        target_points = [
                            p for p in points if existing_map.get(str(p.id)) != int(p.content_version)
                        ]
                        skipped = len(points) - len(target_points)
                    vectors_written, embedding_model_used = await _upsert_exam_point_vectors(
                        session,
                        target_points,
                        registry=registry,
                        batch_size=batch_size,
                        concurrency=concurrency,
                    )
                    total_in_vec = int(
                        (await session.execute(text("SELECT COUNT(*) FROM haystack_exam_points_vec"))).scalar() or 0
                    )
                    if not embedding_model_used:
                        cfg = await registry.get_config(session, "embedding")
                        embedding_model_used = cfg.model_name if cfg and cfg.model_name else ""
                else:
                    total_in_vec = len(points)
                processed = len(points)
                # 将所有 exam_point pending outbox 顺带标记为 done
                while True:
                    pending_rows = (
                        await session.execute(
                            select(IndexOutbox)
                            .where(
                                IndexOutbox.entity_type == "exam_point",
                                IndexOutbox.status == "pending",
                            )
                            .limit(500)
                        )
                    ).scalars().all()
                    if not pending_rows:
                        break
                    for r in pending_rows:
                        r.status = "done"
                    await session.flush()

                state = await session.get(RetrievalState, "haystack_exam_points_vec")
                if state is not None:
                    state.indexed_count = total_in_vec if is_pg else processed
                    state.embedding_dim = settings.embedding_dim
                    if embedding_model_used:
                        state.embedding_model = embedding_model_used
                    state.status = "ready" if processed > 0 else "empty"
                    state.last_synced_at = datetime.now(timezone.utc)
                    state.last_reconciled_at = datetime.now(timezone.utc)
                await session.commit()
        elif full_rebuild:
            points = (
                await session.execute(
                    select(ExamPoint).where(ExamPoint.status == "published")
                )
            ).scalars().all()
            target_ids = [p.id for p in points]
            if not dry_run:
                for p in points:
                    session.add(
                        IndexOutbox(
                            entity_type="exam_point",
                            entity_id=p.id,
                            entity_version=p.content_version,
                            op_type="upsert",
                            status="pending",
                        )
                    )
                await session.commit()
            processed = len(target_ids)
        else:
            while True:
                outbox_rows = (
                    await session.execute(
                        select(IndexOutbox)
                        .where(
                            IndexOutbox.entity_type == "exam_point",
                            IndexOutbox.status == "pending",
                        )
                        .order_by(IndexOutbox.id.asc())
                        .limit(500)
                    )
                ).scalars().all()
                if not outbox_rows:
                    break

                valid_eps: list[ExamPoint] = []
                for row in outbox_rows:
                    ep = await session.get(ExamPoint, row.entity_id)
                    if ep is None or ep.content_version > row.entity_version:
                        if not dry_run:
                            row.status = "done"
                        skipped += 1
                        continue
                    valid_eps.append(ep)
                    if not dry_run:
                        row.status = "done"
                    processed += 1

                if not dry_run and is_pg and valid_eps:
                    w_cnt, mname = await _upsert_exam_point_vectors(
                        session,
                        valid_eps,
                        registry=registry,
                        batch_size=batch_size,
                        concurrency=concurrency,
                    )
                    vectors_written += w_cnt
                    if mname:
                        embedding_model_used = mname

                if dry_run:
                    break
                await session.flush()

            if not dry_run:
                state = await session.get(RetrievalState, "haystack_exam_points_vec")
                if state is not None:
                    total_pub = len(
                        (
                            await session.execute(
                                select(ExamPoint.id).where(ExamPoint.status == "published")
                            )
                        ).scalars().all()
                    )
                    state.indexed_count = total_pub
                    if embedding_model_used:
                        state.embedding_model = embedding_model_used
                    state.status = "ready" if total_pub > 0 else "empty"
                    state.last_synced_at = datetime.now(timezone.utc)
                await session.commit()

    logger.info(
        "标准考点同步完成",
        extra={
            "extra_fields": {
                "full_rebuild": full_rebuild,
                "rebuild_vectors": rebuild_vectors,
                "dry_run": dry_run,
                "processed": processed,
                "vectors_written": vectors_written,
                "embedding_model": embedding_model_used,
                "skipped": skipped,
            }
        },
    )
    return {
        "processed": processed,
        "vectors_written": vectors_written,
        "embedding_model": embedding_model_used,
        "skipped": skipped,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="StarPlus 1.0 标准考点批量向量同步工具")
    parser.add_argument("--full", action="store_true", help="将全部已发布考点重新入队 index_outbox")
    parser.add_argument("--rebuild-vectors", action="store_true", help="使用当前 Embedding 模型全量重建 pgvector 考点向量")
    parser.add_argument("--skip-existing", action="store_true", help="断点续传：跳过向量表中已存在且版本一致的考点")
    parser.add_argument("--batch-size", type=int, default=16, help="每批编码考点数量（默认 16）")
    parser.add_argument("--concurrency", type=int, default=4, help="并发批量编码请求数（默认 4）")
    parser.add_argument("--dry-run", action="store_true", help="仅统计不落库")
    args = parser.parse_args()

    configure_logging()

    async def _run() -> None:
        try:
            summary = await sync_exam_points(
                full_rebuild=args.full,
                rebuild_vectors=args.rebuild_vectors,
                skip_existing=args.skip_existing,
                dry_run=args.dry_run,
                batch_size=args.batch_size,
                concurrency=args.concurrency,
            )
            print(f"sync_exam_points done: {summary}")
        finally:
            await close_db_and_redis()

    asyncio.run(_run())


if __name__ == "__main__":
    main()
