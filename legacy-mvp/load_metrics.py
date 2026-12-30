"""Low-cardinality solve metrics. Never enqueue request bodies, IDs or keys."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import threading
import time

import identity

_EVENTS = ("started", "solved", "failed", "cancelled", "rejected")
_MODELS = ("vision", "coach", "diagram", "embedding")
_FIELDS = ("active", "limit", "requests", "rpm", "tokens", "tpm",
           "errors", "retries", "rejected", "waiting")
_lock = threading.Lock()
_buckets = {}
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="solve-metrics")
_flushing = False
_lost_until = 0


def _key(second):
    return f"sp:{{solve}}:metrics:{second}"


def record(event, wait_ms=0):
    """Nonblocking, even when the metrics store is slow or down."""
    global _flushing
    if event not in _EVENTS:
        return
    now = int(time.time())
    with _lock:
        for old in tuple(_buckets):
            if old <= now - 60:
                del _buckets[old]
        row = _buckets.setdefault(now, Counter())
        row[event] += 1
        if event == "started":
            row["wait_ms"] += max(0, int(wait_ms))
        if identity.redis is not None and not _flushing:
            _flushing = True
            try:
                _pool.submit(_flush)
            except RuntimeError:  # interpreter shutdown
                _flushing = False


def _flush():
    global _flushing, _lost_until
    while True:
        with _lock:
            if not _buckets:
                _flushing = False
                return
            batch = list(_buckets.items())
            _buckets.clear()
        try:
            pipe = identity.redis.pipeline()
            for second, row in batch:
                key = _key(second)
                for field, count in row.items():
                    pipe.hincrby(key, field, count)
                pipe.expire(key, 90)
            pipe.execute()
        except Exception:
            # Retrying a possibly committed increment can double count it.
            _lost_until = time.time() + 60


def minute():
    now = int(time.time())
    total = Counter()
    if identity.redis is None:
        with _lock:
            for second, row in _buckets.items():
                if now - 60 < second <= now:
                    total.update(row)
    else:
        pipe = identity.redis.pipeline(transaction=False)
        fields = (*_EVENTS, "wait_ms")
        for second in range(now - 59, now + 1):
            pipe.hmget(_key(second), fields)
        for values in pipe.execute():
            for field, count in zip(fields, values):
                total[field] += int(count or 0)
    return dict({k:total[k] for k in _EVENTS},
                mean_wait_ms=round(total["wait_ms"]/total["started"]) if total["started"] else None,
                partial=_lost_until > now)


def snapshot():
    import model_limits
    import solve_dispatch
    queue = solve_dispatch.snapshot()
    pools = model_limits.snapshot()
    return {
        "queue": dict({k:int(queue[k]) for k in ("active","queued","capacity","queue_limit")},
                      distributed=bool(queue["distributed"])),
        "models": {name:{k:int(pools[name][k]) for k in _FIELDS} for name in _MODELS},
        "minute": minute(),
    }
