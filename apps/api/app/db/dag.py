"""知识点图谱（DAG）防环写入与前置知识溯源查询。

遵循架构文档第 7.4 节：
1. 仅对 relation_type = 'PREREQUISITE' 强制无环；RELATED 允许双向。
2. 写入新边 A -> B 前，在事务内按学科锁定知识点图版本行（PostgreSQL 使用 SELECT ... FOR UPDATE），
   防止两个并发事务各自写入 A -> B 与 B -> A 形成双边环。
3. 执行全路径递归 CTE 检测 B 是否已可达 A（写入防环严禁设 2~3 跳上限）。
4. 面向学生展示或推题溯源时使用 2~3 跳限制 + 去重保护。
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import KnowledgeEdge, KnowledgeNode


class KnowledgeCycleError(ValueError):
    """写入前置知识边会形成有向环时抛出。"""


async def _would_create_cycle_postgres(
    session: AsyncSession,
    source_id: uuid.UUID,
    target_id: uuid.UUID,
) -> bool:
    """PostgreSQL 原生全路径递归 CTE 防环校验（无跳数上限）。"""
    stmt = text(
        """
        WITH RECURSIVE reachable AS (
            SELECT target_id AS node_id, ARRAY[source_id, target_id] AS path
            FROM knowledge_edges
            WHERE source_id = :target_id AND relation_type = 'PREREQUISITE'
            UNION ALL
            SELECT e.target_id, r.path || e.target_id
            FROM knowledge_edges e
            JOIN reachable r ON e.source_id = r.node_id
            WHERE e.relation_type = 'PREREQUISITE'
              AND NOT (e.target_id = ANY(r.path))
        )
        SELECT EXISTS (SELECT 1 FROM reachable WHERE node_id = :source_id) AS would_create_cycle
        """
    )
    result = await session.execute(stmt, {"source_id": source_id, "target_id": target_id})
    return bool(result.scalar())


async def _would_create_cycle_generic(
    session: AsyncSession,
    source_id: uuid.UUID,
    target_id: uuid.UUID,
) -> bool:
    """非 PostgreSQL（如 SQLite 隔离单测库）的全路径 BFS 防环等价实现。"""
    rows = await session.execute(
        select(KnowledgeEdge.source_id, KnowledgeEdge.target_id).where(
            KnowledgeEdge.relation_type == "PREREQUISITE"
        )
    )
    adjacency: dict[uuid.UUID, list[uuid.UUID]] = {}
    for src, dst in rows.all():
        adjacency.setdefault(src, []).append(dst)

    visited: set[uuid.UUID] = {target_id}
    queue: list[uuid.UUID] = [target_id]
    while queue:
        curr = queue.pop(0)
        for nxt in adjacency.get(curr, ()):
            if nxt == source_id:
                return True
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    return False


async def add_knowledge_edge_safe(
    session: AsyncSession,
    source_id: uuid.UUID,
    target_id: uuid.UUID,
    *,
    relation_type: str = "PREREQUISITE",
    weight: float = 1.0,
) -> KnowledgeEdge:
    """安全写入知识点有向边：事务级锁图版本 + 全路径防环校验。

    调用方应在事务上下文（如 `async with session.begin():`）中调用，或由本函数复用当前事务。
    """
    if source_id == target_id:
        raise KnowledgeCycleError("禁止写入自环边（source_id 不能等于 target_id）")
    if relation_type not in (
        "PREREQUISITE",
        "RELATED",
        "CONTAINS",
        "LEADS_TO",
        "APPLIES_TO",
        "TESTS",
        "SAME_AS",
    ):
        raise ValueError(f"不支持的边关系类型: {relation_type}")

    # 1. 校验两端节点存在，并在 PostgreSQL 上对同课程图节点按确定顺序加行锁（防死锁与并发成环）
    bind = session.get_bind()
    dialect_name = bind.dialect.name if bind is not None else ""

    node_stmt = select(KnowledgeNode).where(KnowledgeNode.id.in_([source_id, target_id]))
    nodes = (await session.execute(node_stmt)).scalars().all()
    if len(nodes) != 2:
        raise ValueError("source_id 或 target_id 对应的知识点节点不存在")

    subjects = sorted({n.subject for n in nodes})
    if dialect_name == "postgresql":
        # 锁定涉及学科的全部图节点行以串行化该课程图版本变更
        lock_stmt = (
            select(KnowledgeNode.id)
            .where(KnowledgeNode.subject.in_(subjects))
            .order_by(KnowledgeNode.id)
            .with_for_update()
        )
        await session.execute(lock_stmt)

    # 2. 若已存在完全相同的边，幂等更新权重并返回
    existing = await session.get(KnowledgeEdge, (source_id, target_id, relation_type))
    if existing is not None:
        existing.weight = weight
        await session.flush()
        return existing

    # 3. 仅对 PREREQUISITE 执行全路径防环校验
    if relation_type == "PREREQUISITE":
        if dialect_name == "postgresql":
            has_cycle = await _would_create_cycle_postgres(session, source_id, target_id)
        else:
            has_cycle = await _would_create_cycle_generic(session, source_id, target_id)
        if has_cycle:
            raise KnowledgeCycleError(
                f"写入前置边 {source_id} -> {target_id} 将在知识图谱中形成环路，已拒绝"
            )

    edge = KnowledgeEdge(
        source_id=source_id,
        target_id=target_id,
        relation_type=relation_type,
        weight=weight,
    )
    session.add(edge)

    # 4. 递增图版本号
    for node in nodes:
        node.graph_version += 1

    await session.flush()
    return edge


async def get_prerequisite_ancestors(
    session: AsyncSession,
    node_id: uuid.UUID,
    *,
    max_depth: int = 3,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """面向学生展示或推题溯源：向前追溯最多 2~3 跳的先修知识点（带去重与上限保护）。"""
    safe_depth = max(1, min(int(max_depth), 3))
    safe_limit = max(1, min(int(limit), 100))
    bind = session.get_bind()
    dialect_name = bind.dialect.name if bind is not None else ""

    if dialect_name == "postgresql":
        stmt = text(
            """
            WITH RECURSIVE ancestors AS (
                SELECT e.source_id AS node_id, 1 AS depth, ARRAY[e.target_id, e.source_id] AS path
                FROM knowledge_edges e
                WHERE e.target_id = :node_id AND e.relation_type = 'PREREQUISITE'
                UNION ALL
                SELECT e.source_id, a.depth + 1, a.path || e.source_id
                FROM knowledge_edges e
                JOIN ancestors a ON e.target_id = a.node_id
                WHERE e.relation_type = 'PREREQUISITE'
                  AND a.depth < :max_depth
                  AND NOT (e.source_id = ANY(a.path))
            )
            SELECT DISTINCT ON (n.id)
                n.id, n.code, n.name, n.subject, n.grade_level, a.depth
            FROM ancestors a
            JOIN knowledge_nodes n ON n.id = a.node_id
            ORDER BY n.id, a.depth ASC
            LIMIT :limit
            """
        )
        rows = (
            await session.execute(
                stmt,
                {"node_id": node_id, "max_depth": safe_depth, "limit": safe_limit},
            )
        ).mappings().all()
        return [dict(r) for r in rows]

    # SQLite 兼容回落实现
    edge_rows = (
        await session.execute(
            select(KnowledgeEdge.source_id, KnowledgeEdge.target_id).where(
                KnowledgeEdge.relation_type == "PREREQUISITE"
            )
        )
    ).all()
    reverse_adj: dict[uuid.UUID, list[uuid.UUID]] = {}
    for src, dst in edge_rows:
        reverse_adj.setdefault(dst, []).append(src)

    visited_depth: dict[uuid.UUID, int] = {}
    frontier: list[tuple[uuid.UUID, int]] = [(node_id, 0)]
    while frontier:
        curr, depth = frontier.pop(0)
        if depth >= safe_depth:
            continue
        for parent in reverse_adj.get(curr, ()):
            if parent == node_id:
                continue
            if parent not in visited_depth:
                visited_depth[parent] = depth + 1
                frontier.append((parent, depth + 1))

    if not visited_depth:
        return []

    nodes = (
        await session.execute(
            select(KnowledgeNode).where(KnowledgeNode.id.in_(list(visited_depth.keys())))
        )
    ).scalars().all()
    results = [
        {
            "id": n.id,
            "code": n.code,
            "name": n.name,
            "subject": n.subject,
            "grade_level": n.grade_level,
            "depth": visited_depth[n.id],
        }
        for n in nodes
    ]
    results.sort(key=lambda item: (item["depth"], item["code"]))
    return results[:safe_limit]
