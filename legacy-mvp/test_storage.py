"""Run directly for ephemeral SQLite or use infra/test_postgres.py for a temporary PG cluster."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from unittest.mock import Mock, patch

if os.getenv("STARPLUS_TEST_POSTGRES")!="1":
    os.environ.update(STARPLUS_TEST_SQLITE="1",STARPLUS_DATABASE_URL="",STARPLUS_PUBLIC="0",REDIS_URL="")
import backend
import store
import catalog
import retrieval
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from vault import transform, file_transform


class Storage(unittest.TestCase):
    def test_data_override_cannot_enable_database(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(store,"DATA",Path(directory)):
            for flag,public,redis_url in (("","0",""),("1","1",""),("1","0","redis://example.invalid")):
                with patch.dict(os.environ, STARPLUS_DATABASE_URL="", STARPLUS_TEST_SQLITE=flag,
                                STARPLUS_PUBLIC=public, REDIS_URL=redis_url):
                    with self.assertRaises(RuntimeError):
                        store.initialize()
                    with self.assertRaises(RuntimeError), store.db(True):
                        self.fail("Unexpected database connection")
                    self.assertEqual(list(Path(directory).iterdir()),[])

    @classmethod
    def setUpClass(cls):
        if os.getenv("STARPLUS_TEST_POSTGRES") != "1":
            directory = tempfile.TemporaryDirectory()
            cls.addClassCleanup(directory.cleanup)
            env = patch.dict(os.environ, {"STARPLUS_DATABASE_URL": ""})
            folder = patch.object(store, "DATA", Path(directory.name))
            for p in (env, folder):
                p.start()
                cls.addClassCleanup(p.stop)
        store.initialize()
        # Simulate an installation created before the native PG metadata and
        # recommendation columns existed. Keep a live version and a later draft.
        cls.legacy_id = str(uuid4())
        cls.legacy = json.dumps(dict(id=cls.legacy_id,subject="物理",grade=12,stem="旧版测试",
                                     media_urls=["https://example.invalid/photo"],difficulty=3,
                                     answer="内部答案",solution="旧版解析",codes=[]),ensure_ascii=False)
        with store.db(True) as c:
            for sql in catalog.DDL:
                c.execute(sql)
            c.execute("""INSERT INTO questions(id,draft,live,version,revision,content_hash,subject,grade,stem_plain)
                         VALUES (?,?,?,1,2,?,'物理',12,'旧版测试')""",
                      (cls.legacy_id,cls.legacy.replace("旧版测试","修订草稿"),cls.legacy,cls.legacy_id))
            c.execute("""INSERT INTO catalog_history(kind,code,version,body,created)
                         VALUES ('question',?,1,?,'2025-01-01')""",(cls.legacy_id,cls.legacy))
        catalog.init_catalog()
        catalog.init_catalog()
        store.initialize()
        backend.migrate_reviews()
        retrieval.warmup()
        cls.addClassCleanup(retrieval.shutdown)

    def test_upgrade(self):
        with store.db() as c:
            row = c.execute("SELECT draft,live,version,revision FROM questions WHERE id=?",(self.legacy_id,)).fetchone()
            self.assertEqual(row["live"],self.legacy)
            self.assertIn("修订草稿",row["draft"])
            self.assertEqual(tuple(row)[2:],(1,2))
            self.assertEqual(c.execute("SELECT body FROM catalog_history WHERE code=?",
                                       (self.legacy_id,)).fetchone()[0], self.legacy)
            if backend.dsn():
                self.assertEqual(c.execute("SELECT version_num FROM starplus_alembic_version").fetchone()[0],
                                 "0003_stage")
                uid,published,media = c.execute("""SELECT business_id,published,media_urls FROM questions
                                                  WHERE id=?""",(self.legacy_id,)).fetchone()
                self.assertEqual(str(uid),self.legacy_id)
                self.assertEqual(published,json.loads(self.legacy))
                self.assertEqual(media,published["media_urls"])
                self.assertEqual(c.execute("""SELECT jsonb_typeof(common_pitfalls),jsonb_typeof(general_tips)
                                            FROM exam_points WHERE code='M701'""").fetchone()[0],"array")
        if backend.dsn():
            with store.db(True) as c:
                c.execute("""INSERT INTO sp_book(uid,stem,subject,grade,diagnosis,due,stage)
                             VALUES ('test','x','数学',7,'注意移项','2026-01-01',0)""")
                self.assertEqual(c.execute("SELECT ai_diagnosis FROM user_mistakes WHERE user_id='test'").fetchone()[0],
                                 {"summary":"注意移项"})

    def test_recommendation_approval(self):
        body = catalog.Question(stem="如何合并同类项：9x+12x？",subject="数学",grade=7,
                                answer="21x",solution="系数相加",source="test")
        reply = '{"picks":[{"index":1,"confidence":0.86},{"index":2,"confidence":0.7}]}'
        with patch("catalog.model"), patch("models.ask",return_value=reply):
            proposed = catalog.suggest(body,use_model=True)
        body.codes = proposed["codes"]
        self.assertEqual(proposed["confidence"], {body.codes[0]:0.86})
        self.assertIsNone(catalog.lookup(body.stem,body.subject,body.grade))
        with store.db(True) as c:
            key = catalog.save(c,body,True)
            score, source = c.execute("""SELECT confidence,tagged_by FROM question_exam_points
                                        WHERE question_id=?""",(key,)).fetchone()
            self.assertAlmostEqual(score, 0.86)
            self.assertEqual(source,"ai_reviewed")

    def test_embedding_transport(self):
        import httpx
        requests = []
        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self,*args):
                pass
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                requests.append((self.client_address,self.headers.get("Authorization"),self.headers.get("Cookie")))
                status = int(self.path[1:])
                self.send_response(status)
                self.send_header("Content-Length","2" if status==200 else "0")
                self.send_header("Set-Cookie","test=one")
                if status!=200:
                    self.send_header("Connection","close")
                if status==307:
                    self.send_header("Location","/200")
                self.end_headers()
                if status==200:
                    self.wfile.write(b"{}")
        with ThreadingHTTPServer(("127.0.0.1",0),Handler) as local:
            thread = threading.Thread(target=local.serve_forever,daemon=True)
            thread.start()
            url = f"http://127.0.0.1:{local.server_port}/"
            try:
                for key in ("one","two"):
                    self.assertEqual(retrieval._embedding_http(url+"200",b"{}",{"Authorization":key},2),b"{}")
                self.assertEqual(requests[0][0],requests[1][0])
                self.assertEqual(requests[1][1:],("two",None))
                for status in ("401","307"):
                    with self.assertRaises(ValueError):
                        retrieval._embedding_http(url+status,b"{}",{},2)
                self.assertEqual(len(requests),4)
                with patch.object(retrieval._embedding_client(url),"send",side_effect=httpx.ReadTimeout("test")):
                    with self.assertRaisesRegex(ValueError,"超时"):
                        retrieval._embedding_http(url+"200",b"{}",{},2)
            finally:
                local.shutdown()
                thread.join(2)
        with patch("retrieval._has_published",return_value=False),patch("retrieval._embeddings") as encode:
            self.assertEqual(retrieval._retrieve("题","数学",7,"",10,True)[2],"empty")
            encode.assert_not_called()

    def test_preprocessing_permissions(self):
        app=FastAPI()
        def denied():
            raise HTTPException(403)
        def tags(request:Request):
            if request.headers.get("x-admin")!="editor":
                raise HTTPException(403)
        catalog.install(app,denied,lambda:"test",tags)
        with TestClient(app,base_url="http://testserver/api/admin/",headers={"x-admin":"editor"}) as client:
            self.assertEqual(client.get("questions/example").status_code,200)
            self.assertEqual(client.get("questions").status_code,200)
            self.assertEqual(client.get("graph").status_code,200)
            self.assertEqual(client.post("nodes",json={}).status_code,403)
            stem="去括号 3(x-123)=5"
            body=dict(items=[dict(subject="数学",grade=7,stem=stem)],auto_tag=True)
            reply='{"picks":[{"index":1,"confidence":0.91,"reason":"有括号"}]}'
            with patch("catalog.model"),patch("models.ask",return_value=reply) as ask:
                self.assertEqual(client.post("questions/import",json=body).status_code,200)
                for _ in range(50):
                    row=next(q for q in client.get("questions").json()["items"] if q["stem"]==stem)
                    if row["preprocessing"]["status"] not in ("pending","running"):
                        break
                    time.sleep(.1)
                catalog.stop_preprocessing()
                ask.assert_called_once()
            job=row["preprocessing"]
            self.assertEqual(job["status"],"proposed")
            self.assertTrue(job["recommendation_id"])
            self.assertFalse(row["live"])
            self.assertEqual(row["codes"],[])
            with patch("retrieval.schedule_sync"):
                self.assertEqual(client.delete("questions/"+row["id"]+"?revision=1").status_code,200)

    def test_stage_batch_and_latest_revision(self):
        """T11. A grade-8 question may use a grade-9 point, never a high-school point."""
        self.assertEqual([retrieval.school_stage(n) for n in (1,6,7,9,10,12,None,0)],
                         ["primary","primary","junior_high","junior_high","high_school","high_school",None,None])
        point = dict(code="T11",subject="数学",grade=9,topic="相似三角形判定",name="相似三角形判定",
                     tip="寻找等角",pitfall="对应顺序")
        item = catalog.Question(stem="在△ABC中，怎样判定两三角形相似？",subject="数学",
                    grade=8,answer="内部答案",solution="内部解析",source="验收",codes=["T11"])
        with store.db(True) as c:
            c.execute("INSERT INTO points(code,draft,live) VALUES(?,?,?)",
                      ("T11",catalog.encode(point),catalog.encode(point)))
            catalog.record_point(c,point)
            key = catalog.save(c,item,True)
        self.assertTrue(retrieval.sync()["ok"])
        with store.db() as c:
            if backend.dsn():
                self.assertEqual(c.execute("SELECT school_stage FROM exam_points WHERE code='T11'").fetchone()[0],
                                 "junior_high")
                for table in ("haystack_questions_vec","haystack_exam_points_vec"):
                    self.assertEqual(c.execute(f"""SELECT count(*) FROM {table} WHERE
                        meta->>'school_stage' IS DISTINCT FROM starplus_stage((meta->>'grade_level')::int)""").fetchone()[0],0)
                self.assertFalse(c.execute("SELECT 1 FROM retrieval_pending").fetchone())
            tracked=Mock(wraps=c,spec=type(c))
            docs = retrieval._batch(tracked,"数学","junior_high",item.stem,"","",{})
            self.assertEqual(tracked.execute.call_count,1)
            self.assertIn(key,[d["key"] for d in docs["questions"]])
        points,related = retrieval.for_solution(item.stem,"数学",7,question_id=key)
        self.assertEqual(points[0]["code"],"T11")
        self.assertNotIn(key,str(related))
        self.assertNotIn("内部答案",str((points,related)))
        self.assertNotIn("T11",str(retrieval.for_solution(item.stem,"数学","high_school")))
        self.assertNotIn("T11",str(retrieval.for_solution(item.stem,"物理",None)))
        self.assertIn("T11",str(retrieval.for_solution(item.stem,"数学",None)))
        point["pitfall"]="新发布的易错点"
        with store.db(True) as c:
            catalog.record_point(c,point)
            c.execute("UPDATE points SET live=? WHERE code='T11'", (catalog.encode(point),))
        points,_ = retrieval.for_solution(item.stem,"数学","junior_high")
        self.assertEqual(points[0]["common_pitfalls"],["新发布的易错点"])
        stop = threading.Event()
        stop.set()
        with patch("retrieval.db",side_effect=AssertionError("cancelled")):
            self.assertEqual(retrieval.for_solution(item.stem,"数学",None,cancelled=stop),([],[]))

    def test_tag_review_safety(self):
        """T05. Reject expired choices and protect human labels."""
        body = catalog.Question(stem="去括号：2(3x+14)=8x",subject="数学",grade=8,answer="14",
                                solution="根据分配律展开",source="验收",codes=["M702"])
        with store.db(True) as c:
            body.id=catalog.save(c,body,True)
        body.revision=1
        matches=dict(points=[dict(code="M701"),dict(code="M702")],questions=[])
        def suggest(reply):
            with patch("catalog.model"), patch("models.ask",return_value=json.dumps(reply)) as ask, \
                 patch("retrieval.search",return_value=matches):
                result=catalog.suggest(body,use_model=True)
                self.assertNotIn("M701",ask.call_args.args[2])
                self.assertNotIn("answer",ask.call_args.args[2])
                return result
        for picks in ([],[dict(index=8,confidence=.98)], [dict(index=1,confidence=.74)],
                      [dict(index="1",confidence=1)], [dict(index=1,confidence=1.1)]):
            result=suggest(dict(picks=picks))
            self.assertTrue(result["needs_review"])
            self.assertEqual(result["codes"],[])
        proposal=dict(picks=[dict(index=1,confidence=.8,reason="分配律"),
                             dict(index=1,confidence=.91,reason="乘数分配到每一项"),
                             dict(index=9,confidence=1)])
        result=suggest(proposal)
        self.assertEqual(result["reasons"],{"M701":"乘数分配到每一项"})
        self.assertEqual(result["codes"],["M701"])
        body.codes=["M701"]
        with self.assertRaises(HTTPException),store.db(True) as c:
            catalog.save(c,body,True)
        body.codes=["M701","M702"]
        with store.db(True) as c:
            c.execute("UPDATE catalog_tag_reviews SET created=0 WHERE id=?",(body.recommendation_id,))
        with self.assertRaises(HTTPException),store.db(True) as c:
            catalog.save(c,body,True)
        suggest(proposal)
        with store.db(True) as c:
            point=catalog.points(c)["M701"]
            catalog.record_point(c,dict(point,tip="临时改变"))
            catalog.record_point(c,point)
        with self.assertRaises(HTTPException),store.db(True) as c:
            catalog.save(c,body,True)
        suggest(proposal)
        with store.db(True) as c:
            catalog.save(c,body,True)
            tags=dict(c.execute("SELECT point_code,tagged_by FROM question_exam_points WHERE question_id=?",
                                (body.id,)))
        self.assertEqual(tags,{"M701":"ai_reviewed","M702":"editor"})

    def test_graph_and_semantic_suggestions(self):
        with store.db() as c:
            rows = catalog.expand_graph(c,["M706"],"数学",7,"",20)
            self.assertTrue(any(q["prerequisite_depth"]>0 for q in rows))
            self.assertTrue(all(q["subject"]=="数学" and q["grade"]==7 and "answer" not in q for q in rows))
            q = catalog.student_view(c.execute("SELECT live FROM questions WHERE subject='数学' LIMIT 1").fetchone()[0])
        query = catalog.Question(stem="求未知量的值。",subject="数学",grade=7)
        hits = dict(points=[], questions=[dict(q,vector_score=.91)],source="haystack-pgvector-embedding")
        with patch("retrieval.search",return_value=hits) as search:
            result = catalog.suggest(query,semantic=True)
            self.assertTrue(search.call_args.kwargs["allow_external"])
            self.assertEqual(result["similar"][0]["method"],"semantic")
            hits["questions"][0]["vector_score"]=.2
            self.assertEqual(catalog.suggest(query,semantic=True)["similar"],[])

    def test_roundtrip(self):
        with store.db(True) as c:
            mid = c.execute("INSERT INTO models(config,sealed) VALUES (?,?)",
                            ('{"name":"local","url":"http://localhost:8000","model":"a"}',
                             transform(b"secret", True))).lastrowid
            self.assertEqual(store.model(c, mid).key, "secret")
            row = c.execute("SELECT * FROM models WHERE id=?", (mid,)).fetchone()
            self.assertEqual(dict(row)["id"], row[0])
            self.assertNotIn(b"secret", row["sealed"])
            c.execute("DELETE FROM models WHERE id=?", (mid,))
        key = store.DATA / "test.key"
        token = file_transform(b"secret", True, key)
        self.assertEqual(file_transform(token, False, key), b"secret")
        with self.assertRaises(ValueError):
            file_transform(b"bad", False, key)

    def test_protection(self):
        for sql in ("UPDATE points SET live=NULL", "UPDATE points SET code='changed'",
                    "UPDATE points SET live='{}'", "DELETE FROM points"):
            with self.assertRaises((sqlite3.IntegrityError,backend.IntegrityError)):
                with store.db(True) as c:
                    c.execute(sql + " WHERE code='M701'")
        if not backend.dsn():
            with self.assertRaises((sqlite3.IntegrityError,backend.IntegrityError)), store.db(True) as c:
                c.execute("INSERT OR REPLACE INTO points(code) VALUES('M701')")
        with store.db() as c:
            self.assertEqual(c.execute("SELECT code FROM points WHERE code=? COLLATE NOCASE", ("m701",)).fetchone()[0], "M701")

    def test_publish(self):
        report = retrieval.rebuild()
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["changed"], report["questions"] + report["points"])
        self.assertEqual(retrieval.sync()["changed"], 0)
        self.assertEqual(retrieval.health()["pending"], 0)
        stem = "分配律 2(x+43)=30"
        item = catalog.Question(stem=stem, subject="数学", grade=7, codes=["M701"], source="test",
                                answer="private-answer", solution="private-solution")
        with store.db(True) as c:
            key = catalog.save(c, item, False)
        item.id, item.revision = key, 1
        self.assertNotIn(key, str(retrieval.search(stem, "数学", 7)))
        with store.db(True) as c:
            catalog.save(c, item, True)
        self.assertEqual(retrieval.health()["pending"], 1)
        self.assertEqual(retrieval.sync()["changed"], 1)
        result = retrieval.search(stem, "数学", 7, "去括号")
        self.assertEqual(result["questions"][0]["id"], key)
        self.assertEqual(result["points"][0]["code"], "M701")
        self.assertNotIn("private-", str(result))
        self.assertNotIn(key, str(retrieval.search(stem, "物理", 7)))
        self.assertNotIn(key, str(retrieval.search(stem, "数学", 8)))
        if backend.dsn():
            self.assertEqual(result["source"], "haystack-pgvector-ngram")
            hits, _, _ = retrieval._retrieve(stem, "数学", 7, "", 10, False)
            self.assertGreater(hits["questions"][key][1], 0.999)
            self.assertTrue(hits["points"])
            self.assertTrue(all(q["subject"]=="数学" and q["grade"]==7 for q in result["questions"]))
            with store.db() as c:
                self.assertEqual(c.execute("""SELECT count(*) FROM exam_points p
                    LEFT JOIN haystack_exam_points_vec v ON p.id::text=v.id
                    WHERE v.id IS NULL OR jsonb_typeof(v.meta->'knowledge_codes')<>'array'""").fetchone()[0],0)
                self.assertIn("K02",c.execute("SELECT meta FROM haystack_questions_vec WHERE id=?",
                                              (key,)).fetchone()[0]["knowledge_codes"])
                self.assertEqual(c.execute("""SELECT count(*) FROM pg_indexes WHERE
                   indexname IN ('haystack_questions_vec_hnsw','haystack_exam_points_vec_hnsw')
                   AND indexdef LIKE '%USING hnsw%'""").fetchone()[0], 2)
                self.assertNotIn("private-", str(c.execute(
                    "SELECT content,meta FROM haystack_questions_vec WHERE id=?", (key,)).fetchone()))
            with ThreadPoolExecutor(max_workers=6) as requests:
                results = list(requests.map(lambda _:retrieval.search(stem,"数学",7),range(12)))
            self.assertTrue(all(r["source"]=="haystack-pgvector-ngram" for r in results))
            with store.db() as c:
                n = c.execute("""SELECT count(*) FROM pg_stat_activity
                                 WHERE application_name='starplus-vector'""").fetchone()[0]
                self.assertTrue(2<=n<=6,n)
            with patch("backend_vector.retrieve", side_effect=TimeoutError):
                fallback = retrieval.search(stem, "数学", 7)
                self.assertEqual(fallback["source"], "lexical")
                self.assertEqual(fallback["questions"][0]["id"], key)
        with store.db(True) as c:
            c.execute("UPDATE questions SET live=NULL WHERE id=?", (key,))
        self.assertNotIn(key, str(retrieval.search(stem, "数学", 7)))
        self.assertEqual(retrieval.sync()["removed"], 1)

    def test_external_consent(self):
        if not backend.dsn():
            self.skipTest("PostgreSQL only")
        with store.db(True) as c:
            mid = c.execute("INSERT INTO models(config,sealed) VALUES (?,?)",
                            ('{"name":"fake","url":"https://example.invalid/v1","model":"a"}', b"")).lastrowid
            c.execute("UPDATE settings SET model_id=? WHERE kind='embedding'", (mid,))

        def respond(url,payload,headers,timeout):
            data = json.loads(payload)
            self.assertEqual(data["dimensions"], 768)
            # Controlled encoder fixture. The two texts deliberately share no
            # characters. The score and filtering still run through pgvector.
            result = [{"index":i, "embedding":retrieval._local_vector(
                        "旧版测试" if s=="重新措辞" else s)} for i,s in enumerate(data["input"])]
            return json.dumps({"data":result}).encode()
        try:
            with patch("retrieval._embedding_http",side_effect=respond) as build:
                self.assertTrue(retrieval.rebuild()["ok"])
                build.reset_mock()
                self.assertEqual(retrieval.search("学生题干", "数学", 7)["source"], "lexical")
                build.assert_not_called()
                result = retrieval.search("学生题干", "数学", 7, allow_external=True)
                self.assertEqual(result["source"], "haystack-pgvector-embedding")
                build.assert_called_once()
                query = catalog.Question(stem="重新措辞",subject="物理",grade=12)
                self.assertEqual(catalog.suggest(query)["similar"],[])
                build.assert_called_once()
                matched = catalog.suggest(query,semantic=True)["similar"]
                self.assertEqual(len(matched),1)
                self.assertEqual(matched[0]["id"],self.legacy_id)
                self.assertEqual(matched[0]["method"],"semantic")
                self.assertEqual(matched[0]["score"],1)
                self.assertNotIn("修订草稿",str(matched))
                self.assertNotIn("内部答案",str(matched))
                build.side_effect = TimeoutError
                self.assertFalse(retrieval.rebuild()["ok"])
                self.assertFalse(retrieval.health()["ok"])
        finally:
            with store.db(True) as c:
                c.execute("UPDATE settings SET model_id=NULL WHERE kind='embedding'")
                c.execute("DELETE FROM models WHERE id=?", (mid,))
            self.assertTrue(retrieval.sync()["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
