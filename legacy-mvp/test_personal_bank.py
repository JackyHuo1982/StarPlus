"""Student-owned copies, isolated with the release suite's test database."""
import json
import time
import unittest
from unittest.mock import patch
import base64
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_release import db, media, photo, member, events, S
import personal_bank as bank


BASE="/api/v2/my-questions"


class PersonalBank(unittest.TestCase):
    def test_tree_snapshot(self):
        from multi_solution import project
        base=self.run_fixture(diagram=False)
        sid=base.rsplit("/",1)[1]
        children=[dict(id=f"q1_{n}",number=f"({n})",content=f"求 {n} 与 25 的和。",type="计算题")
                  for n in (1,2)]
        tree=[dict(id="q1",number="一、",type="计算题",content="按要求计算。",children=children)]
        parts=[dict(q,status="solved",idea="列出加法算式。",steps=["按位相加得出答案。"],
                    answer=str(25+n),pitfalls=["看清运算符。"]) for n,q in enumerate(children,1)]
        with db(True) as c:
            log=json.loads(c.execute("SELECT events FROM sp_runs WHERE id=?",(sid,)).fetchone()[0])
            log[1][1].update(sub_questions=tree,common_stem="完成下列问题。")
            log[-2][1]["solution"]=project(parts,tree)
            for key,code in [("q1","M704"),("q1_1","ghost"),("q1_2","M701")]:
                log.insert(-1,["part_exam_points",dict(part_id=key,points=[{"code":code}])])
            c.execute("UPDATE sp_runs SET events=? WHERE id=?",(json.dumps(log),sid))
        saved=self.client.post(base).json()
        q=self.client.get(BASE+"/"+saved["id"]).json()
        self.assertEqual(q["part_codes"],{"q1":["M704"],"q1_1":[],"q1_2":["M701"]})
        self.assertEqual(q["solution"]["sub_questions"],tree)
        self.assertEqual(q["solution"]["parts"][1]["ancestors"][0]["id"],"q1")

    def test_multipart_snapshot_and_point_whitelist(self):
        from multi_solution import project
        base=self.run_fixture(diagram=False)
        sid=base.rsplit("/",1)[1]
        questions=[dict(id=f"q{n}",number=f"({n})",content=f"求 {n} 与 25 的和。",type="计算题")
                   for n in (1,2)]
        parts=[dict(q,status="solved",idea="列出加法算式。",steps=["按位相加得出答案。"],
                    answer=str(25+n),pitfalls=["看清运算符。"]) for n,q in enumerate(questions,1)]
        with db(True) as c:
            log=json.loads(c.execute("SELECT events FROM sp_runs WHERE id=?",(sid,)).fetchone()[0])
            log[1][1].update(sub_questions=questions,common_stem="完成下列问题。")
            log[-2][1]["solution"]=project(parts)
            log.insert(-1,["part_exam_points",dict(part_id="q1",points=[{"code":"ghost"}])])
            log.insert(-1,["part_exam_points",dict(part_id="q2",points=[{"code":"M704"}])])
            c.execute("UPDATE sp_runs SET events=? WHERE id=?",(json.dumps(log),sid))
        q=self.client.post(base).json()
        self.assertEqual(q["part_codes"],{"q1":[],"q2":["M704"]})
        self.assertEqual(q["solution"],project(parts))
        self.assertEqual(self.client.get(BASE+"/"+q["id"]).json()["sub_questions"],questions)

    def setUp(self):
        self.owner=self.uid=uuid4().hex
        self.links={}
        app=FastAPI()
        bank.install(app,lambda:self.uid,lambda uid,keys:self.links)
        self.client=TestClient(app)
        self.addCleanup(self.client.close)

    def run_fixture(self,photo=b"original",diagram=True,answer="42",intent="solve",
                    state="solved",partial=False,reset=False,failed=False):
        sid=uuid4().hex
        asset=media.save(self.owner,photo) if photo else ""
        log=[["solve_started",{"intent":intent}],
             ["perception_done",dict(is_question=True,school_stage="junior_high",
                                     question_type="填空题",has_diagram=diagram)]]
        if photo and diagram:
            crop=media.save(self.owner,b"crop",True)
            log.append(["diagram_ready",dict(cropped_diagrams=["/api/assets/"+crop])])
        log.extend([["exam_points_ready",[dict(code="M701",name="假名称"),dict(code="ghost")]],
                    ["llm_chunk",dict(status="solved",partial=partial,
                                      solution=dict(idea="思路",steps=["步骤"],answer=answer,pitfalls=["易错"]))]])
        if reset:
            log.append(["llm_reset",{}])
        if failed:
            log.append(["verification_done",{"result":"failed"}])
        log.append(["solve_done",dict(status="solved")])
        with db(True) as c:
            c.execute("""INSERT INTO sp_runs(id,uid,rid,stem,subject,grade,asset,created,state,events)
                         VALUES (?,?,?,?,?,?,?,?,?,?)""",(sid,self.owner,sid,"求 25% 的值","数学",7,asset,
                                                          int(time.time()),state,json.dumps(log)))
        return BASE+"/"+sid

    def test_text_edit_retains_only_owned_photo(self):
        sid=self.run_fixture(diagram=False).split("/")[-1]
        start=dict(intent="edit",parent_solve_id=sid)
        self.assertEqual(bank._edited_photo(self.owner,start),[b"original"])
        self.assertEqual(bank._edited_photo("other",start),[])
        self.assertEqual(bank._edited_photo(self.owner,dict(start,intent="solve")),[])

    def test_owner_snapshot_and_expiry(self):
        path=self.run_fixture()
        result=self.client.post(path,json={"stem":"伪造","solution":{"answer":"0"}})
        self.assertEqual(result.status_code,200,result.text)
        item=result.json()
        self.assertEqual(item["solution"]["answer"],"42")
        self.assertEqual(item["stem"],"求 25% 的值")
        self.assertEqual(item["codes"],["M701"])
        self.assertNotEqual(item["points"][0]["name"],"假名称")
        self.assertEqual(item["status"],"private")
        detail=BASE+"/"+item["id"]
        self.uid=uuid4().hex
        self.assertEqual(self.client.post(path).status_code,404)
        self.assertEqual(self.client.get(BASE).json()["total"],0)
        for url in [detail,*item["media_urls"]]:
            self.assertEqual(self.client.get(url).status_code,404)
        self.uid=self.owner
        with db(True) as c:
            c.execute("DELETE FROM sp_runs WHERE uid=?",(self.uid,))
            c.execute("UPDATE sp_media SET expires=1 WHERE uid=?",(self.uid,))
        self.assertEqual(self.client.post(path).json(),item)
        self.links[item["id"]]={"status":"pending"}
        self.assertEqual(self.client.get(detail).json()["status"],"pending")
        self.assertEqual([self.client.get(url).content for url in item["media_urls"]],[b"original",b"crop"])
        self.assertEqual(self.client.get(BASE,params={"q":"_"}).json()["total"],0)
        self.assertEqual(self.client.get(BASE,params={"q":"%"}).json()["items"][0]["status"],"pending")

    def test_first_solution_immutable_and_different_diagrams_distinct(self):
        first=self.client.post(self.run_fixture()).json()
        same=self.client.post(self.run_fixture(intent="alternative",answer="new")).json()
        self.assertEqual(first,same)
        other=self.client.post(self.run_fixture(photo=b"different")).json()
        self.assertNotEqual(first["id"],other["id"])
        self.assertEqual(self.client.get(BASE).json()["total"],2)

    def test_registered_photo_route_from_sse(self):
        client=member("bank"+uuid4().hex[:12])
        self.addCleanup(client.close)
        raw=base64.b64decode(photo.split(",",1)[1])
        meta=dict(is_question=True,subject="数学",grade=None,school_stage="junior_high",
                  question_type="填空题",stem="如图，求三角形面积。",has_diagram=True,
                  asset_id=uuid4().hex+"00000000",_original=raw,uncertain=[],cropped_diagrams=[])
        result=dict(status="solved",message="作高。",solution=dict(idea="作高。",steps=["底乘高除以二。"],
                                                              answer="6",pitfalls=["记得除以二。"]))
        with (patch("media.perceive",return_value=meta),patch("sessions.lookup",return_value=None),
              patch("sessions.find",return_value=([],[])),patch("sessions.lesson",return_value=result)):
            completed=events(client.post(S,json=dict(image=photo,action="solve")))["solve_done"]
        self.assertEqual(completed["status"],"solved",completed)
        saved=client.post(BASE+"/"+completed["solve_id"]).raise_for_status().json()
        self.assertEqual(saved["solution"],result["solution"])
        self.assertEqual(client.get(saved["media_urls"][0]).content,raw)

    def test_reject_incomplete_and_allow_text_only(self):
        for options in [dict(state="running"),dict(intent="followup"),dict(partial=True),
                        dict(answer=""),dict(reset=True),dict(photo=None),dict(failed=True)]:
            with self.subTest(options=options):
                self.assertEqual(self.client.post(self.run_fixture(**options)).status_code,409)
        self.assertEqual(self.client.get(BASE).json()["total"],0)
        valid=self.client.post(self.run_fixture(intent="edit",photo=None,diagram=False))
        self.assertEqual(valid.json()["media_urls"],[])
