"""StarPlus 1.0 端到端验收测试：T01–T04（题目独立性、无题/模糊图、模态隔离、真实双路并发）。"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

import pytest

from app.schemas.perception import PerceptionResult
from app.services.model_registry import ModelRegistryService
from app.services.prompt_compiler import PromptCompilerService
from tests.conftest import make_jpeg_bytes, parse_sse_events


@pytest.mark.asyncio
async def test_t01_question_independence_vision_payload_zero_identity(client, monkeypatch):
    """T01 题目独立性：访客与不同账号上传同一张题图，发往 vision 的载荷不含身份/账号年级/默认学科。"""
    img_bytes = make_jpeg_bytes(width=300, height=200, color=(240, 245, 255))
    captured_calls: list[dict[str, Any]] = []

    orig_vision = ModelRegistryService.call_vision_perception

    async def spy_vision(self, session, *, image_bytes: bytes, filename: str = "", mime_type: str = "image/jpeg"):
        captured_calls.append(
            {
                "image_bytes_len": len(image_bytes),
                "image_bytes": image_bytes,
                "mime_type": mime_type,
                "filename": filename,
            }
        )
        return await orig_vision(self, session, image_bytes=image_bytes, filename=filename, mime_type=mime_type)

    monkeypatch.setattr(ModelRegistryService, "call_vision_perception", spy_vision)

    identities = [
        {"X-User-Id": "guest_visitor_01"},
        {"X-User-Id": "student_grade3_math"},
        {"X-User-Id": "student_highschool_physics"},
    ]

    for idx, headers in enumerate(identities):
        up = await client.post(
            "/api/v2/assets",
            files={"file": ("same_question.jpg", img_bytes, "image/jpeg")},
            headers=headers,
        )
        assert up.status_code == 201, up.text
        asset_id = up.json()["asset_id"]

        resp = await client.post(
            "/api/v2/solve/stream",
            json={"asset_id": asset_id, "request_id": f"t01-req-{idx}-{uuid.uuid4().hex[:6]}"},
            headers=headers,
        )
        assert resp.status_code == 200
        events = parse_sse_events(resp.text)
        assert any(e["event"] == "solve_done" for e in events)

    assert len(captured_calls) == 3
    # 三次调用发往 vision 的图片字节完全一致，且签名与内容绝不携带用户身份/年级/默认学科
    assert captured_calls[0]["image_bytes"] == captured_calls[1]["image_bytes"] == captured_calls[2]["image_bytes"]
    for call in captured_calls:
        for forbidden in ("guest_visitor_01", "student_grade3", "student_highschool", "grade", "subject"):
            assert forbidden not in call["filename"]


@pytest.mark.asyncio
async def test_t02_non_question_blurry_and_clear_images(client, monkeypatch):
    """T02 无题与模糊图：风景照(is_question=false)、模糊图(needs_confirmation+uncertain_spans)、清晰题(直接并发求解)。"""
    headers = {"X-User-Id": "student_t02"}
    img_bytes = make_jpeg_bytes()

    async def _upload(name: str) -> str:
        r = await client.post(
            "/api/v2/assets",
            files={"file": (name, img_bytes, "image/jpeg")},
            headers=headers,
        )
        assert r.status_code == 201
        return r.json()["asset_id"]

    # 1. 风景照：is_question=False -> 立即终止，不进入求解
    async def mock_landscape(self, session, *, image_bytes, filename="", mime_type="image/jpeg"):
        return (
            PerceptionResult(
                is_question=False,
                grade=None,
                subject=None,
                question_type="unknown",
                stem_md="",
                has_diagram=False,
                diagram_required="no",
                quality_flags=["non_question"],
            ),
            {"mock": True},
        )

    monkeypatch.setattr(ModelRegistryService, "call_vision_perception", mock_landscape)
    a1 = await _upload("landscape.jpg")
    r1 = await client.post(
        "/api/v2/solve/stream",
        json={"asset_id": a1, "request_id": f"t02-landscape-{uuid.uuid4().hex[:6]}"},
        headers=headers,
    )
    ev1 = parse_sse_events(r1.text)
    names1 = [e["event"] for e in ev1]
    assert "needs_confirmation" in names1
    assert "llm_chunk" not in names1
    done1 = [e for e in ev1 if e["event"] == "solve_done"][-1]["data"]
    assert done1["status"] == "needs_confirmation"

    # 2. 模糊图：标出 uncertain_spans 引导补拍/修订
    async def mock_blurry(self, session, *, image_bytes, filename="", mime_type="image/jpeg"):
        return (
            PerceptionResult(
                is_question=None,
                grade="junior_high",
                subject="math",
                question_type="equation",
                stem_md="解方程：2x + [模糊] = 15",
                has_diagram=False,
                diagram_required="no",
                uncertain_spans=["第1行常数项模糊"],
                quality_flags=["severely_blurry"],
            ),
            {"mock": True},
        )

    monkeypatch.setattr(ModelRegistryService, "call_vision_perception", mock_blurry)
    a2 = await _upload("blurry.jpg")
    r2 = await client.post(
        "/api/v2/solve/stream",
        json={"asset_id": a2, "request_id": f"t02-blurry-{uuid.uuid4().hex[:6]}"},
        headers=headers,
    )
    ev2 = parse_sse_events(r2.text)
    nc2 = [e for e in ev2 if e["event"] == "needs_confirmation"][0]["data"]
    assert "第1行常数项模糊" in nc2["uncertain_spans"]
    assert "llm_chunk" not in [e["event"] for e in ev2]

    # 3. 清晰题：直接并发求解并正常完成
    async def mock_clear(self, session, *, image_bytes, filename="", mime_type="image/jpeg"):
        return (
            PerceptionResult(
                is_question=True,
                grade="junior_high",
                subject="math",
                question_type="equation",
                stem_md="解一元一次方程：$2x + 3 = 15$。",
                has_diagram=False,
                diagram_required="no",
                uncertain_spans=[],
                quality_flags=[],
            ),
            {"mock": True},
        )

    monkeypatch.setattr(ModelRegistryService, "call_vision_perception", mock_clear)
    a3 = await _upload("clear.jpg")
    r3 = await client.post(
        "/api/v2/solve/stream",
        json={"asset_id": a3, "request_id": f"t02-clear-{uuid.uuid4().hex[:6]}"},
        headers=headers,
    )
    ev3 = parse_sse_events(r3.text)
    names3 = [e["event"] for e in ev3]
    assert "needs_confirmation" not in names3
    assert "llm_chunk" in names3
    done3 = [e for e in ev3 if e["event"] == "solve_done"][-1]["data"]
    assert done3["status"] == "completed"


@pytest.mark.asyncio
async def test_t03_modality_selection_and_features_exclusion(client, monkeypatch):
    """T03 模态选择与隔离：纯公式题 text_only 不含图；几何图题 multimodal 含原图与识别草稿；两者均排除 features。"""
    compiler = PromptCompilerService()
    secret_feature_marker = "SECRET_INTERNAL_FEATURE_TOKEN_999"

    # 1. 纯公式题：text_only，排除 features 与 boxes
    pure_formula = PerceptionResult(
        is_question=True,
        grade="junior_high",
        subject="math",
        question_type="equation",
        stem_md="解一元一次方程：$2x + 3 = 15$。",
        has_diagram=False,
        diagram_required="no",
        features=[secret_feature_marker],
        boxes=[[10, 20, 30, 40]],
    )
    msgs_text, mod_text, _ = await compiler.compile_solve_messages(
        None, perception=pure_formula, has_image=True, allow_text_only=True
    )
    assert mod_text == "text_only"
    serialized_text = str(msgs_text)
    assert secret_feature_marker not in serialized_text
    assert "识别草稿" not in serialized_text

    # 2. 几何图题：multimodal，含“识别草稿”，同样排除 features 与 boxes
    geo_problem = PerceptionResult(
        is_question=True,
        grade="junior_high",
        subject="math",
        question_type="proof",
        stem_md="如图，在△ABC中，AB=AC，D为BC中点，求证AD⊥BC。",
        has_diagram=True,
        diagram_required="yes",
        features=[secret_feature_marker],
        boxes=[[50, 60, 400, 300]],
    )
    msgs_mm, mod_mm, _ = await compiler.compile_solve_messages(
        None, perception=geo_problem, has_image=True, allow_text_only=True
    )
    assert mod_mm == "multimodal"
    serialized_mm = str(msgs_mm)
    assert "识别草稿" in serialized_mm
    assert secret_feature_marker not in serialized_mm

    # 3. 端到端验证 /api/v2/solve/stream 传给 stream_solve 的 image_bytes 隔离
    observed_solve_calls: list[dict[str, Any]] = []
    orig_stream_solve = ModelRegistryService.stream_solve

    async def spy_stream_solve(self, session, *, role, messages, image_bytes=None, perception=None, action="solve", previous_methods=None):
        observed_solve_calls.append(
            {"role": role, "has_image_bytes": image_bytes is not None, "messages_str": str(messages)}
        )
        async for ch in orig_stream_solve(
            self,
            session,
            role=role,
            messages=messages,
            image_bytes=image_bytes,
            perception=perception,
            action=action,
            previous_methods=previous_methods,
        ):
            yield ch

    monkeypatch.setattr(ModelRegistryService, "stream_solve", spy_stream_solve)
    headers = {"X-User-Id": "student_t03"}
    up = await client.post(
        "/api/v2/assets",
        files={"file": ("t03.jpg", make_jpeg_bytes(), "image/jpeg")},
        headers=headers,
    )
    asset_id = up.json()["asset_id"]

    # 先跑纯公式题
    async def mock_v_text(self, session, **kwargs):
        return pure_formula, {"mock": True}

    monkeypatch.setattr(ModelRegistryService, "call_vision_perception", mock_v_text)
    r_text = await client.post(
        "/api/v2/solve/stream",
        json={"asset_id": asset_id, "request_id": f"t03-text-{uuid.uuid4().hex[:6]}"},
        headers=headers,
    )
    done_text = [e for e in parse_sse_events(r_text.text) if e["event"] == "solve_done"][-1]["data"]
    assert done_text["modality"] == "text_only"

    # 再跑几何图题
    async def mock_v_mm(self, session, **kwargs):
        return geo_problem, {"mock": True}

    monkeypatch.setattr(ModelRegistryService, "call_vision_perception", mock_v_mm)
    r_mm = await client.post(
        "/api/v2/solve/stream",
        json={"asset_id": asset_id, "request_id": f"t03-mm-{uuid.uuid4().hex[:6]}"},
        headers=headers,
    )
    done_mm = [e for e in parse_sse_events(r_mm.text) if e["event"] == "solve_done"][-1]["data"]
    assert done_mm["modality"] == "multimodal"

    assert observed_solve_calls[0]["role"] == "coach"
    assert observed_solve_calls[0]["has_image_bytes"] is False
    assert secret_feature_marker not in observed_solve_calls[0]["messages_str"]

    assert observed_solve_calls[-1]["role"] == "diagram"
    assert observed_solve_calls[-1]["has_image_bytes"] is True
    assert secret_feature_marker not in observed_solve_calls[-1]["messages_str"]


@pytest.mark.asyncio
async def test_t04_true_dual_branch_concurrency_and_slow_rag_isolation(client, monkeypatch):
    """T04 真实双路并发：双向同步屏障证明 A/B 路真正并发，且慢检索超时不拖慢 solve_done。"""
    from app.haystack_pipes.rag_pipeline import KnowledgeRagService

    headers = {"X-User-Id": "student_t04"}
    a_entered = asyncio.Event()
    b_entered = asyncio.Event()
    barrier_passed = False

    async def barrier_rag(self, session, **kwargs):
        nonlocal barrier_passed
        b_entered.set()
        # 如果不是并发执行，这里会永远等不到 a_entered
        await asyncio.wait_for(a_entered.wait(), timeout=3.0)
        barrier_passed = True
        return {
            "retrieval_status": "hit",
            "source_version": "v1",
            "exam_points": [
                {
                    "id": str(uuid.uuid4()),
                    "code": "MATH-EQ-01",
                    "name": "一元一次方程求解",
                    "general_tips": ["先移项再合并同类项"],
                    "common_pitfalls": ["移项忘记变号"],
                }
            ],
            "related_questions": [],
        }

    async def barrier_solve(self, session, **kwargs):
        a_entered.set()
        await asyncio.wait_for(b_entered.wait(), timeout=3.0)
        await asyncio.sleep(0.05)
        yield {"section": "idea", "index": 0, "phase": "done", "delta": "移项求解。"}
        yield {"section": "steps", "index": 0, "step_id": "s1", "phase": "done", "delta": "$2x = 12$"}
        yield {"section": "answer", "index": 0, "phase": "done", "delta": "$x = 6$"}

    monkeypatch.setattr(KnowledgeRagService, "retrieve_for_solve", barrier_rag)
    monkeypatch.setattr(ModelRegistryService, "stream_solve", barrier_solve)

    r1 = await client.post(
        "/api/v2/solve/text/stream",
        json={
            "request_id": f"t04-barrier-{uuid.uuid4().hex[:6]}",
            "stem_md": "解方程：$2x + 3 = 15$",
            "mode": "concurrent",
        },
        headers=headers,
    )
    assert r1.status_code == 200
    assert barrier_passed is True
    ev1 = parse_sse_events(r1.text)
    ev1_names = [e["event"] for e in ev1]
    assert "exam_points_ready" in ev1_names
    assert "llm_chunk" in ev1_names
    assert ev1_names.index("exam_points_ready") < ev1_names.index("llm_chunk")

    # 子测试 2：慢检索阻塞 5 秒，A 路快速结束 -> 立即取消 B 路，不拖慢 solve_done
    async def very_slow_rag(self, session, **kwargs):
        await asyncio.sleep(5.0)
        return {"retrieval_status": "hit", "source_version": "v1", "exam_points": [], "related_questions": []}

    async def fast_solve(self, session, **kwargs):
        yield {"section": "idea", "index": 0, "phase": "done", "delta": "直接求解。"}
        yield {"section": "steps", "index": 0, "step_id": "s1", "phase": "done", "delta": "$x = 6$"}
        yield {"section": "answer", "index": 0, "phase": "done", "delta": "$x = 6$"}

    monkeypatch.setattr(KnowledgeRagService, "retrieve_for_solve", very_slow_rag)
    monkeypatch.setattr(ModelRegistryService, "stream_solve", fast_solve)

    t0 = time.monotonic()
    r2 = await client.post(
        "/api/v2/solve/text/stream",
        json={
            "request_id": f"t04-slow-rag-{uuid.uuid4().hex[:6]}",
            "stem_md": "解方程：$2x + 3 = 15$",
            "mode": "concurrent",
        },
        headers=headers,
    )
    elapsed = time.monotonic() - t0
    assert r2.status_code == 200
    assert elapsed < 3.0, f"慢检索拖慢了 solve_done：耗时 {elapsed:.2f}s"
    done2 = [e for e in parse_sse_events(r2.text) if e["event"] == "solve_done"][-1]["data"]
    assert done2["status"] == "completed"
    assert done2["retrieval_status"] == "timeout"
