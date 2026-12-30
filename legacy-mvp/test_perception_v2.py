"""Isolated contract checks for perception, prompts, streaming and alternatives."""
import asyncio
from contextlib import nullcontext
import json
import os
import threading
import unittest
from unittest.mock import patch

os.environ.update(STARPLUS_TEST_SQLITE="1",STARPLUS_DATABASE_URL="",STARPLUS_PUBLIC="0",REDIS_URL="")
from PIL import Image
import cancellation
import media
import models
import solution
import tutoring as t


def result(idea="作辅助线，利用三角形全等。",steps=None,answer="已证明"):
    return {"idea":idea,"steps":steps or ["利用两边及夹角相等。","由对应角相等得证。"],
            "answer":answer,"pitfalls":["注意区分已知与待证。"]}


def direct(b,replies,deltas):
    def provider(cfg,prompt,payload,stream,on_delta):
        reply=replies.pop(0)
        if isinstance(reply,Exception):
            on_delta('{"idea":"将撤回。","steps":["未完成')
            raise reply
        raw=json.dumps(reply,ensure_ascii=False)
        for pos in range(0,len(raw),3):
            on_delta(raw[pos:pos+3])
        return raw
    with (patch("tutoring.db",return_value=nullcontext(None)),
          patch("tutoring.setting",return_value={"model_id":1,"body":"解题"}),
          patch("tutoring.model",return_value=models.Model(name="测试",url="https://example.org",model="test")),
          patch("tutoring.ask",side_effect=provider) as calls):
        return t._direct(b,"test",None,"",deltas.append),calls


class Perception(unittest.TestCase):
    def read(self,uid,year,p):
        photo=media.Photo(model_id=2,image=media.data_uri(media.jpeg(Image.new("RGB",(64,64),"white"))),
                          subject="历史",grade=year)
        with (patch("media.throttle"),patch("media.db",return_value=nullcontext(None)),
              patch("media.setting",return_value={"model_id":2,"body":"视觉感知"}),
              patch("media.model",return_value="configured"),patch("media.save",return_value="raw"),
              patch("media.ask",return_value=json.dumps(p)) as call):
            value=media.perceive(photo,uid,defer_crops=True)
            self.assertEqual(call.call_count,1)
            return value,call.call_args.args

    def test_parenthesized_reading_questions(self):
        for stem in ("2. 阅读材料，完成下列小题。\n(1)分析句子。\n(2)修改病句。",
                     "完成下面小题。\n（1）概括中心。\n（2）找出依据。"):
            p,_=self.read("reader",11,dict(is_question=True,stem_md=stem,grade="high_school",
                       subject="chinese",question_type="mixed",has_diagram=False))
            self.assertFalse(p["uncertain"])

    def test_no_identity(self):
        sample=dict(is_question=True,stem_md=r"求 $\frac{1}{2}+1$。",grade="primary",
                    subject="math",question_type="calc",has_diagram=False,features=["math_symbol"])
        p,first=self.read("user51",1,sample)
        q,second=self.read("user73",12,sample)
        self.assertEqual(first,second)
        self.assertNotIn("user51",str(first))
        self.assertNotIn("学生选择",str(first))
        self.assertEqual(p,q)
        self.assertIsNone(p["grade"])
        self.assertEqual(p["perception_v2"]["grade"],"primary")
        self.assertEqual(p["features"],["math_symbol"])
        self.assertEqual((p["subject"],p["question_type"]),("数学","计算题"))
        self.assertFalse(p["has_diagram"])

    def test_non_question_and_ambiguous(self):
        for present in (False,None):
            p,_=self.read("a",10,dict(is_question=present,stem_md="看不清",uncertain=["末尾模糊"]))
            self.assertIs(p["is_question"],present)
            self.assertEqual(bool(p["uncertain"]),present is None)
            self.assertIsNone(p["asset_id"])
            self.assertIsNone(p["school_stage"])
            self.assertFalse(p["subject"])

    def test_boxes_do_not_block_perception(self):
        sample=dict(is_question=True,stem_md="如图，求证。",grade="junior_high",
                    subject="math",question_type="proof",has_diagram=False,
                    boxes=[[100,100,800,900],[.6,.7,.4,.4]],features=["invalid","geometry_diagram"])
        with patch("media.clean",return_value=b"png") as crop:
            p,_=self.read("a",10,sample)
            self.assertTrue(p["has_diagram"])
            self.assertEqual(p["boxes"],[[.1,.1,.8,.9]])
            self.assertEqual(p["features"],["geometry_diagram"])
            crop.assert_not_called()
            with patch("media.save",return_value="thumb"):
                self.assertEqual(p["_pending_crops"](),["/api/assets/thumb"])
            crop.assert_called_once()

    def test_chemical_equations_and_structures(self):
        stem="反应式如图所示。\n"+r"$\ce{A}+\ce{B} \xrightarrow{\text{酶}} \ce{C}+\ce{D}$"
        sample=dict(is_question=True,stem_md=stem,grade="high_school",
                    subject="biology",question_type="choice",has_diagram=True,
                    features=["chemistry_symbol"],boxes=[])
        p,_=self.read("a",8,sample)
        self.assertFalse(p["has_diagram"])
        self.assertFalse(media.references_diagram(stem))
        for extra in (dict(features=["chemistry_diagram"]),dict(boxes=[[.1,.2,.3,.4]]),
                      dict(stem_md=stem+"\n右图给出反应速率。"),dict(uncertain=["缺失标注"]),
                      dict(stem_md="反应式如图所示。"),dict(stem_md=stem.replace(r"\ce{C}","?"))):
            q,_=self.read("a",8,dict(sample,**extra))
            self.assertTrue(q["has_diagram"],extra)


