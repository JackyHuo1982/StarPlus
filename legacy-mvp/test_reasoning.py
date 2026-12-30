"""Offline contracts for model selection, image detail, and visible reasoning checks."""
import base64
from contextlib import nullcontext
import io
import json
import unittest
from unittest.mock import patch

from PIL import Image
import models
import solution
import tutoring


def explanation(step,answer="B"):
    return dict(idea="根据题设逐项核对。",steps=[step],answer=answer,pitfalls=["注意题目问法。"])


class Reasoning(unittest.TestCase):
    def test_role_default(self):
        cfg=models.Model(name="text",url="https://example.org/v1",model="custom")
        self.assertEqual(models.for_solution_role(cfg,"coach").max_tokens,12288)
        self.assertEqual(models.for_solution_role(cfg,"diagram").max_tokens,4096)
        self.assertEqual(cfg.max_tokens,4096)
        self.assertNotIn("max_tokens",cfg.model_fields_set)
        for cap in (2048,4096,16384):
            explicit=cfg.model_copy(update={"max_tokens":cap})
            self.assertEqual(models.for_solution_role(explicit,"coach").max_tokens,cap)

    def test_reasoning_budget_respects_explicit_limit(self):
        cfg=models.Model(name="text",url="https://example.org/v1",model="deepseek-v4.1-flash")
        turn=tutoring.Turn(action="solve",subject="数学",school_stage="high_school",
                           stem="已知函数，判断下列命题：①存在递增函数 ②对任意实数 ③是偶函数")
        self.assertEqual(tutoring.completion_budget(cfg,turn),4096)
        self.assertEqual(cfg.max_tokens,4096)
        for cap in (2048,4096,8192):
            self.assertEqual(tutoring.completion_budget(cfg.model_copy(update={"max_tokens":cap}),turn,True),cap)
        easy=turn.model_copy(update={"stem":"求交集"})
        self.assertEqual(tutoring.completion_budget(cfg,easy),4096)
        self.assertEqual(tutoring.completion_budget(cfg,easy,True),4096)
        self.assertEqual(tutoring.completion_budget(cfg,turn.model_copy(update={"intent":"alternative"})),4096)
        self.assertEqual(tutoring.completion_budget(cfg.model_copy(update={"model":"other"}),turn),4096)

    def test_complete_integer_equality(self):
        def issue(text):
            return solution.review_issue("求相对分子质量","化学","计算题",explanation(text))
        for text in ("13×12+18+32=180",r"相对分子质量为 $8\times12+12+2\times16=150$。",
                     "M_r=10*12+6+16=145","H=2C+2−2Ω=28，2×10+2−2×3=17"):
            self.assertTrue(issue(text),text)
        for text in ("13×12+18+32=206", "M_r=8*12+12+2*16=140","2×10+2−2×3=16",
                     "约 13×12+18+32=180", "12.5×12+18+32=180", "10×2+8=27.9",
                     "13×12+18+32=180 g/mol", "3×2+5=11−2", "N/13×12+18+32=180",
                     "2×3+4=8×5", "错误算式：13×12+18+32=180。", "3×5+4=1,900"):
            self.assertFalse(issue(text),text)

    def test_explicit_molecular_mass(self):
        def issue(text,stem="求相对分子质量"):
            return solution.review_issue(stem,"化学","计算题",explanation(text))
        self.assertTrue(issue(r"分子式为 $\ce{C2H4O2}$，相对分子质量为 62。"))
        self.assertTrue(issue("分子式为 CH₂O，其相对分子质量为 42。"))
        self.assertFalse(issue(r"分子式为 $C_{2}H_{4}O_{2}$，相对分子质量为 60。"))
        self.assertFalse(issue("分子式为 CH₂O，其相对分子质量约为 31。"))
        self.assertFalse(issue("分子式为 CH₂O，其相对分子质量为 32。","已知同位素标记"))
        self.assertFalse(issue("甲分子式为 CH₂O，乙相对分子质量为 47。"))
        self.assertFalse(issue("分子式为 C₂H₅NO₂，相对分子质量为 75。"))
    def test_vision_does_not_grade_distractors(self):
        import media
        self.assertFalse(media.content_concerns(["选项 B 与题干存在概念冲突"]))
        self.assertTrue(media.content_concerns(["选项 A 字迹模糊，有概念冲突"]))

    def test_provider_settings_and_budget(self):
        for host,name,phase,expected in [
            ("cn-beijing.maas.qianwenaiapi.com","deepseek-v4.1-flash","解题",{}),
            ("cn-beijing.maas.qianwenaiapi.com","deepseek-v4.1-flash","精简重试",{}),
            ("cn-beijing.maas.qianwenaiapi.com","deepseek-v4-pro","解题",{}),
            ("example.com","deepseek-v4.1-flash","解题",{}),
            ("ark.cn-beijing.volces.com","doubao-seed-2-1-pro-260915","解题",{}),
        ]:
            cfg=models.Model(name="测试",url="https://"+host+"/v1",model=name,max_tokens=2222)
            with patch("models.urllib.request.build_opener") as opener:
                transport=opener.return_value.open
                transport.return_value.__enter__.return_value.read.return_value=b'{"choices":[{"message":{"content":"ok"}}]}'
                self.assertEqual(models.ask(cfg,phase,"example"),"ok")
                body=json.loads(transport.call_args.args[0].data)
                self.assertEqual(body["max_tokens"],2222)
                self.assertEqual({k:body[k] for k in body if k in ("enable_thinking","reasoning_effort")},expected)

    def test_vision_no_thinking_zero_temperature_on_wire(self):
        import media
        image=[{"type":"image_url","image_url":{"url":"data:image/jpeg;base64,AQ=="}}]
        for host in ("cn-beijing.maas.qianwenaiapi.com","dashscope.aliyuncs.com"):
            cfg=models.Model(name="视觉",url="https://"+host+"/v1",model="qwen3.8-flash",temperature=0.7)
            for prompt in (media.vision_prompt("自定义转录要求"),models.GUARDS["vision"]):
                with self.subTest(host=host),patch("models.urllib.request.build_opener") as opener:
                    transport=opener.return_value.open
                    transport.return_value.__enter__.return_value.read.return_value=(
                        b'{"choices":[{"message":{"reasoning_content":"hidden","content":"{}"}}]}')
                    self.assertEqual(models.ask(cfg,prompt,image),"{}")
                    body=json.loads(transport.call_args.args[0].data)
                    self.assertIs(body["enable_thinking"],False)
                    self.assertNotIn("reasoning_effort",body)
                    self.assertNotIn("thinking_budget",body)
                    self.assertEqual(body["response_format"],models.VISION_SCHEMA)
                    self.assertEqual(body["temperature"],0)
                    self.assertEqual(cfg.temperature,0.7)

    def test_vision_effort_isolation(self):
        body={}
        models.apply_provider_options(body,"qwen3.8-flash","dashscope.aliyuncs.com","minimal")
        self.assertEqual(body,{"enable_thinking":False})
        body={}
        models.apply_provider_options(body,"qwen3.8-flash","example.org","low",vision=True)
        self.assertEqual(body,{})

    def test_photo_effort_on_wire(self):
        for host,name,image in [
            ("ark.cn-beijing.volces.com","doubao-seed-2-1-pro-260915","data:image/jpeg;base64,AQ=="),
            ("cn-beijing.maas.qianwenaiapi.com","deepseek-v4.1-flash",None),
        ]:
            turn=tutoring.Turn(action="solve",stem="选择正确的一项",subject="化学",
                               grade=9,question_type="单选题",model_id=7,has_diagram=bool(image))
            cfg=models.Model(name="测试",url="https://"+host+"/v1",model=name)
            def reply(text,reason="stop"):
                return json.dumps({"choices":[{"finish_reason":reason,"message":{"content":text}}]}).encode()
            ok=reply(json.dumps(explanation("只有 B 正确。")))
            for first,expected in [(reply("","length"),"high"),(TimeoutError(),"minimal"),
                                   (reply("invalid"),"minimal"),
                                   (reply(json.dumps(explanation("分析见上。","A、B"))),"minimal")]:
                with (self.subTest(model=name,retry=expected),
                      patch("tutoring.db",return_value=nullcontext(None)),
                      patch("tutoring.setting",return_value={"model_id":7,"body":"解题"}),
                      patch("tutoring.model",return_value=cfg),
                      patch("tutoring._lesson_image",return_value=image),
                      patch("models.urllib.request.build_opener") as opener):
                    transport=opener.return_value.open
                    transport.return_value.__enter__.return_value.read.side_effect=[first,ok]
                    result=tutoring._direct(turn,"test",None,"",None)
                    bodies=[json.loads(c.args[0].data) for c in transport.call_args_list]
                    self.assertEqual([b["reasoning_effort"] for b in bodies],["minimal",expected])
                    self.assertTrue(all("enable_thinking" not in b for b in bodies))
                    self.assertEqual(result["status"],"solved")

    def test_corrupt_stream_rejects_partial(self):
        with self.assertRaises(models.ModelInterrupted):
            models.read_deltas([b'data: {"choices":[{"delta":{"content":"first"}}]}',
                                b'data: {"error":{"message":"failed"}}',b'data: [DONE]'])

    def test_detail_keeps_original_aspect(self):
        buf=io.BytesIO()
        Image.new("RGB",(120,80)).save(buf,format="PNG")
        uri=tutoring._detail_uri(buf.getvalue())
        with Image.open(io.BytesIO(base64.b64decode(uri.split(",")[1]))) as img:
            self.assertEqual(img.size,(480,320))

    def test_single_and_multiple(self):
        def issue(answer,work,kind="单选题"):
            return solution.review_issue("下列叙述错误的是", "化学", kind, explanation(work,answer))
        self.assertTrue(issue("B","B、D两项均错误。"))
        self.assertTrue(issue("A、D","由题意判断。"))
        self.assertFalse(issue("B","A、D两项均正确。"))
        self.assertFalse(issue("A，B错误。","复核题设。"))
        self.assertFalse(issue("B、D","B、D两项均错误。","多选题"))
        self.assertFalse(issue("无法唯一确定，A、D 都有依据。","两种情形都可能出现。"))

    def test_no_keyword_proof_rejection(self):
        text="①取 f(x)=3x，结论不成立。"
        self.assertFalse(solution.review_issue("①存在递增函数满足此性质。","数学","填空题",explanation(text)))

    def test_chart_evidence(self):
        def issue(step):
            return solution.review_issue("读海平面气压图。","地理","选择题组",explanation(step))
        self.assertFalse(issue("图中带三角的锋线给出位置。"))
        self.assertFalse(issue("图中未见冷锋符号。"))
        self.assertFalse(issue("图中冷锋符号附近等压线为1010百帕。"))

    def test_unusable_steps(self):
        for token in ("Steps2","step_1","步骤三","pitfall 4"):
            with self.assertRaises(ValueError):
                solution.parse_solution(json.dumps(explanation(token)))
        problem="根据图形核算"
        self.assertTrue(solution.review_issue(problem,"化学","选择题",
                        explanation(r"相对分子质量：$M=13\times12+16\times1+2\times16=188$。所以 B 项错误。")))
        self.assertTrue(solution.review_issue(problem,"数学","选择题",
                        explanation("△XYZ 的面积为 4；也可取底和高，得面积 S=1/2×4×4=8。")))
        import media
        self.assertFalse(media.content_concerns(["选项与题干存在表述不一致的可能"]))
        self.assertTrue(media.content_concerns(["选项与题干表述不一致且图片截断"]))

    def test_contradictory_choice(self):
        data=explanation("这是单选题，但 B 和 C 都错误。","B（C也错误，题目可能存在选项设置问题）")
        self.assertTrue(solution.review_issue("选择错误的说法","化学","选择题",data))
        self.assertFalse(solution.review_issue("多选题","化学","多选题",explanation("B、C 正确。","BC")))

    def test_modality(self):
        stem="选择正确说法。\nA. 某因素可能导致生长加快"
        def issue(step):
            return solution.review_issue(stem,"生物","单选题",explanation(step))
        self.assertFalse(issue("A项不能保证该现象必然发生，因此错误。"))
        self.assertFalse(issue("B项不能保证该现象必然发生，因此错误。"))
        self.assertFalse(issue("A项不能保证该现象必然发生，但确有可能。"))

    def test_one_correction_or_explicit_failure(self):
        turn=tutoring.Turn(stem="找出错误的是",subject="化学",grade=10,question_type="单选题",model_id=7)
        wrong=json.dumps(explanation("分析见上。","A、B"))
        for final,expected in ((wrong,"unavailable"),(json.dumps(explanation("只有 B 不正确。")),"solved")):
            with (patch("tutoring.db",return_value=nullcontext(None)),
                  patch("tutoring.setting",return_value={"model_id":7,"body":"解题"}),
                  patch("tutoring.model"),patch("tutoring.ask",side_effect=[wrong,final]) as ask):
                result=tutoring._direct(turn,"test",None,"",None)
                self.assertEqual(ask.call_count,2)
                self.assertEqual(result["status"],expected)
                self.assertNotIn("A、B",str(result))


if __name__=="__main__":
    unittest.main(verbosity=2)
