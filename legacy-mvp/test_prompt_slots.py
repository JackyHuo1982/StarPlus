"""Compile real templates offline. No DB connection, credentials or model calls."""
from itertools import product
import json
import os
import unittest
from unittest.mock import patch

import models
from perception_contract import QUESTION_TYPES, STAGES, SUBJECTS

with patch.dict(os.environ, STARPLUS_TEST_SQLITE="1", STARPLUS_DATABASE_URL="", REDIS_URL=""):
    import tutoring


GRID = r"如图，在 $4 \times 4$ 正方形网格中，点 A、B、C 为网格交点，AD⊥BC，垂足为 D，则 $\sin \angle BAD$ 的值为（ ）"
IMAGE = "data:image/jpeg;base64,example"


def keys(req):
    return [item.split(":")[0] for item in req.plugin_versions]


class PromptSlots(unittest.TestCase):
    def test_math_protocol_is_shared_and_json_safe(self):
        from prompt_assembler import MATH_FORMAT, retry_request
        import step_feedback
        self.assertIn(MATH_FORMAT,step_feedback.GUARD)
        self.assertIn(r"$\sqrt{x}$",step_feedback.GUARD)
        for intent in ("solve","alternative","followup"):
            turn=tutoring.Turn(stem=GRID,subject="数学",question_type="计算题",intent=intent)
            for image in (None,IMAGE):
                req=tutoring.compile_request(turn,"基础",image,{"base_kernel":"自定义底座"})
                for attempt in (req,retry_request(req,"interrupt")):
                    text=attempt.messages[0]["content"]
                    self.assertIn("自定义底座",text)
                    self.assertEqual(text.count(MATH_FORMAT),1)
                    self.assertIn(r'"$\\sqrt{x}$"',text.split("【L2")[0])
                    self.assertIn(r"\frac{a}{b}",MATH_FORMAT)
                    content=attempt.messages[1]["content"]
                    self.assertEqual(json.loads(content[1]["text"] if image else content)["stem"],GRID)

    def test_registered_combinations(self):
        defaults = tutoring.registered_rules()
        count = 0
        for subject,kind,stage,image in product(SUBJECTS,QUESTION_TYPES,STAGES,[None, IMAGE]):
            with self.subTest(subject=subject,kind=kind,stage=stage,image=bool(image)):
                b=tutoring.Turn(stem=GRID,subject=subject,question_type=kind,
                                grade=None,school_stage=stage,has_diagram=bool(image))
                req=tutoring.compile_request(b,models.LEGACY_SOLVE,image)
                text=req.messages[0]["content"]
                self.assertEqual(req.role,"diagram" if image else "coach")
                self.assertNotIn("天气图",text)
                self.assertEqual("读图时依据图例" in text,subject=="geography")
                self.assertEqual("键线式" in text,subject=="chemistry")
                self.assertEqual("微积分" in text,subject=="math" and stage=="junior_high")
                self.assertEqual("不列含字母的方程" in text,subject=="math" and stage=="primary")
                self.assertIn("不要给步骤重复编号。",text)
                self.assertEqual(text.count("逐项核验各结论是否成立"),1)
                self.assertNotIn("【L5",text)
                self.assertNotIn("分段函数",text)
                self.assertNotIn("严格递增",text)
                user=req.messages[1]["content"]
                if image:
                    self.assertEqual(user[0],{"type":"image_url","image_url":{"url":IMAGE}})
                    self.assertEqual(json.loads(user[1]["text"]),{"stem":GRID,"source":"识别草稿"})
                else:
                    self.assertEqual(json.loads(user),{"stem":GRID})
                composite=f"{subject}_{kind}"
                generic=[SUBJECTS[subject],QUESTION_TYPES[kind]]
                self.assertIn(composite,defaults)
                self.assertEqual(composite in keys(req),bool(defaults[composite]))
                custom="不要给步骤重复编号。询问规则。禁止错误答案。"
                active=tutoring.compile_request(b,models.LEGACY_SOLVE,image,{composite:custom})
                self.assertIn(custom,active.messages[0]["content"])
                self.assertIn(composite,keys(active))
                self.assertTrue(set(generic).isdisjoint(keys(active)))
                fallback=tutoring.compile_request(b,models.LEGACY_SOLVE,image,{composite:""})
                self.assertNotIn(composite,keys(fallback))
                self.assertTrue(set(generic).issubset(keys(fallback)))
                self.assertNotEqual(active.plugin_versions,fallback.plugin_versions)
                count+=1
        self.assertEqual(count,len(SUBJECTS)*len(QUESTION_TYPES)*len(STAGES)*2)

    def test_no_prescribed_method_or_unregistered_rule(self):
        b=tutoring.Turn(stem=GRID,subject="数学",question_type="证明题",school_stage="junior_high",grade=None)
        baseline=tutoring.compile_request(b,"解题",IMAGE)
        for value in ("角平分线、平分线与外角","极值、零点、二面角、共面、定义域、两条切线","平面平行且区域"):
            b.stem=value
            changed=tutoring.compile_request(b,"解题",IMAGE,{"ray_order":"强制作三条垂线"})
            self.assertEqual(changed.messages[0],baseline.messages[0])
            self.assertEqual(changed.plugin_versions,baseline.plugin_versions)
        b.intent="alternative"
        b.part_id="q2"
        b.stem="已知极值点，证明存在零点。"
        req=tutoring.compile_request(b,"解题",None,{"part_focus":"仅回答本问"})
        self.assertIn("仅回答本问",req.messages[0]["content"])
        self.assertNotIn("对称比较",req.messages[0]["content"])

    def test_retry_and_joint_verdict_registered(self):
        from prompt_assembler import retry_request
        b=tutoring.Turn(stem="判断命题①②是否正确。",subject="数学",question_type="选择题",grade=None)
        overrides={"propositions":"逐条给出依据","retry_verify":"重新计算。{issue}"}
        req=tutoring.compile_request(b,"解题",None,overrides)
        self.assertIn("逐条给出依据",req.messages[0]["content"])
        self.assertNotIn("重新计算。",req.messages[0]["content"])
        overrides["retry_verify"]="变更后的插件"
        self.assertIn("重新计算。符号错误",retry_request(req,"verify","符号错误").messages[0]["content"])

    def test_deprecated_task_labels_cannot_select_plugins(self):
        b=tutoring.Turn(stem="阅读材料并自拟题目写作。",subject="chinese",question_type="writing",
                        grade=None,school_stage="high_school")
        key="chinese_subtype_材料作文"
        request=tutoring.compile_request(b,"标准作答",overrides={key:"已删除的规则"})
        self.assertIn("写作题",keys(request))
        self.assertNotIn(key,keys(request))
        self.assertNotIn("已删除的规则",str(request.messages))
        for phrase in ("审题","立意","构思","完整成文"):
            self.assertIn(phrase,request.layers[2]["content"])

    def test_leaf_rules_are_scoped_to_their_own_paths(self):
        b=tutoring.Turn(subject="语文",question_type="综合题",common_stem="公共材料",sub_questions=[
            dict(id="q1",number="（1）",content="对照原文选择一项。",type="单选题",question_subtype="文言文阅读"),
            dict(id="q2",number="（2）",content="只适用于本组的限制",type="综合题",children=[
                dict(id="q2_1",number="①",content="翻译指定句子。",type="翻译题",question_subtype="文言文翻译"),
                dict(id="q2_2",number="②",content="根据所给材料作文。",type="写作题",question_subtype="材料作文")])])
        req=tutoring.compile_request(b,"解题",overrides={
            "翻译题":"译文专属指令","写作题":"作文专属指令"})
        text=req.layers[2]["content"]
        self.assertIn("〔仅q2_1〕译文专属指令",text)
        self.assertIn("〔仅q2_2〕作文专属指令",text)
        self.assertIn("〔仅q1〕核对题目要求",text)
        self.assertNotIn("只适用于本组的限制",text)
        self.assertIn("part_ancestors",keys(req))
        payload=json.loads(req.messages[1]["content"])
        self.assertNotIn("question_subtype",str(payload))
        self.assertNotIn("ancestors",payload["sub_questions"][0])
        self.assertEqual(payload["sub_questions"][-1]["ancestors"][0]["content"],"只适用于本组的限制")
        self.assertEqual(text.count("作文专属指令"),1)

    def test_legacy_solve_exact_match_only(self):
        b=tutoring.Turn(stem=GRID,subject="数学",question_type="选择题",school_stage="junior_high")
        req=tutoring.compile_request(b,models.LEGACY_SOLVE,IMAGE)
        self.assertEqual(req,tutoring.compile_request(b,models.DEFAULTS["solve"],IMAGE))
        self.assertIn("math_choice",keys(req))
        self.assertNotIn(models.LEGACY_SOLVE,req.messages[0]["content"])
        custom=models.LEGACY_SOLVE+"请用简短的句子。"
        edited=tutoring.compile_request(b,custom,IMAGE)
        self.assertIn(custom,edited.messages[0]["content"])
        self.assertNotEqual(req.plugin_versions,edited.plugin_versions)

    def test_retry_keeps_snapshot(self):
        from prompt_assembler import retry_request
        turn=tutoring.Turn(stem=GRID,subject="数学",question_type="选择题",intent="alternative")
        first=tutoring.compile_request(turn,"基础指令",IMAGE)
        retry=retry_request(first,"review","角度不一致。")
        self.assertEqual(retry.messages[1],first.messages[1])
        self.assertEqual(retry.messages[0]["content"].count("【L5 本轮】"),1)
        self.assertNotIn("角度不一致",first.messages[0]["content"])
        self.assertIn("角度不一致",retry.messages[0]["content"])
        self.assertEqual(keys(retry),keys(first)+["retry_review"])

    def test_context_and_exact_answer(self):
        b=tutoring.Turn(stem="2+3",subject="数学",question_type="选择题")
        rules={"context_solve":"本题输出须核对选项。","math_unknown":"未注册的规则"}
        req=tutoring.compile_request(b,"测试",overrides=rules)
        self.assertIn("context_solve",keys(req))
        self.assertNotIn("exact_answer",keys(req))
        self.assertNotIn("未注册的规则",req.messages[0]["content"])
        b.question_type="计算题"
        self.assertIn("exact_answer",keys(tutoring.compile_request(b,"测试")))
        b.intent="alternative"
        b.exclude_methods=["列式计算"]
        req=tutoring.compile_request(b,"测试",overrides=rules)
        self.assertIn("context_alternative",keys(req))
        self.assertNotIn("context_solve",keys(req))
        self.assertEqual(json.loads(req.messages[1]["content"])["exclude_methods"],b.exclude_methods)


if __name__=="__main__":
    unittest.main(verbosity=2)
