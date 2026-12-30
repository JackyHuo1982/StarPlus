"""学生端只读星图与公共题库 API（考点星云 / 知识星河 / 公共题库）。

严格遵循架构红线：
1. 仅返回已发布公共考点（status='published'）、知识图谱与已发布公共题目（publish_status='published'），
   绝不泄露草稿（draft）、撤稿（withdrawn）或他人私有题。
2. 个人掌握度光晕仅聚合当前登录用户（owner_id）自身的 step_feedback_logs，严禁跨账号泄露。
3. 星图与题库仅用于可视化浏览与复习导航，绝不混入拍照辅导视觉感知与 Prompt 编译。
4. 空库洁净：无数据时返回空列表与 0 统计，绝不捏造或自动灌入假数据。
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import Select, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import AuthPrincipal, get_current_user
from app.db.dag import get_prerequisite_ancestors
from app.db.models import (
    ExamPoint,
    ExamPointKnowledgeMap,
    KnowledgeEdge,
    KnowledgeNode,
    KnowledgeTextbookRef,
    Question,
    QuestionExamPoint,
    StepFeedbackLog,
    TextbookCatalog,
)
from app.db.session import get_db_session

router = APIRouter(tags=["atlas_and_qbank"])

_MASTERY_SCORE_MAP = {
    "completely_lost": 1,
    "slightly_confused": 2,
    "understood": 3,
    "mastered": 4,
}

_SOURCE_REF_KEYS = (
    "source",
    "sources",
    "definition",
    "formula",
    "importance",
    "examples",
    "unit",
    "aliases",
    "description",
    "instrument",
    "process",
    "phenomena",
    "conclusion",
    "is_student",
)


def _compact_source_ref(raw: Any) -> dict[str, Any]:
    """安全精简节点 source_ref 载荷，仅保留前端展示所需且非空的白名单字段。"""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for key in _SOURCE_REF_KEYS:
        if key not in raw:
            continue
        val = raw.get(key)
        if val is None:
            continue
        if isinstance(val, bool):
            out[key] = val
        elif isinstance(val, str):
            text_val = val.strip()
            if not text_val:
                continue
            out[key] = text_val if len(text_val) <= 1200 else f"{text_val[:1200]}..."
        elif isinstance(val, list):
            if not val:
                continue
            cleaned_list: list[Any] = []
            for item in val[:12]:
                if isinstance(item, str):
                    s = item.strip()
                    if s:
                        cleaned_list.append(s if len(s) <= 300 else f"{s[:300]}...")
                elif item is not None:
                    cleaned_list.append(item)
            if cleaned_list:
                out[key] = cleaned_list
        elif isinstance(val, dict):
            if val:
                out[key] = val
        else:
            out[key] = val
    return out


async def _load_textbook_refs_by_node_ids(
    session: AsyncSession,
    kn_ids: list[uuid.UUID],
    *,
    per_node_limit: int = 5,
) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """批量加载知识节点对应的精简教材坐标（绝不加载 toc_json）。

    排序优先级：is_revised_2022 DESC -> match_score DESC -> page_no ASC（空页码排最后）。
    """
    result: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    if not kn_ids:
        return result

    unique_ids = list(dict.fromkeys(kn_ids))
    tb_raw_by_kn: dict[uuid.UUID, list[tuple[tuple[int, float, int], dict[str, Any]]]] = defaultdict(list)
    chunk_size = 2000
    for start in range(0, len(unique_ids), chunk_size):
        id_chunk = unique_ids[start : start + chunk_size]
        tb_rows = (
            await session.execute(
                select(
                    KnowledgeTextbookRef.knowledge_id,
                    KnowledgeTextbookRef.textbook_id,
                    KnowledgeTextbookRef.chapter_title,
                    KnowledgeTextbookRef.page_no,
                    KnowledgeTextbookRef.match_method,
                    KnowledgeTextbookRef.match_score,
                    TextbookCatalog.subject_label,
                    TextbookCatalog.grade,
                    TextbookCatalog.volume,
                    TextbookCatalog.edition,
                    TextbookCatalog.is_revised_2022,
                    TextbookCatalog.status_label,
                    TextbookCatalog.kebiao_url,
                    TextbookCatalog.platform_url,
                )
                .join(TextbookCatalog, TextbookCatalog.id == KnowledgeTextbookRef.textbook_id)
                .where(KnowledgeTextbookRef.knowledge_id.in_(id_chunk))
            )
        ).all()
        for (
            kn_id,
            tb_id,
            chapter_title,
            page_no,
            match_method,
            match_score,
            tb_subj_label,
            tb_grade,
            tb_volume,
            tb_edition,
            tb_is_rev,
            tb_status_label,
            tb_kebiao_url,
            tb_platform_url,
        ) in tb_rows:
            is_rev = bool(tb_is_rev)
            score_val = float(match_score or 0.0)
            page_val = int(page_no) if page_no is not None else None
            sort_key = (0 if is_rev else 1, -score_val, page_val if page_val is not None else 10**9)
            tb_raw_by_kn[kn_id].append(
                (
                    sort_key,
                    {
                        "textbook_id": str(tb_id),
                        "subject_label": tb_subj_label,
                        "grade": int(tb_grade),
                        "volume": tb_volume,
                        "edition": tb_edition,
                        "is_revised_2022": is_rev,
                        "status_label": tb_status_label,
                        "chapter_title": chapter_title,
                        "page_no": page_val,
                        "match_method": match_method,
                        "match_score": round(score_val, 4),
                        "kebiao_url": tb_kebiao_url or None,
                        "platform_url": tb_platform_url or None,
                    },
                )
            )
    for kn_id, candidates in tb_raw_by_kn.items():
        candidates.sort(key=lambda item: item[0])
        result[kn_id] = [item[1] for item in candidates[:per_node_limit]]
    return result


def _mastery_status_from_level(level: str | None) -> str:
    if level == "mastered":
        return "mastered"
    if level == "understood":
        return "understood"
    if level in ("completely_lost", "slightly_confused"):
        return "weak"
    return "unexplored"


async def _load_user_exam_point_mastery(
    session: AsyncSession,
    owner_id: uuid.UUID,
) -> dict[str, dict[str, Any]]:
    """仅聚合当前用户自身在 step_feedback_logs 中按 exam_point_code 的最新掌握态。"""
    stmt = (
        select(StepFeedbackLog)
        .where(
            StepFeedbackLog.owner_id == owner_id,
            StepFeedbackLog.exam_point_code.is_not(None),
        )
        .order_by(desc(StepFeedbackLog.created_at))
    )
    rows = (await session.execute(stmt)).scalars().all()
    mastery: dict[str, dict[str, Any]] = {}
    for row in rows:
        code = (row.exam_point_code or "").strip()
        if not code:
            continue
        if code not in mastery:
            mastery[code] = {
                "latest_level": row.level,
                "mastery_status": _mastery_status_from_level(row.level),
                "score": _MASTERY_SCORE_MAP.get(row.level, 0),
                "feedback_count": 1,
            }
        else:
            mastery[code]["feedback_count"] += 1
    return mastery


async def _collect_facets(session: AsyncSession) -> dict[str, Any]:
    """统计全库已发布考点、知识节点、知识边与已发布题目总量及可用学科/学段。"""
    ep_total = int(
        (await session.execute(select(func.count(ExamPoint.id)).where(ExamPoint.status == "published"))).scalar_one()
        or 0
    )
    kn_total = int((await session.execute(select(func.count(KnowledgeNode.id)))).scalar_one() or 0)
    ke_total = int((await session.execute(select(func.count(KnowledgeEdge.source_id)))).scalar_one() or 0)
    q_total = int(
        (
            await session.execute(
                select(func.count(Question.id)).where(Question.publish_status == "published")
            )
        ).scalar_one()
        or 0
    )

    subj_rows = (
        await session.execute(
            select(ExamPoint.subject, func.count(ExamPoint.id))
            .where(ExamPoint.status == "published")
            .group_by(ExamPoint.subject)
            .order_by(desc(func.count(ExamPoint.id)))
        )
    ).all()
    grade_rows = (
        await session.execute(
            select(ExamPoint.grade_level, func.count(ExamPoint.id))
            .where(ExamPoint.status == "published")
            .group_by(ExamPoint.grade_level)
        )
    ).all()
    node_type_rows = (
        await session.execute(
            select(KnowledgeNode.node_type, func.count(KnowledgeNode.id))
            .group_by(KnowledgeNode.node_type)
            .order_by(desc(func.count(KnowledgeNode.id)))
        )
    ).all()
    tb_total = int((await session.execute(select(func.count(TextbookCatalog.id)))).scalar_one() or 0)
    tb_toc_count = int(
        (
            await session.execute(
                select(func.count(TextbookCatalog.id)).where(TextbookCatalog.toc_synced_at.is_not(None))
            )
        ).scalar_one()
        or 0
    )

    return {
        "exam_point_total": ep_total,
        "knowledge_node_total": kn_total,
        "knowledge_edge_total": ke_total,
        "question_total": q_total,
        "textbook_total": tb_total,
        "textbook_toc_count": tb_toc_count,
        "subjects": [{"code": r[0], "count": int(r[1])} for r in subj_rows],
        "grades": [{"code": r[0], "count": int(r[1])} for r in grade_rows],
        "node_types": [{"code": r[0] or "concept", "count": int(r[1])} for r in node_type_rows],
    }


# ---------------------------------------------------------------------------
# 1. 考点星云：GET /api/v2/atlas/exam-points
# ---------------------------------------------------------------------------


@router.get("/api/v2/atlas/exam-points")
async def get_exam_point_starfield(
    subject: str | None = Query(default=None, max_length=32),
    grade_level: str | None = Query(default=None, max_length=32),
    keyword: str | None = Query(default=None, max_length=128),
    limit: int = Query(default=5000, ge=1, le=5000),
    user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """返回「考点星云」图谱节点、星系连线及当前用户掌握度光晕。"""
    facets = await _collect_facets(session)

    stmt: Select[tuple[ExamPoint]] = select(ExamPoint).where(ExamPoint.status == "published")
    if subject:
        stmt = stmt.where(ExamPoint.subject == subject.strip())
    if grade_level:
        stmt = stmt.where(ExamPoint.grade_level == grade_level.strip())
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        stmt = stmt.where(
            or_(
                ExamPoint.name.ilike(kw),
                ExamPoint.code.ilike(kw),
                ExamPoint.definition_md.ilike(kw),
            )
        )

    total_matched = int(
        (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one() or 0
    )
    if total_matched <= limit:
        points = (
            await session.execute(stmt.order_by(ExamPoint.subject, ExamPoint.grade_level, ExamPoint.code))
        ).scalars().all()
    else:
        # 命中数量大于上限时，限制最多拉取 3 倍上限用于 (subject, grade_level) 均衡抽样，避免全表 OOM
        all_candidates = (
            await session.execute(
                stmt.order_by(ExamPoint.subject, ExamPoint.grade_level, ExamPoint.code).limit(limit * 3)
            )
        ).scalars().all()
        buckets: dict[tuple[str, str], list[ExamPoint]] = defaultdict(list)
        for p in all_candidates:
            buckets[(p.subject or "", p.grade_level or "")].append(p)
        bucket_lists = list(buckets.values())
        sampled: list[ExamPoint] = []
        round_idx = 0
        while len(sampled) < limit:
            added = False
            for bl in bucket_lists:
                if round_idx < len(bl):
                    sampled.append(bl[round_idx])
                    added = True
                    if len(sampled) >= limit:
                        break
            if not added:
                break
            round_idx += 1
        points = sampled

    if not points:
        return {
            "nodes": [],
            "links": [],
            "total_matched": 0,
            "returned": 0,
            "facets": facets,
        }

    point_ids = [p.id for p in points]
    point_id_set = set(point_ids)

    # 批量统计每个考点关联的已发布题目数
    q_count_rows = (
        await session.execute(
            select(QuestionExamPoint.exam_point_id, func.count(func.distinct(QuestionExamPoint.question_id)))
            .join(Question, Question.id == QuestionExamPoint.question_id)
            .where(
                QuestionExamPoint.exam_point_id.in_(point_ids),
                Question.publish_status == "published",
            )
            .group_by(QuestionExamPoint.exam_point_id)
        )
    ).all()
    q_count_map = {row[0]: int(row[1]) for row in q_count_rows}

    # 批量加载考点 <-> 知识节点映射
    map_rows = (
        await session.execute(
            select(ExamPointKnowledgeMap, KnowledgeNode)
            .join(KnowledgeNode, KnowledgeNode.id == ExamPointKnowledgeMap.knowledge_id)
            .where(ExamPointKnowledgeMap.exam_point_id.in_(point_ids))
        )
    ).all()

    ep_to_kn: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    kn_to_eps: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    kn_id_set: set[uuid.UUID] = set()
    for m, kn in map_rows:
        kn_id_set.add(kn.id)
        ep_to_kn[m.exam_point_id].append(
            {
                "id": str(kn.id),
                "code": kn.code,
                "name": kn.name,
                "grade_detail": kn.grade_detail,
                "node_type": kn.node_type or "concept",
                "is_primary": m.is_primary,
            }
        )
        kn_to_eps[kn.id].append(m.exam_point_id)

    # 构建星系连线：
    # 1) 基于知识图谱先修边映射出的考点-考点星轨
    # 2) 共享同一知识节点的考点关联
    links_seen: set[tuple[str, str, str]] = set()
    links: list[dict[str, Any]] = []

    if kn_id_set:
        edge_rows = (
            await session.execute(
                select(KnowledgeEdge).where(
                    KnowledgeEdge.source_id.in_(kn_id_set),
                    KnowledgeEdge.target_id.in_(kn_id_set),
                )
            )
        ).scalars().all()
        for e in edge_rows:
            src_eps = kn_to_eps.get(e.source_id, [])
            tgt_eps = kn_to_eps.get(e.target_id, [])
            for sep in src_eps:
                for tep in tgt_eps:
                    if sep == tep or sep not in point_id_set or tep not in point_id_set:
                        continue
                    key = (str(sep), str(tep), e.relation_type)
                    if key not in links_seen:
                        links_seen.add(key)
                        links.append(
                            {
                                "source": str(sep),
                                "target": str(tep),
                                "relation_type": e.relation_type,
                                "weight": float(e.weight),
                            }
                        )

    # 共享知识节点连接（防止同一知识节点下多考点完全孤立）
    for _kn_id, ep_list in kn_to_eps.items():
        if len(ep_list) < 2:
            continue
        for idx in range(len(ep_list) - 1):
            a, b = str(ep_list[idx]), str(ep_list[idx + 1])
            if a == b:
                continue
            key = (a, b, "SHARED_KNOWLEDGE")
            if key not in links_seen:
                links_seen.add(key)
                links.append(
                    {
                        "source": a,
                        "target": b,
                        "relation_type": "SHARED_KNOWLEDGE",
                        "weight": 0.7,
                    }
                )

    kn_to_tb_refs = (
        await _load_textbook_refs_by_node_ids(session, list(kn_id_set), per_node_limit=3)
        if kn_id_set
        else {}
    )
    ep_to_kn_ids: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for m, kn in map_rows:
        ep_to_kn_ids[m.exam_point_id].append(kn.id)

    mastery_map = await _load_user_exam_point_mastery(session, user.user_id)

    nodes_out: list[dict[str, Any]] = []
    for p in points:
        m_info = mastery_map.get(
            p.code,
            {"latest_level": None, "mastery_status": "unexplored", "score": 0, "feedback_count": 0},
        )
        ep_tb_cands: list[dict[str, Any]] = []
        seen_tb_keys: set[tuple[str, str]] = set()
        for kn_uid in ep_to_kn_ids.get(p.id, []):
            for ref in kn_to_tb_refs.get(kn_uid, []):
                dedup_key = (ref["textbook_id"], ref["chapter_title"])
                if dedup_key not in seen_tb_keys:
                    seen_tb_keys.add(dedup_key)
                    ep_tb_cands.append(ref)
        ep_tb_cands.sort(
            key=lambda r: (
                0 if r["is_revised_2022"] else 1,
                -float(r["match_score"]),
                r["page_no"] if r["page_no"] is not None else 10**9,
            )
        )
        nodes_out.append(
            {
                "id": str(p.id),
                "code": p.code,
                "name": p.name,
                "subject": p.subject,
                "grade_level": p.grade_level,
                "syllabus_version": p.syllabus_version,
                "definition_md": p.definition_md,
                "distinguish_hint": p.distinguish_hint,
                "common_pitfalls": list(p.common_pitfalls or []),
                "general_tips": list(p.general_tips or []),
                "content_version": p.content_version,
                "question_count": q_count_map.get(p.id, 0),
                "knowledge_nodes": ep_to_kn.get(p.id, []),
                "textbook_refs": ep_tb_cands[:3],
                "mastery_status": m_info["mastery_status"],
                "latest_level": m_info["latest_level"],
                "feedback_count": m_info["feedback_count"],
            }
        )

    return {
        "nodes": nodes_out,
        "links": links,
        "total_matched": total_matched,
        "returned": len(nodes_out),
        "facets": facets,
    }


# ---------------------------------------------------------------------------
# 2. 知识星河（DAG 知识图谱）：GET /api/v2/atlas/knowledge-graph
# ---------------------------------------------------------------------------


@router.get("/api/v2/atlas/knowledge-graph")
async def get_knowledge_galaxy(
    subject: str | None = Query(default=None, max_length=32),
    grade_level: str | None = Query(default=None, max_length=32),
    node_type: str | None = Query(default=None, max_length=32),
    keyword: str | None = Query(default=None, max_length=128),
    focus_code: str | None = Query(default=None, max_length=64),
    expand_neighbors: bool = Query(default=True),
    limit: int = Query(default=15000, ge=1, le=20000),
    _user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """返回「知识星河」DAG 节点、有向星轨（先修/相关/验证/归属/引导）、拓扑分层与考点/题库关联计数。

    当指定 focus_code 或关键词命中节点较少时，自动拉入 1~2 跳先修与直接后继邻域，
    并一并带出直接相连的 VERIFIES / IS_A / LEADS_TO / RELATED / TESTS_SKILL 邻域节点
    （如验证概念的教材实验与关联解题技能），最多展开 60 个邻居。
    """
    facets = await _collect_facets(session)

    allowed_node_types: list[str] = []
    if node_type and node_type.strip():
        allowed_node_types = [t.strip().lower() for t in node_type.split(",") if t.strip()]

    focus_node_id: uuid.UUID | None = None
    if focus_code and focus_code.strip():
        focus_row = (
            await session.execute(select(KnowledgeNode).where(KnowledgeNode.code == focus_code.strip()))
        ).scalar_one_or_none()
        if focus_row is None:
            return {
                "nodes": [],
                "edges": [],
                "total_matched": 0,
                "returned": 0,
                "focus_node_id": None,
                "facets": facets,
            }
        focus_node_id = focus_row.id
        seed_rows = [focus_row]
        total_matched = 1
    else:
        stmt: Select[tuple[KnowledgeNode]] = select(KnowledgeNode)
        if subject:
            stmt = stmt.where(KnowledgeNode.subject == subject.strip())
        if grade_level:
            stmt = stmt.where(KnowledgeNode.grade_level == grade_level.strip())
        if allowed_node_types:
            if len(allowed_node_types) == 1:
                stmt = stmt.where(KnowledgeNode.node_type == allowed_node_types[0])
            else:
                stmt = stmt.where(KnowledgeNode.node_type.in_(allowed_node_types))
        if keyword and keyword.strip():
            kw = f"%{keyword.strip()}%"
            stmt = stmt.where(
                or_(
                    KnowledgeNode.name.ilike(kw),
                    KnowledgeNode.code.ilike(kw),
                    KnowledgeNode.grade_detail.ilike(kw),
                )
            )

        total_matched = int(
            (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one() or 0
        )
        if total_matched <= limit:
            seed_rows = list(
                (
                    await session.execute(
                        stmt.order_by(KnowledgeNode.subject, KnowledgeNode.grade_level, KnowledgeNode.code)
                    )
                )
                .scalars()
                .all()
            )
        else:
            # 命中数超出上限时限制最多拉取 3 倍上限用于均衡抽样，避免全表加载爆内存
            all_candidates = list(
                (
                    await session.execute(
                        stmt.order_by(KnowledgeNode.subject, KnowledgeNode.grade_level, KnowledgeNode.code).limit(
                            limit * 3
                        )
                    )
                )
                .scalars()
                .all()
            )
            buckets: dict[tuple[str, str, str], list[KnowledgeNode]] = defaultdict(list)
            for row in all_candidates:
                buckets[(row.subject or "", row.grade_level or "", row.node_type or "concept")].append(row)
            bucket_lists = list(buckets.values())
            sampled: list[KnowledgeNode] = []
            round_idx = 0
            while len(sampled) < limit:
                added = False
                for bl in bucket_lists:
                    if round_idx < len(bl):
                        sampled.append(bl[round_idx])
                        added = True
                        if len(sampled) >= limit:
                            break
                if not added:
                    break
                round_idx += 1
            seed_rows = sampled

    if not seed_rows:
        return {
            "nodes": [],
            "edges": [],
            "total_matched": 0,
            "returned": 0,
            "focus_node_id": None,
            "facets": facets,
        }

    kn_by_id: dict[uuid.UUID, KnowledgeNode] = {n.id: n for n in seed_rows}

    # 在定位单节点或关键词窄搜索时，自动展开 1 跳语义/实验/技能邻域 + 1~2 跳先修/后继邻域，上限 60 个邻居
    should_expand = expand_neighbors and (
        focus_node_id is not None or (bool(keyword and keyword.strip()) and len(kn_by_id) <= 30)
    )
    if should_expand and len(kn_by_id) < limit:
        max_neighbors = min(60, max(0, limit - len(kn_by_id)))
        seed_ids = set(kn_by_id.keys())
        semantic_rel_types = ("VERIFIES", "IS_A", "LEADS_TO", "RELATED", "TESTS_SKILL")

        # 第 1 跳：同时拉取先修/后继边与语义关联边（实验/技能/派生/引导/相关）
        hop1_edges = (
            await session.execute(
                select(KnowledgeEdge).where(
                    or_(
                        KnowledgeEdge.source_id.in_(seed_ids),
                        KnowledgeEdge.target_id.in_(seed_ids),
                    )
                )
            )
        ).scalars().all()

        rel_buckets: dict[str, list[uuid.UUID]] = defaultdict(list)
        prereq_hop1_cands: list[uuid.UUID] = []
        for e in hop1_edges:
            for cid in (e.source_id, e.target_id):
                if cid in kn_by_id:
                    continue
                if e.relation_type == "PREREQUISITE":
                    prereq_hop1_cands.append(cid)
                elif e.relation_type in semantic_rel_types:
                    rel_buckets[e.relation_type].append(cid)

        # 优先轮询合并各类直接关系，确保验证实验(VERIFIES)、先修(PREREQUISITE)与技能/概念关联不被单一关系挤占
        priority_buckets: list[list[uuid.UUID]] = []
        for rt in ("VERIFIES", "PREREQUISITE", "IS_A", "LEADS_TO", "RELATED", "TESTS_SKILL"):
            b = prereq_hop1_cands if rt == "PREREQUISITE" else rel_buckets.get(rt, [])
            if b:
                priority_buckets.append(list(dict.fromkeys(b)))

        hop1_pick: list[uuid.UUID] = []
        hop1_seen: set[uuid.UUID] = set()
        r_idx = 0
        while len(hop1_pick) < max_neighbors:
            progressed = False
            for bucket in priority_buckets:
                if r_idx < len(bucket):
                    cid = bucket[r_idx]
                    progressed = True
                    if cid not in hop1_seen:
                        hop1_seen.add(cid)
                        hop1_pick.append(cid)
                        if len(hop1_pick) >= max_neighbors:
                            break
            if not progressed:
                break
            r_idx += 1

        prereq_hop1_set = set(prereq_hop1_cands)
        prereq_frontier: set[uuid.UUID] = set()
        if hop1_pick:
            nb_nodes = (
                await session.execute(select(KnowledgeNode).where(KnowledgeNode.id.in_(hop1_pick)))
            ).scalars().all()
            for nb in nb_nodes:
                kn_by_id[nb.id] = nb
                if nb.id in prereq_hop1_set:
                    prereq_frontier.add(nb.id)

        # 第 2 跳（仅 focus_code 定位且仍有邻居配额时，沿 PREREQUISITE 继续溯源/解锁）
        remaining_budget = max_neighbors - (len(kn_by_id) - len(seed_ids))
        if focus_node_id is not None and prereq_frontier and remaining_budget > 0:
            hop2_edges = (
                await session.execute(
                    select(KnowledgeEdge).where(
                        KnowledgeEdge.relation_type == "PREREQUISITE",
                        or_(
                            KnowledgeEdge.source_id.in_(prereq_frontier),
                            KnowledgeEdge.target_id.in_(prereq_frontier),
                        ),
                    )
                )
            ).scalars().all()
            hop2_cands: list[uuid.UUID] = []
            for e in hop2_edges:
                if e.source_id not in kn_by_id:
                    hop2_cands.append(e.source_id)
                if e.target_id not in kn_by_id:
                    hop2_cands.append(e.target_id)
            unique_hop2 = list(dict.fromkeys(hop2_cands))[:remaining_budget]
            if unique_hop2:
                nb2_nodes = (
                    await session.execute(select(KnowledgeNode).where(KnowledgeNode.id.in_(unique_hop2)))
                ).scalars().all()
                for nb in nb2_nodes:
                    kn_by_id[nb.id] = nb

    kn_rows = sorted(kn_by_id.values(), key=lambda n: (n.subject, n.grade_level, n.code))
    kn_ids = [n.id for n in kn_rows]
    kn_id_set = set(kn_ids)

    # 分块查询（每批 ≤ 2000 ID），彻底避免 asyncpg 单 SQL 32767 参数上限崩溃
    chunk_size = 2000
    edge_rows: list[KnowledgeEdge] = []
    prereq_count_map: dict[uuid.UUID, int] = defaultdict(int)
    succ_count_map: dict[uuid.UUID, int] = defaultdict(int)

    for idx in range(0, len(kn_ids), chunk_size):
        chunk = kn_ids[idx : idx + chunk_size]
        if not chunk:
            continue
        cand_edges = (
            await session.execute(
                select(KnowledgeEdge).where(KnowledgeEdge.source_id.in_(chunk))
            )
        ).scalars().all()
        for e in cand_edges:
            if e.target_id in kn_id_set:
                edge_rows.append(e)

        prereq_cnt_rows = (
            await session.execute(
                select(KnowledgeEdge.target_id, func.count(KnowledgeEdge.source_id))
                .where(KnowledgeEdge.target_id.in_(chunk), KnowledgeEdge.relation_type == "PREREQUISITE")
                .group_by(KnowledgeEdge.target_id)
            )
        ).all()
        for r_id, r_cnt in prereq_cnt_rows:
            prereq_count_map[r_id] += int(r_cnt)

        succ_cnt_rows = (
            await session.execute(
                select(KnowledgeEdge.source_id, func.count(KnowledgeEdge.target_id))
                .where(KnowledgeEdge.source_id.in_(chunk), KnowledgeEdge.relation_type == "PREREQUISITE")
                .group_by(KnowledgeEdge.source_id)
            )
        ).all()
        for r_id, r_cnt in succ_cnt_rows:
            succ_count_map[r_id] += int(r_cnt)

    # 计算当前子图的 DAG 拓扑层级（供星河自左向右分层排布）
    prereq_parents: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    indegree: dict[uuid.UUID, int] = {nid: 0 for nid in kn_ids}
    children: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for e in edge_rows:
        if e.relation_type == "PREREQUISITE":
            prereq_parents[e.target_id].append(e.source_id)
            children[e.source_id].append(e.target_id)
            indegree[e.target_id] = indegree.get(e.target_id, 0) + 1

    layer_map: dict[uuid.UUID, int] = {nid: 0 for nid in kn_ids}
    queue = [nid for nid, deg in indegree.items() if deg == 0]
    visited: set[uuid.UUID] = set()
    while queue:
        curr = queue.pop(0)
        if curr in visited:
            continue
        visited.add(curr)
        for nxt in children.get(curr, []):
            layer_map[nxt] = max(layer_map.get(nxt, 0), layer_map[curr] + 1)
            indegree[nxt] -= 1
            if indegree[nxt] <= 0:
                queue.append(nxt)

    # 批量加载每个知识节点挂载的已发布考点及对应题库题量
    ep_map_rows = (
        await session.execute(
            select(ExamPointKnowledgeMap, ExamPoint)
            .join(ExamPoint, ExamPoint.id == ExamPointKnowledgeMap.exam_point_id)
            .where(
                ExamPointKnowledgeMap.knowledge_id.in_(kn_ids),
                ExamPoint.status == "published",
            )
        )
    ).all()
    ep_ids_in_galaxy = list({ep.id for _m, ep in ep_map_rows})
    ep_q_count: dict[uuid.UUID, int] = {}
    if ep_ids_in_galaxy:
        ep_q_rows = (
            await session.execute(
                select(QuestionExamPoint.exam_point_id, func.count(func.distinct(QuestionExamPoint.question_id)))
                .join(Question, Question.id == QuestionExamPoint.question_id)
                .where(
                    QuestionExamPoint.exam_point_id.in_(ep_ids_in_galaxy),
                    Question.publish_status == "published",
                )
                .group_by(QuestionExamPoint.exam_point_id)
            )
        ).all()
        ep_q_count = {r[0]: int(r[1]) for r in ep_q_rows}

    kn_q_rows = (
        await session.execute(
            select(
                ExamPointKnowledgeMap.knowledge_id,
                func.count(func.distinct(QuestionExamPoint.question_id)),
            )
            .join(ExamPoint, ExamPoint.id == ExamPointKnowledgeMap.exam_point_id)
            .join(QuestionExamPoint, QuestionExamPoint.exam_point_id == ExamPoint.id)
            .join(Question, Question.id == QuestionExamPoint.question_id)
            .where(
                ExamPointKnowledgeMap.knowledge_id.in_(kn_ids),
                ExamPoint.status == "published",
                Question.publish_status == "published",
            )
            .group_by(ExamPointKnowledgeMap.knowledge_id)
        )
    ).all()
    kn_q_count = {r[0]: int(r[1]) for r in kn_q_rows}

    kn_to_ep_cards: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    for m, ep in ep_map_rows:
        kn_to_ep_cards[m.knowledge_id].append(
            {
                "id": str(ep.id),
                "code": ep.code,
                "name": ep.name,
                "subject": ep.subject,
                "grade_level": ep.grade_level,
                "is_primary": m.is_primary,
                "question_count": ep_q_count.get(ep.id, 0),
            }
        )

    # 批量加载本批次节点对应的教材坐标（仅选精简字段，绝不加载 toc_json；按知识节点保留最多 5 条）
    kn_to_tb_refs = await _load_textbook_refs_by_node_ids(session, kn_ids, per_node_limit=5)

    nodes_out = [
        {
            "id": str(n.id),
            "code": n.code,
            "name": n.name,
            "subject": n.subject,
            "grade_level": n.grade_level,
            "grade_detail": n.grade_detail,
            "node_level": n.node_level,
            "node_type": n.node_type or "concept",
            "source_ref": _compact_source_ref(n.source_ref),
            "topo_layer": layer_map.get(n.id, 0),
            "prereq_count": prereq_count_map.get(n.id, 0),
            "successor_count": succ_count_map.get(n.id, 0),
            "question_count": kn_q_count.get(n.id, 0),
            "exam_points": kn_to_ep_cards.get(n.id, []),
            "exam_point_count": len(kn_to_ep_cards.get(n.id, [])),
            "textbook_refs": kn_to_tb_refs.get(n.id, []),
        }
        for n in kn_rows
    ]
    edges_out = [
        {
            "source": str(e.source_id),
            "target": str(e.target_id),
            "relation_type": e.relation_type,
            "weight": float(e.weight),
        }
        for e in edge_rows
    ]

    return {
        "nodes": nodes_out,
        "edges": edges_out,
        "total_matched": total_matched,
        "returned": len(nodes_out),
        "focus_node_id": str(focus_node_id) if focus_node_id else None,
        "facets": facets,
    }


@router.get("/api/v2/atlas/knowledge-nodes/{node_id}/ancestors")
async def get_knowledge_node_ancestors(
    node_id: uuid.UUID,
    max_depth: int = Query(default=3, ge=1, le=5),
    _user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """查询指定知识节点的 2~3 跳先修溯源链路（复用 db/dag.py）及直接后继解锁节点。"""
    node = await session.get(KnowledgeNode, node_id)
    if node is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="知识节点不存在")

    ancestors = await get_prerequisite_ancestors(session, node_id, max_depth=max_depth)

    # 补充 1 跳直接后继与相关联节点
    succ_rows = (
        await session.execute(
            select(KnowledgeEdge, KnowledgeNode)
            .join(KnowledgeNode, KnowledgeNode.id == KnowledgeEdge.target_id)
            .where(KnowledgeEdge.source_id == node_id)
            .order_by(KnowledgeEdge.relation_type, KnowledgeNode.code)
        )
    ).all()
    successors = [
        {
            "id": str(kn.id),
            "code": kn.code,
            "name": kn.name,
            "subject": kn.subject,
            "grade_level": kn.grade_level,
            "node_type": kn.node_type or "concept",
            "relation_type": edge.relation_type,
            "weight": float(edge.weight),
        }
        for edge, kn in succ_rows
    ]

    return {
        "node_id": str(node.id),
        "code": node.code,
        "name": node.name,
        "max_depth": max_depth,
        "ancestors": ancestors,
        "successors": successors,
    }


# ---------------------------------------------------------------------------
# 3. 公共题库：GET /api/v2/questions & GET /api/v2/questions/{question_id}
# ---------------------------------------------------------------------------


# Only controlled catalog labels may leave this boundary. Source notes remain private.
_CATALOG_TASKS = frozenset("choice fill equation calculation proof application solution general".split())
_CATALOG_SCOPES = ("open_taxonomy", "starplus_original")


def _catalog_task(q: Question) -> str | None:
    if q.license_scope in _CATALOG_SCOPES and q.source_note in _CATALOG_TASKS:
        return q.source_note
    return None


@router.get("/api/v2/questions")
async def list_public_questions(
    subject: str | None = Query(default=None, max_length=32),
    grade_level: str | None = Query(default=None, max_length=32),
    question_type: str | None = Query(default=None, max_length=32),
    difficulty: int | None = Query(default=None, ge=1, le=5),
    exam_point_code: str | None = Query(default=None, max_length=64),
    knowledge_node_code: str | None = Query(default=None, max_length=64),
    keyword: str | None = Query(default=None, max_length=128),
    sort: str = Query(default="default", max_length=24),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=60),
    _user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """分页浏览已发布公共题库（支持难度光谱实时计数、阶梯排序与随机抽题，严禁返回 draft / withdrawn）。"""
    facets = await _collect_facets(session)

    # 基础筛选（不含 difficulty，用于统计当前学科/学段/题型下各难度星级的实时分布）
    base_stmt: Select[tuple[Question]] = select(Question).where(Question.publish_status == "published")
    if subject:
        base_stmt = base_stmt.where(Question.subject == subject.strip())
    if grade_level:
        base_stmt = base_stmt.where(Question.grade_level == grade_level.strip())
    if question_type:
        requested = question_type.strip()
        kinds = [Question.question_type == requested]
        if requested in _CATALOG_TASKS:
            kinds.append(Question.license_scope.in_(_CATALOG_SCOPES) & (Question.source_note == requested))
        if requested == "general":
            kinds.append(Question.license_scope.in_(_CATALOG_SCOPES) & (Question.source_note == "solution"))
        base_stmt = base_stmt.where(or_(*kinds))
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        base_stmt = base_stmt.where(
            or_(
                Question.stem_plain.ilike(kw),
                Question.stem_md.ilike(kw),
            )
        )
    if exam_point_code and exam_point_code.strip():
        ep_subq = (
            select(QuestionExamPoint.question_id)
            .join(ExamPoint, ExamPoint.id == QuestionExamPoint.exam_point_id)
            .where(
                ExamPoint.code == exam_point_code.strip(),
                ExamPoint.status == "published",
            )
        )
        base_stmt = base_stmt.where(Question.id.in_(ep_subq))
    if knowledge_node_code and knowledge_node_code.strip():
        kn_subq = (
            select(QuestionExamPoint.question_id)
            .join(ExamPoint, ExamPoint.id == QuestionExamPoint.exam_point_id)
            .join(ExamPointKnowledgeMap, ExamPointKnowledgeMap.exam_point_id == ExamPoint.id)
            .join(KnowledgeNode, KnowledgeNode.id == ExamPointKnowledgeMap.knowledge_id)
            .where(
                KnowledgeNode.code == knowledge_node_code.strip(),
                ExamPoint.status == "published",
            )
        )
        base_stmt = base_stmt.where(Question.id.in_(kn_subq))

    # 统计当前筛选（不限难度）下各难度星级分布，驱动前端难度光谱条
    base_subq = base_stmt.subquery()
    diff_rows = (
        await session.execute(
            select(base_subq.c.difficulty, func.count()).group_by(base_subq.c.difficulty)
        )
    ).all()
    difficulty_counts: dict[str, int] = {str(d): 0 for d in range(1, 6)}
    difficulty_total = 0
    for d_val, cnt in diff_rows:
        c = int(cnt or 0)
        difficulty_total += c
        if d_val is not None and 1 <= int(d_val) <= 5:
            difficulty_counts[str(int(d_val))] = c

    stmt = base_stmt
    if difficulty is not None:
        stmt = stmt.where(Question.difficulty == difficulty)

    total = int((await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one() or 0)
    offset = (page - 1) * page_size
    sort_mode = (sort or "default").strip().lower()
    if sort_mode == "difficulty_asc":
        order_clauses = (Question.difficulty.asc(), Question.grade_level, Question.subject, Question.id)
    elif sort_mode == "difficulty_desc":
        order_clauses = (Question.difficulty.desc(), Question.grade_level, Question.subject, Question.id)
    elif sort_mode == "random":
        order_clauses = (func.random(),)
        offset = 0
    else:
        order_clauses = (Question.subject, Question.grade_level, Question.difficulty, Question.id)

    rows = (
        await session.execute(
            stmt.order_by(*order_clauses)
            .offset(offset)
            .limit(page_size)
        )
    ).scalars().all()

    q_ids = [q.id for q in rows]
    ep_tags: dict[uuid.UUID, list[dict[str, str]]] = defaultdict(list)
    kn_tags: dict[uuid.UUID, list[dict[str, str]]] = defaultdict(list)
    kn_seen_per_q: dict[uuid.UUID, set[str]] = defaultdict(set)
    if q_ids:
        tag_rows = (
            await session.execute(
                select(QuestionExamPoint.question_id, ExamPoint.id, ExamPoint.code, ExamPoint.name)
                .join(ExamPoint, ExamPoint.id == QuestionExamPoint.exam_point_id)
                .where(
                    QuestionExamPoint.question_id.in_(q_ids),
                    ExamPoint.status == "published",
                )
                .order_by(QuestionExamPoint.sort_order)
            )
        ).all()
        ep_ids_hit: set[uuid.UUID] = set()
        q_to_ep_ids: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
        for qid, ep_id, code, name in tag_rows:
            ep_tags[qid].append({"code": code, "name": name})
            ep_ids_hit.add(ep_id)
            q_to_ep_ids[qid].append(ep_id)

        if ep_ids_hit:
            ep_kn_rows = (
                await session.execute(
                    select(
                        ExamPointKnowledgeMap.exam_point_id,
                        KnowledgeNode.id,
                        KnowledgeNode.code,
                        KnowledgeNode.name,
                        KnowledgeNode.subject,
                        KnowledgeNode.grade_level,
                    )
                    .join(KnowledgeNode, KnowledgeNode.id == ExamPointKnowledgeMap.knowledge_id)
                    .where(ExamPointKnowledgeMap.exam_point_id.in_(ep_ids_hit))
                )
            ).all()
            kn_by_ep: dict[uuid.UUID, list[dict[str, str]]] = defaultdict(list)
            for ep_id, kn_id, kn_code, kn_name, kn_subj, kn_grade in ep_kn_rows:
                kn_by_ep[ep_id].append(
                    {
                        "id": str(kn_id),
                        "code": kn_code,
                        "name": kn_name,
                        "subject": kn_subj,
                        "grade_level": kn_grade,
                    }
                )
            for qid, ep_id_list in q_to_ep_ids.items():
                for ep_id in ep_id_list:
                    for kn_info in kn_by_ep.get(ep_id, []):
                        if kn_info["code"] not in kn_seen_per_q[qid]:
                            kn_seen_per_q[qid].add(kn_info["code"])
                            kn_tags[qid].append(kn_info)

    items = [
        {
            "id": str(q.id),
            "subject": q.subject,
            "grade_level": q.grade_level,
            "grade_detail": q.grade_detail,
            "question_type": q.question_type, "task_type": _catalog_task(q),
            "difficulty": q.difficulty,
            "stem_md": q.stem_md,
            "answer_md": q.answer_md,
            "solution_md": q.solution_md,
            "exam_points": ep_tags.get(q.id, []),
            "knowledge_nodes": kn_tags.get(q.id, []),
            "current_version": q.current_version,
        }
        for q in rows
    ]

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size if total else 0,
        "sort": sort_mode,
        "difficulty_counts": difficulty_counts,
        "difficulty_total": difficulty_total,
        "facets": facets,
    }


@router.get("/api/v2/questions/{question_id}")
async def get_public_question_detail(
    question_id: uuid.UUID,
    _user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """获取单道已发布公共题目详情（非 published 返回 404）。"""
    q = await session.get(Question, question_id)
    if q is None or q.publish_status != "published":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="公共题目不存在或未发布")

    tag_rows = (
        await session.execute(
            select(ExamPoint.id, ExamPoint.code, ExamPoint.name, ExamPoint.common_pitfalls, ExamPoint.general_tips)
            .join(QuestionExamPoint, QuestionExamPoint.exam_point_id == ExamPoint.id)
            .where(
                QuestionExamPoint.question_id == q.id,
                ExamPoint.status == "published",
            )
            .order_by(QuestionExamPoint.sort_order)
        )
    ).all()
    ep_ids = [r[0] for r in tag_rows]
    knowledge_nodes: list[dict[str, str]] = []
    if ep_ids:
        kn_rows = (
            await session.execute(
                select(
                    KnowledgeNode.id,
                    KnowledgeNode.code,
                    KnowledgeNode.name,
                    KnowledgeNode.subject,
                    KnowledgeNode.grade_level,
                )
                .join(ExamPointKnowledgeMap, ExamPointKnowledgeMap.knowledge_id == KnowledgeNode.id)
                .where(ExamPointKnowledgeMap.exam_point_id.in_(ep_ids))
            )
        ).all()
        seen_kn: set[str] = set()
        for kn_id, kn_code, kn_name, kn_subj, kn_grade in kn_rows:
            if kn_code not in seen_kn:
                seen_kn.add(kn_code)
                knowledge_nodes.append(
                    {
                        "id": str(kn_id),
                        "code": kn_code,
                        "name": kn_name,
                        "subject": kn_subj,
                        "grade_level": kn_grade,
                    }
                )

    return {
        "id": str(q.id),
        "subject": q.subject,
        "grade_level": q.grade_level,
        "grade_detail": q.grade_detail,
        "question_type": q.question_type, "task_type": _catalog_task(q),
        "difficulty": q.difficulty,
        "stem_md": q.stem_md,
        "answer_md": q.answer_md,
        "solution_md": q.solution_md,
        "current_version": q.current_version,
        "exam_points": [
            {
                "id": str(r[0]),
                "code": r[1],
                "name": r[2],
                "common_pitfalls": list(r[3] or []),
                "general_tips": list(r[4] or []),
            }
            for r in tag_rows
        ],
        "knowledge_nodes": knowledge_nodes,
    }


# ---------------------------------------------------------------------------
# 4. 教材目录清单：GET /api/v2/atlas/textbooks
# ---------------------------------------------------------------------------


@router.get("/api/v2/atlas/textbooks")
async def list_textbook_catalog(
    subject: str | None = Query(default=None, max_length=32),
    stage: str | None = Query(default=None, max_length=16),
    grade: int | None = Query(default=None, ge=1, le=9),
    edition: str | None = Query(default=None, max_length=64),
    is_revised_2022: bool | None = Query(default=None),
    has_toc: bool | None = Query(default=None),
    keyword: str | None = Query(default=None, max_length=128),
    include_toc: bool = Query(default=False),
    limit: int = Query(default=300, ge=1, le=500),
    _user: AuthPrincipal = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """查询已挂载的国家中小学教材目录清单（可选返回完整 toc_json）。"""
    stmt: Select[tuple[TextbookCatalog]] = select(TextbookCatalog)
    if subject and subject.strip():
        stmt = stmt.where(TextbookCatalog.subject == subject.strip().lower())
    if stage and stage.strip():
        stmt = stmt.where(TextbookCatalog.stage == stage.strip().lower())
    if grade is not None:
        stmt = stmt.where(TextbookCatalog.grade == grade)
    if edition and edition.strip():
        stmt = stmt.where(TextbookCatalog.edition == edition.strip())
    if is_revised_2022 is not None:
        stmt = stmt.where(TextbookCatalog.is_revised_2022 == is_revised_2022)
    if has_toc is True:
        stmt = stmt.where(TextbookCatalog.toc_synced_at.is_not(None))
    elif has_toc is False:
        stmt = stmt.where(TextbookCatalog.toc_synced_at.is_(None))
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        stmt = stmt.where(
            or_(
                TextbookCatalog.subject_label.ilike(kw),
                TextbookCatalog.edition.ilike(kw),
                TextbookCatalog.volume.ilike(kw),
                TextbookCatalog.status_label.ilike(kw),
                TextbookCatalog.source_name.ilike(kw),
                TextbookCatalog.repo_path.ilike(kw),
            )
        )

    total = int((await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one() or 0)
    rows = (
        await session.execute(
            stmt.order_by(
                TextbookCatalog.subject,
                TextbookCatalog.grade,
                TextbookCatalog.volume,
                TextbookCatalog.edition,
            ).limit(limit)
        )
    ).scalars().all()

    items: list[dict[str, Any]] = []
    for tb in rows:
        toc_list = tb.toc_json if isinstance(tb.toc_json, list) else []
        entry: dict[str, Any] = {
            "id": str(tb.id),
            "sha256": tb.sha256,
            "stage": tb.stage,
            "subject": tb.subject,
            "subject_label": tb.subject_label,
            "grade": int(tb.grade),
            "volume": tb.volume,
            "edition": tb.edition,
            "status_label": tb.status_label,
            "is_revised_2022": bool(tb.is_revised_2022),
            "pages": int(tb.pages or 0),
            "bytes": int(tb.bytes or 0),
            "repo_path": tb.repo_path,
            "platform_url": tb.platform_url or None,
            "kebiao_url": tb.kebiao_url or None,
            "source_name": tb.source_name or "",
            "toc_count": len(toc_list),
            "toc_synced_at": tb.toc_synced_at.isoformat() if tb.toc_synced_at else None,
        }
        if include_toc:
            entry["toc_json"] = toc_list
        items.append(entry)

    return {
        "items": items,
        "total": total,
    }
