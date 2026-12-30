"""后台单题耗时瀑布图（19 项监控指标）与管理员观测接口端到端单元测试。"""

from __future__ import annotations

import uuid

import pytest

from tests.conftest import make_jpeg_bytes, parse_sse_events


@pytest.mark.asyncio
async def test_admin_ops_trace_waterfall_19_metrics(client) -> None:
    """完成一次拍照解题后，管理员观测接口返回完整 19 项监控指标与瀑布图 spans，普通用户不可访问。"""
    student_headers = {"X-User-Id": "student_trace_test"}
    admin_headers = {"X-Admin-Token": "test-admin-secret"}

    # 1. 未带管理员令牌访问监控接口应被拒绝
    denied = await client.get("/api/admin/ops/traces", headers=student_headers)
    assert denied.status_code in (401, 403)

    # 2. 上传一张清晰题图并完成主解题流
    img_bytes = make_jpeg_bytes(width=400, height=300, color=(248, 250, 252))
    up = await client.post(
        "/api/v2/assets",
        files={"file": ("linear_equation.jpg", img_bytes, "image/jpeg")},
        headers=student_headers,
    )
    assert up.status_code == 201, up.text
    asset_id = up.json()["asset_id"]

    req_id = f"trace-req-{uuid.uuid4().hex[:8]}"
    resp = await client.post(
        "/api/v2/solve/stream",
        json={"asset_id": asset_id, "request_id": req_id, "mode": "concurrent"},
        headers=student_headers,
    )
    assert resp.status_code == 200
    events = parse_sse_events(resp.text)
    assert any(e["event"] == "solve_done" for e in events)

    # 3. 管理员拉取最近耗时瀑布图列表
    list_resp = await client.get("/api/admin/ops/traces?limit=10", headers=admin_headers)
    assert list_resp.status_code == 200, list_resp.text
    items = list_resp.json()["items"]
    matched = [it for it in items if it["request_id"] == req_id]
    assert len(matched) == 1
    solve_id = matched[0]["solve_id"]
    assert matched[0]["has_trace"] is True
    assert matched[0]["total_solve_ms"] >= 1

    # 4. 拉取单题瀑布图详情，核验 19 项关键指标结构完整
    detail_resp = await client.get(f"/api/admin/ops/traces/{solve_id}", headers=admin_headers)
    assert detail_resp.status_code == 200, detail_resp.text
    detail = detail_resp.json()
    tm = detail["trace_metrics"]
    s = tm["summary"]

    required_keys = [
        "redis_queue_ms",
        "image_preprocess_ms",
        "llm1_request_ms",
        "prompt_compile_ms",
        "hit_plugins",
        "model_pool_wait_ms",
        "llm2_request_sent_ms",
        "llm2_response_headers_ms",
        "llm2_first_packet_ms",
        "llm2_first_content_token_ms",
        "first_visible_content_ms",
        "input_tokens",
        "reasoning_tokens",
        "output_tokens",
        "retry_count",
        "retries",
        "embedding_ms",
        "vector_search_ms",
        "retrieval_ms",
        "math_verify_ms",
        "total_solve_ms",
    ]
    for k in required_keys:
        assert k in s, f"缺少监控指标字段: {k}"

    assert s["image_preprocess_ms"] is not None and s["image_preprocess_ms"] >= 1
    assert s["llm1_request_ms"] is not None
    assert s["prompt_compile_ms"] is not None
    assert s["first_visible_content_ms"] is not None
    assert s["total_solve_ms"] >= 1
    assert "cached_tokens" in s and "image_tokens" in s
    assert len(tm["spans"]) >= 3
    assert any(sp.get("depth", 0) >= 1 for sp in tm["spans"])
    assert len(tm["milestones"]) == 5
    assert isinstance(tm.get("stage_details"), list) and len(tm["stage_details"]) >= 2
    prompt_stages = [sd for sd in tm["stage_details"] if sd.get("prompts")]
    assert len(prompt_stages) >= 1
    assert any(p.get("role") == "system" and len(p.get("content", "")) > 20 for p in prompt_stages[0]["prompts"])

    # 4. 校验学生端体感计时上报接口（归属权拦截 + 正常合并写入）
    forbidden_resp = await client.post(
        f"/api/v2/solves/{solve_id}/client-timing",
        headers={"X-User-Id": "other_student"},
        json={"first_event_ms": 20.5, "stream_end_ms": 1200.0},
    )
    assert forbidden_resp.status_code == 403

    ok_timing_resp = await client.post(
        f"/api/v2/solves/{solve_id}/client-timing",
        headers=student_headers,
        json={
            "image_process_ms": 48.2,
            "first_event_ms": 18.6,
            "stem_received_ms": 210.4,
            "first_visible_ms": 420.1,
            "full_answer_ms": 980.0,
            "stream_end_ms": 995.5,
        },
    )
    assert ok_timing_resp.status_code == 200

    detail_after = (await client.get(f"/api/admin/ops/traces/{solve_id}", headers=admin_headers)).json()
    ct = detail_after["trace_metrics"].get("client_timing")
    assert ct is not None
    assert ct["first_event_ms"] == 18.6
    assert ct["stream_end_ms"] == 995.5
