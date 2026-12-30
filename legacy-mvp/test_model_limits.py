"""Run locally, or with an explicitly isolated STARPLUS_TEST_LIMIT_REDIS."""
import asyncio
import os
import threading
import time
import unittest
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import cancellation
import model_limits as gate
import models


class Limits(unittest.TestCase):
    def setUp(self):
        env=patch.dict(os.environ,REDIS_URL="",STARPLUS_VISION_CONCURRENCY="2")
        env.start()
        self.addCleanup(env.stop)
        state=patch.object(gate,"_local",{})
        state.start()
        self.addCleanup(state.stop)

    def test_independent_lanes(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            release=threading.Event()
            def hold():
                release.wait(2)
            jobs=[pool.submit(gate.invoke,"vision",10,hold) for _ in range(6)]
            try:
                for _ in range(50):
                    s=gate.snapshot()["vision"]
                    if s["waiting"]==4:break
                    time.sleep(.01)
                self.assertEqual((s["active"],s["waiting"]),(2,4))
                self.assertEqual(pool.submit(gate.invoke,"coach",10,lambda: "ok").result(.5),"ok")
            finally:
                release.set()
            for job in jobs:job.result()
        self.assertEqual(gate.snapshot()["vision"]["active"],0)

    def test_quota_and_rolling_expiry(self):
        with patch.dict(os.environ,STARPLUS_DIAGRAM_RPM="2",STARPLUS_DIAGRAM_TPM="10"):
            self.assertTrue(gate._change("diagram","try","a",6))
            self.assertFalse(gate._change("diagram","try","b",5))
            self.assertTrue(gate._change("diagram","try","b",3))
            self.assertFalse(gate._change("diagram","try","c",1))
            with patch.object(time,"monotonic",return_value=time.monotonic()+61):
                self.assertTrue(gate._change("diagram","try","c",1))

    def test_first_token_budget_and_bounded_drain(self):
        content=b'data: {"choices":[{"delta":{"content":"ok"}}]}'
        reasoning=b'data: {"choices":[{"delta":{"reasoning_content":"silent"}}]}'
        end=b'data: [DONE]'
        with patch("models.time.monotonic",side_effect=[104,104,112]):
            self.assertEqual(models.read_deltas([content,end],deadline=105),"ok")
        with patch("models.time.monotonic",side_effect=[104,112]):
            with self.assertRaises(models.ModelInterrupted):
                models.read_deltas([reasoning,end],deadline=105)
        with patch("models.time.monotonic",side_effect=[104,104,119,119,135,135,146]):
            with self.assertRaises(models.ModelInterrupted):
                models.read_deltas([content,content,content,end],deadline=105)

    def test_multimodal_multi_part_stream_deadline(self):
        from types import SimpleNamespace
        cfg=models.Model(name="demo",model="demo",url="https://example.org",max_tokens=4096)
        with patch("models.urllib.request.build_opener") as opener,patch("models.read_deltas",return_value="ok") as read:
            response=opener.return_value.open.return_value.__enter__.return_value
            response.headers.get_content_type.return_value="text/event-stream"
            for schema,title,budget in ((models.MULTI_SCHEMA,"原题",105),(models.MULTI_SCHEMA,"精简重试",60),
                                        (models.SOLUTION_SCHEMA,"原题",62)):
                start=time.monotonic()
                models.ask(cfg,title,[dict(type="image_url")],stream=True,on_delta=SimpleNamespace(solution_schema=schema))
                self.assertAlmostEqual(read.call_args.args[-1]-start,budget,delta=1)
                self.assertEqual(cfg.max_tokens,4096)

    def test_chat_retry_after(self):
        before=gate.snapshot()["coach"]
        cfg=models.Model(name="demo",model="demo",url="https://example.org")
        with patch.object(gate,"_pause") as pause,patch("models.urllib.request.build_opener") as build:
            send=build.return_value.open
            send.return_value.__enter__.return_value.read.return_value=b'{"choices":[{"message":{"content":"ok"}}]}'
            send.side_effect=[urllib.error.HTTPError(cfg.url,429,"busy",{"Retry-After":"3"},None),send.return_value]
            self.assertEqual(models.ask(cfg,"task","body"),"ok")
            pause.assert_called_once_with(3)
            stats=gate.snapshot()["coach"]
            self.assertEqual((stats["requests"]-before["requests"],stats["retries"]-before["retries"],stats["active"]),(2,1,0))

    def test_query_avoids_long_wait(self):
        with patch.dict(os.environ,STARPLUS_EMBEDDING_CONCURRENCY="1"):
            self.assertTrue(gate._change("embedding","try","a",1))
            start=time.monotonic()
            with self.assertRaises(gate.Busy):
                gate.invoke("embedding",1,lambda:self.fail("unexpected admission"),query=True)
            self.assertLess(time.monotonic()-start,1.2)
            self.assertEqual(gate.snapshot()["embedding"]["waiting"],0)
            gate._change("embedding","done","a")
            with self.assertRaises(gate.RateLimited):
                gate.invoke("embedding",1,lambda: (_ for _ in ()).throw(gate.RateLimited("30")),query=True)
            self.assertEqual(gate.snapshot()["embedding"]["rejected"],2)

    def test_cancellation_releases_queue(self):
        signal=threading.Event()
        self.addCleanup(cancellation.stop_event.reset,cancellation.stop_event.set(signal))
        with patch.dict(os.environ,STARPLUS_VISION_CONCURRENCY="1"):
            gate._change("vision","try","a",1)
            threading.Timer(.08,signal.set).start()
            with self.assertRaises(asyncio.CancelledError):
                gate.invoke("vision",1,lambda:0)
            self.assertEqual(gate.snapshot()["vision"]["waiting"],0)

    @unittest.skipUnless(os.getenv("STARPLUS_TEST_LIMIT_REDIS"),"requires isolated Redis")
    def test_redis(self):
        import subprocess,sys
        with patch.dict(os.environ,REDIS_URL=os.environ["STARPLUS_TEST_LIMIT_REDIS"]):
            self.test_independent_lanes()
            self.test_query_avoids_long_wait()
            self.test_chat_retry_after()
            self.assertEqual(gate.snapshot()["vision"]["tokens"],60)
            gate._change("vision","try","worker-1",5)
            gate._change("vision","try","worker-2",5)
            subprocess.run([sys.executable,"-B","-c",
                            "import model_limits as g; assert not g._change('vision','try','third',5)"],check=True)
            self.assertEqual(gate.snapshot()["vision"]["waiting"],1)
