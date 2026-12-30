"""基于 asyncio.Queue 的单写者有序 SSE 发射器与进程内/Redis 协作取消信号管理。

核心约束（对应架构文档第 3.4、3.5、9.2、9.3 节）：
1. 单写者定序：并发分支（A 路求解、B 路检索、异步裁图、验算）只向同一请求的 asyncio.Queue 投递事件，
   由唯一消费者按严格递增 seq 格式化为 `id: {solve_id}:{revision}:{seq}` 的 SSE 帧。
2. 版本与取消隔离：严格丢弃取消后（除终态 solve_done）或旧 revision 的迟到帧。
3. 断线重连补发：每帧事件同步写入 Redis/内存缓存列表，并在关键节点更新 `solve_snapshots`，
   客户端携带 `Last-Event-ID` 重连时自动补发缺失帧。
4. 心跳保活：空闲超过 `sse_heartbeat_sec` 时输出 `: heartbeat\n\n`。
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models import SolveRun, SolveSnapshot
from app.db.session import get_redis_client, get_session_factory

logger = get_logger(__name__)

_EVENT_CACHE_TTL_SEC = 24 * 3600
_CANCEL_TTL_SEC = 3600


def format_sse_frame(
    event_name: str,
    data: dict[str, Any],
    *,
    event_id: str | None = None,
) -> str:
    """将事件序列化为标准 SSE 双换行帧。"""
    lines: list[str] = []
    if event_id:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event_name}")
    payload = json.dumps(data, ensure_ascii=False, default=str)
    lines.append(f"data: {payload}")
    return "\n".join(lines) + "\n\n"


def parse_last_event_id(last_event_id: str | None) -> tuple[str | None, int | None, int]:
    """解析 Last-Event-ID。

    支持：
    - 标准格式 `{solve_id}:{revision}:{seq}`
    - 兼容格式 `{solve_id}:{seq}`
    - 纯数字 `{seq}`
    返回 `(solve_id, revision, seq)`。
    """
    if not last_event_id or not last_event_id.strip():
        return None, None, 0
    raw = last_event_id.strip()
    parts = raw.split(":")
    try:
        if len(parts) == 3:
            return parts[0], int(parts[1]), max(0, int(parts[2]))
        if len(parts) == 2:
            return parts[0], None, max(0, int(parts[1]))
        if len(parts) == 1:
            return None, None, max(0, int(parts[0]))
    except ValueError:
        return None, None, 0
    return None, None, 0


class CancellationRegistry:
    """进程内 + Redis 协作取消信号注册表（支持多 worker 协同取消）。"""

    def __init__(self) -> None:
        self._events: dict[str, asyncio.Event] = {}
        self._tasks: dict[str, set[asyncio.Task[Any]]] = {}

    def register(self, key: str) -> asyncio.Event:
        ev = self._events.get(key)
        if ev is None:
            ev = asyncio.Event()
            self._events[key] = ev
        return ev

    def track_task(self, key: str, task: asyncio.Task[Any]) -> None:
        bucket = self._tasks.setdefault(key, set())
        bucket.add(task)
        task.add_done_callback(lambda t: bucket.discard(t))

    async def cancel(self, key: str) -> None:
        """触发取消信号：置位本进程 Event + 写入 Redis 协作键 + 取消登记的子任务。"""
        ev = self._events.get(key)
        if ev is not None:
            ev.set()
        else:
            ev = asyncio.Event()
            ev.set()
            self._events[key] = ev

        try:
            redis = await get_redis_client()
            await redis.set(f"sp:cancel:{key}", "1", ex=_CANCEL_TTL_SEC)
        except Exception as exc:
            logger.warning(
                "写入 Redis 取消信号失败，已退化为进程内取消",
                extra={"extra_fields": {"stage": "cancel_signal", "key": key, "error": type(exc).__name__}},
            )

        for task in list(self._tasks.get(key, ())):
            if not task.done():
                task.cancel()

    async def is_cancelled(self, key: str) -> bool:
        ev = self._events.get(key)
        if ev is not None and ev.is_set():
            return True
        try:
            redis = await get_redis_client()
            flag = await redis.get(f"sp:cancel:{key}")
            if flag == "1":
                if ev is not None:
                    ev.set()
                return True
        except Exception:
            pass
        return False

    def cleanup(self, key: str, *, event: asyncio.Event | None = None) -> None:
        if event is None or self._events.get(key) is event:
            self._events.pop(key, None)
        self._tasks.pop(key, None)

    async def clear_cancel(self, key: str) -> None:
        """清除 Redis 中的取消标志键，防止同槽位新子流被历史残留键误杀。"""
        try:
            redis = await get_redis_client()
            await redis.delete(f"sp:cancel:{key}")
        except Exception:
            pass

    async def mark_reconnected(self, key: str, ttl_sec: int = 60) -> None:
        """标记客户端已通过 Last-Event-ID 或幂等复用重连，用于中止断线宽限期取消任务。"""
        try:
            redis = await get_redis_client()
            await redis.set(f"sp:reconnect:{key}", "1", ex=ttl_sec)
        except Exception:
            pass

    async def consume_reconnected(self, key: str) -> bool:
        """检查并消费重连标记。"""
        try:
            redis = await get_redis_client()
            flag = await redis.get(f"sp:reconnect:{key}")
            if flag == "1":
                await redis.delete(f"sp:reconnect:{key}")
                return True
        except Exception:
            pass
        return False


# 全局协作取消注册表（主流按 solve_id，子流按 explain_request_id 或 solve_id:step_id）
cancellation_registry = CancellationRegistry()


async def cache_sse_event(solve_id: str, frame: dict[str, Any]) -> None:
    """将单帧事件 O(1) 追加缓存到 Redis List（或内存降级实现）以供断线重连补发。"""
    cache_key = f"sp:sse:events:{solve_id}"
    try:
        redis = await get_redis_client()
        encoded = json.dumps(frame, ensure_ascii=False, default=str)
        await redis.rpush(cache_key, encoded)
        await redis.ltrim(cache_key, -2000, -1)
        await redis.expire(cache_key, _EVENT_CACHE_TTL_SEC)
    except Exception as exc:
        logger.warning(
            "缓存 SSE 事件失败",
            extra={"extra_fields": {"stage": "sse_cache", "solve_id": solve_id, "error": type(exc).__name__}},
        )


async def get_cached_sse_events(solve_id: str, *, after_seq: int = 0) -> list[dict[str, Any]]:
    """读取缓存的 SSE 帧列表（仅返回 seq > after_seq 的帧，兼容 List 与旧 String 格式）。"""
    cache_key = f"sp:sse:events:{solve_id}"
    try:
        redis = await get_redis_client()
        raw_items = await redis.lrange(cache_key, 0, -1)
        events: list[dict[str, Any]] = []
        for item in raw_items:
            try:
                ev = json.loads(item)
                if isinstance(ev, dict) and int(ev.get("seq", 0)) > after_seq:
                    events.append(ev)
            except Exception:
                continue
        return events
    except Exception:
        return []


async def clear_cached_sse_events(solve_id: str) -> None:
    try:
        redis = await get_redis_client()
        await redis.delete(f"sp:sse:events:{solve_id}")
    except Exception:
        pass


@dataclass(slots=True)
class _QueuedEvent:
    event: str
    data: dict[str, Any]
    revision: int | None
    allow_after_cancel: bool = False


_END_SENTINEL = object()


class SolveSseHub:
    """单题请求的单写者有序 SSE 发射器。

    特点：
    - 并发生产者调用 `emit(...)` 投递到 `asyncio.Queue`；
    - 唯一消费者 `iter_sse_frames()` 分配严格递增的 `seq`、校验 `revision` 与取消态、
      缓存帧到 Redis、按需持久化快照，并以标准 SSE 文本帧 yield 给 FastAPI StreamingResponse。
    """

    def __init__(
        self,
        solve_id: uuid.UUID,
        *,
        revision: int = 1,
        initial_seq: int = 0,
        heartbeat_sec: float | None = None,
    ) -> None:
        settings = get_settings()
        self.solve_id = solve_id
        self.solve_id_str = str(solve_id)
        self.revision = revision
        self.seq = initial_seq
        self.heartbeat_sec = heartbeat_sec if heartbeat_sec is not None else settings.sse_heartbeat_sec
        self._queue: asyncio.Queue[_QueuedEvent | object] = asyncio.Queue()
        self._closed = False
        self._cancel_event = cancellation_registry.register(self.solve_id_str)
        self._snapshot_state: dict[str, Any] = {
            "perception_json": {},
            "idea_md": "",
            "steps_map": {},  # step_id -> {index, step_id, text, frozen}
            "answer_md": "",
            "pitfalls_json": [],
            "exam_points_json": [],
            "related_questions_json": [],
            "cropped_diagrams_json": [],
        }

    @property
    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    async def check_cancelled(self) -> bool:
        if self._cancel_event.is_set():
            return True
        return await cancellation_registry.is_cancelled(self.solve_id_str)

    def advance_revision(self, new_revision: int) -> None:
        """验算冲突触发 llm_reset 时切换 revision，并清空当前可见解答快照。"""
        if new_revision > self.revision:
            self.revision = new_revision
            self._snapshot_state["idea_md"] = ""
            self._snapshot_state["steps_map"] = {}
            self._snapshot_state["answer_md"] = ""
            self._snapshot_state["pitfalls_json"] = []

    async def emit(
        self,
        event: str,
        data: dict[str, Any],
        *,
        revision: int | None = None,
        allow_after_cancel: bool = False,
    ) -> None:
        """由并发工作协程调用，向单写者队列投递一帧事件。"""
        if self._closed:
            return
        await self._queue.put(
            _QueuedEvent(
                event=event,
                data=dict(data),
                revision=revision,
                allow_after_cancel=allow_after_cancel,
            )
        )

    async def close(self) -> None:
        """通知单写者所有分支已结束，排空队列后关闭流。"""
        if not self._closed:
            self._closed = True
            await self._queue.put(_END_SENTINEL)

    def _apply_to_snapshot_state(self, event: str, payload: dict[str, Any]) -> bool:
        """将事件增量同步到内存快照，返回是否需要立即刷库。"""
        if event in ("perception_done", "paper"):
            self._snapshot_state["perception_json"] = {
                k: v
                for k, v in payload.items()
                if k not in ("solve_id", "revision", "seq")
            }
            if payload.get("cropped_diagrams"):
                self._snapshot_state["cropped_diagrams_json"] = list(payload["cropped_diagrams"])
            return True
        if event == "diagram_ready":
            self._snapshot_state["cropped_diagrams_json"] = list(payload.get("cropped_diagrams") or [])
            return True
        if event == "exam_points_ready":
            self._snapshot_state["exam_points_json"] = list(payload.get("exam_points") or [])
            return True
        if event == "related_questions":
            self._snapshot_state["related_questions_json"] = list(payload.get("items") or [])
            return True
        if event == "llm_reset":
            self._snapshot_state["idea_md"] = ""
            self._snapshot_state["steps_map"] = {}
            self._snapshot_state["answer_md"] = ""
            self._snapshot_state["pitfalls_json"] = []
            return True
        if event == "llm_chunk":
            section = payload.get("section")
            delta = str(payload.get("delta") or "")
            phase = payload.get("phase", "delta")
            idx = int(payload.get("index") or 0)
            if section == "idea":
                self._snapshot_state["idea_md"] += delta
                return phase == "done"
            if section == "answer":
                self._snapshot_state["answer_md"] += delta
                return phase == "done"
            if section == "pitfalls":
                pitfalls: list[str] = self._snapshot_state["pitfalls_json"]
                while len(pitfalls) <= idx:
                    pitfalls.append("")
                pitfalls[idx] += delta
                return phase == "done"
            if section == "steps":
                step_id = str(payload.get("step_id") or f"s{idx + 1}")
                steps_map: dict[str, dict[str, Any]] = self._snapshot_state["steps_map"]
                entry = steps_map.setdefault(
                    step_id,
                    {"index": idx, "step_id": step_id, "text": "", "frozen": False},
                )
                entry["text"] += delta
                if phase == "done":
                    entry["frozen"] = True
                    return True
            return False
        if event in ("verify_done", "needs_confirmation", "solve_done"):
            return True
        return False

    async def persist_snapshot(self, session: AsyncSession | None = None) -> None:
        """将当前可见快照幂等写入 `solve_snapshots` 并更新 `solve_runs.last_seq`。"""
        steps_list = sorted(
            self._snapshot_state["steps_map"].values(),
            key=lambda item: int(item.get("index", 0)),
        )
        pitfalls_clean = [p for p in self._snapshot_state["pitfalls_json"] if p]

        async def _write(db: AsyncSession) -> None:
            stmt = select(SolveSnapshot).where(
                SolveSnapshot.solve_id == self.solve_id,
                SolveSnapshot.revision == self.revision,
            )
            snap = (await db.execute(stmt)).scalar_one_or_none()
            if snap is None:
                snap = SolveSnapshot(
                    solve_id=self.solve_id,
                    revision=self.revision,
                )
                db.add(snap)
            snap.perception_json = dict(self._snapshot_state["perception_json"])
            snap.idea_md = self._snapshot_state["idea_md"]
            snap.steps_json = steps_list
            snap.answer_md = self._snapshot_state["answer_md"]
            snap.pitfalls_json = pitfalls_clean
            snap.exam_points_json = list(self._snapshot_state["exam_points_json"])
            snap.related_questions_json = list(self._snapshot_state["related_questions_json"])
            snap.cropped_diagrams_json = list(self._snapshot_state["cropped_diagrams_json"])
            snap.last_seq = self.seq

            run = await db.get(SolveRun, self.solve_id)
            if run is not None and self.seq > run.last_seq:
                run.last_seq = self.seq
            await db.commit()

        try:
            if session is not None:
                await _write(session)
            else:
                factory = get_session_factory()
                async with factory() as db:
                    await _write(db)
        except Exception as exc:
            logger.warning(
                "持久化解题快照失败",
                extra={"extra_fields": {"stage": "persist_snapshot", "solve_id": self.solve_id_str, "error": type(exc).__name__}},
            )

    async def iter_sse_frames(self) -> AsyncGenerator[str, None]:
        """单写者消费者循环：产出标准 SSE 文本帧与保活心跳。"""
        while True:
            try:
                item = await asyncio.wait_for(self._queue.get(), timeout=self.heartbeat_sec)
            except asyncio.TimeoutError:
                yield ": heartbeat\n\n"
                continue

            if item is _END_SENTINEL:
                break

            assert isinstance(item, _QueuedEvent)
            target_rev = item.revision if item.revision is not None else self.revision

            # 严格丢弃旧 revision 迟到帧（llm_reset 除外）
            if item.event != "llm_reset" and target_rev < self.revision:
                continue

            # 严格丢弃取消后的迟到帧（除非显式标记允许，例如 solve_done(status=cancelled)）
            if not item.allow_after_cancel and await self.check_cancelled():
                continue

            # llm_reset 触发版本切换
            if item.event == "llm_reset":
                new_rev = int(item.data.get("new_revision") or (self.revision + 1))
                self.advance_revision(new_rev)
                target_rev = self.revision

            self.seq += 1
            payload = dict(item.data)
            payload["solve_id"] = self.solve_id_str
            payload["revision"] = target_rev
            payload["seq"] = self.seq

            event_id = f"{self.solve_id_str}:{target_rev}:{self.seq}"
            await cache_sse_event(
                self.solve_id_str,
                {
                    "id": event_id,
                    "event": item.event,
                    "revision": target_rev,
                    "seq": self.seq,
                    "data": payload,
                },
            )

            should_persist = self._apply_to_snapshot_state(item.event, payload)
            if should_persist:
                await self.persist_snapshot()

            yield format_sse_frame(item.event, payload, event_id=event_id)


async def replay_sse_from_cache_or_snapshot(
    session: AsyncSession,
    run: SolveRun,
    *,
    last_event_id: str | None = None,
) -> AsyncGenerator[str, None]:
    """断线重连或幂等复用时：优先按 Redis 事件缓存补发 `seq > last_seq` 的帧，
    若缓存已失效则从 `solve_snapshots` 重建标准 SSE 序列补推。
    """
    _, _, after_seq = parse_last_event_id(last_event_id)
    solve_id_str = str(run.solve_id)
    await cancellation_registry.mark_reconnected(solve_id_str)
    cached = await get_cached_sse_events(solve_id_str, after_seq=after_seq)
    if cached:
        for frame in cached:
            ev_rev = int(frame.get("revision") or run.revision)
            if ev_rev < run.revision and frame.get("event") != "llm_reset":
                continue
            yield format_sse_frame(
                str(frame["event"]),
                dict(frame["data"]),
                event_id=str(frame["id"]),
            )
        return

    # 缓存未命中：从数据库快照重建可重放帧
    stmt = select(SolveSnapshot).where(
        SolveSnapshot.solve_id == run.solve_id,
        SolveSnapshot.revision == run.revision,
    )
    snap = (await session.execute(stmt)).scalar_one_or_none()
    seq = 0

    def _next_frame(event_name: str, data: dict[str, Any]) -> str | None:
        nonlocal seq
        seq += 1
        if seq <= after_seq:
            return None
        payload = {
            "solve_id": solve_id_str,
            "revision": run.revision,
            "seq": seq,
            **data,
        }
        return format_sse_frame(event_name, payload, event_id=f"{solve_id_str}:{run.revision}:{seq}")

    started = _next_frame("solve_started", {"mode": "concurrent", "action": run.action})
    if started:
        yield started

    if snap is not None:
        if snap.perception_json:
            paper = snap.perception_json.get("page_type") == "exam_paper"
            frame = _next_frame(
                "paper" if paper else "perception_done",
                snap.perception_json if paper else {**snap.perception_json, "cropped_diagrams": snap.cropped_diagrams_json or []},
            )
            if frame:
                yield frame
        if snap.exam_points_json:
            frame = _next_frame(
                "exam_points_ready",
                {"source_version": "", "exam_points": snap.exam_points_json},
            )
            if frame:
                yield frame
        if snap.related_questions_json:
            frame = _next_frame("related_questions", {"items": snap.related_questions_json})
            if frame:
                yield frame
        if snap.idea_md:
            frame = _next_frame(
                "llm_chunk",
                {"section": "idea", "index": 0, "step_id": None, "phase": "done", "delta": snap.idea_md},
            )
            if frame:
                yield frame
        for idx, step in enumerate(snap.steps_json or []):
            step_id = str(step.get("step_id") or f"s{idx + 1}")
            text = str(step.get("text") or "")
            frame = _next_frame(
                "llm_chunk",
                {"section": "steps", "index": idx, "step_id": step_id, "phase": "done", "delta": text},
            )
            if frame:
                yield frame
        if snap.answer_md:
            frame = _next_frame(
                "llm_chunk",
                {"section": "answer", "index": 0, "step_id": None, "phase": "done", "delta": snap.answer_md},
            )
            if frame:
                yield frame
        for idx, pitfall in enumerate(snap.pitfalls_json or []):
            frame = _next_frame(
                "llm_chunk",
                {"section": "pitfalls", "index": idx, "step_id": None, "phase": "done", "delta": str(pitfall)},
            )
            if frame:
                yield frame

    terminal_status = run.status if run.status in ("completed", "needs_confirmation", "failed", "cancelled") else "completed"
    done_frame = _next_frame(
        "solve_done",
        {
            "status": terminal_status,
            "retrieval_status": run.retrieval_status or "empty",
            "verification_status": run.verification_status or "unsupported",
            "modality": run.modality,
            "error_code": run.error_code,
            "usage_summary": {"replayed": True},
        },
    )
    if done_frame:
        yield done_frame
