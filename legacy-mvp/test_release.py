"""Cross-module regression suite, isolated from the desktop database."""
import os,tempfile,unittest,json,asyncio
from unittest.mock import patch
from pathlib import Path
from PIL import Image
from models import read_deltas
from fastapi.testclient import TestClient
from concurrent.futures import ThreadPoolExecutor

if not os.getenv("STARPLUS_TEST_POSTGRES"):
    os.environ.pop("STARPLUS_DATABASE_URL",None)
else:
    assert "127.0.0.1" in os.environ["STARPLUS_DATABASE_URL"]
tmp=tempfile.TemporaryDirectory()
os.environ["STARPLUS_TEST_SQLITE"]="1"
os.environ["STARPLUS_DATA"]=tmp.name
for name in ("REDIS_URL","STARPLUS_S3_BUCKET","STARPLUS_PUBLIC"):
    os.environ.pop(name,None)
import server,media,catalog,sessions,identity,retrieval
from store import db,DATA

def client():
    return TestClient(server.app,headers={"x-starplus":"1"})

def events(res):
    assert res.status_code==200,res.text
    result={}
    for line in res.text.splitlines():
        if line.startswith("event: "):
            name=line[7:]
        if line.startswith("data: "):
            result[name]=json.loads(line[6:])
    return result

def member(name):
    c=client()
    r=c.post("/api/account/register",json=dict(username=name,password="private-test-22",grade=8))
    assert r.status_code==200,r.text
    return c

A="/api/admin/"
S="/api/v2/solve/stream"
admin=client()
admin.headers["X-Admin"]=(DATA/"admin.key").read_text()
photo=media.data_uri(media.jpeg(Image.new("RGB",(120,100),"white")))


