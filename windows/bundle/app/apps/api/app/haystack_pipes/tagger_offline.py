"""离线题库防幻觉自动打标服务（三层防线：Top-10 召回 → 局部序号精选 → 白名单强校验 + 人工标签保护）。

严格遵循架构文档第 6.3–6.4、7.2、16.2（T05）节：
1. 第一层：按学段 + 学科从已发布 ExamPoint 召回 Top-10 候选并保存版本号快照。
2. 第二层：仅向精选阶段暴露局部序号 1..10（严禁暴露或输出 36 位 UUID），允许返回空列表（拒选）。
3. 第三层：调用 filter_candidates_whitelist(threshold=0.75) 越界拦截、去重、阈值过滤并还原真实 UUID；
   写入前二次核验 ExamPoint.content_version 未在打标期间发生变更；
   **严格保护 question_exam_points 中 tagged_by == "human" 的人工已确认标签不被覆盖或删除**。
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import ExamPoint, Question, QuestionExamPoint
from app.haystack_pipes.rag_pipeline import (
    CandidateScorerRetriever,
    LocalIndexMapper,
    filter_candidates_whitelist,
)
from app.services.model_registry import ModelRegistryService

logger = get_logger(__name__)


class OfflineTaggerService:
    """离线题库考点打标与人工标签保护服务。"""

    def __init__(
        self,
        model_registry: ModelRegistryService | None = None,
        *,
        threshold: float = 0.75,
    ) -> None:
        self._models = model_registry or ModelRegistryService()
        self._threshold = threshold
        self._retriever = CandidateScorerRetriever(top_k=10)
        self._mapper = LocalIndexMapper()

    async def tag_question(
        self,
        session: AsyncSession,
        *,
        question_id: uuid.UUID,
        custom_selections: list[dict[str, Any]] | None = None,
        threshold: float | None = None,
    ) -> dict[str, Any]:
        """对指定题目执行三层防幻觉打标，保护 tagged_by='human' 的人工标签。

        custom_selections 可用于测试注入（如 T05 注入越界序号/重复项/低分项/过期版本）。
        """
        eff_threshold = self._threshold if threshold is None else threshold
        question = await session.get(Question, question_id)
        if question is None:
            raise FileNotFoundError("待打标题目不存在")

        # 第一层：硬过滤召回已发布考点 Top-10，并记录本轮 content_version 快照
        ep_stmt = select(ExamPoint).where(
            ExamPoint.status == "published",
            ExamPoint.subject == question.subject,
            ExamPoint.grade_level == question.grade_level,
        )
        ep_rows = (await session.execute(ep_stmt)).scalars().all()
        if not ep_rows:
            return {
                "question_id": str(question.id),
                "question_ver": question.current_version,
                "applied": [],
                "protected_human_ids": [],
                "status": "empty_candidates",
            }

        records: list[dict[str, Any]] = []
        for ep in ep_rows:
            records.append(
                {
                    "id": str(ep.id),
                    "code": ep.code,
                    "name": ep.name,
                    "content_version": ep.content_version,
                    "_search_text": f"{ep.code} {ep.name} {ep.definition_md} {ep.distinguish_hint}",
                }
            )

        query_emb = await self._models.embed_text(session, question.stem_md)
        top10 = self._retriever.run(
            query_text=question.stem_md,
            query_embedding=query_emb,
            records=records,
        )["candidates"]

        # 第二层：局部序号 1..10 映射与精选（不含 UUID）
        mapped = self._mapper.run(candidates=top10)
        indexed_candidates: list[dict[str, Any]] = mapped["indexed_candidates"]
        selections = custom_selections if custom_selections is not None else mapped["auto_selections"]

        # 第三层：白名单强校验（越界拦截 + 去重 + >=threshold + 本地字典还原真实 UUID）
        verified = filter_candidates_whitelist(
            indexed_candidates,
            selections,
            threshold=eff_threshold,
            max_items=3,
        )

        # 读取已有绑定，识别并保护 tagged_by == "human" 的人工标签
        existing_rows = (
            await session.execute(
                select(QuestionExamPoint).where(
                    QuestionExamPoint.question_id == question.id,
                    QuestionExamPoint.question_ver == question.current_version,
                )
            )
        ).scalars().all()

        human_protected_ids: set[uuid.UUID] = {
            row.exam_point_id for row in existing_rows if row.tagged_by == "human"
        }

        # 清除旧的 haystack_ai 自动标签，绝不触碰 tagged_by == "human"
        await session.execute(
            delete(QuestionExamPoint).where(
                QuestionExamPoint.question_id == question.id,
                QuestionExamPoint.question_ver == question.current_version,
                QuestionExamPoint.tagged_by != "human",
            )
        )

        # 写入前重验 ExamPoint 最新 content_version 与发布状态（防并发修改过期快照）
        applied: list[dict[str, Any]] = []
        skipped_stale: list[str] = []
        sort_order = len(human_protected_ids) + 1

        for item in verified:
            ep_uuid = uuid.UUID(str(item["id"]))
            if ep_uuid in human_protected_ids:
                # 人工已确认标签不可被 AI 覆盖
                continue

            fresh_ep = await session.get(ExamPoint, ep_uuid)
            expected_ver = item.get("content_version")
            if (
                fresh_ep is None
                or fresh_ep.status != "published"
                or (expected_ver is not None and fresh_ep.content_version != expected_ver)
            ):
                skipped_stale.append(str(ep_uuid))
                continue

            session.add(
                QuestionExamPoint(
                    question_id=question.id,
                    question_ver=question.current_version,
                    exam_point_id=ep_uuid,
                    sort_order=sort_order,
                    confidence=float(item["confidence"]),
                    tagged_by="haystack_ai",
                )
            )
            sort_order += 1
            applied.append(
                {
                    "exam_point_id": str(ep_uuid),
                    "code": fresh_ep.code,
                    "name": fresh_ep.name,
                    "confidence": float(item["confidence"]),
                    "tagged_by": "haystack_ai",
                }
            )

        await session.flush()
        logger.info(
            "offline_tagging_done",
            extra={
                "extra_fields": {
                    "question_id": str(question.id),
                    "applied_count": len(applied),
                    "protected_human_count": len(human_protected_ids),
                    "skipped_stale_count": len(skipped_stale),
                }
            },
        )
        return {
            "question_id": str(question.id),
            "question_ver": question.current_version,
            "applied": applied,
            "protected_human_ids": [str(uid) for uid in human_protected_ids],
            "skipped_stale_ids": skipped_stale,
            "status": "ok" if applied else "needs_review",
        }
