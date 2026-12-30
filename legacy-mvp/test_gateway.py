"""Real HTTP/SSE test with a controllable loopback model, isolated data and no external requests."""
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
from PIL import Image
import uvicorn

tmp=tempfile.TemporaryDirectory()
for name in list(os.environ):
    if name.startswith("STARPLUS_") or name=="REDIS_URL":
        del os.environ[name]
os.environ["STARPLUS_TEST_SQLITE"]="1"
os.environ["STARPLUS_DATA"]=tmp.name
import media,server

S="/api/v2/solve/stream"
A="/api/admin/"
seen=[]
proceed=threading.Event()
photo=media.data_uri(media.jpeg(Image.new("RGB",(160,130),"white")))


class Provider(BaseHTTPRequestHandler):
    setting="text"

    def log_message(self,*args):
        pass

    def do_POST(self):
        req=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        seen.append(req)
        role=req["model"]
        if role=="vision":
            if self.setting=="unsupported" and "response_format" in req:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(b"response_format not supported")
                return
            obj=dict(stem_md="请观察实验的两个步骤。",grade=8,subject="物理",question_type="实验题",
                     has_diagram=False,boxes=[],uncertain=[])
            if self.setting in ("image","unclear"):
                obj.update(has_diagram=True,boxes=[[.15,.20,.93,.99]])
            if self.setting=="table":
                obj.update(stem_md="请比较下表两组实验数据。")
            if self.setting=="box":
                obj.update(boxes=[[.15,.20,.93,.99]])
            if self.setting=="unclear":
                obj["uncertain"]=["请核对示数"]
        elif role=="judge":
            obj={"a":1,"b":4,"reason":"鼓励自己核对变量"}
        elif self.setting in ("stream","abort"):
            self.send_response(200)
            self.send_header("Content-Type","text/event-stream")
            self.end_headers()
            def part(**delta):
                data={"choices":[{"delta":delta}]}
                self.wfile.write(b"data: "+json.dumps(data,ensure_ascii=False).encode()+b"\n\n")
                self.wfile.flush()
            part(reasoning_content="private draft")
            part(content='{"idea":"先比较实验条件。",')
            if self.setting=="abort":
                return
            if not proceed.wait(5):
                return
            part(content='"steps":["记录第一组的温度。","对比第二组的温度。"],"answer":"两组温度相同。","pitfalls":["检查单位。"]}')
            self.wfile.write(b"data: [DONE]\n\n")
            return
        elif self.setting=="math":
            value="2" if len(seen)==1 else "3"
            obj=dict(idea="两边同除以2。",steps=["方程两边同时除以2。"],answer="x="+value,pitfalls=["系数非零。"])
        else:
            obj=dict(idea="比较两组实验。",steps=["对比两组实验条件。"],answer="两组条件不同。",pitfalls=["注意变量。"])
        body=json.dumps({"choices":[{"message":{"content":json.dumps(obj,ensure_ascii=False)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.end_headers()
        self.wfile.write(body)


class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.provider=ThreadingHTTPServer(("127.0.0.1",0),Provider)
        threading.Thread(target=cls.provider.serve_forever,daemon=True).start()
        cls.api=uvicorn.Server(uvicorn.Config(server.app,host="127.0.0.1",port=0,log_level="error"))
        cls.thread=threading.Thread(target=cls.api.run,daemon=True)
        cls.thread.start()
        for _ in range(150):
            if cls.api.started:break
            time.sleep(.04)
        port=cls.api.servers[0].sockets[0].getsockname()[1]
        cls.http=httpx.Client(base_url=f"http://127.0.0.1:{port}",trust_env=False,timeout=15,
                              headers={"X-StarPlus":"1","X-Admin":Path(tmp.name,"admin.key").read_text().strip()})
        cls.roles={}
        for key in ("vision","coach","diagram","judge"):
            cfg=dict(name=key,url=f"http://127.0.0.1:{cls.provider.server_port}/v1",model=key,temperature=.8)
            cls.roles[key]=cls.http.post(A+"models/0",json=cfg).raise_for_status().json()["id"]
        cls.http.post(A+"assign",json=cls.roles).raise_for_status()

    @classmethod
    def tearDownClass(cls):
        cls.http.close()
        cls.api.should_exit=True
        cls.thread.join(5)
        cls.provider.shutdown()
        cls.provider.server_close()

    def setUp(self):
        seen.clear()
        proceed.clear()
        Provider.setting="text"

    def collect(self,body,wait=False):
        events={}
        with self.http.stream("POST",S,json=body) as res:
            res.raise_for_status()
            for line in res.iter_lines():
                self.assertNotIn("private draft",line)
                self.assertNotIn("candidate",line)
                if line.startswith("event: "):
                    key=line[7:]
                if line.startswith("data: "):
                    obj=json.loads(line[6:])
                    events[key]=obj
                    if wait and key=="llm_chunk" and obj.get("delta") and not proceed.is_set():
                        self.assertEqual(obj["delta"],"先比较实验条件。")
                        proceed.set()
        return events

    def upload(self,mode,allow=True):
        Provider.setting=mode
        return self.collect(dict(image=photo,vision_id=self.roles["vision"],model_id=self.roles["coach"],
                                 diagram_id=self.roles["diagram"],allow_tutor_image=allow,action="solve"))

    def test_queue(self):
        Provider.setting="stream"
        r=self.collect(dict(stem="比较两组实验。",subject="物理",model_id=self.roles["coach"]),True)
        self.assertTrue(proceed.is_set())
        self.assertEqual(r["llm_chunk"]["solution"]["pitfalls"],["检查单位。"])
        self.assertIn("exam_points_ready",r)
        self.assertEqual(r["solve_done"]["status"],"solved")

    def test_incomplete(self):
        Provider.setting="abort"
        r=self.collect(dict(stem="观察两组实验。",subject="物理",model_id=self.roles["coach"]))
        self.assertIn("llm_reset",r)
        self.assertEqual(r["solve_done"]["status"],"unavailable")
        self.assertNotIn("solution",r["llm_chunk"])
        self.assertNotIn("先比较实验条件",r["llm_chunk"]["message"])

    def test_modes(self):
        r=self.upload("text")
        self.assertEqual([s["model"] for s in seen],["vision","coach"])
        self.assertEqual(seen[0]["temperature"],0)
        self.assertTrue(seen[0]["response_format"]["json_schema"]["strict"])
        self.assertIsInstance(seen[1]["messages"][1]["content"],str)
        self.assertEqual(r["perception_done"]["grade"],8)
        seen.clear()
        r=self.upload("image")
        self.assertEqual([s["model"] for s in seen],["vision","diagram"])
        self.assertEqual(r["solve_done"]["model_used"],"diagram")
        self.assertEqual(r["solve_done"]["modality"],"multimodal")
        crop=self.http.get(r["diagram_ready"]["cropped_diagrams"][0]).raise_for_status()
        self.assertEqual(crop.headers["content-type"],"image/png")
        self.assertTrue(crop.content.startswith(b"\x89PNG"))
        seen.clear()
        self.upload("image",False)
        self.assertEqual([s["model"] for s in seen],["vision","diagram"])
        seen.clear()
        r=self.upload("unclear")
        self.assertIn("needs_confirmation",r)
        self.assertEqual(len(seen),1)
        seen.clear()
        r=self.upload("unsupported")
        self.assertEqual([s["model"] for s in seen],["vision","vision","coach"])
        self.assertNotIn("response_format",seen[1])

    def test_implicit_diagrams(self):
        for mode in ("table","box"):
            seen.clear()
            r=self.upload(mode)
            self.assertTrue(r["perception_done"]["has_diagram"])
            self.assertEqual([s["model"] for s in seen],["vision","diagram"])

    def test_math(self):
        Provider.setting="math"
        r=self.collect(dict(stem="2x=6",subject="数学",action="solve",model_id=self.roles["coach"]))
        self.assertEqual(len(seen),2)
        self.assertTrue(r["verify_done"]["corrected"])
        self.assertEqual(r["llm_chunk"]["solution"]["answer"],"x=3")

    def test_assess(self):
        result=self.http.post(A+"prompt/coach/assess",json=dict(text="引导思考",sample="实验分组？",
                               judge_id=self.roles["judge"])).raise_for_status().json()
        self.assertEqual((result["before_score"],result["after_score"]),(1,4))
        self.assertEqual([r["model"] for r in seen],["coach","coach","judge"])

    def test_rule_versions(self):
        path=A+"rules/实验题/"
        self.http.post(path+"save",json={"text":"请检查独立变量。"}).raise_for_status()
        role=self.http.get(A+"state").json()["roles"]["rule:实验题"]
        self.assertNotEqual(role["body"],role["draft"])
        self.http.post(path+"publish",json={"text":role["draft"]}).raise_for_status()
        self.upload("text")
        self.assertIn(role["draft"],seen[-1]["messages"][0]["content"])
        self.http.post(A+"restore/"+str(role["active"]),json={}).raise_for_status()
        self.assertEqual(self.http.get(A+"state").json()["roles"]["rule:实验题"]["body"],role["body"])

    def test_benchmark(self):
        import evaluation
        sample=dict(approved=True,stem="求一加一",subject="数学",school_stage="primary",question_type="计算题",
                    idea="按加法计算",steps=["把两个一相加得到二"],answer="2",pitfalls=["注意运算符号"])
        with self.assertRaisesRegex(ValueError,"重复"):
            evaluation.evaluate_candidates("solve",[sample],[sample],"原版","草稿",None)

if __name__=="__main__":
    unittest.main(verbosity=2)