class Release(unittest.TestCase):
    def test_no_practice_submission(self):
        from tutoring import Turn
        from pydantic import ValidationError
        self.assertEqual(Turn().action,"solve")
        for action in ("init","hint","step"):
            with self.assertRaises(ValidationError):
                Turn(action=action)
    def test_provider_sse(self):
        def chunk(**delta):
            return b"data: "+json.dumps({"choices":[{"delta":delta}]}).encode()
        self.assertEqual(read_deltas([chunk(reasoning_content="private"),chunk(content="一道"),chunk(content="题"),b"data: [DONE]"]), "一道题")
        with self.assertRaises(ValueError):
            read_deltas([chunk(content="unfinished")])

    def test_isolation(self):
        first,second=member("隔离甲"),member("隔离乙")
        one=dict(stem="5x=10",subject="数学",grade=7)
        first.post("/api/book/save",json=one).raise_for_status()
        self.assertEqual(len(first.get("/api/book").json()["items"]),1)
        self.assertEqual(second.get("/api/book").json()["items"],[])
        self.assertEqual(second.get(A+"state").status_code,401)
        asset=first.post("/api/v2/assets",json={"image":photo}).json()["asset_id"]
        self.assertEqual(first.get("/api/assets/"+asset).status_code,200)
        self.assertEqual(second.get("/api/assets/"+asset).status_code,404)
        self.assertEqual(second.post(S,json=dict(one,asset_id=asset)).status_code,404)
        res=events(first.post(S,json=one))
        sid=res["solve_started"]["solve_id"]
        self.assertEqual(second.get("/api/v2/solves/"+sid).status_code,404)
        first.post("/api/v2/solves/"+sid+"/feedback",json={"category":"公式疑问"}).raise_for_status()
        item=admin.get(A+"feedback").json()[0]
        self.assertEqual(item["category"],"公式疑问")
        admin.post(A+"feedback/"+item["id"],json={}).raise_for_status()
        uid=first.get("/api/me").json()["user"]["id"]
        admin.post(A+"students/"+uid,json={"enabled":False}).raise_for_status()
        self.assertEqual(first.get("/api/book").status_code,401)
        with patch("identity.PUBLIC",True):
            self.assertEqual(client().get("/api/book").status_code,401)
        with db(True) as c:
            c.execute("UPDATE sp_media SET expires=1 WHERE id=?",(asset,))
        sessions.expire()
        with db() as c:
            self.assertFalse(c.execute("SELECT 1 FROM sp_media WHERE id=?",(asset,)).fetchone())

    def test_idempotent(self):
        c=member("重试")
        body=dict(stem="3(x-2)=12",subject="数学",grade=7,request_id="retry")
        r=events(c.post(S,json=body))
        self.assertEqual(r["solve_done"]["status"],"solved",r)
        self.assertEqual(r["verification_done"]["result"],"passed")
        sid=r["solve_done"]["solve_id"]
        self.assertEqual(events(c.post(S,json=body)),r)
        self.assertEqual(c.post(S,json=dict(body,stem="2x=7")).status_code,409)
        self.assertEqual(c.post("/api/finish",json=dict(body,solve_id=sid)).status_code,404)
        self.assertEqual(c.get("/api/book").json()["stats"],dict(total=0,independent=0))

    def test_all_subjects(self):
        c=member("学科")
        with db() as conn:
            subjects={row["subject"]:json.loads(row["live"]) for row in conn.execute("SELECT subject,live FROM questions WHERE live IS NOT NULL")}
        self.assertEqual(set(subjects),set(catalog.SUBJECTS))
        for key,q in subjects.items():
            body=dict(stem=q["stem"],subject=key,grade=q["grade"],question_id=q["id"])
            r=events(c.post(S,json=body))
            self.assertTrue(r.get("exam_points_ready"),(key,r))
            self.assertEqual(r["solve_done"]["status"],"solved",(key,r))

    def test_routes(self):
        c=member("图文")
        mids=[]
        for name in ["vision","coach","diagram"]:
            r=admin.post(A+"models/0",json=dict(name=name,model=name,url="https://example.com/v1"))
            mids.append(r.json()["id"])
        admin.post(A+"assign",json=dict(zip(["vision","coach","diagram"],mids))).raise_for_status()
        for role in ("diagram","vision"):
            path=A+"prompt/"+role+"/"
            draft=admin.post(path+"improve",json={"text":"检查标注"}).raise_for_status().json()["text"]
            with patch("server.ask",return_value="对比完成") as calls:
                admin.post(path+"compare",json=dict(text=draft,image=photo)).raise_for_status()
                self.assertEqual(calls.call_count,2)
                self.assertEqual(calls.call_args.args[0].model,role)
                self.assertEqual(calls.call_args.args[2][0]["type"],"image_url")
                self.assertNotEqual(calls.call_args_list[0].args[1],calls.call_args_list[1].args[1])
        payload=dict(image=photo,vision_id=mids[0],model_id=mids[2],action="solve")
        def vision(*args):
            return json.dumps(dict(stem="如图，角 A 多大？",subject="数学",grade=8,has_diagram=True,boxes=[[0,0,.75,.8]]))
        with patch("media.ask",side_effect=vision),patch("tutoring.ask",return_value='{"idea":"标记相等的角。","steps":["根据图示求出角度。"],"answer":"30°","pitfalls":["注意标记。"]}') as ai:
            r=events(c.post(S,json=payload))
            self.assertEqual(r["solve_done"]["status"],"solved",r)
            self.assertEqual(len(r["diagram_ready"]["cropped_diagrams"]),1,r)
            self.assertEqual(ai.call_args.args[0].model,"diagram")
            self.assertIsInstance(ai.call_args.args[2],list)
            c.post(S,json=dict(stem="如图，角 B 多大？",has_diagram=True,intent="edit",action="solve",parent_solve_id=r["solve_done"]["solve_id"],model_id=mids[2])).raise_for_status()
            self.assertEqual(ai.call_count,2)
        with patch("tutoring.ask",return_value='{"idea":"比较两组条件。","steps":["温度发生改变。"],"answer":"温度不同。","pitfalls":["检查单位。"]}') as ai:
            r=events(c.post(S,json=dict(stem="解释一个实验现象。",action="solve",subject="物理",grade=8,model_id=mids[1])))
            self.assertEqual(ai.call_args.args[0].model,"coach")
            self.assertIsInstance(ai.call_args.args[2],str)
        with patch("retrieval.search",side_effect=TimeoutError):
            r=events(c.post(S,json=dict(stem="2x+1=7",subject="数学",action="solve")))
            self.assertEqual(r["llm_chunk"]["status"],"solved")
            self.assertIn("warning",r)

if __name__=="__main__":
    unittest.main(verbosity=2)
