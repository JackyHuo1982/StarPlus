"""Check persisted traces are private and separate from the student event log."""
import json
import time
from unittest import TestCase
from unittest.mock import patch
from test_solutions import client, db, frames, image, server
import solve_trace
import sessions

class Traces(TestCase):
    def test_roundtrip_with_call(self):
        sid=sessions.new_id()
        t=solve_trace.Trace(sid)
        with solve_trace.span("model_call",role="coach",body={"headers":{"secret":"bad"},"messages":[{"content":"原始提示词"}]}) as call:
            call.mark("headers")
            call.mark("first_content")
        t.close("solved","数学","填空题")
        t.save()
        with db() as c:
            row=c.execute("SELECT payload FROM sp_solve_traces WHERE solve_id=?",(sid,)).fetchone()
            self.assertNotIn("原始提示词",row["payload"])
        uri="/api/admin/traces/"+sid
        self.assertEqual(client.get(uri,headers={"x-admin":"wrong"}).status_code,401)
        a=client.get(uri).raise_for_status().json()["spans"][-1]
        self.assertIn("headers",a["marks"])
        self.assertNotIn("headers",a["attrs"]["body"])
        self.assertIn("原始提示词",str(a["attrs"]))
        with db(True) as c:
            c.execute("UPDATE sp_solve_traces SET created=? WHERE solve_id=?",(int(time.time())-87000,sid))
        self.assertEqual(client.get(uri).status_code,404)
        sessions.expire()
        with db() as c:
            self.assertFalse(c.execute("SELECT * FROM sp_solve_traces WHERE solve_id=?",(sid,)).fetchone())

    def test_telemetry(self):
        events=frames(dict(stem="2x+1=7",subject="数学",action="solve",grade=7))
        sid=dict(events)["solve_done"]["solve_id"]
        self.assertNotIn("model_call",str(events))
        uri="/api/v2/solves/"+sid+"/timings"
        self.assertEqual(client.post(uri,json=dict(stream_end=-1)).status_code,422)
        body=dict(stream_end=400,first_event=100)
        client.post(uri,json=body).raise_for_status()
        client.post(uri,json=dict(stream_end=800)).raise_for_status()
        data=client.get("/api/admin/traces/"+sid).raise_for_status().json()
        self.assertEqual(data["client"],body)
        self.assertTrue({"queue","search","solve","configuration","final_event"}.issubset({x["name"] for x in data["spans"]}))

    def test_instrumentation_failure_does_not_hide_answer(self):
        with patch("solve_trace.vault.transform",side_effect=ValueError("no vault")):
            events=frames(dict(stem="2x+1=7",subject="数学",action="solve",grade=7))
        self.assertEqual(dict(events)["solve_done"]["status"],"solved")
