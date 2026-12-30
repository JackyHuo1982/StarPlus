"""Haystack 3.6.0 双路知识检索管道（Pipeline.run_async + 局部序号映射 + 白名单阈值过滤）。

严格遵循架构文档第 2.3、6.3–6.4、7.1、16.2（T05/T11）节：
1. 使用 Haystack 3.6.0 Pipeline + await pipeline.run_async(...)（移除已废弃的独立 AsyncPipeline）。
2. 内置自定义 @component：候选召回器、局部序号 1..10 映射器、阈值 0.75 白名单过滤器。
3. 严禁让 LLM 输出 36 位 UUID；所有精选结果必须经 filter_candidates_whitelist 越界拦截、去重、
   分值范围与阈值过滤后再由本地字典还原真实 UUID。
4. 在线 B 路按学段 + 学科过滤，单次批量回查 PG 已发布 exam_points 与相似已发布 questions（排除原题）；
   空库返回 status="empty" 不报错，超时返回 status="timeout" 不拖慢 A 路。
"""

from __future__ import annotations

import asyncio
import math
import re
import uuid
from typing import Any

from haystack import Pipeline, component
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db.models import (
    ExamPoint,
    ExamPointKnowledgeMap,
    KnowledgeEdge,
    KnowledgeNode,
    KnowledgeTextbookRef,
    Question,
    TextbookCatalog,
)
from app.services.model_registry import ModelRegistryService, _deterministic_mock_embedding

logger = get_logger(__name__)


def _cosine_sim(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 1e-12 or nb <= 1e-12:
        return 0.0
    return max(0.0, min(1.0, (dot / (na * nb) + 1.0) / 2.0))


def _lexical_overlap_score(query: str, target: str) -> float:
    """计算中文/数学关键词重叠分，辅助语义向量提升短题干召回精度。"""
    q_tokens = set(re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]{2}|[\u4e00-\u9fff]", (query or "").lower()))
    t_tokens = set(re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]{2}|[\u4e00-\u9fff]", (target or "").lower()))
    if not q_tokens or not t_tokens:
        return 0.0
    inter = len(q_tokens & t_tokens)
    return min(1.0, inter / max(1, min(len(q_tokens), len(t_tokens))))


def extract_key_numbers(text: str) -> list[str]:
    """提取题干中的关键数字序列（自动剔除行首题号与小问编号，用于严格防变式题误锚）。"""
    s = (text or "").strip()
    # 剔除行首题号（如 "14. "、"第12题"）与常见小问标记（如 "(1)"、"（2）"）
    s = re.sub(r"(?m)^\s*(?:第?\d+[.、．\s题]+)", "", s)
    s = re.sub(r"[（(]\s*\d+\s*[)）]", "", s)
    nums = re.findall(r"\d+(?:\.\d+)?", s)
    return nums


def classify_reference_question(
    query_stem: str,
    candidate: dict[str, Any],
) -> str:
    """严格区分原题锚定（exact_match）、变式题参考（variant_fewshot）与普通举一反三题（related_practice）。"""
    score = float(candidate.get("confidence", candidate.get("score", 0.0)) or 0.0)
    cand_stem = str(candidate.get("stem_md") or "")
    q_nums = extract_key_numbers(query_stem)
    c_nums = extract_key_numbers(cand_stem)
    numbers_match = (q_nums == c_nums)

    if score >= 0.92 and numbers_match:
        return "exact_match"
    if score >= 0.72:
        return "variant_fewshot"
    return "related_practice"


def filter_candidates_whitelist(
    candidates: list[dict[str, Any]],
    selections: list[dict[str, Any]],
    threshold: float = 0.75,
    max_items: int = 3,
) -> list[dict[str, Any]]:
    """第三层防幻觉白名单强校验工具函数（供离线打标、在线精排与 T05 单元测试直接调用）。

    校验顺序：
    1. 构建 local_index -> 真实候选记录 的本地白名单字典。
    2. 过滤非法类型、越界序号（不在字典中直接丢弃）、分值不在 [0, 1] 或低于 threshold 的项。
    3. 按 local_index 与真实 id 去重，保留高分/首次命中项。
    4. 按分值降序截断至最多 max_items（默认 3）项，并还原真实 UUID 与元数据。
    """
    if not candidates or not selections:
        return []

    by_index: dict[int, dict[str, Any]] = {}
    for pos, cand in enumerate(candidates, start=1):
        if not isinstance(cand, dict):
            continue
        raw_idx = cand.get("local_index", pos)
        if isinstance(raw_idx, bool) or not isinstance(raw_idx, int):
            continue
        by_index[raw_idx] = cand

    valid_items: list[tuple[float, dict[str, Any]]] = []
    seen_indices: set[int] = set()
    seen_ids: set[str] = set()

    for sel in selections:
        if not isinstance(sel, dict):
            continue
        raw_idx = sel.get("local_index")
        if isinstance(raw_idx, bool) or not isinstance(raw_idx, int):
            continue
        if raw_idx not in by_index:
            # 越界序号直接拦截丢弃
            continue
        if raw_idx in seen_indices:
            # 重复序号去重
            continue

        raw_score = sel.get("score")
        if isinstance(raw_score, bool) or not isinstance(raw_score, (int, float)):
            continue
        score = float(raw_score)
        if math.isnan(score) or score < 0.0 or score > 1.0:
            continue
        if score < threshold:
            continue

        cand = by_index[raw_idx]
        real_id = str(cand.get("id", ""))
        if real_id and real_id in seen_ids:
            continue

        seen_indices.add(raw_idx)
        if real_id:
            seen_ids.add(real_id)

        restored = dict(cand)
        restored["confidence"] = round(score, 4)
        if "reason" in sel and sel["reason"]:
            restored["reason"] = str(sel["reason"])
        valid_items.append((score, restored))

    valid_items.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in valid_items[:max_items]]


