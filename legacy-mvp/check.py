"""Isolated regression checks. Does not send requests to external models."""
from tempfile import TemporaryDirectory
import os
from unittest.mock import patch
import json
import sqlite3
import unittest
from fastapi.testclient import TestClient

tmp = TemporaryDirectory()
for name in ("STARPLUS_DATABASE_URL","REDIS_URL","STARPLUS_S3_BUCKET","STARPLUS_PUBLIC"):
    os.environ.pop(name,None)
os.environ["STARPLUS_TEST_SQLITE"]="1"
os.environ["STARPLUS_DATA"] = tmp.name
from server import app
from store import db, model, DATA, initialize
from algebra import guide, equation, practice
from vault import transform

client = TestClient(app, headers={"x-starplus":"1"})
admin = TestClient(app, headers={"x-starplus":"1","x-admin":(DATA/"admin.key").read_text()})
A = "/api/admin/"


class Checks(unittest.TestCase):
    def test_math(self):
        for s, x in [("3(x−2)=12","6"),("3-x=9","-6"),("x/3+1=0","-3"),("-2x=1","-1/2"),
                     ("5x-3=2x+9","4"),("0.2x=2","10"), ("2(3x+1)=14","2")]:
            self.assertEqual(guide(s,attempt=x)["status"],"done")
            self.assertNotEqual(equation(s)[1],equation(practice(s))[1])
        self.assertEqual(guide("3(x-2)=12",attempt="3x-2=12")["status"],"retry")
        self.assertEqual(guide("3(x-2)=12",attempt="x-2=4")["status"],"progress")
        for bad in ("x=x","x*x=2","2/x=1","x/0=2","x=3=5","x=1 2","x=__","3(x-1=2","1",""):
            with self.assertRaises(ValueError):
                equation(bad)

    def test_private(self):
        self.assertEqual(client.get(A+"state").status_code,401)
        self.assertEqual(client.get("/data/admin.key").status_code,404)
        self.assertEqual(client.post("/api/book/save",json={"stem":"x=1"},headers={"origin":"https://other.test"}).status_code,403)

    def test_model(self):
        private="fake-regression-only"
        item=dict(model="sample",name="test",url="https://example.com/v1",key=private)
        mid=admin.post(A+"models/0",json=item).json()["id"]
        path=A+f"models/{mid}"
        self.assertNotIn(private,admin.get(A+"state").text)
        with db() as c:
            self.assertNotIn(private,c.execute("SELECT config FROM models WHERE id=?",(mid,)).fetchone()[0])
            self.assertEqual(model(c,mid).key,private)
        self.assertNotIn(private,(DATA/"starplus.db").read_bytes().decode(errors="ignore"))
        self.assertEqual(admin.post(path,json=dict(item,url="https://other.test",key="")).status_code,400)
        self.assertEqual(admin.post(path,json=dict(item,key="",name="updated")).status_code,200)
        self.assertTrue(admin.post(A+"assign",json={"vision":mid,"coach":mid}).is_success)
        self.assertEqual(admin.delete(path).status_code,400)
        import media
        from PIL import Image
        photo=media.data_uri(media.jpeg(Image.new("RGB",(40,40),"white")))
        with patch("media.ask",return_value='{"stem":"2x=6"}'):
            self.assertEqual(client.post("/api/read",json={"model_id":mid,"image":photo}).json()["stem"],"2x=6")
        with patch("models.ask",return_value="请检查减号。"):
            q=admin.post(A+"prompt/coach/compare",json={"text":"只给提示","sample":"2x=6"})
            self.assertEqual(q.json()["after"],"请检查减号。")
        with patch("tutoring.ask",return_value="答案 x=3"):
            stream=client.post("/api/v2/solve/stream",json={"stem":"2x=6","model_id":mid}).text
            # A malformed provider reply must not replace the verified local solution.
            replies=[json.loads(line[6:]) for line in stream.splitlines() if line.startswith("data: {")]
            result=next(r for r in replies if "solution" in r)
            self.assertEqual(result["source"],"本地求解")
            self.assertEqual(result["solution"]["answer"],"x=3")
            self.assertEqual(replies[-1]["status"],"solved")
            self.assertNotIn("答案 x=3",stream)
        self.assertTrue(admin.post(A+"assign",json={"vision":None,"coach":None}).is_success)
        self.assertTrue(admin.delete(path).is_success)

    def test_point(self):
        data=dict(code="A01",topic="去括号",name="new",tip="A",pitfall="C")
        def visible():
            # Exercise publication with a new stem. The seeded 3(x-2)=12
            # already has three reviewed labels, the online display limit.
            raw=client.post("/api/v2/solve/stream",json={"stem":"3(x-17)=36"}).text
            return next(json.loads(line[6:]) for line in raw.splitlines() if line.startswith("data: ["))
        for action,label,expected in [("draft","v1",None),("publish","v1","v1"),("draft","v2","v1"),("publish","v2","v2")]:
            self.assertTrue(admin.post(A+"point/"+action,json=dict(data,name=label)).is_success)
            self.assertEqual(next((p["name"] for p in visible() if p["code"]=="A01"),None),expected)
        self.assertFalse(admin.post(A+"point/disable",json=data).is_success)
        with self.assertRaises(sqlite3.IntegrityError):
            with db(True) as c:
                c.execute("UPDATE points SET live=NULL WHERE code='A01'")
        initialize()
        self.assertEqual(next(p["name"] for p in visible() if p["code"]=="A01"),"v2")

    def test_prompt(self):
        def active():
            return admin.get(A+"state").json()["roles"]["coach"]
        old=active()
        for action in ["save","publish"]:
            self.assertTrue(admin.post(A+"prompt/coach/"+action,json={"text":"changed"}).is_success)
            self.assertEqual(active()["body"],old["body"] if action=="save" else "changed")
        admin.post(A+"restore/"+str(old["active"]),json={})
        self.assertEqual(active()["body"],old["body"])

    def test_review(self):
        body={"stem":"3x=9"}
        client.post("/api/book/save",json=body)
        self.assertTrue(client.get("/api/book").json()["items"][0]["ready"])
        client.post("/api/finish",json=dict(body,attempt="3",assisted=False,retry=False))
        self.assertFalse(client.get("/api/book").json()["items"][0]["ready"])
        client.post("/api/book/remove",json=body)
        self.assertFalse(client.get("/api/book").json()["items"])


if __name__=="__main__":
    unittest.main(verbosity=2)