class Compiler(unittest.TestCase):
    def test_registered_slot_routing(self):
        b=t.Turn(stem="求证：命题甲。",subject="数学",question_type="证明题",
                 grade=None,school_stage="junior_high")
        overrides={"数学":"通用学科","证明题":"通用题型","math_proof":"复合规则",
                   "unregistered":"不应插入","context_solve":"本次按要求解答。"}
        req=t.compile_request(b,"基础规则","data:image/jpeg;base64,xxx",overrides)
        system=req.messages[0]["content"]
        self.assertEqual(req.role,"diagram")
        self.assertEqual([x["type"] for x in req.messages[1]["content"]],["image_url","text"])
        self.assertIn("图文冲突以原图为准，并在解析开头简要更正",system)
        self.assertIn("复合规则",system)
        for needle in ("通用学科","通用题型","不应插入","None年级","命题甲","features","boxes"):
            self.assertNotIn(needle,system)
        self.assertEqual([line[:3] for line in system.splitlines()],[f"【L{i}" for i in range(1,6)])
        overrides["math_proof"]="新版"
        newer=t.compile_request(b,"基础规则","data:image/jpeg;base64,xxx",overrides)
        self.assertNotEqual(req.plugin_versions,newer.plugin_versions)
        self.assertIn("复合规则",req.messages[0]["content"])
        ordinary=t.compile_request(b.model_copy(update={"question_type":"计算题"}),"基础规则",None,overrides)
        self.assertIn("通用学科",ordinary.messages[0]["content"])
        self.assertIn("先判断运算顺序",ordinary.messages[0]["content"])
        self.assertEqual(ordinary.role,"coach")
        self.assertEqual(json.loads(ordinary.messages[1]["content"]),{"stem":b.stem})
        self.assertEqual(req.schema,models.SOLUTION_SCHEMA)

    def test_unknown_stage_and_foreign_fields(self):
        b=t.Turn(stem="用户题目",grade=None,subject="不可信学科",question_type="不可信题型",
                 intent="followup",attempt="追问内容",history=["任意历史"])
        b._prior_solutions=[result("前一版本"),result("旧版本")]
        req=t.compile_request(b,"基础规则")
        self.assertNotIn("不可信",str(req.messages))
        self.assertNotIn("任意历史",str(req.messages))
        self.assertNotIn("旧版本",str(req.messages))
        self.assertIn("前一版本",req.messages[1]["content"])
        self.assertIn("追问内容",req.messages[1]["content"])
        self.assertNotIn("追问内容",req.messages[0]["content"])
        self.assertIn("学段待定",req.messages[0]["content"])
        b.intent="edit"
        req=t.compile_request(b,"基础规则")
        self.assertEqual(json.loads(req.messages[1]["content"]),{"stem":b.stem})

    def test_schema_on_the_wire(self):
        cfg=models.Model(name="A",url="https://example.com",model="demo",temperature=.17)
        with patch("models.urllib.request.build_opener") as opener:
            send=opener.return_value.open
            send.return_value.__enter__.return_value.read.return_value=b'{"choices":[{"message":{"content":"ok"}}]}'
            models.ask(cfg,"解题","题干",stream=True,on_delta=solution.SolutionStream(None))
            payload=json.loads(send.call_args.args[0].data)
            self.assertTrue(payload["stream"])
            self.assertEqual(payload["temperature"],.17)
            self.assertEqual(payload["response_format"],models.SOLUTION_SCHEMA)
            models.ask(cfg,models.GUARDS["vision"],[])
            vision=json.loads(send.call_args.args[0].data)
            self.assertEqual(vision["response_format"],models.VISION_SCHEMA)
            self.assertEqual(vision["temperature"],0)
            self.assertEqual(cfg.temperature,.17)


