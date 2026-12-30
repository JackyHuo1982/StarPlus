"""Stream, retry and projection contract for the multi-question route."""
import json
from contextlib import nullcontext
import unittest
from unittest.mock import patch

import models
import solution
import tutoring
from multi_solution import frames, PartStream


def question():
    return tutoring.Turn(subject="数学",stem="给定数列。（1）求和。（2）证明。",grade=11,common_stem="给定数列。",
                         sub_questions=[dict(id="q1",number="（1）",content="求和。",type="计算题"),
                                        dict(id="q2",number="（2）",content="证明。",type="证明题")],
                         model_id=1,action="solve")


def response(k):
    return dict(id=f"q{k}",status="solved",idea="逐项代入。",
                steps=[r'代入 $x_{1}=\sqrt{2}$。','注意字符串 "}"。'],
                answer="结论成立。",pitfalls=["要先核对条件。"])


class Multi(unittest.TestCase):
    def test_same_proof_with_shorter_narration(self):
        a,b=response(1),response(2)
        a["steps"]=["长证明。",r"\[F'(t)=e^t\left[1+t^3\right].\]", "P'(t)=1+2t+t^2，P''(t)=2+2t+0。"]
        b["steps"]=["简写。","F'(t)=e^t[1+t^3]，P'(t)=1+2t+t^2，P''(t)=2+2t+0>0。"]
        self.assertTrue(solution.repeated_method(a,b))


    def test_nested_leaves_only_resume_and_review_with_ancestor_conditions(self):
        b=question()
        b.sub_questions[1].update(content="若存在极值点。",children=[
            dict(id="q2_1",number="①",content="求参数。",type="计算题"),
            dict(id="q2_2",number="②",content="设参数为正。",type="解答题",children=[
                dict(id="q2_2_1",number="Ⅰ",content="求零点。",type="计算题"),
                dict(id="q2_2_2",number="Ⅱ",content="证明不等式。",type="证明题")])])
        ids=["q1","q2_1","q2_2_1","q2_2_2"]
        def provider(cfg,prompt,payload,stream,on_delta):
            rows=payload.splitlines()
            questions=json.loads(rows[0])["sub_questions"]
            self.assertEqual([item["id"] for item in questions],ids if on_delta.reasoning_effort=="minimal" else ids[2:])
            self.assertEqual([a["content"] for a in questions[-1]["ancestors"]],["若存在极值点。","设参数为正。"])
            if on_delta.reasoning_effort=="minimal":
                self.assertFalse(questions[0].get("ancestors"))
                on_delta('{"parts":['+json.dumps(response(1))+','+json.dumps(response("2_1"))+',')
                raise models.OutputLimit("中断")
            self.assertEqual(json.loads(payload)["remaining_ids"],ids[2:])
            self.assertNotIn("求和。",payload)
            self.assertEqual([x["id"] for x in json.loads(payload)["completed"]],ids[:2])
            return json.dumps(dict(parts=[response("2_2_1"),response("2_2_2")]))
        with patch("solution.review_issue",return_value=None) as review:
            result,events,n=self.run_model(provider,b)
        self.assertEqual(n,2)
        self.assertEqual([e["part_id"] for e in events if e["event"]=="part_done"],ids)
        self.assertEqual(review.call_args.args[0],"给定数列。\n若存在极值点。\n设参数为正。\n证明不等式。")
        content=result["solution"]
        self.assertEqual(content["sub_questions"],b.sub_questions)
        self.assertIn("（2）②Ⅱ",content["answer"])
        self.assertEqual(content,solution.reference(dict(structured_solution=content),[]))

    def test_targeted_previous_parts(self):
        b=question()
        b.intent="alternative"
        b.part_id="q2_2"
        b.stem="公共条件。父问条件。证明。"
        b._part_context=[dict(id="q2_1",number="①",answer="参数为正。")]
        request=tutoring.compile_request(b,"解题")
        self.assertIs(request.schema,models.SOLUTION_SCHEMA)
        payload=json.loads(request.messages[1]["content"])
        self.assertEqual(payload["previous_parts"],b._part_context)
        self.assertNotIn("sub_questions",payload)

    def test_public_fields_arrive_before_part_finishes(self):
        events=[]
        done=[]
        stream=PartStream(question(),done,events.append,"minimal")
        stream('{"parts":[{"id":"q1","status":"solved","idea":"先化')
        self.assertFalse(events)
        stream('简"')
        self.assertEqual([x["event"] for x in events],["part_start","part_idea"])
        stream(r',"steps":["代入 $x_{1}=\\sqrt{2}$","仍未闭合')
        self.assertEqual(events[-1]["event"],"part_step")
        self.assertEqual(events[-1]["index"],0)
        stream('。"],"answer":"暂未核对"')
        self.assertEqual([x["index"] for x in events if x["event"]=="part_step"],[0,1])
        self.assertFalse(done)
        self.assertNotIn("暂未核对",repr(events))
        stream(',"pitfalls":["取值需非负。"]}')
        self.assertEqual(events,list(frames(done[0])))

    def test_unsafe_and_wrong_ids_never_previewed(self):
        for prefix in ('{"id":"q2","status":"solved","idea":"求和。"',
                       '{"id":"q1","status":"solved","idea":"<script>"',
                       '{"id":"q1","status":"missing","idea":"缺条件"'):
            events=[]
            stream=PartStream(question(),[],events.append,"minimal")
            stream('{"parts":['+prefix)
            self.assertFalse(events)

    def test_same_or_conflicting_resume_preserves_first(self):
        for changed in [False,True]:
            def provider(cfg,prompt,payload,stream,on_delta):
                if on_delta.reasoning_effort=="minimal":
                    prefix=json.dumps(response(2)).split(', "answer"')[0]
                    on_delta('{"parts":['+json.dumps(response(1))+','+prefix)
                    raise models.OutputLimit("中断")
                last=response(2)
                if changed:last["steps"][1]="再整理各项。"
                raw=json.dumps(dict(parts=[response(1),last]))
                for ch in raw:on_delta(ch)
                return raw
            r,events,n=self.run_model(provider)
            self.assertEqual(n,2)
            self.assertEqual([x for x in events if x["part_id"]=="q1"],list(frames(r["solution"]["parts"][0])))
            q2=[x for x in events if x["part_id"]=="q2"]
            resets=[i for i,x in enumerate(q2) if x["event"]=="part_reset"]
            self.assertEqual(len(resets),int(changed))
            self.assertEqual(q2[resets[0]+1 if changed else 0:],list(frames(r["solution"]["parts"][1])))

    def run_model(self,provider,b=None):
        events=[]
        with (patch("tutoring.db",return_value=nullcontext(None)),
              patch("tutoring.setting",return_value={"model_id":1,"body":"解题"}),
              patch("tutoring.model",return_value=models.Model(name="测试",url="https://example.org",model="test")),
              patch("tutoring.ask",side_effect=provider) as calls):
            result=tutoring._direct(b or question(),"test",None,"",events.append)
        return result,events,calls.call_count

    def test_atomic_stream_and_reference(self):
        def provider(cfg,prompt,payload,stream,on_delta):
            self.assertIs(on_delta.solution_schema,models.MULTI_SCHEMA)
            self.assertEqual(on_delta.reasoning_effort,"minimal")
            self.assertIn("sub_questions",json.loads(payload))
            self.assertIn("前问",prompt)
            raw=json.dumps(dict(parts=[response(1),response(2)]),ensure_ascii=False)
            for ch in raw:on_delta(ch)
            return raw
        r,events,n=self.run_model(provider)
        self.assertEqual(n,1)
        content=r["solution"]
        self.assertEqual(events,[f for p in content["parts"] for f in frames(p)])
        self.assertEqual(content,solution.reference(dict(structured_solution=content),[]))
        self.assertEqual([f["index"] for f in events if f["event"]=="part_step"],[0,1,0,1])

    def test_resume_only_unfinished(self):
        def provider(cfg,prompt,payload,stream,on_delta):
            if on_delta.reasoning_effort=="minimal":
                on_delta('{"parts":['+json.dumps(response(1))+',{"id":"q2","idea":"断')
                raise models.OutputLimit("截断")
            self.assertEqual(json.JSONDecoder().raw_decode(payload.splitlines()[-1])[0]["remaining_ids"],["q2"])
            return json.dumps(dict(parts=[response(2)]))
        r,events,n=self.run_model(provider)
        self.assertEqual(n,2)
        self.assertEqual([f["part_id"] for f in events if f["event"]=="part_done"],["q1","q2"])
        self.assertEqual(r["resumed_parts"],1)

    def test_missing_and_out_of_order(self):
        def provider(*a,**kw):
            return json.dumps(dict(parts=[dict(response(1),status="missing",idea="缺少数列的定义。"),response(2)]))
        r,events,n=self.run_model(provider)
        self.assertTrue(r["partial"])
        self.assertEqual(r["solution"]["parts"][1]["status"],"solved")
        r,events,n=self.run_model(lambda *a,**kw:json.dumps(dict(parts=[response(2),response(1)])))
        self.assertEqual(r["status"],"unavailable")
        self.assertEqual(events,[])

    def test_independently_confirmed_missing_tail(self):
        b=question()
        b._missing_tail="最后一问缺少备选条件。"
        r,events,n=self.run_model(lambda *a,**kw:json.dumps(dict(parts=[response(1)])),b)
        self.assertEqual(n,1)
        self.assertTrue(r["partial"])
        self.assertEqual(events[-1]["part"]["idea"],b._missing_tail)

    def test_exhausted_retries_retract_only_unfinished(self):
        def provider(cfg,prompt,payload,stream,on_delta):
            before=json.dumps(response(1))+',' if on_delta.reasoning_effort=="minimal" else ""
            on_delta('{"parts":['+before+json.dumps(response(2)).split(', "answer"')[0])
            raise models.OutputLimit("截断")
        r,events,n=self.run_model(provider)
        self.assertEqual(n,2)
        self.assertEqual(r["status"],"unavailable")
        self.assertEqual([x["part_id"] for x in events if x["event"]=="part_done"],["q1"])
        self.assertEqual([x["part_id"] for x in events if x["event"]=="part_reset"],["q2"])
        self.assertEqual(events[-1]["event"],"part_reset")

    def test_legacy_missing_tail_is_retained(self):
        b=question()
        b._missing_tail="最后一问缺少备选条件。"
        r,events,n=self.run_model(lambda *a,**kw:json.dumps(response(1)),b)
        self.assertEqual(n,1)
        self.assertTrue(r["partial"])
        self.assertEqual(events[-1]["part"]["idea"],b._missing_tail)

    def test_targeted_followup_single_schema(self):
        b=question()
        b.intent="followup"
        b.part_id="q2"
        self.assertIs(tutoring.compile_request(b,"解题").schema,models.SOLUTION_SCHEMA)
