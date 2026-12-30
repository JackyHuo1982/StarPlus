"""单题解题全链路耗时追踪器（覆盖 19 项后台监控瀑布图指标）。"""

from __future__ import annotations

import time
from typing import Any


class SolveTraceCollector:
    """轻量级单题请求耗时与 Token/重试/插件追踪器（内存零外部依赖）。"""

    def __init__(self, *, t0: float | None = None) -> None:
        self._t0 = t0 if t0 is not None else time.perf_counter()
        self.spans: list[dict[str, Any]] = []
        self.retries: list[dict[str, Any]] = []
        self.hit_plugins: list[dict[str, Any]] = []
        self.stage_details: list[dict[str, Any]] = []
        self.model_request_count: int = 0

        # 19 项核心标量指标
        self.redis_queue_ms: int = 0
        self.image_preprocess_ms: int | None = None
        self.llm1_request_ms: int | None = None
        self.llm1_cache_hit: bool = False
        self.prompt_compile_ms: int | None = None
        self.vision_pool_wait_ms: int = 0
        self.solve_pool_wait_ms: int = 0

        # LLM 2 里程碑（均以整题 t0 为 0ms 基准）
        self.llm2_request_sent_ms: int | None = None
        self.llm2_response_headers_ms: int | None = None
        self.llm2_first_packet_ms: int | None = None
        self.llm2_first_content_token_ms: int | None = None
        self.first_visible_content_ms: int | None = None

        # Token 统计（累加 LLM 1 + LLM 2 + Embedding）
        self.input_tokens: int | None = None
        self.cached_tokens: int | None = None
        self.image_tokens: int | None = None
        self.reasoning_tokens: int | None = None
        self.output_tokens: int | None = None

        # 检索与核验
        self.embedding_ms: int | None = None
        self.vector_search_ms: int | None = None
        self.retrieval_ms: int | None = None
        self.math_verify_ms: int | None = None

        # 附加元信息
        self.llm1_model: str = ""
        self.llm2_model: str = ""
        self.llm2_role: str = ""

    def now_ms(self) -> int:
        return max(0, int(round((time.perf_counter() - self._t0) * 1000)))

    def add_span(
        self,
        key: str,
        label: str,
        *,
        category: str,
        start_ms: int,
        end_ms: int,
        detail: str = "",
        parent: str | None = None,
        depth: int = 0,
    ) -> None:
        s = max(0, int(start_ms))
        e = max(s, int(end_ms))
        self.spans.append(
            {
                "key": key,
                "label": label,
                "category": category,
                "start_ms": s,
                "end_ms": e,
                "duration_ms": e - s,
                "detail": detail,
                "parent": parent,
                "depth": max(0, int(depth)),
            }
        )

    def add_stage_detail(
        self,
        key: str,
        title: str,
        *,
        start_ms: int,
        duration_ms: int,
        meta: dict[str, Any] | None = None,
        usage: dict[str, Any] | None = None,
        timings: dict[str, Any] | None = None,
        prompts: list[dict[str, str]] | None = None,
    ) -> None:
        item: dict[str, Any] = {
            "key": key,
            "title": title,
            "start_ms": max(0, int(start_ms)),
            "duration_ms": max(0, int(duration_ms)),
            "meta": dict(meta or {}),
        }
        if usage is not None:
            item["usage"] = dict(usage)
        if timings is not None:
            item["timings"] = dict(timings)
        if prompts:
            item["prompts"] = [
                {"role": str(p.get("role") or ""), "content": str(p.get("content") or "")}
                for p in prompts
            ]
        self.stage_details.append(item)

    def add_retry(
        self,
        *,
        stage: str,
        attempt: int,
        reason: str,
        duration_ms: int,
        start_ms: int | None = None,
        end_ms: int | None = None,
    ) -> None:
        dur = max(0, int(duration_ms))
        e = self.now_ms() if end_ms is None else max(0, int(end_ms))
        s = max(0, e - dur) if start_ms is None else max(0, int(start_ms))
        self.retries.append(
            {
                "stage": stage,
                "attempt": int(attempt),
                "reason": str(reason or "unknown"),
                "duration_ms": dur,
                "start_ms": s,
                "end_ms": e,
            }
        )
        self.add_span(
            f"retry_{stage}_{attempt}",
            f"重试（{stage} #{attempt}）",
            category="retry",
            start_ms=s,
            end_ms=e,
            detail=str(reason or ""),
        )

    def add_tokens(
        self,
        *,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        reasoning_tokens: int | None = None,
        cached_tokens: int | None = None,
        image_tokens: int | None = None,
    ) -> None:
        if input_tokens is not None:
            self.input_tokens = (self.input_tokens or 0) + int(input_tokens)
        if output_tokens is not None:
            self.output_tokens = (self.output_tokens or 0) + int(output_tokens)
        if reasoning_tokens is not None:
            self.reasoning_tokens = (self.reasoning_tokens or 0) + int(reasoning_tokens)
        if cached_tokens is not None:
            self.cached_tokens = (self.cached_tokens or 0) + int(cached_tokens)
        if image_tokens is not None:
            self.image_tokens = (self.image_tokens or 0) + int(image_tokens)

    def set_plugins(self, prompt_versions: dict[str, Any] | None) -> None:
        if not prompt_versions or not isinstance(prompt_versions, dict):
            return
        items: list[dict[str, Any]] = []
        for k, v in prompt_versions.items():
            if isinstance(v, dict):
                items.append(
                    {
                        "layer": str(v.get("layer") or ""),
                        "plugin_key": str(v.get("plugin_key") or k),
                        "version": v.get("version"),
                    }
                )
            else:
                items.append({"layer": "", "plugin_key": str(k), "version": v})
        self.hit_plugins = items

    def finalize(self, *, status: str, error_code: str | None = None) -> dict[str, Any]:
        total_ms = max(1, self.now_ms())
        model_pool_wait_ms = self.vision_pool_wait_ms + self.solve_pool_wait_ms

        milestones = [
            {"key": "llm2_request_sent_ms", "label": "LLM 2 请求发送", "ms": self.llm2_request_sent_ms},
            {"key": "llm2_response_headers_ms", "label": "模型响应头返回", "ms": self.llm2_response_headers_ms},
            {"key": "llm2_first_packet_ms", "label": "首个模型数据包", "ms": self.llm2_first_packet_ms},
            {"key": "llm2_first_content_token_ms", "label": "首个正文 Token", "ms": self.llm2_first_content_token_ms},
            {"key": "first_visible_content_ms", "label": "首段学生可见内容", "ms": self.first_visible_content_ms},
        ]

        return {
            "version": 2,
            "status": status,
            "error_code": error_code,
            "total_solve_ms": total_ms,
            "model_request_count": self.model_request_count,
            "llm1_model": self.llm1_model,
            "llm2_model": self.llm2_model,
            "llm2_role": self.llm2_role,
            "summary": {
                "redis_queue_ms": self.redis_queue_ms,
                "image_preprocess_ms": self.image_preprocess_ms,
                "llm1_request_ms": self.llm1_request_ms,
                "llm1_cache_hit": self.llm1_cache_hit,
                "prompt_compile_ms": self.prompt_compile_ms,
                "hit_plugins": self.hit_plugins,
                "model_pool_wait_ms": model_pool_wait_ms,
                "vision_pool_wait_ms": self.vision_pool_wait_ms,
                "solve_pool_wait_ms": self.solve_pool_wait_ms,
                "llm2_request_sent_ms": self.llm2_request_sent_ms,
                "llm2_response_headers_ms": self.llm2_response_headers_ms,
                "llm2_first_packet_ms": self.llm2_first_packet_ms,
                "llm2_first_content_token_ms": self.llm2_first_content_token_ms,
                "first_visible_content_ms": self.first_visible_content_ms,
                "input_tokens": self.input_tokens,
                "cached_tokens": self.cached_tokens,
                "image_tokens": self.image_tokens,
                "reasoning_tokens": self.reasoning_tokens,
                "output_tokens": self.output_tokens,
                "model_request_count": self.model_request_count,
                "retry_count": len(self.retries),
                "retries": self.retries,
                "embedding_ms": self.embedding_ms,
                "vector_search_ms": self.vector_search_ms,
                "retrieval_ms": self.retrieval_ms,
                "math_verify_ms": self.math_verify_ms,
                "total_solve_ms": total_ms,
            },
            "milestones": milestones,
            "spans": sorted(self.spans, key=lambda x: (x["start_ms"], x.get("depth", 0), x["end_ms"])),
            "stage_details": self.stage_details,
            "client_timing": None,
        }