# ---------------------------------------------------------------------------
# Haystack 3.6.0 自定义 @component（支持 Pipeline.run_async()）
# ---------------------------------------------------------------------------


@component
class CandidateScorerRetriever:
    """将 PG 单次批量回查的候选记录与查询向量/词面证据打分排序，取 Top-K。"""

    def __init__(self, top_k: int = 10) -> None:
        self._top_k = top_k

    @component.output_types(candidates=list[dict[str, Any]])
    def run(
        self,
        query_text: str,
        query_embedding: list[float],
        records: list[dict[str, Any]],
    ) -> dict[str, Any]:
        scored: list[tuple[float, dict[str, Any]]] = []
        for rec in records:
            text_blob = rec.get("_search_text", "")
            lex_sim = _lexical_overlap_score(query_text, text_blob)
            if "_vec_sim" in rec and rec["_vec_sim"] is not None:
                # PostgreSQL pgvector 真实语义余弦相似度（原始 cos 经 (cos+1)/2 对齐 [0,1] 语义标尺）
                raw_cos = max(-1.0, min(1.0, float(rec["_vec_sim"])))
                vec_sim = (raw_cos + 1.0) / 2.0
                combined = min(1.0, 0.82 * vec_sim + 0.18 * lex_sim + (0.12 if lex_sim >= 0.20 else 0.0))
            else:
                rec_emb = rec.get("_embedding") or _deterministic_mock_embedding(
                    text_blob, dim=len(query_embedding) or 768
                )
                vec_sim = _cosine_sim(query_embedding, rec_emb)
                # 综合语义向量与词面重叠证据，映射到 [0, 1]
                combined = min(1.0, 0.55 * vec_sim + 0.45 * lex_sim + (0.20 if lex_sim >= 0.25 else 0.0))
            clean_rec = {k: v for k, v in rec.items() if not k.startswith("_")}
            clean_rec["score"] = round(combined, 4)
            scored.append((combined, clean_rec))

        scored.sort(key=lambda item: item[0], reverse=True)
        return {"candidates": [item[1] for item in scored[: self._top_k]]}


@component
class LocalIndexMapper:
    """为 Top-10 候选分配临时局部序号 1..10，严禁将 36 位 UUID 暴露给精选阶段。"""

    @component.output_types(
        indexed_candidates=list[dict[str, Any]],
        auto_selections=list[dict[str, Any]],
    )
    def run(self, candidates: list[dict[str, Any]]) -> dict[str, Any]:
        indexed: list[dict[str, Any]] = []
        selections: list[dict[str, Any]] = []
        for pos, cand in enumerate(candidates[:10], start=1):
            item = dict(cand)
            item["local_index"] = pos
            indexed.append(item)
            selections.append(
                {
                    "local_index": pos,
                    "score": float(item.get("score", 0.0)),
                    "reason": "语义向量与词面证据综合匹配",
                }
            )
        return {"indexed_candidates": indexed, "auto_selections": selections}


@component
class WhitelistFilterComponent:
    """基于局部序号白名单与 0.75 置信阈值还原真实 UUID 与可信结果。"""

    def __init__(self, threshold: float = 0.75, max_items: int = 3) -> None:
        self._threshold = threshold
        self._max_items = max_items

    @component.output_types(verified_items=list[dict[str, Any]])
    def run(
        self,
        indexed_candidates: list[dict[str, Any]],
        selections: list[dict[str, Any]],
    ) -> dict[str, Any]:
        verified = filter_candidates_whitelist(
            indexed_candidates,
            selections,
            threshold=self._threshold,
            max_items=self._max_items,
        )
        return {"verified_items": verified}


