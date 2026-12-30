"""FIFO admission across API workers. Redis holds opaque IDs only."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from functools import partial
import os
from threading import Lock
import time

import identity

CAPACITY=max(1,int(os.getenv("STARPLUS_SOLVE_ACTIVE","20")))
QUEUE=max(0,int(os.getenv("STARPLUS_SOLVE_QUEUE","80")))
WAIT=max(1,int(os.getenv("STARPLUS_SOLVE_WAIT","240")))
# Longer than the entire active pipeline timeout. No renewal required.
ACTIVE_TTL=240
POLL_TTL=15
_pools={name:ThreadPoolExecutor(max_workers=n,thread_name_prefix="sp-"+name)
        for name,n in dict(vision=min(CAPACITY,16),solve=CAPACITY,search=CAPACITY,
                           fallback=6,crop=4,io=8,gate=6).items()}


async def worker(label,fn,*args,**kwargs):
    return await asyncio.get_running_loop().run_in_executor(
        _pools[label],copy_context().run,partial(fn,*args,**kwargs))


class Busy(ValueError):
    pass


_keys=["sp:{solve}:"+name for name in ("active","queue","lease","counter")]
_lua="""
local active,queue,lease,counter=unpack(KEYS)
local op,id=ARGV[1],ARGV[2]
local cap,limit=tonumber(ARGV[3]),tonumber(ARGV[4])
local now=tonumber(redis.call('TIME')[1])
redis.call('ZREMRANGEBYSCORE',active,'-inf',now)
for _,dead in ipairs(redis.call('ZRANGEBYSCORE',lease,'-inf',now)) do
    redis.call('ZREM',queue,dead)
end
redis.call('ZREMRANGEBYSCORE',lease,'-inf',now)
local n=redis.call('ZCARD',active)
local q=redis.call('ZCARD',queue)
if op=='stats' then return {n,q} end
if op=='release' then
    redis.call('ZREM',active,id)
    redis.call('ZREM',queue,id)
    redis.call('ZREM',lease,id)
    return 0
end
if redis.call('ZSCORE',active,id) then return 0 end
local rank=redis.call('ZRANK',queue,id)
if not rank then
    if op~='join' or n+q>=cap+limit then return -1 end
    rank=q
    redis.call('ZADD',queue,redis.call('INCR',counter),id)
end
if rank<cap-n then
    redis.call('ZREM',queue,id)
    redis.call('ZREM',lease,id)
    redis.call('ZADD',active,now+tonumber(ARGV[5]),id)
    return 0
end
redis.call('ZADD',lease,now+tonumber(ARGV[6]),id)
return rank+1
"""
_lock=Lock()
_active={}
_queue={}


def _command(op,sid):
    if identity.redis is not None:
        try:
            return identity.redis.eval(_lua,len(_keys),*_keys,op,sid,CAPACITY,QUEUE,ACTIVE_TTL,POLL_TTL)
        except Exception:
            # Never create independent capacity on a Redis outage.
            raise Busy("调度服务暂时不可用，请稍后重试。") from None
    with _lock:
        now=time.monotonic()
        for group in (_active,_queue):
            for key in list(group):
                if group[key]<=now or (op=="release" and key==sid):
                    del group[key]
        if op=="stats":
            return len(_active),len(_queue)
        if op=="release" or sid in _active:
            return 0
        if sid not in _queue and (op!="join" or len(_active)+len(_queue)>=CAPACITY+QUEUE):
            return -1
        _queue[sid]=now+POLL_TTL
        rank=list(_queue).index(sid)
        if rank<CAPACITY-len(_active):
            del _queue[sid]
            _active[sid]=now+ACTIVE_TTL
            return 0
        return rank+1


def snapshot():
    active,queued=_command("stats","")
    return dict(active=active,queued=queued,capacity=CAPACITY,queue_limit=QUEUE,
                distributed=identity.redis is not None)


async def acquire(sid,notify,check):
    start=time.monotonic()
    # Cancelling an asyncio future cannot stop a Redis call already in a thread.
    # Ensure a late join cannot re-create a slot after the producer releases it.
    join=asyncio.create_task(worker("gate",_command,"join",sid))
    try:
        position=await asyncio.shield(join)
    except asyncio.CancelledError:
        await asyncio.gather(join,return_exceptions=True)
        raise
    if position<0:
        raise Busy("当前拍题人数较多，队列已满，请稍后重试。")
    if position:
        await notify("solve_queued",dict(position=position))
    while position:
        if time.monotonic()-start>=WAIT:
            raise Busy("排队超时，请稍后重试。")
        await asyncio.sleep(min(.65,.15+position*.01))
        if not await worker("io",check):
            raise asyncio.CancelledError()
        position=await worker("gate",_command,"poll",sid)
        if position<0:
            raise Busy("排队已过期，请重试。")
    return round((time.monotonic()-start)*1000,1)


async def release(sid):
    try:
        await worker("gate",_command,"release",sid)
    except Busy:
        pass  # Redis will expire this lease on the next admission.
