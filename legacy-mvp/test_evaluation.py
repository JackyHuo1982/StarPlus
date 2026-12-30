"""Offline task boundaries, DSPy selection and blind scoring with deterministic replies."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from test_release import admin,A,db
from evaluation import compile_candidate,evaluate_candidates,validate
from store import setting
from types import SimpleNamespace


class Evaluation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        role=admin.post(A+"models/0",json=dict(name="offline",model="offline",
            url="http://127.0.0.1:1/v1")).raise_for_status().json()["id"]
        admin.post(A+"assign",json=dict(vision=None,coach=role)).raise_for_status()

    def test_tasks(self):
        sol=dict(idea="比较条件。",steps=["比较两侧。"],answer="B",pitfalls=["注意单位。"])
        data=dict(subject="物理",school_stage="junior_high",question_type="选择题",
                  stem="给出两组数据。",approved=True,**sol,step="比较两侧。",explanation="单位相同才可比较。")
        for task in ("solve","explain_hint","explain_deep"):
            with self.subTest(task=task):
                with self.assertRaises(ValueError):
                    validate([dict(data,approved=False)],task)
                proposal=compile_candidate([data],task,1)
                self.assertIn("物理",proposal)
                self.assertEqual("pitfalls" in proposal,task=="solve")
                with self.assertRaises(ValueError):
                    evaluate_candidates(task,[data],[data],"a","b")
                def predict(cfg,system,text,**kw):
                    if kw.get("stream"):
                        return json.dumps(sol,ensure_ascii=False) if task=="solve" else data["explanation"]
                    return '{"a":2,"b":4,"reason":"步骤清楚"}'
                with patch("models.ask",side_effect=predict) as model:
                    report=evaluate_candidates(task,[data],[dict(data,stem="比较这组数据。")],"a",proposal)
                    self.assertEqual(model.call_count,3)
                    self.assertTrue(report["improved"])
                    self.assertEqual(report["items"][0]["group"],("物理","junior_high","选择题",False))
                with db() as c:
                    self.assertEqual(setting(c,task)["draft"],setting(c,task)["body"])

    def test_solve_draft_is_scoped(self):
        import evaluation
        data=dict(subject="物理",school_stage="junior_high",question_type="选择题",
                  stem="观察数据。",approved=True,idea="比较。",steps=["统一单位。"],
                  answer="A",pitfalls=["单位。"])
        args=SimpleNamespace(task="solve",count=1,draft=True,benchmark=None,evaluate=False)
        with db() as c:
            before=dict(setting(c,"solve"))
        with self.assertRaises(ValueError):
            evaluation.solve_plugin([data,dict(data,subject="数学")])
        evaluation.offline(args,[data])
        with db() as c:
            row=setting(c,"rule:physics_choice")
            self.assertEqual(row["body"],"")
            draft=row["draft"]
            self.assertIn(data["stem"],draft)
            self.assertEqual(dict(setting(c,"solve")),before)
        with self.assertRaises(ValueError):
            evaluation.solve_draft(args,[data],"不能覆盖草稿")
        path=A+"rules/preview"
        sample=dict(subject="物理",question_type="选择题",school_stage="junior_high",stem="独立题目")
        base=admin.post(path,json=sample).raise_for_status().json()
        def preview(subject):
            return admin.post(path,json={**sample,"subject":subject,"draft_kind":"rule:physics_choice",
                                         "draft_text":draft}).raise_for_status().json()
        self.assertNotIn(data["stem"],base["prompt"])
        self.assertIn(data["stem"],preview("物理")["prompt"])
        self.assertNotIn(data["stem"],preview("数学")["prompt"])
        for change in (dict(school_stage="high_school"),dict(has_diagram=True)):
            result=admin.post(path,json={**sample,**change,"draft_kind":"rule:physics_choice",
                                         "draft_text":draft}).raise_for_status().json()
            self.assertNotIn(data["stem"],result["prompt"])
            self.assertIn("研究对象",result["prompt"])
        with db() as c:
            initial=setting(c,"rule:physics_choice")["active"]
        admin.post(A+"rules/physics_choice/publish",json=dict(text=draft,evidence="检查插件范围")).raise_for_status()
        self.assertEqual(admin.post(path,json=sample).json(),preview("物理"))
        admin.post(A+f"restore/{initial}",json={}).raise_for_status()
        self.assertEqual(admin.post(path,json=sample).json(),base)

    def test_release_record_and_rollback(self):
        path=A+"prompt/explain_hint/"
        old=admin.get(A+"state").json()["roles"]["explain_hint"]["active"]
        admin.post(path+"publish",json=dict(text="只提示关键前提。",evidence="已审核步骤推导")).raise_for_status()
        state=admin.get(A+"state").json()
        version=state["roles"]["explain_hint"]["active"]
        self.assertNotEqual(old,version)
        self.assertEqual(next(v["evidence"] for v in state["versions"] if v["id"]==version),"已审核步骤推导")
        admin.post(A+f"restore/{old}",json={}).raise_for_status()
        self.assertEqual(admin.get(A+"state").json()["roles"]["explain_hint"]["active"],old)


if __name__=="__main__":
    unittest.main(verbosity=2)