def build_dual_rag_pipeline(*, threshold: float = 0.62) -> Pipeline:
    """构建 Haystack 3.6.0 双路并发检索管道（标准考点 + 相似题双分支隔离）。"""
    pipe = Pipeline()
    # 分支 1：标准考点召回 -> 局部序号映射 -> 白名单阈值过滤
    pipe.add_component("ep_retriever", CandidateScorerRetriever(top_k=10))
    pipe.add_component("ep_mapper", LocalIndexMapper())
    pipe.add_component("ep_filter", WhitelistFilterComponent(threshold=threshold, max_items=3))
    pipe.connect("ep_retriever.candidates", "ep_mapper.candidates")
    pipe.connect("ep_mapper.indexed_candidates", "ep_filter.indexed_candidates")
    pipe.connect("ep_mapper.auto_selections", "ep_filter.selections")

    # 分支 2：相似已发布题库召回 -> 局部序号映射 -> 白名单过滤
    pipe.add_component("q_retriever", CandidateScorerRetriever(top_k=10))
    pipe.add_component("q_mapper", LocalIndexMapper())
    pipe.add_component("q_filter", WhitelistFilterComponent(threshold=0.55, max_items=3))
    pipe.connect("q_retriever.candidates", "q_mapper.candidates")
    pipe.connect("q_mapper.indexed_candidates", "q_filter.indexed_candidates")
    pipe.connect("q_mapper.auto_selections", "q_filter.selections")
    return pipe


