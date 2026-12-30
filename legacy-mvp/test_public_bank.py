"""Isolated tests for public question moderation. No remote model calls."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4
from unittest.mock import patch
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

POSTGRES=os.getenv("STARPLUS_TEST_POSTGRES")=="1"
if POSTGRES:
    assert "127.0.0.1" in os.environ["STARPLUS_DATABASE_URL"]
else:
    os.environ.update(STARPLUS_TEST_SQLITE="1",STARPLUS_DATABASE_URL="",STARPLUS_PUBLIC="0",REDIS_URL="")
import store
import catalog
import media
import personal_bank
import public_bank


class ContributionTest(unittest.TestCase):
    def test_tree_review_roundtrip(self):
        from multi_solution import project
        import solution
        from question_parts import leaves
        def node(key,label,text,*children):
            q=dict(id=key,number=label,content=text,type="计算题")
            if children:
                q["children"]=list(children)
            return q
        tree=[node("q1","（1）","解方程 2x=6。"),node("q2","（2）","使用上一问的解。",
              node("q2_1","①","代入求值。",node("q2_1_1","(i)","求这个未知数的平方与三倍的差。"),
                   node("q2_1_2","(ii)","求这个未知数的平方与三倍的和。")),
              node("q2_2","②","求这个未知数的立方。"))]
        parts=[dict(q,status="solved",idea="利用等式的性质或代入。",steps=["等式两边除以 2 后代入得 "+a+"。"],
                    answer=a,pitfalls=["注意运算顺序。"]) for q,a in zip(leaves(tree),("3","0","18","27"))]
        src=dict(common_stem="给定正整数。",sub_questions=tree,solution=project(parts,tree),
                 part_codes={"q2":["M701"],"q2_1_2":["M704"]})
        tree[1]["children"][0]["children"][1]["images"]=[1]
        self.seed(stem="给定正整数。求这个未知数的平方与三倍的差。",images=[b"original",b"crop",b"crop2"],**src)
        sid=public_bank.submit(self.alice,self.prefix+"p1")["id"]
        edited=self.admin.get(sid).json()["sub_questions"]
        edited[1]["content"]="使用（1）的结果。"
        bad=self.admin.get(sid).json()["sub_questions"]
        bad[1]["children"].pop()
        for change in [dict(sub_questions=bad),dict(part_codes={"q2_1_4":["M704"]})]:
            self.assertEqual(self.admin.post(sid+"/publish",json=change).status_code,400)
        result=self.admin.post(sid+"/publish",json=dict(sub_questions=edited,image_indices=[2]))
        self.assertEqual(result.status_code,200,result.text)
        with store.db() as c:
            raw=c.execute("SELECT live FROM questions WHERE id=?",(result.json()["question_id"],)).fetchone()[0]
        q=json.loads(raw)
        self.assertEqual(q["part_codes"],src["part_codes"])
        self.assertIn(edited[1]["content"],q["stem"])
        edited[1]["children"][0]["children"][1]["images"]=[0]
        self.assertEqual(catalog.student_view(raw)["sub_questions"],edited)
        read=solution.reference(q,[])
        self.assertEqual(read["sub_questions"],edited)
        self.assertEqual([p["id"] for p in read["parts"]],["q1","q2_1_1","q2_1_2","q2_2"])
        self.assertEqual(read["parts"][1]["ancestors"][0]["content"],edited[1]["content"])
        self.assertIn("（2）①(ii) 18",read["answer"])
        self.seed("p2",stem="换一组条件。求这个未知数的平方与三倍的差。",**src)
        other=public_bank.submit(self.alice,self.prefix+"p2")
        self.assertEqual(other["status"],"pending")
        self.assertIn("（2）①(i)",self.admin.get(other["id"]).json()["candidates"][0]["shared_parts"])

    def test_part_review_roundtrip_and_partial_overlap(self):
        from multi_solution import project
        import solution
        common="给定一个正整数。"
        questions=[dict(id="q"+str(n),number=f"（{n}）",content=f"求解下列一元一次方程 {n}x={3*n}。",type="计算题")
                   for n in (1,2)]
        parts=[dict(q,status="solved",idea="利用等式的性质。",steps=["两边除以未知数的系数。"],
                    answer="x=3",pitfalls=["注意系数不为零。"]) for q in questions]
        initial=project(parts)
        src=dict(common_stem=common,sub_questions=questions,solution=initial,part_codes={"q2":["M701"]})
        self.seed(stem=common+"".join(q["content"] for q in questions),**src)
        sid=public_bank.submit(self.alice,self.prefix+"p1")["id"]
        view=self.admin.get(sid).json()
        self.assertEqual(view["solution"],initial)
        incomplete=project(parts[:1])
        self.assertEqual(self.admin.post(sid+"/publish",json=dict(solution=incomplete)).status_code,400)
        self.assertEqual(self.admin.post(sid+"/publish",json=dict(part_codes={"q1":["ghost"]})).status_code,400)
        edited=view["solution"]
        edited["parts"][1]["steps"]=["等式两边同时除以2，得到 x=3。"]
        result=self.admin.post(sid+"/publish",json=dict(solution=edited))
        self.assertEqual(result.status_code,200,result.text)
        with store.db() as c:
            raw=c.execute("SELECT live FROM questions WHERE id=?",(result.json()["question_id"],)).fetchone()[0]
            q=json.loads(raw)
            self.assertEqual(q["part_codes"],{"q2":["M701"]})
            self.assertEqual(q["codes"],["M704"])
            self.assertEqual({r[0] for r in c.execute("SELECT point_code FROM question_exam_points WHERE question_id=?",
                                                    (q["id"],))},{"M704","M701"})
            self.assertEqual(q["solution"].splitlines()[-1],edited["parts"][1]["steps"][0])
            self.assertEqual(solution.reference(q,[])["parts"],edited["parts"])
            self.assertNotIn("answer",catalog.student_view(raw))
        self.seed("p2",stem=questions[0]["content"]+"换一个非常不同的条件，计算第二问中的最小值。",**src)
        other=public_bank.submit(self.alice,self.prefix+"p2")
        self.assertEqual(other["status"],"pending")
        self.assertIn("（1）",self.admin.get(other["id"]).json()["candidates"][0]["shared_parts"])

    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name)
        self.prefix=uuid4().hex
        self.alice=self.prefix+"alice"
        self.bob=self.prefix+"bob"
        if not POSTGRES:
            self.enterContext(patch("backend.dsn",return_value=""))
        for p in (patch.object(store,'DATA',folder),patch.object(media,'folder',folder/'images'),
                  patch.object(media,'bucket','')):
            p.start()
            self.addCleanup(p.stop)
        self.sync=self.enterContext(patch("retrieval.schedule_sync"))
        self.search=self.enterContext(patch("retrieval.search",return_value=dict(source="lexical",questions=[])))
        store.initialize()
        catalog.init_catalog()
        personal_bank.init()
        public_bank.init()
        with store.db(True) as c:
            c.execute("CREATE TABLE IF NOT EXISTS sp_illustrations(id TEXT PRIMARY KEY,created INTEGER)")
            c.execute("CREATE TABLE IF NOT EXISTS sp_photo_index(illustration TEXT PRIMARY KEY,fingerprint TEXT NOT NULL)")
        app=FastAPI()

        @app.exception_handler(ValueError)
        async def fail(request,exc):
            return JSONResponse({"detail":str(exc)},400)

        def admin(request:Request):
            if request.headers.get("x-admin")!="test":
                raise HTTPException(401)

        public_bank.install(app,lambda:self.alice,admin)
        self.student=TestClient(app)
        self.admin=TestClient(app,headers={"x-admin":"test"},base_url="http://testserver/api/admin/submissions/")
        self.sync.reset_mock()

    def seed(self,key="p1",uid="alice",images=(),**changes):
        obj=dict(id=key,stem="9x=27",grade=7,subject="数学",school_stage="junior_high",codes=["M704"],
                 question_type="解答题",solve_id="private"+key,has_diagram=bool(images),
                 media_urls=["/private/"+str(i) for i in range(len(images))],
                 solution=dict(idea="利用等式性质。",steps=["两边同除以9，得 x=3。"],
                               answer="x=3",pitfalls=["不要忘记等式两边同时除以9。"]))
        obj.update(changes)
        key=self.prefix+key
        uid=self.prefix+uid
        obj["id"]=key
        obj["stem"]=self.prefix+" "+obj["stem"]
        with store.db(True) as c:
            c.execute("INSERT INTO sp_personal_questions(id,uid,solve_id,fingerprint,stem,created,body) VALUES (?,?,?,?,?,?,?)",
                      (key,uid,obj['solve_id'],key,obj["stem"],1,json.dumps(obj)))
            for i,raw in enumerate(images):
                c.execute("INSERT INTO sp_personal_media(question_id,position,raw) VALUES (?,?,?)",(key,i,raw))

    def test_access_reject_and_resubmit(self):
        self.seed()
        self.seed("p2","bob")
        submit="/api/v2/my-questions/"+self.prefix+"p1/submit"
        self.assertEqual(self.student.post("/api/v2/my-questions/"+self.prefix+"p2/submit").status_code,404)
        first=self.student.post(submit).json()
        sid=first["id"]
        self.assertEqual(self.student.post(submit).json(),first)
        self.assertFalse(public_bank.statuses(self.bob,[self.prefix+"p1"]))
        self.assertEqual(self.student.get("/api/admin/submissions").status_code,401)
        self.assertEqual(self.student.post("/api/admin/submissions/"+sid+"/publish",json={}).status_code,401)
        self.assertNotIn("private",self.admin.get(sid).text)
        self.assertEqual(self.admin.post(sid+"/reject",json={}).status_code,400)
        self.assertEqual(self.admin.post(sid+"/reject",json={"reason":"核对题干"}).json()['status'],"rejected")
        self.assertEqual(self.student.get("/api/v2/submissions").json()["items"][0]["reason"],"核对题干")
        self.assertNotEqual(self.student.post(submit).json()["id"],sid)
        self.assertEqual(self.admin.post(sid+"/publish",json={}).status_code,404)
        self.assertEqual(public_bank.listing("all",1,self.alice)["total"],1)
        self.sync.assert_not_called()

    def test_review_preserves_solution_and_links_identical(self):
        self.seed(grade=None,codes=[])
        sid=public_bank.submit(self.alice,self.prefix+"p1")["id"]
        self.assertEqual(self.admin.post(sid+"/publish",json={}).status_code,400)
        draft=self.admin.get(sid).json()['solution']
        draft["idea"]="等式两边同时除以非零数。"
        result=self.admin.post(sid+"/publish",json=dict(grade=7,codes=["M704"],solution=draft))
        self.assertEqual(result.status_code,200,result.text)
        qid=result.json()['question_id']
        self.assertEqual(self.admin.post(sid+"/publish",json={}).status_code,409)
        self.sync.assert_called_once()
        with store.db() as c:
            q=json.loads(c.execute("SELECT live FROM questions WHERE id=?",(qid,)).fetchone()[0])
            self.assertEqual(q['structured_solution'],draft)
            self.assertNotIn("private",json.dumps(q))
            self.assertNotEqual(personal_bank.get_item(c,self.alice,self.prefix+"p1")["solution"],draft)
        self.seed("p2","bob")
        self.assertEqual(public_bank.submit(self.bob,self.prefix+"p2")["question_id"],qid)
        self.seed("p3",stem="求出未知数x，9x=27")
        sid=public_bank.submit(self.alice,self.prefix+"p3")["id"]
        self.search.return_value=dict(source="test-embedding",questions=[dict(id=qid,vector_score=.999)])
        candidate=self.admin.get(sid).json()["candidates"][0]
        self.assertEqual((candidate["answer"],candidate["method"]),("x=3","semantic"))
        self.assertEqual(self.admin.post(sid+"/link",json=dict(question_id=qid)).json()["status"],"linked")

    def test_same_original_when_review_selected_full_photo(self):
        self.seed(images=[b"original",b"crop"])
        sid=public_bank.submit(self.alice,self.prefix+"p1")["id"]
        published=self.admin.post(sid+"/publish",json=dict(image_indices=[0])).json()
        self.assertEqual(published["status"],"published")
        self.assertEqual(media.published_original(b"original","数学","junior_high")["id"],published["question_id"])
        self.assertIsNone(media.published_original(b"crop","数学","junior_high"))
        self.assertIsNone(media.published_original(b"original","数学","high_school"))
        self.seed("p2","bob",images=[b"original",b"new crop"])
        self.assertEqual(public_bank.submit(self.bob,self.prefix+"p2")["status"],"linked")

    def test_images_private_until_publish_and_different_diagram_not_merged(self):
        self.seed(images=[b"original",b"diagram"])
        sid=public_bank.submit(self.alice,self.prefix+"p1")["id"]
        path=sid+"/images/1"
        self.assertEqual(self.student.get("/api/admin/submissions/"+path).status_code,401)
        self.assertEqual(self.admin.get(path).content,b"diagram")
        self.assertEqual(self.admin.post(sid+"/publish",json=dict(image_indices=[])).status_code,400)
        with patch("catalog.save",side_effect=ValueError("rollback")):
            self.assertEqual(self.admin.post(sid+"/publish",json={}).status_code,400)
        self.assertEqual(list(media.folder.iterdir()),[])
        result=self.admin.post(sid+"/publish",json={})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual([f.read_bytes() for f in media.folder.iterdir()],[b"diagram"])
        self.seed("p2","bob",images=[b"diagram"])
        self.assertEqual(public_bank.submit(self.bob,self.prefix+"p2")["status"],"linked")
        self.seed("p3","bob",images=[b"different"])
        different=public_bank.submit(self.bob,self.prefix+"p3")
        self.assertEqual(different["status"],"pending")
        self.search.side_effect=TimeoutError()
        self.assertEqual(self.admin.get(different["id"]).json()["candidates"][0]["method"],"text")
