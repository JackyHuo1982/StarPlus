"""No external calls. Check the real compiler, retry classification and prefix recovery."""
import json
import unittest

import model_limits
import models
import tutoring
from test_multi_solution import Multi as _Multi, question, response

run_model=_Multi.run_model
del _Multi


class Policy(unittest.TestCase):
    def test_joint_verdict(self):
        b=tutoring.Turn(stem="已知函数的值域集合，判断下列结论。①存在满足条件的函数；②任意函数均成立。正确的是____。",
                        school_stage="high_school",grade=None,subject="数学",question_type="填空题",action="solve")
        compile=lambda: tutoring.compile_request(b,"解题").messages[0]["content"]
        text=compile()
        self.assertIn("逐条独立判断",text)
        self.assertIn("反例",text)
        self.assertNotIn("集合相等",text)
        self.assertNotIn("振荡函数",text)
        before=b.stem
        b.stem+=r"在 $x\geq t$ 和 $x\leq -t$ 上考虑偶函数。"
        self.assertEqual(text,compile())
        b.stem=before
        self.assertIn("核对各空",text)
        self.assertIn("核对自定义条件",tutoring.compile_request(b,"解题",None,{"填空题":"核对自定义条件"}).messages[0]["content"])
        b.subject="语文"
        self.assertNotIn("多命题判断",compile())
        b.subject="物理"
        b.stem="选择正确的说法。①动能增大；②势能减小。"
        self.assertIn("多命题判断",compile())
        b.stem="从条件①恒温、②恒压中选择一个补充，使结论成立。"
        self.assertNotIn("多命题判断",compile())
        # Independent tasks must never inherit the global joint-verdict rule.
        b.stem="选择正确的说法。①动能增大；②势能减小。"
        b.sub_questions=question().sub_questions
        self.assertNotIn("多命题判断",compile())

    def test_retry_tiers(self):
        for exc,expected in [(models.ModelNetworkError(),"minimal"),(models.ModelFormatError(),"minimal"),
                             (models.OutputLimit(),"high"),(models.ModelInterrupted(),"high")]:
            for multi in (True,False):
                with self.subTest(exc=type(exc).__name__,multi=multi):
                    efforts=[]
                    def ask(cfg,prompt,payload,stream,on_delta):
                        efforts.append(on_delta.reasoning_effort)
                        if len(efforts)==1:raise exc
                        return json.dumps({"parts":[response(1),response(2)]} if multi else response(1))
                    b=question()
                    if not multi:b.sub_questions=[]
                    result,_,_=run_model(self,ask,b)
                    self.assertEqual(efforts,["minimal",expected])
                    self.assertEqual(result["status"],"solved")

    def test_no_nested_retry_on_rate_limit(self):
        def ask(*a,**kw):raise model_limits.RateLimited("3")
        for b in (question(),question().model_copy(update={"sub_questions":[]})):
            self.assertEqual(run_model(self,ask,b)[2],1)

    def test_prefix_recovery(self):
        def ask(cfg,prompt,payload,stream,on_delta):
            if on_delta.reasoning_effort=="minimal":
                on_delta('{"idea":"代入。","steps":["先求第一项。","未完成')
                raise models.OutputLimit()
            self.assertIn("先求第一项。",payload)
            self.assertNotIn("未完成",payload)
            return json.dumps(response(1))
        b=question().model_copy(update={"sub_questions":[]})
        result,_,_=run_model(self,ask,b)
        self.assertEqual(result["solution"]["steps"],["先求第一项。",*response(1)["steps"]])
