"""API and database tests. No production data or remote model calls."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

import os
if os.getenv("STARPLUS_TEST_POSTGRES")!="1":
    os.environ.update(STARPLUS_TEST_SQLITE="1",STARPLUS_DATABASE_URL="",STARPLUS_PUBLIC="0",REDIS_URL="")
import catalog
import store


class CatalogTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (patch.object(store,"DATA",Path(tmp.name)),patch("backend.dsn",return_value=""),
                  patch("retrieval.schedule_sync")):
            p.start()
            self.addCleanup(p.stop)
        store.initialize()
        catalog.init_catalog()
        app = FastAPI()

        @app.exception_handler(ValueError)
        async def fail(request, exc):
            return JSONResponse({"detail":str(exc)},400)

        def admin(request:Request):
            if request.headers.get("x-admin")!="test":
                raise HTTPException(401)

        catalog.install(app,admin,lambda:"guest")
        self.client=TestClient(app)
        self.admin=TestClient(app,headers={"x-admin":"test"},base_url="http://testserver/api/admin/")
        self.q=dict(stem="9x=27",subject="数学",grade=7,answer="x=3",solution="两边同除以9。",codes=["M704"],source="自编")

    def post(self,path,obj,status=200):
        reply=self.admin.post(path,json=obj)
        self.assertEqual(reply.status_code,status,reply.text)
        return reply.json()

    def test_home_challenges(self):
        with store.db(True) as c, patch("catalog.check_codes"):
            for i,(subject,grade,difficulty,published) in enumerate([
                ("数学",10,4,True),("数学",12,5,True),("数学",11,3,True),
                ("数学",9,5,True),("物理",11,4,True),("数学",11,5,False)]):
                item=catalog.Question(**dict(self.q,stem=f"例题{i}",subject=subject,grade=grade,difficulty=difficulty))
                catalog.save(c,item,published)
        rows=self.client.get("/api/home-samples").json()
        self.assertEqual({row["stem"] for row in rows},{"例题0","例题1"})
        self.assertTrue(all("answer" not in row and "solution" not in row for row in rows))

    def test_samples(self):
        catalog.init_catalog()
        self.assertEqual(self.client.get("/api/admin/questions").status_code,401)
        self.assertEqual(catalog.questions()["total"],22)
        self.assertEqual(len(catalog.questions(page=2)["items"]),2)
        self.assertEqual(catalog.questions(q="%")["total"],0)
        for subject in catalog.SUBJECTS:
            self.assertGreaterEqual(catalog.questions(subject=subject)["total"],2)
        rows=self.client.get("/api/questions",params={"code":"M701"}).json()["items"]
        self.assertTrue(rows)
        for q in rows:
            self.assertNotIn("answer",q)
            self.assertNotIn("solution",q)
            self.assertIn("M701",q["codes"])
        variants=self.client.get("/api/variants",params={"code":"M701","exclude":rows[0]["stem"]}).json()
        self.assertTrue(variants["items"])
        self.assertNotIn(rows[0]["stem"],[q["stem"] for q in variants["items"]])
        self.assertNotIn("answer",variants["items"][0])

    def test_lifecycle(self):
        key=self.post("questions/draft",self.q)["id"]
        self.assertIsNone(catalog.lookup("9x=27","数学",7))
        self.post("questions/publish",dict(self.q,id=key,revision=1))
        self.assertEqual(catalog.lookup("9x=27","数学",7)["answer"],"x=3")
        edited=dict(self.q,id=key,revision=2,stem="9x=36",answer="x=4")
        self.post("questions/draft",edited)
        self.assertIsNone(catalog.lookup("9x=36","数学",7))
        self.assertIsNotNone(catalog.lookup("9x=27","数学",7))
        self.post("questions/draft",self.q,409)
        self.post("questions/publish",edited,409)
        self.post("questions/publish",dict(edited,revision=3))
        self.assertIsNone(catalog.lookup("9x=27","数学",7))
        self.assertEqual(catalog.lookup("9x=36","数学",7)["answer"],"x=4")
        versions=self.admin.get("history/question/"+key).json()["items"]
        self.assertEqual([v["version"] for v in versions],[2,1])
        self.assertEqual(self.admin.delete("questions/"+key+"?revision=4").status_code,200)
        self.assertIsNone(catalog.lookup("9x=36","数学",7))
        self.assertEqual(catalog.questions(q="9x=36")["total"],0)
        self.assertEqual(self.admin.delete("questions/"+key+"?revision=5").status_code,200)
        catalog.init_catalog()
        self.assertEqual(len(self.admin.get("questions").json()["items"]),22)

    def test_reject_invalid(self):
        for change in (dict(source=""),dict(codes=["M701","M701"]),dict(codes=["ENG701"]),
                       dict(codes=["draft"]),dict(media_urls=["javascript:alert(1)"]),dict(stem=" ")):
            self.post("questions/publish",dict(self.q,**change),400)
        self.post("questions/import",dict(items=[self.q,self.q]),400)
        self.assertEqual(len(self.admin.get("questions").json()["items"]),22)
        result=self.post("questions/import",dict(items=[self.q,dict(self.q,stem="9x=-27")]))
        self.assertEqual(result["count"],2)
        self.assertIsNone(catalog.lookup("9x=27","数学",7))
        suggestion=self.post("questions/suggest",self.q)
        self.assertTrue(suggestion["similar"][0]["exact"])

    def test_graph(self):
        self.assertEqual([n["depth"] for n in catalog.graph("M705")["prerequisites"]],[1,2,3])
        edge=dict(source="K04",target="K01",relation="prerequisite")
        self.post("edges/save",edge,400)
        self.post("edges/save",dict(edge,target="K04"),400)
        self.post("edges/save",dict(edge,target="KENG701"),400)
        self.post("edges/save",dict(edge,relation="related"))
        self.post("edges/save",dict(source="K01",target="K04",relation="related"))
        self.assertEqual(len(catalog.graph()["edges"]),5)
        self.post("edges/remove",dict(edge,relation="related"))
        self.assertEqual(len(catalog.graph()["edges"]),4)
        self.assertEqual(self.admin.delete("nodes/K01").status_code,400)
        node=dict(code="N10",subject="数学",grade=7,name="补充",codes=["M701","M702"])
        self.post("nodes",node)
        self.assertIn(node,catalog.graph()["nodes"])
        self.assertEqual(self.admin.delete("nodes/N10").status_code,200)
        self.assertNotIn(node,catalog.graph()["nodes"])
        self.assertIn("M701",[p["code"] for p in catalog.graph()["points"]])

    def test_import_example(self):
        data=self.admin.get("questions/example").json()
        self.assertEqual(self.post("questions/import",dict(items=data))["count"],3)
        self.assertEqual(catalog.questions()["total"],22)
        self.assertEqual(len(self.admin.get("questions").json()["items"]),25)
        self.post("questions/import",dict(items=data),400)
        rows=self.admin.get("questions").json()["items"]
        self.assertEqual(len(rows),25)
        q=next(r for r in rows if r["stem"]==data[0]["stem"])
        path="/api/questions/"+q["id"]
        self.assertEqual(self.client.get(path).status_code,404)
        self.post("questions/publish",q)
        self.assertEqual(self.client.get(path).json()["stem"],data[0]["stem"])
        self.assertNotIn("answer",self.client.get(path).json())

    def test_model_whitelist(self):
        reply=json.dumps(dict(picks=[dict(index=1,confidence=.81),dict(index=2,confidence=.4),
                                      dict(index=10,confidence=.91)]))
        self.assertEqual(catalog.selected_codes([{"code":"M701"},{"code":"M702"}],reply),["M701"])
        for text in ('{"picks":[{"index":"1","confidence":1}]}','{"picks":[{"code":"M704"}]}','{}'):
            with self.assertRaises(ValueError):
                catalog.selected_codes([],text)
        with patch("catalog.model"),patch("models.ask",return_value=reply) as ask:
            result=self.post("questions/suggest?use_model=true",dict(self.q,stem="如何合并同类项？"))
            self.assertEqual(result["codes"],[result["points"][0]["code"]])
            self.assertNotIn("M702",ask.call_args.args[2])
            self.assertNotIn(self.q["solution"],ask.call_args.args[2])

    def test_textbook_proposals_require_review(self):
        text="等式变形是代入验证的基础。"
        good=dict(source=1,target=2,relation="prerequisite",evidence=text)
        reply=json.dumps({"items":[good,dict(good,target=30),dict(good,evidence="不存在的引文")]})
        before=catalog.graph()["edges"]
        with patch("catalog.model"),patch("models.ask",return_value=reply):
            items=self.post("extract-edges",dict(subject="数学",text=text))["items"]
        self.assertEqual(items,[dict(good,source="K01",target="K04")])
        self.assertEqual(catalog.graph()["edges"],before)
        self.post("edges/save",items[0])
        self.assertEqual(len(catalog.graph()["edges"]),len(before)+1)


if __name__=="__main__":
    unittest.main(verbosity=2)