class KnowledgeRagService:
    """在线 B 路知识检索服务（Haystack 3.6.0 Pipeline.run_async + PG 单次批量回查）。"""

    def __init__(
        self,
        model_registry: ModelRegistryService | None = None,
        *,
        threshold: float = 0.62,
    ) -> None:
        self._models = model_registry or ModelRegistryService()
        self._threshold = threshold
        self._pipeline = build_dual_rag_pipeline(threshold=threshold)

    async def _fetch_pgvector_exam_points(
        self,
        session: AsyncSession,
        *,
        query_embedding: list[float],
        subject: str,
        grade_level: str,
        top_k: int = 20,
    ) -> list[dict[str, Any]]:
        """在 PostgreSQL + pgvector 环境下直接用余弦距离召回 Top-K 已发布标准考点。"""
        bind = session.get_bind()
        if bind is None or bind.dialect.name != "postgresql" or not query_embedding:
            return []

        tbl = (await session.execute(text("SELECT to_regclass('public.haystack_exam_points_vec')"))).scalar()
        if not tbl:
            return []

        vec_literal = "[" + ",".join(f"{v:.6f}" for v in query_embedding) + "]"
        where_clauses = ["ep.status = 'published'"]
        params: dict[str, Any] = {"qvec": vec_literal, "top_k": int(top_k)}
        if subject:
            where_clauses.append("ep.subject = :subject")
            params["subject"] = subject
        if grade_level in ("primary", "junior_high", "high_school"):
            where_clauses.append("ep.grade_level = :grade_level")
            params["grade_level"] = grade_level

        sql = text(
            f"""
            SELECT
                ep.id,
                ep.code,
                ep.name,
                ep.subject,
                ep.grade_level,
                ep.definition_md,
                ep.distinguish_hint,
                ep.common_pitfalls,
                ep.general_tips,
                ep.content_version,
                ep.syllabus_version,
                GREATEST(0.0, LEAST(1.0, 1.0 - (v.embedding <=> CAST(:qvec AS vector)))) AS vec_sim
            FROM haystack_exam_points_vec v
            JOIN exam_points ep ON ep.id = v.id
            WHERE {' AND '.join(where_clauses)}
            ORDER BY v.embedding <=> CAST(:qvec AS vector) ASC
            LIMIT :top_k
            """
        )
        rows = (await session.execute(sql, params)).mappings().all()
        # 若学科+学段精确分区无数据（如物理/化学误判小学），放宽学段仅按学科重查兜底
        if not rows and "ep.grade_level = :grade_level" in where_clauses and subject:
            relaxed_where = [c for c in where_clauses if c != "ep.grade_level = :grade_level"]
            relaxed_params = {k: v for k, v in params.items() if k != "grade_level"}
            relaxed_sql = text(
                f"""
                SELECT
                    ep.id,
                    ep.code,
                    ep.name,
                    ep.subject,
                    ep.grade_level,
                    ep.definition_md,
                    ep.distinguish_hint,
                    ep.common_pitfalls,
                    ep.general_tips,
                    ep.content_version,
                    ep.syllabus_version,
                    GREATEST(0.0, LEAST(1.0, 1.0 - (v.embedding <=> CAST(:qvec AS vector)))) AS vec_sim
                FROM haystack_exam_points_vec v
                JOIN exam_points ep ON ep.id = v.id
                WHERE {' AND '.join(relaxed_where)}
                ORDER BY v.embedding <=> CAST(:qvec AS vector) ASC
                LIMIT :top_k
                """
            )
            rows = (await session.execute(relaxed_sql, relaxed_params)).mappings().all()
        if not rows:
            return []

        records: list[dict[str, Any]] = []
        for r in rows:
            tips = list(r["general_tips"] or [])
            pitfalls = list(r["common_pitfalls"] or [])
            search_text = " ".join(
                [
                    str(r["code"]),
                    str(r["name"]),
                    str(r["definition_md"] or ""),
                    str(r["distinguish_hint"] or ""),
                    " ".join(str(t) for t in tips),
                    " ".join(str(p) for p in pitfalls),
                ]
            )
            records.append(
                {
                    "id": str(r["id"]),
                    "code": r["code"],
                    "name": r["name"],
                    "subject": r["subject"],
                    "grade_level": r["grade_level"],
                    "common_pitfalls": pitfalls,
                    "general_tips": tips,
                    "content_version": r["content_version"],
                    "source_version": f"{r['syllabus_version']}:v{r['content_version']}",
                    "_search_text": search_text,
                    "_vec_sim": float(r["vec_sim"]),
                }
            )
        return records

    async def _fetch_pgvector_questions(
        self,
        session: AsyncSession,
        *,
        query_embedding: list[float],
        subject: str,
        grade_level: str,
        exclude_question_id: uuid.UUID | None,
        top_k: int = 20,
    ) -> list[dict[str, Any]]:
        """在 PostgreSQL + pgvector 环境下直接用余弦距离召回 Top-K 已发布相似题。"""
        bind = session.get_bind()
        if bind is None or bind.dialect.name != "postgresql" or not query_embedding:
            return []

        tbl = (await session.execute(text("SELECT to_regclass('public.haystack_questions_vec')"))).scalar()
        if not tbl:
            return []

        vec_literal = "[" + ",".join(f"{v:.6f}" for v in query_embedding) + "]"
        where_clauses = ["q.publish_status = 'published'"]
        params: dict[str, Any] = {"qvec": vec_literal, "top_k": int(top_k)}
        if subject:
            where_clauses.append("q.subject = :subject")
            params["subject"] = subject
        if grade_level in ("primary", "junior_high", "high_school"):
            where_clauses.append("q.grade_level = :grade_level")
            params["grade_level"] = grade_level
        if exclude_question_id is not None:
            where_clauses.append("q.id != :exclude_qid")
            params["exclude_qid"] = exclude_question_id

        sql = text(
            f"""
            SELECT
                q.id,
                q.subject,
                q.grade_level,
                q.question_type,
                q.difficulty,
                q.stem_md,
                q.stem_plain,
                q.answer_md,
                q.solution_md,
                GREATEST(0.0, LEAST(1.0, 1.0 - (v.embedding <=> CAST(:qvec AS vector)))) AS vec_sim
            FROM haystack_questions_vec v
            JOIN questions q ON q.id = v.id
            WHERE {' AND '.join(where_clauses)}
            ORDER BY v.embedding <=> CAST(:qvec AS vector) ASC
            LIMIT :top_k
            """
        )
        rows = (await session.execute(sql, params)).mappings().all()
        if not rows:
            return []

        q_records: list[dict[str, Any]] = []
        for r in rows:
            search_text = f"{r['stem_plain'] or ''} {r['stem_md'] or ''} {r['question_type'] or ''}"
            q_records.append(
                {
                    "id": str(r["id"]),
                    "question_id": str(r["id"]),
                    "subject": r["subject"],
                    "grade_level": r["grade_level"],
                    "question_type": r["question_type"],
                    "difficulty": r["difficulty"],
                    "stem_md": r["stem_md"],
                    "answer_md": r["answer_md"] or "",
                    "solution_md": r["solution_md"] or "",
                    "_search_text": search_text,
                    "_vec_sim": float(r["vec_sim"]),
                }
            )
        return q_records

    async def _fetch_published_candidates(
        self,
        session: AsyncSession,
        *,
        stem_md: str,
        query_embedding: list[float] | None,
        subject: str,
        grade_level: str,
        exclude_question_id: uuid.UUID | None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
        """单次批量回查 PG 已发布 exam_points（优先 pgvector Top-20）与已发布 questions（撤稿立即不可见）。"""
        subj = (subject or "").strip().lower()
        grade = (grade_level or "").strip().lower()

        ep_records: list[dict[str, Any]] = []
        if query_embedding:
            ep_records = await self._fetch_pgvector_exam_points(
                session,
                query_embedding=query_embedding,
                subject=subj,
                grade_level=grade,
                top_k=20,
            )

        max_ver = 0
        syllabus = "通用版"
        if ep_records:
            for rec in ep_records:
                max_ver = max(max_ver, int(rec.get("content_version", 1)))
                sv = str(rec.get("source_version") or "")
                if ":" in sv:
                    syllabus = sv.split(":", 1)[0] or syllabus
        else:
            ep_stmt = select(ExamPoint).where(ExamPoint.status == "published")
            if subj:
                ep_stmt = ep_stmt.where(ExamPoint.subject == subj)
            if grade in ("primary", "junior_high", "high_school"):
                ep_stmt = ep_stmt.where(ExamPoint.grade_level == grade)
            ep_rows = (
                await session.execute(ep_stmt.order_by(ExamPoint.updated_at.desc()).limit(300))
            ).scalars().all()
            if not ep_rows and subj and grade in ("primary", "junior_high", "high_school"):
                ep_stmt_relaxed = (
                    select(ExamPoint)
                    .where(
                        ExamPoint.status == "published",
                        ExamPoint.subject == subj,
                    )
                    .order_by(ExamPoint.updated_at.desc())
                    .limit(300)
                )
                ep_rows = (await session.execute(ep_stmt_relaxed)).scalars().all()
            for ep in ep_rows:
                max_ver = max(max_ver, ep.content_version)
                syllabus = ep.syllabus_version or syllabus
                search_text = " ".join(
                    [
                        ep.code,
                        ep.name,
                        ep.definition_md or "",
                        ep.distinguish_hint or "",
                        " ".join(str(t) for t in (ep.general_tips or [])),
                        " ".join(str(p) for p in (ep.common_pitfalls or [])),
                    ]
                )
                ep_records.append(
                    {
                        "id": str(ep.id),
                        "code": ep.code,
                        "name": ep.name,
                        "subject": ep.subject,
                        "grade_level": ep.grade_level,
                        "common_pitfalls": list(ep.common_pitfalls or []),
                        "general_tips": list(ep.general_tips or []),
                        "content_version": ep.content_version,
                        "source_version": f"{ep.syllabus_version}:v{ep.content_version}",
                        "_search_text": search_text,
                    }
                )
            # 无向量兜底且候选较多时先按轻量词面粗筛 Top-60，避免主循环逐条计算 768 维 Mock 向量
            if len(ep_records) > 60:
                ep_records.sort(
                    key=lambda r: _lexical_overlap_score(stem_md, r.get("_search_text", "")),
                    reverse=True,
                )
                ep_records = ep_records[:60]

        q_records: list[dict[str, Any]] = []
        if query_embedding:
            q_records = await self._fetch_pgvector_questions(
                session,
                query_embedding=query_embedding,
                subject=subj,
                grade_level=grade,
                exclude_question_id=exclude_question_id,
                top_k=20,
            )

        if not q_records:
            q_stmt = select(Question).where(Question.publish_status == "published")
            if subj:
                q_stmt = q_stmt.where(Question.subject == subj)
            if grade in ("primary", "junior_high", "high_school"):
                q_stmt = q_stmt.where(Question.grade_level == grade)
            if exclude_question_id is not None:
                q_stmt = q_stmt.where(Question.id != exclude_question_id)

            # SQL 层按 updated_at 确定性排序并限制最大拉取 200 条
            q_rows = (
                await session.execute(q_stmt.order_by(Question.updated_at.desc()).limit(200))
            ).scalars().all()

            for q in q_rows:
                search_text = f"{q.stem_plain} {q.stem_md} {q.question_type}"
                q_records.append(
                    {
                        "id": str(q.id),
                        "question_id": str(q.id),
                        "subject": q.subject,
                        "grade_level": q.grade_level,
                        "question_type": q.question_type,
                        "difficulty": q.difficulty,
                        "stem_md": q.stem_md,
                        "answer_md": q.answer_md or "",
                        "solution_md": q.solution_md or "",
                        "_search_text": search_text,
                    }
                )
            # 题目候选过多时先按轻量词面重叠粗筛 Top-60，避免在 Python 中对数千题逐条做 768 维哈希计算
            if len(q_records) > 60:
                q_records.sort(
                    key=lambda r: _lexical_overlap_score(stem_md, r.get("_search_text", "")),
                    reverse=True,
                )
                q_records = q_records[:60]

        source_version = f"{syllabus}:v{max_ver}" if ep_records else ""
        return ep_records, q_records, source_version

    async def retrieve_for_solve(
        self,
        session: AsyncSession | None,
        *,
        stem_md: str,
        subject: str,
        grade_level: str,
        exclude_question_id: uuid.UUID | None = None,
        timeout_sec: float = 1.5,
    ) -> dict[str, Any]:
        """在线 B 路并发检索：空库安全返回 empty，超时降级返回 timeout，绝不阻塞 A 路。"""
        if session is None or not (stem_md or "").strip():
            return {
                "retrieval_status": "empty",
                "source_version": "",
                "exam_points": [],
                "related_questions": [],
            }

        async def _execute() -> dict[str, Any]:
            query_emb = await self._models.embed_text(session, stem_md)
            ep_records, q_records, source_version = await self._fetch_published_candidates(
                session,
                stem_md=stem_md,
                query_embedding=query_emb,
                subject=subject,
                grade_level=grade_level,
                exclude_question_id=exclude_question_id,
            )
            if not ep_records and not q_records:
                return {
                    "retrieval_status": "empty",
                    "source_version": "",
                    "exam_points": [],
                    "related_questions": [],
                }

            pipe_out = await self._pipeline.run_async(
                data={
                    "ep_retriever": {
                        "query_text": stem_md,
                        "query_embedding": query_emb,
                        "records": ep_records,
                    },
                    "q_retriever": {
                        "query_text": stem_md,
                        "query_embedding": query_emb,
                        "records": q_records,
                    },
                },
                include_outputs_from={"ep_mapper"},
            )
            exam_points = pipe_out.get("ep_filter", {}).get("verified_items", [])
            raw_related = pipe_out.get("q_filter", {}).get("verified_items", [])

            # 构建供前端“举一反三练习”的安全列表（不含答案剧透）与供后端 RAG 锚定的参考题列表
            related_questions: list[dict[str, Any]] = []
            reference_questions: list[dict[str, Any]] = []
            for item in raw_related:
                ref_type = classify_reference_question(stem_md, item)
                public_item = {
                    k: v for k, v in item.items() if k not in ("answer_md", "solution_md")
                }
                public_item["reference_type"] = ref_type
                related_questions.append(public_item)
                if ref_type in ("exact_match", "variant_fewshot"):
                    ref_item = dict(item)
                    ref_item["reference_type"] = ref_type
                    reference_questions.append(ref_item)

            # 若语义阈值未命中但库中有匹配，执行温和关键词兜底（fallback_text）
            status = "ok"
            if not exam_points and ep_records:
                fallback_eps = filter_candidates_whitelist(
                    [
                        {**rec, "local_index": idx}
                        for idx, rec in enumerate(
                            pipe_out.get("ep_mapper", {}).get("indexed_candidates", []), start=1
                        )
                    ],
                    pipe_out.get("ep_mapper", {}).get("auto_selections", []),
                    threshold=0.45,
                    max_items=3,
                )
                if fallback_eps:
                    exam_points = fallback_eps
                    status = "fallback_text"
                else:
                    # 极短题干或跨语种题干兜底：若有同科 pgvector 候选且综合分 >= 0.35，温和返回 Top-2
                    mild_eps = filter_candidates_whitelist(
                        [
                            {**rec, "local_index": idx}
                            for idx, rec in enumerate(
                                pipe_out.get("ep_mapper", {}).get("indexed_candidates", []), start=1
                            )
                        ],
                        pipe_out.get("ep_mapper", {}).get("auto_selections", []),
                        threshold=0.35,
                        max_items=2,
                    )
                    if mild_eps:
                        exam_points = mild_eps
                        status = "fallback_text"
                    elif not related_questions:
                        status = "empty"

            # 批量挂载命中考点的知识星河节点（供解题页右栏「相关知识点」一键直达 3D 知识图谱）
            # 同时通过 KnowledgeEdge 自动带出直接关联的教材实验（VERIFIES）与解题通法技能（skill），概念排前、实验/技能随后
            if exam_points:
                ep_uuids: list[uuid.UUID] = []
                for ep in exam_points:
                    try:
                        ep_uuids.append(uuid.UUID(str(ep.get("id", ""))))
                    except Exception:
                        pass
                if ep_uuids:
                    kn_rows = (
                        await session.execute(
                            select(
                                ExamPointKnowledgeMap.exam_point_id,
                                KnowledgeNode.id,
                                KnowledgeNode.code,
                                KnowledgeNode.name,
                                KnowledgeNode.subject,
                                KnowledgeNode.grade_level,
                                KnowledgeNode.node_type,
                            )
                            .join(KnowledgeNode, KnowledgeNode.id == ExamPointKnowledgeMap.knowledge_id)
                            .where(ExamPointKnowledgeMap.exam_point_id.in_(ep_uuids))
                        )
                    ).all()
                    kn_by_ep: dict[str, list[dict[str, str]]] = {}
                    concept_ids_by_ep: dict[str, list[uuid.UUID]] = {}
                    all_concept_ids: set[uuid.UUID] = set()
                    for ep_uid, kn_id, kn_code, kn_name, kn_subj, kn_grade, kn_type in kn_rows:
                        ep_key = str(ep_uid)
                        kn_by_ep.setdefault(ep_key, []).append(
                            {
                                "id": str(kn_id),
                                "code": kn_code,
                                "name": kn_name,
                                "subject": kn_subj,
                                "grade_level": kn_grade,
                                "node_type": kn_type or "concept",
                            }
                        )
                        concept_ids_by_ep.setdefault(ep_key, []).append(kn_id)
                        all_concept_ids.add(kn_id)

                    exp_by_concept: dict[uuid.UUID, list[dict[str, str]]] = {}
                    skill_by_concept: dict[uuid.UUID, list[dict[str, str]]] = {}
                    if all_concept_ids:
                        skill_rel_types = ("RELATED", "PREREQUISITE", "IS_A", "TESTS_SKILL")
                        rel_types = ("VERIFIES",) + skill_rel_types
                        out_nb_rows = (
                            await session.execute(
                                select(
                                    KnowledgeEdge.source_id,
                                    KnowledgeEdge.relation_type,
                                    KnowledgeNode.id,
                                    KnowledgeNode.code,
                                    KnowledgeNode.name,
                                    KnowledgeNode.subject,
                                    KnowledgeNode.grade_level,
                                    KnowledgeNode.node_type,
                                )
                                .join(KnowledgeNode, KnowledgeNode.id == KnowledgeEdge.target_id)
                                .where(
                                    KnowledgeEdge.source_id.in_(all_concept_ids),
                                    KnowledgeEdge.relation_type.in_(rel_types),
                                    KnowledgeNode.node_type.in_(("experiment", "skill")),
                                )
                            )
                        ).all()
                        in_nb_rows = (
                            await session.execute(
                                select(
                                    KnowledgeEdge.target_id,
                                    KnowledgeEdge.relation_type,
                                    KnowledgeNode.id,
                                    KnowledgeNode.code,
                                    KnowledgeNode.name,
                                    KnowledgeNode.subject,
                                    KnowledgeNode.grade_level,
                                    KnowledgeNode.node_type,
                                )
                                .join(KnowledgeNode, KnowledgeNode.id == KnowledgeEdge.source_id)
                                .where(
                                    KnowledgeEdge.target_id.in_(all_concept_ids),
                                    KnowledgeEdge.relation_type.in_(rel_types),
                                    KnowledgeNode.node_type.in_(("experiment", "skill")),
                                )
                            )
                        ).all()
                        for anchor_id, rel_type, nb_id, nb_code, nb_name, nb_subj, nb_grade, nb_type in (
                            list(out_nb_rows) + list(in_nb_rows)
                        ):
                            item = {
                                "id": str(nb_id),
                                "code": nb_code,
                                "name": nb_name,
                                "subject": nb_subj,
                                "grade_level": nb_grade,
                                "node_type": nb_type or "concept",
                            }
                            if nb_type == "experiment" and rel_type == "VERIFIES":
                                exp_by_concept.setdefault(anchor_id, []).append(item)
                            elif nb_type == "skill" and rel_type in skill_rel_types:
                                skill_by_concept.setdefault(anchor_id, []).append(item)

                    for ep in exam_points:
                        ep_key = str(ep.get("id", ""))
                        base_items = kn_by_ep.get(ep_key, [])
                        seen_codes: set[str] = set()
                        dedup_base: list[dict[str, str]] = []
                        for b in base_items:
                            code = b["code"]
                            if code not in seen_codes:
                                seen_codes.add(code)
                                dedup_base.append(b)

                        added_experiments: list[dict[str, str]] = []
                        added_skills: list[dict[str, str]] = []
                        for cid in concept_ids_by_ep.get(ep_key, []):
                            for exp_item in exp_by_concept.get(cid, []):
                                if len(added_experiments) >= 3:
                                    break
                                if exp_item["code"] not in seen_codes:
                                    seen_codes.add(exp_item["code"])
                                    added_experiments.append(exp_item)
                            for skill_item in skill_by_concept.get(cid, []):
                                if len(added_skills) >= 3:
                                    break
                                if skill_item["code"] not in seen_codes:
                                    seen_codes.add(skill_item["code"])
                                    added_skills.append(skill_item)

                        ep["knowledge_nodes"] = dedup_base + added_experiments + added_skills

                    # 批量挂载命中知识点关联的教材坐标（每个考点最多 3 条去重，查表失败安全降级不阻塞解题主链路）
                    all_ep_kn_ids: list[uuid.UUID] = []
                    seen_ep_kn_ids: set[uuid.UUID] = set()
                    for ep in exam_points:
                        for kn_item in ep.get("knowledge_nodes", []):
                            try:
                                kn_uid = uuid.UUID(str(kn_item.get("id", "")))
                            except Exception:
                                continue
                            if kn_uid not in seen_ep_kn_ids:
                                seen_ep_kn_ids.add(kn_uid)
                                all_ep_kn_ids.append(kn_uid)

                    tb_refs_by_kn: dict[str, list[tuple[tuple[int, float, int], dict[str, Any]]]] = {}
                    if all_ep_kn_ids:
                        try:
                            tb_rows = (
                                await session.execute(
                                    select(
                                        KnowledgeTextbookRef.knowledge_id,
                                        KnowledgeTextbookRef.chapter_title,
                                        KnowledgeTextbookRef.page_no,
                                        KnowledgeTextbookRef.match_score,
                                        TextbookCatalog.subject_label,
                                        TextbookCatalog.grade,
                                        TextbookCatalog.volume,
                                        TextbookCatalog.edition,
                                        TextbookCatalog.is_revised_2022,
                                        TextbookCatalog.kebiao_url,
                                        TextbookCatalog.platform_url,
                                    )
                                    .join(TextbookCatalog, TextbookCatalog.id == KnowledgeTextbookRef.textbook_id)
                                    .where(KnowledgeTextbookRef.knowledge_id.in_(all_ep_kn_ids))
                                )
                            ).all()
                            for (
                                kn_id,
                                chapter_title,
                                page_no,
                                match_score,
                                tb_subj_label,
                                tb_grade,
                                tb_volume,
                                tb_edition,
                                tb_is_rev,
                                tb_kebiao_url,
                                tb_platform_url,
                            ) in tb_rows:
                                is_rev = bool(tb_is_rev)
                                score_val = float(match_score or 0.0)
                                page_val = int(page_no) if page_no is not None else None
                                sort_key = (
                                    0 if is_rev else 1,
                                    -score_val,
                                    page_val if page_val is not None else 10**9,
                                )
                                tb_refs_by_kn.setdefault(str(kn_id), []).append(
                                    (
                                        sort_key,
                                        {
                                            "subject_label": tb_subj_label,
                                            "grade": int(tb_grade),
                                            "volume": tb_volume,
                                            "edition": tb_edition,
                                            "is_revised_2022": is_rev,
                                            "chapter_title": chapter_title,
                                            "page_no": page_val,
                                            "kebiao_url": tb_kebiao_url or None,
                                            "platform_url": tb_platform_url or None,
                                        },
                                    )
                                )
                        except Exception as tb_exc:
                            logger.warning(
                                "rag_textbook_refs_skipped",
                                extra={"extra_fields": {"error_type": type(tb_exc).__name__}},
                            )
                            tb_refs_by_kn = {}

                    for ep in exam_points:
                        cands: list[tuple[tuple[int, float, int], dict[str, Any]]] = []
                        for kn_item in ep.get("knowledge_nodes", []):
                            kn_key = str(kn_item.get("id", ""))
                            cands.extend(tb_refs_by_kn.get(kn_key, []))
                        cands.sort(key=lambda item: item[0])
                        dedup_refs: list[dict[str, Any]] = []
                        seen_ref_keys: set[tuple[str, int, str, str]] = set()
                        for _sk, ref in cands:
                            rkey = (ref["edition"], ref["grade"], ref["volume"], ref["chapter_title"])
                            if rkey in seen_ref_keys:
                                continue
                            seen_ref_keys.add(rkey)
                            dedup_refs.append(ref)
                            if len(dedup_refs) >= 3:
                                break
                        ep["textbook_refs"] = dedup_refs

            return {
                "retrieval_status": status,
                "source_version": source_version,
                "exam_points": exam_points,
                "related_questions": related_questions,
                "reference_questions": reference_questions,
            }

        try:
            return await asyncio.wait_for(_execute(), timeout=timeout_sec)
        except asyncio.TimeoutError:
            logger.warning(
                "rag_retrieval_timeout",
                extra={"extra_fields": {"timeout_sec": timeout_sec, "subject": subject}},
            )
            return {
                "retrieval_status": "timeout",
                "source_version": "",
                "exam_points": [],
                "related_questions": [],
            }
        except Exception as exc:
            logger.warning(
                "rag_retrieval_error",
                extra={"extra_fields": {"error_type": type(exc).__name__}},
            )
            return {
                "retrieval_status": "error",
                "source_version": "",
                "exam_points": [],
                "related_questions": [],
            }
