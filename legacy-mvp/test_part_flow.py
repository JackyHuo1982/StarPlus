"""Integration checks using the disposable server in test_solutions."""
from unittest.mock import patch
from uuid import uuid4
import unittest
import json
from test_solutions import frames,client,db
from test_multi_solution import response
from question_parts import split


class PartFlow(unittest.TestCase):
    def test_followup_uses_leaf_labels_from_perception(self):
        import sessions
        stem="材料。（1）比较概率。（2）设硬币均匀。（ⅰ）求熵。（ⅱ）求证上界。"
        meta=split(stem,[{"number":"(ii)","type":"proof","question_subtype":"概率统计分析"}])
        meta.update(question_type="综合题",question_subtype="综合解答")
        # A legacy result may omit task labels even when the perception tree has them.
        part=dict(id="q2_2",status="solved",idea="原思路",type="综合题")
        events=[["solve_started",{}],["perception_done",meta],["llm_chunk",{"solution":{"parts":[part]}}]]
        parent=dict(state="solved",subject="数学",stem=stem,grade=11,events=json.dumps(events))
        for intent in ("alternative","followup"):
            turn=sessions.Turn(part_id="q2_2",intent=intent,parent_solve_id="parent")
            with patch.object(sessions,"owned",return_value=parent):
                sessions.parent_context(turn,"test")
            self.assertEqual(turn.question_type,"证明题")
            self.assertNotIn("question_subtype",turn.model_dump())
            self.assertIn("设硬币均匀",turn.stem)
            self.assertNotIn("比较概率",turn.stem)

    def test_numbering_is_not_always_a_question(self):
        self.assertFalse(split("根据要求作文。要求：（1）自拟题目；（2）不少于800字。"))
        self.assertFalse(split("判断下列结论：①求和合理；②证明正确。"))
        self.assertFalse(split("求 f(1)+f(2) 的值。"))
        self.assertFalse(split("已知 f(1)为正且 f(2)为负。"))
        self.assertEqual([s["number"] for s in split("读图，完成小题。\n4. 根本热源\n5. 大气分层")["sub_questions"]],["4.","5."])
        self.assertEqual([s["id"] for s in split("材料（Ⅰ）求值（Ⅱ）证明结论")["sub_questions"]],["q1","q2"])
        self.assertEqual([s["type"] for s in split("已知函数。(1)求值。(2)证明：单调。")["sub_questions"]],["计算题","证明题"])

    def test_same_step_different_question(self):
        cfg=dict(name="part test",model="loopback",url="http://127.0.0.1:1/v1")
        mid=client.post("/api/admin/models/0",json=cfg).raise_for_status().json()["id"]
        client.post("/api/admin/assign",json={"coach":mid,"vision":None}).raise_for_status()
        data=dict(stem="公共条件。（1）求第一项。（2）求第二项。",grade=11,model_id=mid,
                  action="solve",sub_questions=[{"id":"q1","content":"伪造"}])
        reply=json.dumps(dict(parts=[response(1),response(2)]))
        with patch("tutoring.ask",return_value=reply):
            events=frames(data)
        last=dict(events)["solve_done"]
        self.assertEqual(last["status"],"solved")
        self.assertNotIn("伪造",str(dict(events)["perception_done"]))
        self.assertEqual([(p["part_id"],p["step_id"]) for name,p in events if name=="part_step"],
                         [("q1","s1"),("q1","s2"),("q2","s1"),("q2","s2")])
        sid=last["solve_id"]
        for key in ("q1","q2","q3"):
            r=client.post("/api/v2/telemetry/step-feedback",json=dict(solve_id=sid,revision=last["revision"],
                step_id="s1",level="understood",part_id=key,feedback_id=uuid4().hex))
            self.assertEqual(r.status_code,409 if key=="q3" else 200,r.text)
        with db() as c:
            self.assertEqual({r[0] for r in c.execute("SELECT step_id FROM step_feedback_logs WHERE solve_id=? AND current_flag=1",(sid,))},{"q1:s1","q2:s1"})
        with patch("tutoring.ask",return_value=json.dumps(response(2))):
            more=dict(frames(dict(action="solve",part_id="q2",parent_solve_id=sid,intent="followup",
                                  attempt="为什么？",model_id=mid)))
        self.assertIn("第二项",more["perception_done"]["stem"])
        self.assertNotIn("第一项",more["perception_done"]["stem"])

