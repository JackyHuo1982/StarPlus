"""Exercise the SSE fork with controlled workers, no DB or external models."""
from contextvars import ContextVar
import threading
import time
import unittest
from unittest.mock import patch

import cancellation
import sessions


class RecallFanout(unittest.IsolatedAsyncioTestCase):
    async def collect(self, find, on_frame=None):
        request = sessions.Turn(action="solve", subject="物理", grade=8,
                                stem="比较两组实验。", embedding_id=3)
        stats = {"retrieval_status":"skipped"}
        frames = []

        def lesson(b,uid,q,topic,emit):
            emit("比较。")
            return dict(status="solved", message="比较。", solution=dict(
                idea="比较。", steps=["比较数据。"], answer="B", pitfalls=["单位一致。"]))

        with (patch("sessions.lookup", return_value=None),
              patch("sessions.lesson", side_effect=lesson),
              patch("sessions.find", side_effect=find),
              patch("sessions.retrieval.observe_search", side_effect=self.details.set)):
            async for frame in sessions.pipeline(request, "u", "sid", stats, lambda _:None):
                frames.append(frame)
                if on_frame:
                    on_frame(*frame)
        self.assertEqual(sum(k=="exam_points_ready" for k,_ in frames),1)
        self.assertEqual(dict(frames)["llm_chunk"]["status"],"solved")
        return stats, dict(frames)["exam_points_ready"]

    async def test_original_lookup_runs_inside_solver(self):
        barrier=threading.Barrier(2,timeout=1)
        request=sessions.Turn(subject="物理",grade=8,stem="比较两组实验。",has_diagram=True,asset_id="owned")
        def lookup(*args):
            barrier.wait()
            return None
        def recall(*args):
            barrier.wait()
            return [],[]
        with (patch("sessions.lookup",side_effect=lookup),patch("sessions.find",side_effect=recall),
              patch("sessions.lesson",return_value={"status":"solved","message":"比较。"})):
            events=[event async for event in sessions.pipeline(request,"u","id",{"retrieval_status":"skipped"},lambda x:None)]
        self.assertFalse(barrier.broken)
        self.assertEqual(dict(events)["llm_chunk"]["status"],"solved")

    def setUp(self):
        self.details=ContextVar("test_search_stats")

    async def test_answer_emitted_before_recall_finishes(self):
        released=threading.Event()
        order=[]
        def observe(k,v):
            if k=="llm_chunk" and v.get("section")=="idea":
                order.append("first")
            if k=="llm_chunk" and v.get("status")=="solved":
                order.append("answer")
                released.set()
        def search(*args):
            if not released.wait(.8):
                raise AssertionError("The solver waited for retrieval")
            time.sleep(.12)  # longer than the old 80 ms cutoff
            order.append("recall")
            return [{"code":"A"}],[]
        stats,points=await self.collect(search, observe)
        self.assertEqual(order,["first","answer","recall"])
        self.assertEqual(points,[{"code":"A"}])
        self.assertEqual(stats["retrieval_status"],"ok")

    async def test_timeout_and_fallback_share_one_deadline(self):
        first_stopped,second_stopped=threading.Event(),threading.Event()
        def search(b,*args):
            if cancellation.stop_event.get().wait(.9):
                (first_stopped if b.embedding_id else second_stopped).set()
            return [{"code":"late"}],[]
        with patch("sessions.SEARCH_BUDGET",.26),patch("sessions.LEXICAL_BUDGET",.1):
            start=time.monotonic()
            stats,points=await self.collect(search)
            duration=time.monotonic()-start
        self.assertEqual(points,[])
        self.assertEqual(stats["retrieval_status"],"timeout")
        self.assertTrue(first_stopped.wait(.2))
        self.assertTrue(second_stopped.wait(.2))
        self.assertLess(duration,.55)

    async def test_lexical_fallback_can_return_published_point(self):
        def search(b,*args):
            if b.embedding_id:
                cancellation.stop_event.get().wait(.8)
                return [],[]
            return [{"code":"P"}],[]
        with patch("sessions.SEARCH_BUDGET",.3),patch("sessions.LEXICAL_BUDGET",.2):
            stats,points=await self.collect(search)
        self.assertEqual(points,[{"code":"P"}])
        self.assertEqual(stats["retrieval_status"],"timeout")
        self.assertEqual(stats["retrieval_fallback"],"lexical")

    async def test_empty_is_distinct_from_internal_vector_failure(self):
        for error in (None, "timeout", "unavailable"):
            def search(*args):
                if error:
                    self.details.get()["retrieval_error"]=error
                return [],[]
            stats,points=await self.collect(search)
            self.assertEqual(points,[])
            self.assertEqual(stats["retrieval_status"],error or "empty")


if __name__=="__main__":
    unittest.main()
