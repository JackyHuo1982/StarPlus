"""并发削峰闸门、429 抖动退避重试与同图 sha256 识图缓存专项单元测试。"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.db.session import InMemoryRedisFallback
from app.services import model_registry as mr


class _FakeRateLimitError(Exception):
    def __init__(self, msg: str = "Too Many Requests", status_code: int = 429) -> None:
        super().__init__(msg)
        self.status_code = status_code


def _fake_vision_cfg() -> SimpleNamespace:
    return SimpleNamespace(
        role_key="vision",
        provider="qwen",
        model_name="qwen3.8-flash",
        base_url="https://example.invalid/v1",
        api_key_encrypted="dummy-encrypted",
        timeout_sec=25.0,
        temperature=0.0,
        enabled=True,
        version=1,
    )


def _fake_openai_response(stem_md: str) -> SimpleNamespace:
    payload = {
        "is_question": True,
        "grade": "high_school",
        "subject": "math",
        "question_type": "calculation",
        "stem_md": stem_md,
        "has_diagram": False,
        "diagram_required": "no",
        "boxes": [],
        "features": [],
        "uncertain_spans": [],
        "student_work_detected": False,
        "quality_flags": [],
    }
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload, ensure_ascii=False)))],
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=50),
    )


@pytest.mark.asyncio
async def test_vision_concurrency_semaphore_and_queue_callback(monkeypatch: pytest.MonkeyPatch) -> None:
    """加固 1：6 个并发不同图片请求在 vision_max_concurrency=2 时，峰值并发严格 <= 2 且触发排队回调。"""
    mr._ROLE_SEMAPHORES.clear()
    fake_redis = InMemoryRedisFallback()

    async def _get_redis(_settings=None):
        return fake_redis

    monkeypatch.setattr(mr, "get_redis_client", _get_redis)

    settings = Settings(mock_mode=False, vision_max_concurrency=2, vision_cache_ttl_sec=60)
    registry = mr.ModelRegistryService(settings=settings)

    async def _fake_get_config(_session, _role):
        return _fake_vision_cfg()

    monkeypatch.setattr(registry, "get_config", _fake_get_config)
    monkeypatch.setattr(registry, "_should_use_mock", lambda _cfg: False)

    in_flight = 0
    peak_in_flight = 0
    queue_notified = 0

    class _FakeCompletions:
        async def create(self, **kwargs):
            nonlocal in_flight, peak_in_flight
            in_flight += 1
            peak_in_flight = max(peak_in_flight, in_flight)
            await asyncio.sleep(0.08)
            in_flight -= 1
            return _fake_openai_response("求 $x+1=2$ 的解")

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    monkeypatch.setattr(registry, "_build_openai_client", lambda _cfg: fake_client)

    async def _on_wait() -> None:
        nonlocal queue_notified
        queue_notified += 1

    registry.set_vision_queue_callback(_on_wait)

    results = await asyncio.gather(
        *[
            registry.call_vision_perception(
                None,
                image_bytes=f"unique_image_payload_{i}".encode("utf-8"),
            )
            for i in range(6)
        ]
    )

    assert len(results) == 6
    assert peak_in_flight == 2
    assert queue_notified >= 1


@pytest.mark.asyncio
async def test_vision_429_jitter_retry_vs_no_timeout_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    """加固 2：429 限流精准抖动重试 1 次成功；慢超时严禁重试（直接抛出）。"""
    mr._ROLE_SEMAPHORES.clear()
    fake_redis = InMemoryRedisFallback()

    async def _get_redis(_settings=None):
        return fake_redis

    monkeypatch.setattr(mr, "get_redis_client", _get_redis)
    # 缩短测试中退避等待时间
    monkeypatch.setattr(mr.random, "uniform", lambda _a, _b: 0.02)

    settings = Settings(mock_mode=False, vision_max_concurrency=4, vision_cache_ttl_sec=0)
    registry = mr.ModelRegistryService(settings=settings)

    async def _fake_get_config(_session, _role):
        return _fake_vision_cfg()

    monkeypatch.setattr(registry, "get_config", _fake_get_config)
    monkeypatch.setattr(registry, "_should_use_mock", lambda _cfg: False)

    # 场景 A：第 1 次 429，第 2 次成功
    attempts_429 = 0

    class _Flaky429Completions:
        async def create(self, **kwargs):
            nonlocal attempts_429
            attempts_429 += 1
            if attempts_429 == 1:
                raise _FakeRateLimitError("429 Too Many Requests", status_code=429)
            return _fake_openai_response("429 重试后成功识别")

    monkeypatch.setattr(
        registry,
        "_build_openai_client",
        lambda _cfg: SimpleNamespace(chat=SimpleNamespace(completions=_Flaky429Completions())),
    )
    perception, meta = await registry.call_vision_perception(None, image_bytes=b"img_429_test")
    assert attempts_429 == 2
    assert perception.stem_md == "429 重试后成功识别"
    assert meta["cache_hit"] is False

    # 场景 B：超时错误绝不重试（仅调用 1 次）
    attempts_timeout = 0

    class _TimeoutCompletions:
        async def create(self, **kwargs):
            nonlocal attempts_timeout
            attempts_timeout += 1
            raise asyncio.TimeoutError("upstream timed out")

    monkeypatch.setattr(
        registry,
        "_build_openai_client",
        lambda _cfg: SimpleNamespace(chat=SimpleNamespace(completions=_TimeoutCompletions())),
    )
    with pytest.raises(asyncio.TimeoutError):
        await registry.call_vision_perception(None, image_bytes=b"img_timeout_test")
    assert attempts_timeout == 1


@pytest.mark.asyncio
async def test_vision_sha256_cache_reuses_same_image(monkeypatch: pytest.MonkeyPatch) -> None:
    """加固 3：相同图片字节二次识图直接命中 sha256 缓存（零上游调用），不同图片各自独立。"""
    mr._ROLE_SEMAPHORES.clear()
    fake_redis = InMemoryRedisFallback()

    async def _get_redis(_settings=None):
        return fake_redis

    monkeypatch.setattr(mr, "get_redis_client", _get_redis)

    settings = Settings(mock_mode=False, vision_max_concurrency=4, vision_cache_ttl_sec=3600)
    registry = mr.ModelRegistryService(settings=settings)

    async def _fake_get_config(_session, _role):
        return _fake_vision_cfg()

    monkeypatch.setattr(registry, "get_config", _fake_get_config)
    monkeypatch.setattr(registry, "_should_use_mock", lambda _cfg: False)

    upstream_calls = 0

    class _CountingCompletions:
        async def create(self, **kwargs):
            nonlocal upstream_calls
            upstream_calls += 1
            return _fake_openai_response(f"第 {upstream_calls} 次上游识别")

    monkeypatch.setattr(
        registry,
        "_build_openai_client",
        lambda _cfg: SimpleNamespace(chat=SimpleNamespace(completions=_CountingCompletions())),
    )

    p1, m1 = await registry.call_vision_perception(None, image_bytes=b"same_exam_photo_bytes")
    p2, m2 = await registry.call_vision_perception(None, image_bytes=b"same_exam_photo_bytes")
    p3, m3 = await registry.call_vision_perception(None, image_bytes=b"another_exam_photo_bytes")

    assert upstream_calls == 2
    assert m1["cache_hit"] is False
    assert m2["cache_hit"] is True
    assert p1.stem_md == p2.stem_md == "第 1 次上游识别"
    assert m3["cache_hit"] is False
    assert p3.stem_md == "第 2 次上游识别"
