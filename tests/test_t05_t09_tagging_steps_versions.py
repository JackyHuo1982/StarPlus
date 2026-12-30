"""StarPlus 1.0 端到端验收测试：T05–T09（候选白名单、主子流分步、等级切换缓存、版本断流恢复、一题多解）。"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from sqlalchemy import select

from app.db.models import ExamPoint, Question, QuestionExamPoint, SolveRun
from app.db.session import get_session_factory
from app.haystack_pipes.tagger_offline import OfflineTaggerService
from app.schemas.perception import PerceptionResult
from app.services.model_registry import ModelRegistryService
from tests.conftest import make_jpeg_bytes, parse_sse_events


@pytest.mark.asyncio
async def test_t05_candidate_whitelist_and_human_tag_protection(isolated_env):
    """T05 候选白名单校验：拦截越界/重复/低分(<0.75)/过期版本，严格保护 tagged_by='human'。"""
    factory = get_session_factory()
    async with factory() as db:
        ep_human = ExamPoint(
            code="MATH-HUMAN-01",
            name="人工确认考点",
            subject="math",
            grade_level="junior_high",
            definition_md="人工核定核心考点",
            content_version=1,
            status="published",
        )
        ep_valid = ExamPoint(
            code="MATH-EQ-01",
            name="一元一次方程移项",
            subject="math",
            grade_level="junior_high",
            definition_md="一元一次方程移项与合并同类项",
            content_version=1,
            status="published",
        )
        ep_stale = ExamPoint(
            code="MATH-STALE-01",
            name="将被并发修改版本的考点",
            subject="math",
            grade_level="junior_high",
            definition_md="方程求解步骤",
            content_version=1,
            status="published",
        )
        db.add_all([ep_human, ep_valid, ep_stale])
        await db.flush()

        q = Question(
            subject="math",
            grade_level="junior_high",
            question_type="equation",
            difficulty=2,
            stem_md="解一元一次方程：$2x + 3 = 15$",
            stem_plain="解一元一次方程 2x + 3 = 15",
            answer_md="$x = 6$",
            solution_md="移项得 $2x = 12$，故 $x = 6$。",
            content_hash="hash_t05_001",
            publish_status="published",
            current_version=1,
        )
        db.add(q)
        await db.flush()

        # 预先写入人工确认标签
        db.add(
            QuestionExamPoint(
                question_id=q.id,
                question_ver=1,
                exam_point_id=ep_human.id,
                sort_order=1,
                confidence=1.0,
                tagged_by="human",
            )
        )
        await db.commit()
        q_id = q.id
        ep_human_id = ep_human.id
        ep_stale_id = ep_stale.id

    tagger = OfflineTaggerService(threshold=0.75)

    # 1. 注入越界序号(0, 99)、重复项(index=1 两次)、低分项(0.60 < 0.75)
    async with factory() as db:
        res = await tagger.tag_question(
            db,
            question_id=q_id,
            custom_selections=[
                {"local_index": 0, "score": 0.99},   # 越界拦截
                {"local_index": 99, "score": 0.99},  # 越界拦截
                {"local_index": 1, "score": 0.92},   # 合法
                {"local_index": 1, "score": 0.88},   # 重复去重
                {"local_index": 2, "score": 0.60},   # 低分(<0.75)拦截
                {"local_index": 3, "score": 0.95},   # 合法
            ],
        )
        await db.commit()
        assert str(ep_human_id) in res["protected_human_ids"]
        # 最多保留非重复且 >= 0.75 的项，人工标签不被覆盖
        rows = (
            await db.execute(select(QuestionExamPoint).where(QuestionExamPoint.question_id == q_id))
        ).scalars().all()
        by_ep = {r.exam_point_id: r for r in rows}
        assert ep_human_id in by_ep
        assert by_ep[ep_human_id].tagged_by == "human"
        assert all(r.confidence >= 0.75 for r in rows)

    # 2. 验证过期版本校验：打标前修改 content_version，过期候选被拦截不写入
    from app.haystack_pipes import tagger_offline as tagger_mod

    orig_filter = tagger_mod.filter_candidates_whitelist

    def inject_stale_version(indexed_candidates, selections, *, threshold=0.75, max_items=3):
        items = orig_filter(indexed_candidates, selections, threshold=threshold, max_items=max_items)
        for it in items:
            if it["id"] == str(ep_stale_id):
                it["content_version"] = 999  # 故意制造过期快照版本号不匹配
        return items

    orig_attr = tagger_mod.filter_candidates_whitelist
    tagger_mod.filter_candidates_whitelist = inject_stale_version
    try:
        async with factory() as db:
            res2 = await tagger.tag_question(
                db,
                question_id=q_id,
                custom_selections=[
                    {"local_index": 1, "score": 0.90},
                    {"local_index": 2, "score": 0.90},
                    {"local_index": 3, "score": 0.90},
                ],
            )
            await db.commit()
            assert str(ep_stale_id) in res2["skipped_stale_ids"]
            assert all(item["exam_point_id"] != str(ep_stale_id) for item in res2["applied"])
    finally:
        tagger_mod.filter_candidates_whitelist = orig_attr


@pytest.mark.asyncio
async def test_t06_main_and_sub_stream_non_blocking_step_explain(client, monkeypatch):
    """T06 主子流分步交互：主流 s1 已冻结、s2 未结束时，对 s1 触发子流讲解，互不阻塞。"""
    headers = {"X-User-Id": "student_t06"}
    s1_frozen_ready = asyncio.Event()
    release_s2 = asyncio.Event()

    async def slow_step2_solve(self, session, **kwargs):
        yield {"section": "idea", "index": 0, "phase": "done", "delta": "分步求解方程。"}
        yield {"section": "steps", "index": 0, "step_id": "s1", "phase": "done", "delta": "移项：$2x = 15 - 3 = 12$。"}
        # 等待一会儿确保 s1 已落库冻结，然后通知外部可以发起单步子流
        await asyncio.sleep(0.08)
        s1_frozen_ready.set()
        # 阻塞主流 s2，直到子流完成再放行
        await asyncio.wait_for(release_s2.wait(), timeout=5.0)
        yield {"section": "steps", "index": 1, "step_id": "s2", "phase": "done", "delta": "两边同除以 2：$x = 6$。"}
        yield {"section": "answer", "index": 0, "phase": "done", "delta": "$x = 6$"}

    monkeypatch.setattr(ModelRegistryService, "stream_solve", slow_step2_solve)

    req_id = f"t06-main-{uuid.uuid4().hex[:6]}"
    main_task = asyncio.create_task(
        client.post(
            "/api/v2/solve/text/stream",
            json={"request_id": req_id, "stem_md": "解方程：$2x + 3 = 15$"},
            headers=headers,
        )
    )

    await asyncio.wait_for(s1_frozen_ready.wait(), timeout=4.0)
    # 主流此时肯定还没结束
    assert not main_task.done()

    # 从隔离库查出正在运行的 solve_id
    factory = get_session_factory()
    solve_id = None
    for _ in range(20):
        async with factory() as db:
            run = (await db.execute(select(SolveRun).where(SolveRun.request_id == req_id))).scalar_one_or_none()
            if run and "s1" in (run.frozen_steps or {}):
                solve_id = str(run.solve_id)
                break
        await asyncio.sleep(0.05)
    assert solve_id is not None

    # 在主流尚未结束时，对 s1 提交 completely_lost 反馈并消费独立子流
    fb_resp = await client.post(
        "/api/v2/telemetry/step-feedback",
        json={
            "solve_id": solve_id,
            "revision": 1,
            "step_id": "s1",
            "level": "completely_lost",
            "request_id": f"t06-fb-{uuid.uuid4().hex[:6]}",
        },
        headers=headers,
    )
    assert fb_resp.status_code == 200
    fb_data = fb_resp.json()
    assert fb_data["triggers_explain"] is True

    sub_resp = await client.post(
        "/api/v2/solve/step-explain/stream",
        json={
            "solve_id": solve_id,
            "revision": 1,
            "step_id": "s1",
            "feedback_id": fb_data["feedback_id"],
            "request_id": f"t06-ex-{uuid.uuid4().hex[:6]}",
            "level": "completely_lost",
        },
        headers=headers,
    )
    assert sub_resp.status_code == 200
    sub_events = parse_sse_events(sub_resp.text)
    assert [e["event"] for e in sub_events][0] == "explain_started"
    assert any(e["event"] == "explain_chunk" for e in sub_events)
    assert [e["event"] for e in sub_events][-1] == "explain_done"

    # 此时主流仍在等待，说明子流完全独立于主流完成
    assert not main_task.done()
    release_s2.set()

    main_resp = await main_task
    assert main_resp.status_code == 200
    main_events = parse_sse_events(main_resp.text)
    assert any(e["event"] == "solve_done" and e["data"]["status"] == "completed" for e in main_events)


@pytest.mark.asyncio
async def test_t07_feedback_levels_dedup_cache_and_zero_llm_positive(client, monkeypatch):
    """T07 等级切换与缓存：同等级连点去重、两级负反馈差异、二次缓存命中 from_cache=true、正反馈零调用、跨账号禁止读缓存。"""
    headers_a = {"X-User-Id": "student_t07_a"}
    headers_b = {"X-User-Id": "student_t07_b"}

    r = await client.post(
        "/api/v2/solve/text/stream",
        json={"request_id": f"t07-solve-{uuid.uuid4().hex[:6]}", "stem_md": "解方程：$2x + 3 = 15$"},
        headers=headers_a,
    )
    assert r.status_code == 200
    events = parse_sse_events(r.text)
    solve_id = [e["data"]["solve_id"] for e in events if e["event"] == "solve_started"][0]

    explain_llm_calls = 0
    orig_explain = ModelRegistryService.stream_step_explain

    async def spy_explain(self, session, **kwargs):
        nonlocal explain_llm_calls
        explain_llm_calls += 1
        async for piece in orig_explain(self, session, **kwargs):
            yield piece

    monkeypatch.setattr(ModelRegistryService, "stream_step_explain", spy_explain)

    # 1. 同等级连点去重（相同 request_id）
    dup_req_id = f"t07-fb-dup-{uuid.uuid4().hex[:6]}"
    fb1 = await client.post(
        "/api/v2/telemetry/step-feedback",
        json={"solve_id": solve_id, "revision": 1, "step_id": "s1", "level": "completely_lost", "request_id": dup_req_id},
        headers=headers_a,
    )
    fb2 = await client.post(
        "/api/v2/telemetry/step-feedback",
        json={"solve_id": solve_id, "revision": 1, "step_id": "s1", "level": "completely_lost", "request_id": dup_req_id},
        headers=headers_a,
    )
    assert fb1.status_code == 200 and fb2.status_code == 200
    assert fb1.json()["deduplicated"] is False
    assert fb2.json()["deduplicated"] is True
    assert fb1.json()["feedback_id"] == fb2.json()["feedback_id"]

    # 2. 首次 completely_lost 调模型，二次同等级命中缓存 from_cache=True 且不再调模型
    ex1 = await client.post(
        "/api/v2/solve/step-explain/stream",
        json={
            "solve_id": solve_id,
            "revision": 1,
            "step_id": "s1",
            "feedback_id": fb1.json()["feedback_id"],
            "request_id": f"t07-ex1-{uuid.uuid4().hex[:6]}",
            "level": "completely_lost",
        },
        headers=headers_a,
    )
    ev_ex1 = parse_sse_events(ex1.text)
    assert ev_ex1[0]["data"]["from_cache"] is False
    assert explain_llm_calls == 1

    ex2 = await client.post(
        "/api/v2/solve/step-explain/stream",
        json={
            "solve_id": solve_id,
            "revision": 1,
            "step_id": "s1",
            "feedback_id": fb1.json()["feedback_id"],
            "request_id": f"t07-ex2-{uuid.uuid4().hex[:6]}",
            "level": "completely_lost",
        },
        headers=headers_a,
    )
    ev_ex2 = parse_sse_events(ex2.text)
    assert ev_ex2[0]["data"]["from_cache"] is True
    assert ev_ex2[-1]["data"]["from_cache"] is True
    assert explain_llm_calls == 1  # 未再次调用模型

    # 3. 切换到 slightly_confused：不同等级，触发一次新调用
    fb_sc = await client.post(
        "/api/v2/telemetry/step-feedback",
        json={
            "solve_id": solve_id,
            "revision": 1,
            "step_id": "s1",
            "level": "slightly_confused",
            "request_id": f"t07-fb-sc-{uuid.uuid4().hex[:6]}",
        },
        headers=headers_a,
    )
    ex_sc = await client.post(
        "/api/v2/solve/step-explain/stream",
        json={
            "solve_id": solve_id,
            "revision": 1,
            "step_id": "s1",
            "feedback_id": fb_sc.json()["feedback_id"],
            "request_id": f"t07-ex-sc-{uuid.uuid4().hex[:6]}",
            "level": "slightly_confused",
        },
        headers=headers_a,
    )
    assert ex_sc.status_code == 200
    assert explain_llm_calls == 2

    # 4. 正反馈 understood / mastered：triggers_explain=False，零模型调用
    for lvl in ("understood", "mastered"):
        fb_pos = await client.post(
            "/api/v2/telemetry/step-feedback",
            json={
                "solve_id": solve_id,
                "revision": 1,
                "step_id": "s1",
                "level": lvl,
                "request_id": f"t07-fb-{lvl}-{uuid.uuid4().hex[:6]}",
            },
            headers=headers_a,
        )
        assert fb_pos.status_code == 200
        assert fb_pos.json()["triggers_explain"] is False
    assert explain_llm_calls == 2

    # 5. 跨账号 student_b 不得读取 student_a 的缓存或提交反馈
    cross_ex = await client.post(
        "/api/v2/solve/step-explain/stream",
        json={
            "solve_id": solve_id,
            "revision": 1,
            "step_id": "s1",
            "feedback_id": fb1.json()["feedback_id"],
            "request_id": f"t07-cross-{uuid.uuid4().hex[:6]}",
            "level": "completely_lost",
        },
        headers=headers_b,
    )
    assert cross_ex.status_code == 403


@pytest.mark.asyncio
async def test_t08_idempotency_conflict_reconnect_replay_and_revision_inherit_image(client, monkeypatch):
    """T08 版本、断流与恢复：同 request_id 同指纹按 Last-Event-ID 补发、不同指纹 409、改题重解递增 revision 且有图题继承原图。"""
    headers = {"X-User-Id": "student_t08"}

    # 上传几何图题
    up = await client.post(
        "/api/v2/assets",
        files={"file": ("geo.jpg", make_jpeg_bytes(), "image/jpeg")},
        headers=headers,
    )
    assert up.status_code == 201
    asset_id = up.json()["asset_id"]

    async def mock_geo_vision(self, session, **kwargs):
        return (
            PerceptionResult(
                is_question=True,
                grade="junior_high",
                subject="math",
                question_type="proof",
                stem_md="如图，△ABC中AB=AC，求证∠B=∠C。",
                has_diagram=True,
                diagram_required="yes",
                boxes=[[20, 20, 200, 150]],
            ),
            {"mock": True},
        )

    monkeypatch.setattr(ModelRegistryService, "call_vision_perception", mock_geo_vision)

    req_id = f"t08-idem-{uuid.uuid4().hex[:6]}"
    r1 = await client.post(
        "/api/v2/solve/stream",
        json={"asset_id": asset_id, "request_id": req_id, "mode": "concurrent"},
        headers=headers,
    )
    assert r1.status_code == 200
    ev1 = parse_sse_events(r1.text)
    assert len(ev1) >= 4
    solve_id = ev1[0]["data"]["solve_id"]
    mid_event_id = ev1[1]["id"]
    mid_seq = ev1[1]["data"]["seq"]

    # 1. 同 request_id + 同指纹 + Last-Event-ID -> 仅补发 seq > mid_seq 的帧
    r_replay = await client.post(
        "/api/v2/solve/stream",
        json={"asset_id": asset_id, "request_id": req_id, "mode": "concurrent"},
        headers={**headers, "Last-Event-ID": mid_event_id},
    )
    assert r_replay.status_code == 200
    ev_replay = parse_sse_events(r_replay.text)
    assert len(ev_replay) > 0
    assert all(e["data"]["seq"] > mid_seq for e in ev_replay)

    # 2. 同 request_id + 不同指纹 -> 409 Conflict
    r_conflict = await client.post(
        "/api/v2/solve/stream",
        json={"asset_id": asset_id, "request_id": req_id, "mode": "textbook_grounded"},
        headers=headers,
    )
    assert r_conflict.status_code == 409

    # 3. 改题重解递增 revision，且有图题自动继承原 asset_id 走 multimodal
    r_rev = await client.post(
        "/api/v2/solve/text/stream",
        json={
            "request_id": f"t08-rev2-{uuid.uuid4().hex[:6]}",
            "parent_solve_id": solve_id,
            "source_revision": 1,
            "stem_md": "如图，△ABC中AB=AC=5，求证∠B=∠C。",
            "action": "text_re_solve",
        },
        headers=headers,
    )
    assert r_rev.status_code == 200
    ev_rev = parse_sse_events(r_rev.text)
    started_rev = [e["data"] for e in ev_rev if e["event"] == "solve_started"][0]
    done_rev = [e["data"] for e in ev_rev if e["event"] == "solve_done"][-1]
    assert started_rev["revision"] == 2
    assert done_rev["modality"] == "multimodal"

    # 核对数据库中新轮次确实继承了原 asset_id
    factory = get_session_factory()
    async with factory() as db:
        run_rev2 = await db.get(SolveRun, uuid.UUID(started_rev["solve_id"]))
        assert run_rev2 is not None
        assert str(run_rev2.asset_id) == asset_id
        assert run_rev2.revision == 2


@pytest.mark.asyncio
async def test_t09_multiple_methods_and_independent_feedback(client):
    """T09 一题多解：连续 retry_method 产出不同 method_summary，且各版本四级反馈相互独立。"""
    headers = {"X-User-Id": "student_t09"}

    # 第 1 种解法
    r1 = await client.post(
        "/api/v2/solve/text/stream",
        json={"request_id": f"t09-m1-{uuid.uuid4().hex[:6]}", "stem_md": "解方程：$2x + 3 = 15$"},
        headers=headers,
    )
    assert r1.status_code == 200
    ev1 = parse_sse_events(r1.text)
    sid1 = [e["data"]["solve_id"] for e in ev1 if e["event"] == "solve_started"][0]

    # 第 2 种解法（retry_method）
    r2 = await client.post(
        "/api/v2/solve/text/stream",
        json={
            "request_id": f"t09-m2-{uuid.uuid4().hex[:6]}",
            "parent_solve_id": sid1,
            "source_revision": 1,
            "stem_md": "解方程：$2x + 3 = 15$",
            "action": "retry_method",
        },
        headers=headers,
    )
    assert r2.status_code == 200
    ev2 = parse_sse_events(r2.text)
    sid2 = [e["data"]["solve_id"] for e in ev2 if e["event"] == "solve_started"][0]
    rev2 = [e["data"]["revision"] for e in ev2 if e["event"] == "solve_started"][0]

    snap1 = (await client.get(f"/api/v2/solves/{sid1}", headers=headers)).json()
    snap2 = (await client.get(f"/api/v2/solves/{sid2}", headers=headers)).json()
    assert snap1["method_summary"] is not None
    assert snap2["method_summary"] is not None
    assert snap1["method_summary"]["method_name"] != snap2["method_summary"]["method_name"]

    # 两版分别提交不同的四级步骤反馈，互不影响
    fb1 = await client.post(
        "/api/v2/telemetry/step-feedback",
        json={
            "solve_id": sid1,
            "revision": 1,
            "step_id": "s1",
            "level": "completely_lost",
            "request_id": f"t09-fb1-{uuid.uuid4().hex[:6]}",
        },
        headers=headers,
    )
    fb2 = await client.post(
        "/api/v2/telemetry/step-feedback",
        json={
            "solve_id": sid2,
            "revision": rev2,
            "step_id": "s1",
            "level": "mastered",
            "request_id": f"t09-fb2-{uuid.uuid4().hex[:6]}",
        },
        headers=headers,
    )
    assert fb1.status_code == 200 and fb2.status_code == 200
    assert fb1.json()["level"] == "completely_lost"
    assert fb2.json()["level"] == "mastered"
    assert fb1.json()["feedback_id"] != fb2.json()["feedback_id"]
