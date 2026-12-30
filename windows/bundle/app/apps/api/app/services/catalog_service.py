"""公共考点体系、题库发布（含 index_outbox 事务发件箱）、DAG 知识图谱与错题本服务。

严格遵循架构文档第 7.2、7.4、8.4、10.4、12.1 节：
1. 公共考点（exam_points）：支持新增、编辑与版本发布，持续有效，严禁停用/删除操作。
2. 题库（questions）：支持 CRUD、版本留痕（question_versions）、审核发布与撤稿，同事务写入 index_outbox。
3. 知识点图谱（knowledge_nodes / knowledge_edges）：新增边强制调用 add_knowledge_edge_safe 防环。
4. 错题本（user_mistakes / mistake_attempts）：强校验 user_id，published_qid 与 private_stem_md 二选一，
   按 1/3/7 天艾宾浩斯间隔更新 next_review_at。
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.dag import add_knowledge_edge_safe, get_prerequisite_ancestors
from app.db.models import (
    ExamPoint,
    IndexOutbox,
    KnowledgeEdge,
    KnowledgeNode,
    MistakeAttempt,
    Question,
    QuestionVersion,
    UserMistake,
)
from app.schemas.catalog import (
    ExamPointCreate,
    ExamPointUpdate,
    KnowledgeEdgeCreate,
    KnowledgeNodeCreate,
    MistakeAttemptCreate,
    QuestionCreate,
    QuestionUpdate,
    UserMistakeCreate,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_stem_plain(stem_md: str) -> str:
    text = re.sub(r"\$+", "", stem_md or "")
    text = re.sub(r"\\[a-zA-Z]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _compute_content_hash(subject: str, grade_level: str, stem_plain: str) -> str:
    payload = f"{subject.strip().lower()}|{grade_level.strip().lower()}|{stem_plain.strip().lower()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# 艾宾浩斯起步复习间隔（天）
_REVIEW_INTERVAL_DAYS = (1, 3, 7, 14, 30)


class CatalogService:
    """公共考点、题库、DAG 知识图谱与错题本业务服务。"""

    # ------------------------------------------------------------------
    # 1. 公共考点 CRUD 与版本发布（严禁停用/删除）
    # ------------------------------------------------------------------

    async def list_exam_points(
        self,
        session: AsyncSession,
        *,
        subject: str | None = None,
        grade_level: str | None = None,
        syllabus_version: str | None = None,
    ) -> list[ExamPoint]:
        stmt = select(ExamPoint).order_by(ExamPoint.subject, ExamPoint.code)
        if subject:
            stmt = stmt.where(ExamPoint.subject == subject)
        if grade_level:
            stmt = stmt.where(ExamPoint.grade_level == grade_level)
        if syllabus_version:
            stmt = stmt.where(ExamPoint.syllabus_version == syllabus_version)
        return list((await session.execute(stmt)).scalars().all())

    async def get_exam_point(
        self,
        session: AsyncSession,
        exam_point_id: uuid.UUID,
    ) -> ExamPoint | None:
        return await session.get(ExamPoint, exam_point_id)

    async def create_exam_point(
        self,
        session: AsyncSession,
        payload: ExamPointCreate | dict[str, Any],
    ) -> ExamPoint:
        data = (
            payload
            if isinstance(payload, ExamPointCreate)
            else ExamPointCreate.model_validate(payload)
        )
        ep = ExamPoint(
            code=data.code.strip(),
            name=data.name.strip(),
            subject=data.subject.strip().lower(),
            grade_level=data.grade_level,
            syllabus_version=data.syllabus_version.strip() or "通用版",
            definition_md=data.definition_md,
            distinguish_hint=data.distinguish_hint,
            common_pitfalls=list(data.common_pitfalls),
            general_tips=list(data.general_tips),
            content_version=1,
            status="published",
        )
        session.add(ep)
        await session.flush()

        # 同事务写入 index_outbox 待同步向量
        session.add(
            IndexOutbox(
                entity_type="exam_point",
                entity_id=ep.id,
                entity_version=ep.content_version,
                op_type="upsert",
                status="pending",
            )
        )
        await session.flush()
        return ep

    async def update_exam_point(
        self,
        session: AsyncSession,
        exam_point_id: uuid.UUID,
        payload: ExamPointUpdate | dict[str, Any],
    ) -> ExamPoint:
        """更新公共考点并递增 content_version（同事务写 index_outbox，持续有效不可停用）。"""
        data = (
            payload
            if isinstance(payload, ExamPointUpdate)
            else ExamPointUpdate.model_validate(payload)
        )
        ep = await session.get(ExamPoint, exam_point_id)
        if ep is None:
            raise FileNotFoundError("公共考点不存在")

        if data.name is not None:
            ep.name = data.name.strip()
        if data.definition_md is not None:
            ep.definition_md = data.definition_md
        if data.distinguish_hint is not None:
            ep.distinguish_hint = data.distinguish_hint
        if data.common_pitfalls is not None:
            ep.common_pitfalls = list(data.common_pitfalls)
        if data.general_tips is not None:
            ep.general_tips = list(data.general_tips)

        ep.content_version += 1
        ep.status = "published"
        await session.flush()

        session.add(
            IndexOutbox(
                entity_type="exam_point",
                entity_id=ep.id,
                entity_version=ep.content_version,
                op_type="upsert",
                status="pending",
            )
        )
        await session.flush()
        return ep

    # ------------------------------------------------------------------
    # 2. 公共题库 CRUD、审核发布与撤稿（同事务写 index_outbox）
    # ------------------------------------------------------------------

    async def list_questions(
        self,
        session: AsyncSession,
        *,
        subject: str | None = None,
        grade_level: str | None = None,
        publish_status: str | None = None,
        limit: int = 100,
    ) -> list[Question]:
        stmt = select(Question).order_by(Question.updated_at.desc()).limit(max(1, min(limit, 500)))
        if subject:
            stmt = stmt.where(Question.subject == subject)
        if grade_level:
            stmt = stmt.where(Question.grade_level == grade_level)
        if publish_status:
            stmt = stmt.where(Question.publish_status == publish_status)
        return list((await session.execute(stmt)).scalars().all())

    async def get_question(self, session: AsyncSession, question_id: uuid.UUID) -> Question | None:
        return await session.get(Question, question_id)

    async def create_question(
        self,
        session: AsyncSession,
        payload: QuestionCreate | dict[str, Any],
        *,
        editor_id: uuid.UUID | None = None,
    ) -> Question:
        data = (
            payload
            if isinstance(payload, QuestionCreate)
            else QuestionCreate.model_validate(payload)
        )
        stem_plain = (data.stem_plain or "").strip() or _normalize_stem_plain(data.stem_md)
        content_hash = _compute_content_hash(data.subject, data.grade_level, stem_plain)

        q = Question(
            subject=data.subject.strip().lower(),
            grade_level=data.grade_level,
            grade_detail=data.grade_detail,
            question_type=data.question_type.strip().lower(),
            difficulty=data.difficulty,
            stem_md=data.stem_md,
            stem_plain=stem_plain,
            answer_md=data.answer_md,
            solution_md=data.solution_md,
            media_keys=list(data.media_keys),
            content_hash=content_hash,
            license_scope=data.license_scope,
            publish_status="draft",
            current_version=1,
            vector_sync_status="pending",
        )
        session.add(q)
        await session.flush()

        session.add(
            QuestionVersion(
                question_id=q.id,
                version_no=1,
                stem_md=q.stem_md,
                stem_plain=q.stem_plain,
                answer_md=q.answer_md,
                solution_md=q.solution_md,
                media_keys=list(q.media_keys),
                content_hash=q.content_hash,
                change_note="初始创建",
                editor_id=editor_id,
            )
        )
        await session.flush()
        return q

    async def update_question(
        self,
        session: AsyncSession,
        question_id: uuid.UUID,
        payload: QuestionUpdate | dict[str, Any],
        *,
        editor_id: uuid.UUID | None = None,
    ) -> Question:
        data = (
            payload
            if isinstance(payload, QuestionUpdate)
            else QuestionUpdate.model_validate(payload)
        )
        q = await session.get(Question, question_id)
        if q is None:
            raise FileNotFoundError("题目不存在")

        content_changed = False
        if data.grade_detail is not None:
            q.grade_detail = data.grade_detail
        if data.question_type is not None:
            q.question_type = data.question_type.strip().lower()
        if data.difficulty is not None:
            q.difficulty = data.difficulty
        if data.stem_md is not None:
            q.stem_md = data.stem_md
            q.stem_plain = (data.stem_plain or "").strip() or _normalize_stem_plain(data.stem_md)
            q.content_hash = _compute_content_hash(q.subject, q.grade_level, q.stem_plain)
            content_changed = True
        elif data.stem_plain is not None:
            q.stem_plain = data.stem_plain.strip()
            q.content_hash = _compute_content_hash(q.subject, q.grade_level, q.stem_plain)
            content_changed = True
        if data.answer_md is not None:
            q.answer_md = data.answer_md
            content_changed = True
        if data.solution_md is not None:
            q.solution_md = data.solution_md
            content_changed = True
        if data.media_keys is not None:
            q.media_keys = list(data.media_keys)
            content_changed = True

        if content_changed:
            q.current_version += 1
            session.add(
                QuestionVersion(
                    question_id=q.id,
                    version_no=q.current_version,
                    stem_md=q.stem_md,
                    stem_plain=q.stem_plain,
                    answer_md=q.answer_md,
                    solution_md=q.solution_md,
                    media_keys=list(q.media_keys),
                    content_hash=q.content_hash,
                    change_note=data.change_note or "内容修订",
                    editor_id=editor_id,
                )
            )

        if data.publish_status is not None:
            q.publish_status = data.publish_status
            op = "upsert" if data.publish_status == "published" else "delete"
            q.vector_sync_status = "pending"
            session.add(
                IndexOutbox(
                    entity_type="question",
                    entity_id=q.id,
                    entity_version=q.current_version,
                    op_type=op,
                    status="pending",
                )
            )
        elif content_changed and q.publish_status == "published":
            q.vector_sync_status = "pending"
            session.add(
                IndexOutbox(
                    entity_type="question",
                    entity_id=q.id,
                    entity_version=q.current_version,
                    op_type="upsert",
                    status="pending",
                )
            )

        await session.flush()
        return q

    async def publish_question(
        self,
        session: AsyncSession,
        question_id: uuid.UUID,
    ) -> Question:
        """审核发布公共题目并在同一事务写入 index_outbox(upsert)。"""
        q = await session.get(Question, question_id)
        if q is None:
            raise FileNotFoundError("题目不存在")
        q.publish_status = "published"
        q.vector_sync_status = "pending"
        session.add(
            IndexOutbox(
                entity_type="question",
                entity_id=q.id,
                entity_version=q.current_version,
                op_type="upsert",
                status="pending",
            )
        )
        await session.flush()
        return q

    async def withdraw_question(
        self,
        session: AsyncSession,
        question_id: uuid.UUID,
    ) -> Question:
        """撤稿：先关闭业务表可见性（在线回查立即不可见），同事务写 index_outbox(delete)。"""
        q = await session.get(Question, question_id)
        if q is None:
            raise FileNotFoundError("题目不存在")
        q.publish_status = "withdrawn"
        q.vector_sync_status = "pending"
        session.add(
            IndexOutbox(
                entity_type="question",
                entity_id=q.id,
                entity_version=q.current_version,
                op_type="delete",
                status="pending",
            )
        )
        await session.flush()
        return q

    # ------------------------------------------------------------------
    # 3. 知识点图谱（DAG，强制调用 add_knowledge_edge_safe 防环）
    # ------------------------------------------------------------------

    async def list_knowledge_nodes(
        self,
        session: AsyncSession,
        *,
        subject: str | None = None,
        grade_level: str | None = None,
    ) -> list[KnowledgeNode]:
        stmt = select(KnowledgeNode).order_by(KnowledgeNode.subject, KnowledgeNode.code)
        if subject:
            stmt = stmt.where(KnowledgeNode.subject == subject)
        if grade_level:
            stmt = stmt.where(KnowledgeNode.grade_level == grade_level)
        return list((await session.execute(stmt)).scalars().all())

    async def create_knowledge_node(
        self,
        session: AsyncSession,
        payload: KnowledgeNodeCreate | dict[str, Any],
    ) -> KnowledgeNode:
        data = (
            payload
            if isinstance(payload, KnowledgeNodeCreate)
            else KnowledgeNodeCreate.model_validate(payload)
        )
        node = KnowledgeNode(
            code=data.code.strip(),
            name=data.name.strip(),
            subject=data.subject.strip().lower(),
            grade_level=data.grade_level,
            grade_detail=data.grade_detail,
            node_level=data.node_level,
            graph_version=1,
        )
        session.add(node)
        await session.flush()
        return node

    async def list_knowledge_edges(self, session: AsyncSession) -> list[KnowledgeEdge]:
        stmt = select(KnowledgeEdge)
        return list((await session.execute(stmt)).scalars().all())

    async def add_knowledge_edge(
        self,
        session: AsyncSession,
        payload: KnowledgeEdgeCreate | dict[str, Any],
    ) -> KnowledgeEdge:
        data = (
            payload
            if isinstance(payload, KnowledgeEdgeCreate)
            else KnowledgeEdgeCreate.model_validate(payload)
        )
        return await add_knowledge_edge_safe(
            session,
            data.source_id,
            data.target_id,
            relation_type=data.relation_type,
            weight=data.weight,
        )

    async def get_prerequisites(
        self,
        session: AsyncSession,
        node_id: uuid.UUID,
        *,
        max_depth: int = 3,
    ) -> list[dict[str, Any]]:
        return await get_prerequisite_ancestors(session, node_id, max_depth=max_depth)

    # ------------------------------------------------------------------
    # 4. 学生私有错题本与今日复习（强校验 user_id）
    # ------------------------------------------------------------------

    async def list_mistakes(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        status: str | None = "active",
    ) -> list[UserMistake]:
        stmt = (
            select(UserMistake)
            .where(UserMistake.user_id == user_id)
            .order_by(UserMistake.created_at.desc())
        )
        if status:
            stmt = stmt.where(UserMistake.status == status)
        return list((await session.execute(stmt)).scalars().all())

    async def create_mistake(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        payload: UserMistakeCreate | dict[str, Any],
    ) -> UserMistake:
        data = (
            payload
            if isinstance(payload, UserMistakeCreate)
            else UserMistakeCreate.model_validate(payload)
        )
        next_review = _utcnow() + timedelta(days=_REVIEW_INTERVAL_DAYS[0])
        mistake = UserMistake(
            user_id=user_id,
            published_qid=data.published_qid,
            private_stem_md=data.private_stem_md.strip() if data.private_stem_md else None,
            original_media_key=data.original_media_key,
            user_wrong_answer=data.user_wrong_answer,
            error_type=data.error_type,
            error_source=data.error_source,
            mastery_level=0,
            next_review_at=next_review,
            status="active",
        )
        session.add(mistake)
        await session.flush()
        return mistake

    async def add_mistake_attempt(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        mistake_id: uuid.UUID,
        payload: MistakeAttemptCreate | dict[str, Any],
    ) -> MistakeAttempt:
        """追加错题练习作答并按 1/3/7 天艾宾浩斯间隔调整 next_review_at。"""
        data = (
            payload
            if isinstance(payload, MistakeAttemptCreate)
            else MistakeAttemptCreate.model_validate(payload)
        )
        mistake = await session.get(UserMistake, mistake_id)
        if mistake is None:
            raise FileNotFoundError("错题记录不存在")
        if mistake.user_id != user_id:
            raise PermissionError("无权操作他人的错题记录")

        attempt = MistakeAttempt(
            mistake_id=mistake.id,
            user_id=user_id,
            submitted_answer=data.submitted_answer,
            is_correct=data.is_correct,
            used_hint=data.used_hint,
            time_spent_sec=data.time_spent_sec,
        )
        session.add(attempt)

        if data.is_correct and not data.used_hint:
            mistake.mastery_level = min(5, mistake.mastery_level + 1)
            idx = min(mistake.mastery_level - 1, len(_REVIEW_INTERVAL_DAYS) - 1)
            mistake.next_review_at = _utcnow() + timedelta(days=_REVIEW_INTERVAL_DAYS[max(0, idx)])
        else:
            mistake.mastery_level = max(0, mistake.mastery_level - 1)
            mistake.next_review_at = _utcnow() + timedelta(days=_REVIEW_INTERVAL_DAYS[0])

        await session.flush()
        return attempt

    async def get_today_reviews(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        as_of: datetime | None = None,
    ) -> list[UserMistake]:
        """获取当前用户已到期的复习错题列表。"""
        now = as_of or _utcnow()
        stmt = (
            select(UserMistake)
            .where(
                UserMistake.user_id == user_id,
                UserMistake.status == "active",
                UserMistake.next_review_at.is_not(None),
                UserMistake.next_review_at <= now,
            )
            .order_by(UserMistake.next_review_at.asc())
        )
        return list((await session.execute(stmt)).scalars().all())
