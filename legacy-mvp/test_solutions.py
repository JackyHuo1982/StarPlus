"""Direct photo solutions, using a private temporary database and simulated models."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from fastapi.testclient import TestClient

temp=tempfile.TemporaryDirectory()
for key in list(os.environ):
    if key.startswith("STARPLUS_") or key=="REDIS_URL":
        del os.environ[key]
os.environ["STARPLUS_TEST_SQLITE"]="1"
os.environ["STARPLUS_DATA"]=temp.name
import server, media, retrieval, sessions
from store import DATA, db

client=TestClient(server.app,headers={"X-StarPlus":"1","X-Admin":(DATA/"admin.key").read_text()})
url="/api/v2/solve/stream"
image=media.data_uri(media.jpeg(Image.new("RGB",(96,90),"white")))


def frames(body):
    response=client.post(url,json=body)
    response.raise_for_status()
    result=[]
    for line in response.text.splitlines():
        if line.startswith("event: "):
            key=line[7:]
        if line.startswith("data: "):
            result.append((key,json.loads(line[6:])))
    return result


def reply(answer="4",**extra):
    return json.dumps(dict(idea="利用等式的性质求解。",steps=["等号两侧同除以 4。","把结果代入原式检验。"],
                           answer=answer,pitfalls=["两边必须同时除以同一个数。"],**extra),ensure_ascii=False)


class Direct(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.roles={}
        for k in ("vision","coach","diagram","embedding"):
            cfg=dict(name=k,model=k,url="http://127.0.0.1:1/v1")
            cls.roles[k]=client.post("/api/admin/models/0",json=cfg).raise_for_status().json()["id"]
        client.post("/api/admin/assign",json=cls.roles).raise_for_status()

    def setUp(self):
        self.calls=[]
        from test_support import fixture_vectors
        fixture_vectors.clear()
        def vector(texts,cfg,query=False):
            self.assertEqual(cfg.model,"embedding")
            self.calls.append(texts)
            return [retrieval._local_vector(t) for t in texts]
        stub=patch("retrieval._embeddings",side_effect=vector)
        stub.start()
        self.addCleanup(stub.stop)

    def test_photo_direct_routes(self):
        for diagram in (True,False):
            stem="如图，正方形边长为 9，求面积。" if diagram else "一个正方形的边长是 9，求它的面积。"
            perception=json.dumps(dict(stem=stem,grade=7,subject="数学",has_diagram=diagram))
            solution=json.dumps(dict(idea="正方形的面积等于边长的平方。",steps=["边长为 9。","9 × 9 = 81。"],
                                     answer="81",pitfalls=["不要误求周长。"],candidate="secret-internal"))
            body=dict(image=image,vision_id=self.roles["vision"],model_id=self.roles["coach"],
                      diagram_id=self.roles["diagram"],embedding_id=self.roles["embedding"],
                      request_id="picture-"+str(diagram))
            with patch("media.ask",return_value=perception) as see,patch("tutoring.ask",return_value=solution) as solve:
                events=frames(body)
                self.assertEqual(frames(body),events)
                self.assertEqual(see.call_count,1)
                self.assertEqual(solve.call_count,1)
                cfg,prompt,payload=solve.call_args.args
                self.assertEqual(cfg.model,"diagram" if diagram else "coach")
                self.assertEqual(isinstance(payload,list),diagram)
                self.assertNotIn("禁止透露答案",prompt)
                self.assertIn("最终答案",prompt)
            self.assertEqual(dict(events)["solve_done"]["status"],"solved")
            public=dict(events)["llm_chunk"]["solution"]
            self.assertEqual(set(public),{"idea","steps","answer","pitfalls"})
            self.assertEqual(public["answer"],"81")
            self.assertNotIn("secret-internal",str(events))
            self.assertEqual([p["section"] for k,p in events if k=="llm_chunk" and "delta" in p],
                             ["idea","steps","steps","answer","pitfalls"])
            self.assertTrue(any(stem in batch[0] for batch in self.calls))
        with db() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM sp_attempts").fetchone()[0],0)

    def test_recover_rendering(self):
        from solution import repair_math,parse_solution
        self.assertEqual(repair_math("B. \frac{1}{2}"),r"B. $\frac{1}{2}$")
        self.assertEqual(repair_math("$\triangle ABC$，$53^{\text{o}}$"),r"$\triangle ABC$，$53^{\circ}$")
        self.assertEqual(repair_math("one\nunit two"),"one\nunit two")
        self.assertEqual(repair_math(r"$\frac{a}{b}$"),r"$\frac{a}{b}$")
        self.assertEqual(repair_math(r"（1）A\n（2）B"),"（1）A\n（2）B")
        self.assertEqual(parse_solution(reply(63))["answer"],"63")
        self.assertEqual(parse_solution(r'{"idea":"用 $\sqrt{9}$","steps":["开方"],"answer":3,"pitfalls":["正根"]}')["idea"],r"用 $\sqrt{9}$")
        with self.assertRaises(ValueError):
            parse_solution(reply(True))
        with self.assertRaises(ValueError):
            parse_solution(reply(63)[:-2])

    def test_multiple_strong_points(self):
        from tutoring import Turn
        import catalog
        with db() as c:
            published=catalog.points(c)
            allowed=[published[k] for k in ("M701","M702","M703")]
        hits=dict(source="haystack-pgvector-embedding",questions=[],points=[
            dict(p,vector_score=score,lexical_score=.16) for p,score in zip(
                [published["BIO701"],*allowed],[.99,.93,.81,.22])])
        with patch("retrieval.search",return_value=hits):
            points,_=sessions.find(Turn(stem="例题"),None,"")
        self.assertEqual([p["code"] for p in points],[p["code"] for p in allowed[:2]])

    def test_retry_only_interrupted_response(self):
        import models
        with self.assertRaises(models.ModelInterrupted):
            models.read_deltas([b'data: {"choices":[{"finish_reason":"length"}]}'])
        with patch("tutoring.ask",side_effect=[models.ModelInterrupted("中断"),reply("B")]) as ask:
            events=dict(frames(dict(stem="这是哪一种气体？",subject="化学",grade=9,model_id=self.roles["coach"])))
        self.assertEqual(ask.call_count,2)
        self.assertIn("精简重试",ask.call_args.args[1])
        self.assertEqual(events["llm_chunk"]["solution"]["answer"],"B")

    def test_original_only_crop_is_independent(self):
        photo=dict(stem="如图，下列物质属于哪一类？",subject="化学",grade=10,has_diagram=True,
                   boxes=[[.05,.05,.95,.95]])
        with patch("media.ask",return_value=json.dumps(photo)),patch("tutoring.ask",return_value=reply("B")) as ask:
            events=dict(frames(dict(image=image,vision_id=self.roles["vision"],model_id=self.roles["coach"],
                                    diagram_id=self.roles["diagram"])))
        self.assertEqual(ask.call_count,1)
        payload=ask.call_args.args[2]
        self.assertEqual([p["type"] for p in payload],["image_url","text"])
        self.assertTrue(payload[0]["image_url"]["url"].startswith("data:image/jpeg;"))
        self.assertIn("识别草稿",payload[1]["text"])
        self.assertIn(photo["stem"],payload[1]["text"])
        self.assertFalse(events["perception_done"]["cropped_diagrams"])
        crop=client.get(events["diagram_ready"]["cropped_diagrams"][0]).raise_for_status()
        self.assertTrue(crop.content.startswith(b"\x89PNG"))
        self.assertEqual(events["solve_done"]["modality"],"multimodal")

    def test_optional_box_and_partial(self):
        self.assertEqual(media.content_concerns(["图形坐标为归一化范围，未提供像素尺寸。"]),[])
        self.assertTrue(media.content_concerns(["归一化坐标轴的刻度模糊"]))
        self.assertFalse(media.incomplete_tail("(1)求证 (2)从条件①、条件②中选择一个，①平行，②垂直",[]))
        self.assertFalse(media.incomplete_tail("(1)求证 (2)从条件①、条件②中选择一个",["第一问条件缺失"]))
        photo=dict(stem="如图 (1) 求证平行 (2) 再从条件①、条件②中选择一个",has_diagram=True,
                   uncertain=["图片底部截断，缺少条件①、条件②的内容"],boxes=[[100,100,800,900]])
        with patch("media.ask",return_value=json.dumps(photo)),patch("tutoring.ask",return_value=reply("已证")):
            events=dict(frames(dict(image=image,vision_id=self.roles["vision"],model_id=self.roles["coach"],
                                    diagram_id=self.roles["diagram"])))
        self.assertFalse(events["perception_done"]["cropped_diagrams"])
        self.assertTrue(events["diagram_ready"]["cropped_diagrams"])
        self.assertTrue(events["llm_chunk"]["partial"])
        self.assertIn("缺少备选条件",events["llm_chunk"]["solution"]["answer"])

    def test_recover_sibling_question(self):
        intro="读图完成下面小题。\n3. 选择正确的描述。"
        with patch("media.ask",side_effect=[json.dumps(dict(stem=intro)),json.dumps(dict(stem=intro+"\n4. 风向如何？"))]),\
             patch("tutoring.ask",return_value=reply("3.A，4.B")):
            events=dict(frames(dict(image=image,vision_id=self.roles["vision"],model_id=self.roles["coach"],
                                    diagram_id=self.roles["diagram"])))
        self.assertIn("4. 风向",events["perception_done"]["stem"])
        self.assertEqual(events["solve_done"]["modality"],"multimodal")

    def test_validate_visible_answer_and_correct(self):
        with patch("tutoring.ask",side_effect=[reply("x=7",candidate="4"),reply("x=4")]) as ask:
            events=frames(dict(stem="4x=16",action="solve",model_id=self.roles["coach"]))
            self.assertEqual(ask.call_count,2)
        self.assertNotIn("x=7",str(events))
        self.assertEqual(dict(events)["llm_chunk"]["solution"]["answer"],"x=4")
        self.assertEqual(dict(events)["verify_done"]["result"],"passed")
        self.assertTrue(dict(events)["verify_done"]["corrected"])

    def test_recognized_grade_label(self):
        stem="七年级数学 解方程： $5(x-3)=2x+6$。"
        result=dict(frames(dict(stem=stem)))
        self.assertEqual(result["llm_chunk"]["stem"],stem)
        self.assertEqual(result["llm_chunk"]["solution"]["answer"],"x=7")
        self.assertEqual(result["verify_done"]["result"],"passed")
        self.assertTrue(result["exam_points_ready"])

    def test_failure_no_fake_answer(self):
        with patch("sessions.lesson",side_effect=TimeoutError):
            events=dict(frames(dict(stem="未录入的物理题",subject="物理")))
        self.assertEqual(events["solve_done"]["status"],"unavailable")
        self.assertNotIn("solution",events["llm_chunk"])
        with patch("media.ask",return_value=json.dumps(dict(stem="题面缺少选项",uncertain=["选项不清"]))),patch("tutoring.ask") as solve:
            result=dict(frames(dict(image=image,vision_id=self.roles["vision"],model_id=self.roles["coach"])))
            self.assertEqual(result["solve_done"]["status"],"needs_confirmation")
            solve.assert_not_called()
        self.assertFalse(self.calls)

    def test_fixture_embedding_scope_and_cache(self):
        for allowed in (False,99999):
            self.assertEqual(retrieval.search("示例查询","数学",7,allow_external=allowed)["source"],"lexical")
        self.assertFalse(self.calls)
        for query in ("示例查询","另一条私有题干"):
            output=retrieval.search(query,"数学",7,allow_external=self.roles["embedding"])
            self.assertEqual(output["source"],"sqlite-embedding")
        self.assertEqual(self.calls[-1],["另一条私有题干"])
        with patch("retrieval._embeddings",side_effect=TimeoutError):
            self.assertEqual(retrieval.search("去括号","数学",7,allow_external=True)["source"],"lexical")

    def test_compatible_embedding_url(self):
        base="https://cn-beijing.maas.qianwenaiapi.com"
        for url in (base+"/api/v1",base+"/compatible-mode/v1",base+"/compatible-mode/v1/embeddings"):
            self.assertEqual(retrieval.embedding_endpoint(url),base+"/compatible-mode/v1/embeddings")
        self.assertEqual(retrieval.embedding_endpoint("https://example.com/api/v1"),
                         "https://example.com/api/v1/embeddings")

    def test_all_published(self):
        with db() as c:
            items=[json.loads(r[0]) for r in c.execute("SELECT live FROM questions WHERE live IS NOT NULL")]
        self.assertGreater(len(items),0)
        for q in items:
            with self.subTest(stem=q["stem"]):
                result=dict(frames({key:q[key] for key in ("stem","subject","grade")}))
                self.assertEqual(result["solve_done"]["status"],"solved",result)
                answer=result["llm_chunk"]["solution"]
                self.assertTrue(all(answer[k] for k in ("idea","steps","answer","pitfalls")))


if __name__=="__main__":
    unittest.main(verbosity=2)
