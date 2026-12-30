import asyncio
from contextvars import ContextVar
from threading import Event
import unittest
from unittest.mock import AsyncMock,patch

import solve_dispatch as gate


class DispatchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for ctx in (patch.object(gate.identity,"redis",None),
                    patch.multiple(gate,CAPACITY=1,QUEUE=2,_active={},_queue={})):
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_fifo_limit_and_expiry(self):
        run=gate._command
        self.assertEqual([run("join",k) for k in "abcd"],[0,1,2,-1])
        run("release","a")
        self.assertEqual(run("poll","c"),2)
        self.assertEqual(run("poll","b"),0)
        self.assertEqual(run("poll","c"),1)
        gate._active["b"]=0
        self.assertEqual(run("poll","c"),0)
        self.assertEqual(run("join","d"),1)
        gate._queue["d"]=0
        self.assertEqual(run("poll","d"),-1)
        self.assertEqual(run("stats",""),(1,0))

    async def test_cancellation_and_overload(self):
        notice=AsyncMock()
        gate._command("join","a")
        try:
            with self.assertRaises(asyncio.CancelledError):
                await gate.acquire("b",notice,lambda:False)
        finally:
            await gate.release("b")
        notice.assert_awaited_once_with("solve_queued",{"position":1})
        self.assertEqual(gate.snapshot()["queued"],0)
        with patch.object(gate,"QUEUE",0), self.assertRaises(gate.Busy):
            await gate.acquire("c",notice,lambda:True)

    async def test_context_and_solver_isolation(self):
        token=ContextVar("frozen_configuration")
        token.set("expected")
        ready,stop=Event(),Event()
        def slow():
            ready.set()
            stop.wait(3)
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=1) as pool,patch.dict(gate._pools,search=pool):
            search=asyncio.create_task(gate.worker("search",slow))
            try:
                await asyncio.wait_for(asyncio.to_thread(ready.wait,1),2)
                self.assertEqual(await asyncio.wait_for(gate.worker("solve",token.get),1),"expected")
                self.assertFalse(search.done())
            finally:
                stop.set()
                await search

    async def test_cancel_inflight_admission(self):
        entered,finish=Event(),Event()
        run=gate._command
        def slow(op,sid):
            if op=="join":
                entered.set()
                finish.wait(2)
            return run(op,sid)
        async def producer():
            try:
                await gate.acquire("x",AsyncMock(),lambda:True)
            finally:
                await gate.release("x")
        with patch.object(gate,"_command",slow):
            task=asyncio.create_task(producer())
            self.assertTrue(await asyncio.to_thread(entered.wait,1))
            task.cancel()
            await asyncio.sleep(.02)
            finish.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(gate.snapshot()["active"],0)

    def test_redis_error_fails_closed(self):
        with patch.object(gate.identity,"redis") as client:
            client.eval.side_effect=TimeoutError
            with self.assertRaises(gate.Busy):
                gate._command("join","a")
            self.assertEqual(gate._active,{})
