"""Synthetic checks for the photo pipeline; no network, pictures or configured models."""
import json
from unittest import TestCase
from unittest.mock import patch

import media
import local_verification as local
import test_multi_solution as fixture

class LocalVerification(TestCase):
    def test_no_review_model_and_bounded_resume(self):
        b=fixture.question()
        b.common_stem=""
        b.sub_questions[0].update(content="计算2+5",type="计算题")
        b.sub_questions[1].update(content="解方程 √(x+1)=x-1",type="计算题")
        b.stem="（1）计算2+5（2）解方程 √(x+1)=x-1"
        efforts=[]
        def send(cfg,prompt,payload,stream,on_delta):
            efforts.append(on_delta.reasoning_effort)
            self.assertEqual(cfg.model,"test")
            if len(efforts)==1:
                parts=[dict(fixture.response(1),answer="7"),dict(fixture.response(2),answer="x=0")]
            else:
                self.assertIn("定义域",prompt)
                self.assertEqual(json.loads(payload.splitlines()[-1])["remaining_ids"],["q2"])
                self.assertNotIn("计算2+5",payload)
                self.assertEqual([item["id"] for item in json.loads(payload)["sub_questions"]],["q2"])
                parts=[dict(fixture.response(2),answer="x=3")]
            raw=json.dumps(dict(parts=parts))
            on_delta(raw)
            if len(efforts)==1:self.fail("closed mismatch should immediately abort the stream")
            return raw
        result,events,count=fixture.Multi.run_model(self,send,b)
        self.assertEqual(count,2)
        self.assertEqual(efforts,["minimal","high"])
        self.assertEqual(result["verification"]["result"],"passed")
        self.assertTrue(result["verification"]["corrected"])
        self.assertEqual([e["answer"] for e in events if e.get("event")=="part_answer"],["7","x=3"])

    def test_unverifiable_and_timeout_no_retry(self):
        def send(cfg,prompt,payload,stream,on_delta):
            return json.dumps(dict(parts=[fixture.response(1),fixture.response(2)]))
        for state in ("unsupported","timeout","inconclusive"):
            with patch("math_checks.local_math",return_value=dict(scope="math",result=state,reason="未确认")):
                result,_,count=fixture.Multi.run_model(self,send,fixture.question())
                self.assertEqual(count,1)
                self.assertEqual(result["verification"]["result"],state)

    def test_scope_and_partial_not_certificate(self):
        report,issue=local.verify("写出反应方程式","化学","解答题",dict(answer="2H2+O2=2H2O",steps=[]))
        self.assertEqual(report["result"],"partial")
        self.assertFalse(issue)
        self.assertEqual(local.summarize([{"id":"a"},{"id":"b"}],{"a":{"result":"passed"}})["result"],"partial")
        self.assertEqual(local.verify("请写一篇文章，不少于800字","语文","作文",dict(answer="标题\n只写了开头",steps=[]))[0]["result"],"failed")

    def test_missing_option_isolated(self):
        s="共同条件。\n(1)简答。\n(2)请选择。\nA.甲\nB.乙\nC.丙\nD.容器中还含有"
        self.assertTrue(media.incomplete_tail(s,["第(2)题选项D内容不完整，句子末尾缺失宾语"]))
        self.assertFalse(media.incomplete_tail(s,["第(1)题选项D内容缺失"]))
        self.assertFalse(media.incomplete_tail(s,["第一问缺失数值"]))
        self.assertFalse(media.incomplete_tail(s+"水。",[]))


    def test_underline_style_only(self):
        s="修改画波浪线的句子。<u>原文</u>"
        date="题干中“2030年”与当前时间不符，可能为预测数据。"
        self.assertFalse(media.reading_concerns("2030年", [date], False))
        self.assertTrue(media.reading_concerns("2030年", [date+"末尾字迹模糊"], False))
        self.assertTrue(media.reading_concerns("2003年", [date], False))
        notice="原文中划线样式为直线，但题目要求处理画波浪线语句"
        self.assertFalse(media.reading_concerns(s,[notice],False))
        self.assertEqual(media.reading_concerns(s,[notice,"第2行模糊"],False),["第2行模糊"])
        self.assertTrue(media.reading_concerns("画波浪线",[notice],False))
        self.assertTrue(media.reading_concerns(s,[notice+"，文字截断"],False))

    def test_exact_scoped_correction(self):
        b=fixture.question()
        b.sub_questions=[]
        b.common_stem=""
        b.question_type="填空题"
        b.stem="解方程 √(x+1)=x-1"
        efforts=[]
        def send(cfg,prompt,payload,stream,on_delta):
            efforts.append(on_delta.reasoning_effort)
            if len(efforts)==2:
                self.assertIn("定义域",prompt)
            return json.dumps(dict(fixture.response(1),answer="x=0" if len(efforts)==1 else "x=3"))
        result,_,count=fixture.Multi.run_model(self,send,b)
        self.assertEqual(count,2)
        self.assertEqual(efforts,["minimal","high"])
        self.assertTrue(result["verification"]["corrected"])
        self.assertEqual(result["solution"]["answer"],"x=3")