class Stream(unittest.TestCase):
    def test_escape_boundaries_and_private_drafts(self):
        steps=['标记 "AB" 和 "CD"。',r"得 $\frac{1}{2}$。","<think>私密推理</think>整理后可得。","验证😀。"]
        value=result(steps=steps)
        raw=json.dumps(dict(value,candidate="私有候选"))
        events=[]
        scan=solution.SolutionStream(events.append)
        pos=raw.index('"answer"')
        for char in raw[:pos]:
            scan(char)
        self.assertEqual(events[0],value["idea"])
        self.assertEqual(sum(isinstance(e,dict) and e.get("phase")=="done" for e in events),len(steps))
        scan(raw[pos:])
        self.assertNotIn("私密推理",str(events))
        self.assertNotIn("私有候选",str(events))
        self.assertNotIn("已证明",str(events))
        self.assertNotIn("reset",str(events))
        for i,line in enumerate(solution.parse_solution(raw)["steps"]):
            frames=[e for e in events if isinstance(e,dict) and e["index"]==i]
            self.assertEqual(frames[0],dict(section="steps",phase="start",index=i,step_id=f"s{i+1}"))
            self.assertEqual("".join(e.get("delta","") for e in frames),line)
            self.assertEqual(frames[-1]["phase"],"done")
            self.assertNotIn("delta",frames[-1])

    def test_wrong_structure(self):
        bad=[dict(result(),steps="单步字符串"),dict(result(),pitfalls=[]),
             {"answer":"3",**result()},dict(result(),steps=[False])]
        for value in bad:
            with self.assertRaises(ValueError):
                solution.parse_solution(json.dumps(value))
        with self.assertRaises(ValueError):
            solution.parse_solution('{"idea":"前","idea":"后","steps":["步骤"],"answer":"答","pitfalls":["易错"]}')

    def test_failed_stream_retracted(self):
        events=[]
        b=t.Turn(stem="证明本题。",model_id=1,question_type="证明题")
        out,calls=direct(b,[models.ModelInterrupted(),result()],events)
        self.assertEqual(out["status"],"solved")
        self.assertEqual(calls.call_count,2)
        self.assertEqual(events.count({"reset":True}),1)
        self.assertEqual(events[events.index({"reset":True})+1],result()["idea"])

    def test_contradiction_rejected_after_interrupt(self):
        b=t.Turn(subject="数学",stem="判断下列结论是否成立。",grade=None,school_stage="high_school",model_id=1,
                 question_type="填空题")
        bad=result("比较结论。",["重新核对，仍然矛盾。"],"成立")
        events=[]
        out,calls=direct(b,[models.ModelInterrupted(),bad],events)
        self.assertEqual(calls.call_count,2)
        self.assertNotIn("严格递增",calls.call_args.args[1])
        self.assertIn("精简重试",calls.call_args.args[1])
        self.assertEqual(out["status"],"unavailable")
        self.assertNotIn("solution",out)
        self.assertEqual(events[-1],{"reset":True})
        self.assertFalse(any(isinstance(e,dict) and e.get("phase")=="done" for e in events))

    def test_disagreeing_choice(self):
        b=t.Turn(stem="选择正确的叙述。",model_id=1,question_type="选择题")
        bad=result("逐项代入。",["因此正确选项为 A。"],"B")
        good=result("逐项代入。",["因此正确选项为 A。"],"A")
        out,calls=direct(b,[bad,good],[])
        self.assertEqual(calls.call_count,2)
        self.assertEqual(out["solution"]["answer"],"A")

    def test_atom_count_contradiction(self):
        b=t.Turn(stem="下列说法错误的是",subject="化学",model_id=1,question_type="选择题")
        wrong=result(steps=[r"氢原子总数为2+6+3+4=15，分子中还有2个氧，所以分子式为$\ce{C13H16O2}$。"])
        correct=result(steps=[r"氢原子总数为16，因此分子式为$\ce{C11H16O2}$。"])
        out,calls=direct(b,[wrong,correct],[])
        self.assertEqual(calls.call_count,2)
        self.assertIn("原子计数与分子式不一致",calls.call_args.args[1])
        self.assertEqual(out["solution"],correct)
        self.assertFalse(solution.review_issue("化学题","化学","选择题",
                         result(steps=["碳原子总数为2，脱去一个碳后，分子式为CH2O。"])))

    def test_cancel_before_send(self):
        flag=threading.Event()
        flag.set()
        token=cancellation.stop_event.set(flag)
        try:
            cfg=models.Model(name="A",url="https://example.com",model="demo")
            with patch("models.urllib.request.build_opener") as opener:
                with self.assertRaises(asyncio.CancelledError):
                    models.ask(cfg,"解题","题干")
                opener.assert_not_called()
        finally:
            cancellation.stop_event.reset(token)


