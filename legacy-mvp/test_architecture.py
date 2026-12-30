"""End-to-end event invariants. Use only the isolated fixture in test_release."""
import asyncio
import json
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import uuid
from test_release import client,admin,member,S,A,db,photo,sessions
import cancellation
import step_feedback

F="/api/v2/telemetry/step-feedback"
E="/api/v2/solve/step-explain/stream"


def frames(response):
    response.raise_for_status()
    out=[]
    for line in response.text.splitlines():
        if line.startswith("event: "):
            event=line[7:]
        if line.startswith("data: "):
            out.append((event,json.loads(line[6:])))
    return out


def answer(b,uid,q,topic,emit):
    return dict(status="solved",message="按定义。",solution=dict(idea="按定义。",
        steps=["列出条件。","分别比较。","排除干扰项。","核对选项。"],answer="B",pitfalls=["先看单位。"]))


def sample():
    return dict(stem="比较两组实验，选择正确的一项。",subject="物理",school_stage="junior_high",
                grade=None,action="solve",request_id=uuid.uuid4().hex)


def feedback(sid,**kw):
    return dict(dict(solve_id=sid,step_id="s1",revision=1,feedback_id=uuid.uuid4().hex,
                level="completely_lost"),**kw)


class Architecture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http=client()
        cls.roles={}
        for role in ("vision","coach","diagram"):
            cfg=dict(name=role,model=role,url="http://127.0.0.1:1/v1")
            cls.roles[role]=admin.post(A+"models/0",json=cfg).raise_for_status().json()["id"]
        admin.post(A+"assign",json=cls.roles).raise_for_status()

    def post(self,path,body):
        return frames(self.http.post(path,json=body))

    def test_t01_t02_account_and_gate(self):
        payloads=[]
        def read(cfg,prompt,material):
            payloads.append((prompt,material))
            return json.dumps(dict(is_question=False,stem_md=""))
        with patch("media.ask",side_effect=read),patch("sessions.lesson") as solve,patch("sessions.find") as find:
            for http,grade in ((self.http,1),(member("年级验收"),8)):
                result=dict(frames(http.post(S,json=dict(image=photo,grade=grade,subject="语文"))))
                self.assertEqual(result["solve_done"]["status"],"non_question")
            self.assertEqual(payloads[0],payloads[1])
            with patch("media.ask",return_value='{"is_question":null}'):
                res=dict(self.post(S,dict(image=photo)))
                self.assertIn("needs_confirmation",res)
            find.assert_not_called()
            solve.assert_not_called()

    def test_t04_two_way_barrier_and_cancellation(self):
        for slow in ("solve","find","stalled"):
            barrier=threading.Barrier(2,timeout=2)
            released=threading.Event()
            stopped=threading.Event()
            def lookup(b):
                barrier.wait()
                if slow=="solve":
                    time.sleep(.12)
                return None
            def search(*_):
                barrier.wait()
                if slow=="find":
                    time.sleep(.02)
                if slow=="stalled":
                    if cancellation.stop_event.get().wait(2):
                        stopped.set()
                released.set()
                return [{"code":"P"}],[]
            with patch("sessions.lookup",side_effect=lookup),patch("sessions.find",side_effect=search),patch("sessions.lesson",side_effect=answer):
                result=self.post(S,sample())
            self.assertFalse(barrier.broken)
            labels=[k for k,_ in result]
            self.assertEqual(labels.count("solve_done"),1)
            meta=dict(result)["solve_done"]
            self.assertEqual(meta["status"],"solved")
            if slow=="stalled":
                self.assertEqual(meta["retrieval_status"],"cancelled")
                self.assertTrue(stopped.wait(.5))
            else:
                self.assertEqual(labels.index("exam_points_ready")<labels.index("llm_chunk"),slow=="solve")
                self.assertTrue(released.is_set())
            self.assertLess(meta["timing_ms"]["search_submitted"]-meta["timing_ms"]["perception_ready"],50)

    def test_t04_original_storage_outside_fork(self):
        import media
        store=media.save
        barrier=threading.Barrier(3,timeout=2)
        def save(*args,**kw):
            barrier.wait()
            return store(*args,**kw)
        def read(*args):
            return json.dumps(dict(is_question=True,stem_md="比较两组实验。",has_diagram=True,
                                 subject="physics",grade="junior_high",question_type="choice"))
        def find(*args):
            barrier.wait()
            return [],[]
        def lesson(*args):
            barrier.wait()
            self.assertTrue(args[0]._original)
            return answer(*args)
        with (patch("media.save",side_effect=save),patch("media.ask",side_effect=read),
              patch("sessions.find",side_effect=find),patch("sessions.lesson",side_effect=lesson)):
            result=dict(self.post(S,dict(image=photo)))
            self.assertFalse(barrier.broken)
            self.assertEqual(result["solve_done"]["status"],"solved")
            self.assertTrue(self.http.get("/api/assets/"+result["perception_done"]["asset_id"]).is_success)

    def test_t08_snapshot_during_perception(self):
        before=admin.get(A+"state").json()["roles"]["solve"]
        captured=[]
        def perception(*args):
            admin.post(A+"prompt/solve/publish",json={"text":"新版本标志"}).raise_for_status()
            return json.dumps(dict(stem_md="比较两组实验。",is_question=True,subject="physics",
                                  grade="junior_high",question_type="calc",has_diagram=False))
        def provider(cfg,prompt,material,**kw):
            captured.append(prompt)
            return json.dumps(answer(None,None,None,None,None,None)["solution"])
        try:
            with patch("media.ask",side_effect=perception),patch("tutoring.ask",side_effect=provider):
                r=dict(self.post(S,dict(image=photo)))
                self.assertEqual(r["solve_started"]["roles"]["solve"]["version"],before["active"])
                self.assertNotIn("新版本标志",captured[0])
                self.post(S,dict(sample(),model_id=self.roles["coach"]))
                self.assertIn("新版本标志",captured[1])
        finally:
            admin.post(A+"restore/"+str(before["active"]),json={}).raise_for_status()

    def test_t09_methods_and_parent_scope(self):
        saved=[]
        def solve(b,*args):
            saved.append([item["method"]["name"] for item in b._prior_solutions])
            return dict(answer(b,*args),method=dict(name=f"解法{len(saved)}",basis="依据",transformation="变换"))
        with patch("sessions.lesson",side_effect=solve):
            req=sample()
            for step in range(3):
                sid=dict(self.post(S,req))["solve_done"]["solve_id"]
                req=dict(sample(),intent="alternative",source_revision=1,parent_solve_id=sid)
            self.assertEqual(saved,[[],["解法1"],["解法2","解法1"]])
            other=member("多解权限")
            self.assertEqual(other.post(S,json=req).status_code,404)
            req.update(stem="修改题面",intent="edit")
            self.post("/api/v2/solve/text/stream",req)
            self.assertEqual(saved[-1],[])

    def test_t06_t07_concurrent_child_and_cache(self):
        active=threading.Event()
        proceed=threading.Event()
        def solve(*args):
            emit=args[-1]
            for i,step in enumerate(answer(*args)["solution"]["steps"]):
                emit(sessions.step_frame(i,"start"))
                emit(sessions.step_frame(i,"delta",step))
                if i==3:
                    active.set()
                    proceed.wait(5)
                emit(sessions.step_frame(i,"done"))
            return answer(*args)
        def explain(cfg,prompt,material,stream,on_delta):
            self.assertNotIn("分别比较",material)
            self.assertIn("列出条件",material)
            on_delta("先看")
            return "先看条件。"
        req=sample()
        with (patch("sessions.lesson",side_effect=solve),patch("models.ask",side_effect=explain) as model,
              ThreadPoolExecutor(2) as pool):
            main=pool.submit(self.post,S,req)
            try:
                self.assertTrue(active.wait(4))
                with db() as c:
                    sid=c.execute("SELECT id FROM sp_runs WHERE rid=?",(req["request_id"],)).fetchone()[0]
                for _ in range(100):
                    snap=self.http.get("/api/v2/solves/"+sid).json()
                    if any(p.get("step_id")=="s4" for k,p in snap["events"] if k=="llm_chunk"):
                        break
                    time.sleep(.01)
                self.assertEqual(snap["status"],"running")
                self.assertEqual(self.http.post(F,json=feedback(sid,step_id="s4")).status_code,409)
                first=feedback(sid)
                self.assertTrue(self.http.post(F,json=first).raise_for_status().json()["current"])
                self.assertTrue(self.http.post(F,json=first).json()["duplicate"])
                body=dict(first,request_id="first")
                self.assertIn("explain_done",dict(self.post(E,body)))
                self.assertTrue(dict(self.post(E,body))["explain_started"]["cached"])
                self.assertEqual(model.call_count,1)
                self.assertFalse(main.done())
                self.assertEqual(member("异主验收").post(F,json=first).status_code,404)
            finally:
                proceed.set()
            self.assertEqual(dict(main.result())["solve_done"]["status"],"solved")
            for level in ("slightly_confused","understood","mastered"):
                current=feedback(sid,level=level)
                self.http.post(F,json=current).raise_for_status()
                r=self.http.post(E,json=dict(current,request_id=level))
                self.assertEqual(r.status_code,200 if level=="slightly_confused" else 422)
            self.assertEqual(model.call_count,2)
            with db() as c:
                self.assertEqual(c.execute("SELECT count(*),sum(current_flag) FROM step_feedback_logs WHERE solve_id=?",
                                          (sid,)).fetchone()[:],(4,1))
                self.assertEqual(c.execute("SELECT count(*) FROM sp_feedback WHERE run_id=?",(sid,)).fetchone()[0],0)

    def test_t08_revision_replay(self):
        def reset(*args):
            emit=args[-1]
            emit("旧版")
            emit({"reset":True})
            return answer(*args)
        req=sample()
        with patch("sessions.lesson",side_effect=reset) as model:
            result=self.post(S,req)
            sid=dict(result)["solve_done"]["solve_id"]
            state=self.http.get("/api/v2/solves/"+sid).json()
            self.assertEqual(state["revision"],2)
            self.assertEqual(state["last_seq"],len(result))
            res=self.http.post(S,json=req,headers={"Last-Event-ID":sid+":2:6"})
            self.assertEqual(frames(res),result[6:])
            self.assertEqual(model.call_count,1)
            self.assertEqual(self.http.post(F,json=feedback(sid)).status_code,409)
            self.http.post(F,json=feedback(sid,revision=2)).raise_for_status()
            edit=dict(sample(),parent_solve_id=sid,intent="edit",source_revision=1)
            self.assertEqual(self.http.post(S,json=edit).status_code,409)
            edit.update(stem="另一个条件",source_revision=2)
            with patch("media.ask") as read:
                new=dict(self.post("/api/v2/solve/text/stream",edit))
                self.assertNotEqual(new["solve_done"]["solve_id"],sid)
                read.assert_not_called()

    def test_t07_partial_and_deduplication(self):
        with patch("sessions.lesson",side_effect=answer):
            sid=dict(self.post(S,sample()))["solve_done"]["solve_id"]
        f=feedback(sid)
        self.http.post(F,json=f).raise_for_status()
        body=dict(f,request_id="duplicate")
        def fail(*args,**kw):
            kw["on_delta"]("半段")
            raise ValueError()
        with patch("models.ask",side_effect=fail):
            self.assertIn("explain_error",dict(self.post(E,body)))
        def delayed(*args,**kw):
            time.sleep(.2)
            return "讲解完整。"
        with patch("models.ask",side_effect=delayed) as ask,ThreadPoolExecutor(2) as pool:
            jobs=[pool.submit(self.post,E,dict(body,request_id=f"t{i}")) for i in range(2)]
            for task in jobs:
                self.assertIn("explain_done",dict(task.result()))
            self.assertEqual(ask.call_count,1)
            admin.post(A+"prompt/explain_deep/publish",json={"text":"用图形分解。"}).raise_for_status()
            self.post(E,dict(body,request_id="template2"))
            self.assertEqual(ask.call_count,2)

    def test_authorization_revocation(self):
        learner=member("权限变更")
        with patch("sessions.lesson",side_effect=answer):
            sid=dict(frames(learner.post(S,json=sample())))["solve_done"]["solve_id"]
        f=feedback(sid)
        learner.post(F,json=f).raise_for_status()
        with patch("models.ask",return_value="说明依据。"):
            self.assertIn("explain_done",dict(frames(learner.post(E,json=dict(f,request_id="cache")))))
        with db() as c:
            uid=c.execute("SELECT uid FROM sp_runs WHERE id=?",(sid,)).fetchone()[0]
        admin.post(A+"students/"+uid,json={"enabled":False}).raise_for_status()
        with db() as c:
            self.assertFalse(c.execute("SELECT 1 FROM step_explanations WHERE uid=?",(uid,)).fetchone())
        self.assertEqual(learner.post(F,json=f).status_code,401)

    def test_t08_cancel(self):
        started=threading.Event()
        cancelled=threading.Event()
        def slow(*args):
            started.set()
            if cancellation.stop_event.get().wait(3):
                cancelled.set()
            return answer(*args)
        req=sample()
        with patch("sessions.lesson",side_effect=slow),ThreadPoolExecutor(1) as pool:
            job=pool.submit(self.post,S,req)
            self.assertTrue(started.wait(3))
            with db() as c:
                sid=c.execute("SELECT id FROM sp_runs WHERE rid=?",(req["request_id"],)).fetchone()[0]
            for _ in range(2):
                self.http.post("/api/v2/solves/"+sid+"/cancel").raise_for_status()
            self.assertEqual(dict(job.result())["solve_done"]["status"],"cancelled")
            self.assertTrue(cancelled.wait(1))
            snapshot=self.http.get("/api/v2/solves/"+sid).json()
            self.assertEqual(sum(k=="solve_done" for k,p in snapshot["events"]),1)
            self.assertFalse(any(k=="llm_chunk" for k,p in snapshot["events"]))


if __name__=="__main__":
    unittest.main(verbosity=2)
