"""Per-role admission for blocking model I/O, shared across API workers."""
import functools
import os
import random
import threading
import time
import uuid
from collections import Counter, deque
from email.utils import parsedate_to_datetime

import cancellation

DEFAULTS = {"vision": (20,180,1500000), "coach": (25,150,2500000),
            "diagram": (20,150,2500000), "embedding": (20,240,1000000)}


def limits(role):
    return tuple(max(1,int(os.getenv(f"STARPLUS_{role.upper()}_{key}",default)))
                 for key,default in zip(("CONCURRENCY","RPM","TPM"),DEFAULTS[role]))


class Busy(ValueError):
    pass


class RateLimited(ValueError):
    def __init__(self, header=None):
        super().__init__("模型服务限流（HTTP 429），请稍后再试。")
        try:
            self.delay = max(0,float(header))
        except (ValueError,TypeError):
            try:
                self.delay = max(0,parsedate_to_datetime(header).timestamp()-time.time())
            except (TypeError,ValueError,OverflowError,AttributeError):
                self.delay = 0


def estimate(content):
    """Reserve image and text input separately. Never count base64 as text."""
    if isinstance(content,list):
        return sum(2048 if isinstance(c,dict) and c.get("type")=="image_url"
                   else estimate(c.get("text","") if isinstance(c,dict) else c) for c in content)
    return len(str(content).encode("utf8"))//2+1


# A unique lease per upstream call, plus rolling usage independent of lease
# lifetime. Redis time avoids skew. No identities, prompts or keys are stored.
_SCRIPT = """
local active,queue,log,usage,stats = unpack(KEYS)
local op,id,n,max,rpm,tpm = unpack(ARGV)
local t = redis.call('TIME')
local now = t[1]*1000+math.floor(t[2]/1000)
redis.call('ZREMRANGEBYSCORE',active,'-inf',now)
redis.call('ZREMRANGEBYSCORE',queue,'-inf',now)
local old=redis.call('ZRANGEBYSCORE',log,'-inf',now-60000)
for _,k in ipairs(old) do
  local cost=redis.call('HGET',usage,k)
  if cost then redis.call('HINCRBY',usage,'total',-tonumber(cost)) end
  redis.call('HDEL',usage,k)
  redis.call('ZREM',log,k)
end
local a=redis.call('ZCARD',active)
local r=redis.call('ZCARD',log)
local u=tonumber(redis.call('HGET',usage,'total') or 0)
if op=='snapshot' then
  local s=redis.call('HMGET',stats,'errors','retries','rejected')
  return {a,r,u,redis.call('ZCARD',queue),s[1] or 0,s[2] or 0,s[3] or 0}
end
if op=='try' then
  if a>=tonumber(max) or r>=tonumber(rpm) or u+tonumber(n)>tonumber(tpm) then
    redis.call('ZADD',queue,now+5000,id)
    redis.call('EXPIRE',queue,6)
    return 0
  end
  redis.call('ZREM',queue,id)
  redis.call('ZADD',active,now+210000,id)
  redis.call('EXPIRE',active,211)
  redis.call('ZADD',log,now,id)
  redis.call('HSET',usage,id,n)
  redis.call('HINCRBY',usage,'total',n)
  redis.call('EXPIRE',log,65)
  redis.call('EXPIRE',usage,65)
else
  redis.call('ZREM',queue,id)
  redis.call('ZREM',active,id)
  if op~='done' then redis.call('HINCRBY',stats,op,1) end
end
return 1
"""


@functools.lru_cache(maxsize=1)
def _script(url):
    from redis import Redis
    return Redis.from_url(url,socket_timeout=.5,socket_connect_timeout=.5).register_script(_SCRIPT)


_lock=threading.Lock()
_local={}
_names=("active","requests","tokens","waiting","errors","retries","rejected")


def _change(role,op,key="",tokens=0):
    limit,rpm,tpm=limits(role)
    url=os.getenv("REDIS_URL")
    if url:
        prefix="sp:model:{"+role+"}:"
        keys=[prefix+k for k in ("active","queue","log","usage","stats")]
        try:
            return _script(url)(keys=keys,args=[op,key,tokens,limit,rpm,tpm])
        except Exception:
            raise Busy("模型调度服务暂不可用，请稍后再试。") from None
    with _lock:
        active,waiting,log,stats=_local.setdefault(role,(set(),set(),deque(),Counter()))
        now=time.monotonic()
        while log and log[0][0]<=now-60:
            log.popleft()
        used=sum(n for _,n in log)
        if op=="snapshot":
            return (len(active),len(log),used,len(waiting),*(stats[k] for k in _names[4:]))
        if op=="try":
            if len(active)>=limit or len(log)>=rpm or used+tokens>tpm:
                waiting.add(key)
                return False
            active.add(key)
            waiting.discard(key)
            log.append((now,tokens))
            return True
        waiting.discard(key)
        active.discard(key)
        if op!="done":
            stats[op]+=1


def snapshot():
    return {role:dict(zip(_names,map(int,_change(role,"snapshot"))),
                      **dict(zip(("limit","rpm","tpm"),limits(role)))) for role in DEFAULTS}


def _pause(seconds):
    event=cancellation.stop_event.get()
    if event is None:
        time.sleep(seconds)
    else:
        event.wait(seconds)
        cancellation.check()


def invoke(role,tokens,fn,*,query=False):
    # Retrieval has a separate short queue budget. Never delay the solver.
    deadline=time.monotonic()+(.65 if query else 40)
    for attempt in range(3):
        key=uuid.uuid4().hex
        status="done"
        try:
            import solve_trace
            with solve_trace.span("model_wait",role=role,estimated_tokens=tokens,attempt=attempt+1):
                cancellation.check()
                while not _change(role,"try",key,tokens):
                    if time.monotonic()>=deadline or tokens>limits(role)[2]:
                        status="rejected"
                        raise Busy("模型请求过多，请稍后重试。")
                    _pause(random.uniform(.07,.16))
                cancellation.check()
            return fn()
        except RateLimited as exc:
            delay=max(exc.delay,.4*(2**attempt)+random.uniform(.01,.18))
            if attempt==2 or time.monotonic()+delay>=deadline:
                status="rejected"
                raise
            status="retries"
        except Busy:
            raise
        except Exception:
            status="errors"
            raise
        finally:
            try:
                _change(role,status,key)
            except Busy:
                # A lease self-expires even if the worker dies during I/O.
                pass
        with solve_trace.span("retry_backoff",role=role,attempt=attempt+1,delay_s=delay):
            _pause(delay)