class Alternatives(unittest.TestCase):
    def test_repeat_then_distinct(self):
        events=[]
        b=t.Turn(stem="证明 AD 垂直 BC。",model_id=1,intent="alternative",question_type="证明题")
        b._prior_solutions=[result()]
        repeat=result("比较两个全等三角形。",["对应边长相等，由 SSS 可得。"])
        other=result("借助垂直平分线的判定。",["A、D 到 B、C 均等距。","两点确定一条直线。"])
        out,calls=direct(b,[repeat,other],events)
        self.assertEqual(calls.call_count,2)
        self.assertEqual(events.count({"reset":True}),1)
        self.assertEqual(out["method"]["name"],"垂直平分线法")
        self.assertEqual(out["solution"],other)
        self.assertIn("三角形全等法",calls.call_args.args[2])
        self.assertNotIn("三角形全等法",calls.call_args.args[1])

    def test_conflict_and_exact_comparison(self):
        self.assertFalse(solution.conflicting_answers(result(answer="x=0.5"),result(answer="1/2")))
        self.assertFalse(solution.conflicting_answers(result(answer="A、B"),result(answer="BA")))
        self.assertTrue(solution.conflicting_answers(result(answer="A"),result(answer="C")))
        b=t.Turn(stem="求长度。",model_id=1,intent="alternative")
        b._prior_solutions=[result(answer="2")]
        out,calls=direct(b,[result(answer="3"),result(answer="4")],[])
        self.assertEqual(calls.call_count,2)
        self.assertEqual(out["method_status"],"conflict")
        self.assertNotIn("solution",out)


if __name__=="__main__":
    unittest.main(verbosity=2)
