"""考点星空、知识星河与公共题库集成测试（隔离库运行，绝不污染正式数据）。"""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient

from app.db.models import SolveRun, StepFeedbackLog
from app.db.session import get_session_factory


@pytest.mark.asyncio
async def test_atlas_and_qbank_clean_empty_state(client: AsyncClient) -> None:
    """空库洁净启动下：考点星空、知识星河与公共题库均返回空集与 0 统计。"""
    headers = {"X-User-Id": "student_a"}

    sf = await client.get("/api/v2/atlas/exam-points", headers=headers)
    assert sf.status_code == 200
    sf_data = sf.json()
    assert sf_data["nodes"] == []
    assert sf_data["facets"]["exam_point_total"] == 0

    gx = await client.get("/api/v2/atlas/knowledge-graph", headers=headers)
    assert gx.status_code == 200
    gx_data = gx.json()
    assert gx_data["nodes"] == []
    assert gx_data["edges"] == []

    qb = await client.get("/api/v2/questions", headers=headers)
    assert qb.status_code == 200
    qb_data = qb.json()
    assert qb_data["items"] == []
    assert qb_data["total"] == 0


@pytest.mark.asyncio
async def test_atlas_starfield_galaxy_qbank_and_isolation(
    client: AsyncClient,
) -> None:
    """验证发布图谱/考点/题目后的星空、星河先修溯源、草稿隔离与跨账号掌握度隔离。"""
    admin_headers = {"X-Admin-Token": "test-admin-secret"}
    # 1. 管理员创建 2 个知识节点与先修边 N1 -> N2
    n1 = (
        await client.post(
            "/api/admin/graph/nodes",
            headers=admin_headers,
            json={"code": "KN_BASE", "name": "有理数运算", "subject": "math", "grade_level": "junior_high"},
        )
    ).json()
    n2 = (
        await client.post(
            "/api/admin/graph/nodes",
            headers=admin_headers,
            json={"code": "KN_EQ", "name": "一元一次方程", "subject": "math", "grade_level": "junior_high"},
        )
    ).json()

    edge_resp = await client.post(
        "/api/admin/graph/edges",
        headers=admin_headers,
        json={"source_id": n1["id"], "target_id": n2["id"], "relation_type": "PREREQUISITE", "weight": 1.0},
    )
    assert edge_resp.status_code == 201

    # 2. 创建 2 个已发布考点并映射至知识节点
    ep1 = (
        await client.post(
            "/api/admin/exam-points",
            headers=admin_headers,
            json={
                "code": "EP-BASE",
                "name": "有理数加减",
                "subject": "math",
                "grade_level": "junior_high",
                "common_pitfalls": ["负号漏变号"],
                "general_tips": ["先定符号再算绝对值"],
                "knowledge_node_ids": [n1["id"]],
            },
        )
    ).json()
    ep2 = (
        await client.post(
            "/api/admin/exam-points",
            headers=admin_headers,
            json={
                "code": "EP-EQ",
                "name": "去括号解方程",
                "subject": "math",
                "grade_level": "junior_high",
                "knowledge_node_ids": [n2["id"]],
            },
        )
    ).json()

    # 补充考点-知识节点主映射（模拟教研映射或分类法融合入库）
    from app.db.models import ExamPointKnowledgeMap

    factory = get_session_factory()
    async with factory() as db:
        db.add(ExamPointKnowledgeMap(exam_point_id=uuid.UUID(ep1["id"]), knowledge_id=uuid.UUID(n1["id"]), is_primary=True))
        db.add(ExamPointKnowledgeMap(exam_point_id=uuid.UUID(ep2["id"]), knowledge_id=uuid.UUID(n2["id"]), is_primary=True))
        await db.commit()

    # 3. 创建 1 道已发布题 + 1 道草稿题（验证草稿绝不泄露给学生）
    q_pub = (
        await client.post(
            "/api/admin/questions",
            headers=admin_headers,
            json={
                "subject": "math",
                "grade_level": "junior_high",
                "question_type": "calculation",
                "difficulty": 2,
                "stem_md": "解方程：$3(x-2)=12$",
                "answer_md": "$x=6$",
                "solution_md": "展开得 $3x-6=12$，解得 $x=6$。",
                "exam_point_ids": [ep2["id"]],
            },
        )
    ).json()
    pub_res = await client.post(f"/api/admin/questions/{q_pub['id']}/publish", headers=admin_headers)
    assert pub_res.status_code == 200

    from app.db.models import QuestionExamPoint

    async with factory() as db:
        db.add(
            QuestionExamPoint(
                question_id=uuid.UUID(q_pub["id"]),
                question_ver=1,
                exam_point_id=uuid.UUID(ep2["id"]),
                sort_order=1,
                confidence=1.0,
                tagged_by="human",
            )
        )
        await db.commit()

    q_draft = (
        await client.post(
            "/api/admin/questions",
            headers=admin_headers,
            json={
                "subject": "math",
                "grade_level": "junior_high",
                "question_type": "calculation",
                "difficulty": 3,
                "stem_md": "草稿未发布题目",
                "answer_md": "1",
                "solution_md": "草稿解析",
            },
        )
    ).json()

    # 4. student_a 通过真实接口用 question_id 直连解题并提交 mastered 反馈（验证 student_b 不可见）
    from tests.conftest import parse_sse_events

    solve_resp = await client.post(
        "/api/v2/solve/stream",
        headers={"X-User-Id": "student_a"},
        json={"question_id": q_pub["id"], "request_id": "req_atlas_qbank_solve", "mode": "concurrent"},
    )
    assert solve_resp.status_code == 200
    events = parse_sse_events(solve_resp.text)
    started = next(e for e in events if e["event"] == "solve_started")
    solve_id = started["data"]["solve_id"]
    revision = started["data"]["revision"]

    fb_resp = await client.post(
        "/api/v2/telemetry/step-feedback",
        headers={"X-User-Id": "student_a"},
        json={
            "solve_id": solve_id,
            "revision": revision,
            "step_id": "s1",
            "level": "mastered",
            "exam_point_code": "EP-EQ",
            "request_id": "fb_atlas_seed_1",
        },
    )
    assert fb_resp.status_code == 200

    # 5. 验证考点星空：student_a 看到 EP-EQ 已点亮，student_b 看到未探索，且有星系连线
    sf_a = (await client.get("/api/v2/atlas/exam-points?subject=math", headers={"X-User-Id": "student_a"})).json()
    sf_b = (await client.get("/api/v2/atlas/exam-points?subject=math", headers={"X-User-Id": "student_b"})).json()
    assert len(sf_a["nodes"]) == 2
    assert len(sf_a["links"]) >= 1
    ep_eq_a = next(n for n in sf_a["nodes"] if n["code"] == "EP-EQ")
    ep_eq_b = next(n for n in sf_b["nodes"] if n["code"] == "EP-EQ")
    assert ep_eq_a["mastery_status"] == "mastered"
    assert ep_eq_a["question_count"] == 1
    assert ep_eq_b["mastery_status"] == "unexplored"

    # 6. 验证知识星河 DAG 拓扑分层、focus_code 邻域展开、先修+后继双向溯源与关联题量
    gx = (
        await client.get(
            "/api/v2/atlas/knowledge-graph?focus_code=KN_EQ&expand_neighbors=true",
            headers={"X-User-Id": "student_a"},
        )
    ).json()
    assert gx["focus_node_id"] == n2["id"]
    assert len(gx["nodes"]) == 2
    assert len(gx["edges"]) == 1
    node_eq = next(n for n in gx["nodes"] if n["code"] == "KN_EQ")
    assert node_eq["topo_layer"] == 1
    assert node_eq["prereq_count"] == 1
    assert node_eq["successor_count"] == 0
    assert node_eq["question_count"] == 1
    assert node_eq["exam_points"][0]["question_count"] == 1

    anc = (
        await client.get(
            f"/api/v2/atlas/knowledge-nodes/{n2['id']}/ancestors?max_depth=3",
            headers={"X-User-Id": "student_a"},
        )
    ).json()
    assert len(anc["ancestors"]) == 1
    assert anc["ancestors"][0]["code"] == "KN_BASE"
    assert anc["successors"] == []

    base_rel = (
        await client.get(
            f"/api/v2/atlas/knowledge-nodes/{n1['id']}/ancestors?max_depth=3",
            headers={"X-User-Id": "student_a"},
        )
    ).json()
    assert len(base_rel["successors"]) == 1
    assert base_rel["successors"][0]["code"] == "KN_EQ"
    assert base_rel["successors"][0]["relation_type"] == "PREREQUISITE"

    # 7. 验证公共题库支持按考点与知识星河节点筛选、返回双向关联且不泄露 draft
    qb = (
        await client.get(
            "/api/v2/questions?subject=math&knowledge_node_code=KN_EQ",
            headers={"X-User-Id": "student_a"},
        )
    ).json()
    assert qb["total"] == 1
    assert qb["items"][0]["id"] == q_pub["id"]
    assert qb["items"][0]["knowledge_nodes"][0]["code"] == "KN_EQ"

    q_detail = (await client.get(f"/api/v2/questions/{q_pub['id']}", headers={"X-User-Id": "student_a"})).json()
    assert q_detail["knowledge_nodes"][0]["code"] == "KN_EQ"

    draft_detail = await client.get(f"/api/v2/questions/{q_draft['id']}", headers={"X-User-Id": "student_a"})
    assert draft_detail.status_code == 404
