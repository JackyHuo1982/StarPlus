"""Exercise a disposable Compose environment. Never run against an existing installation."""
import argparse
import json
import secrets
import subprocess
from pathlib import Path
import httpx

root=Path(__file__).resolve().parents[1]


def main(project,port):
    if not project.startswith("starplus_verify") or not project.replace("_","").isalnum():
        raise SystemExit("This script is for an isolated starplus_verify instance only.")
    url="http://127.0.0.1:"+str(port)
    def run(*args):
        return subprocess.check_output(["docker","compose","-p",project,"exec","-T",*args],cwd=root,text=True).strip()
    headers={"X-StarPlus":"1","Origin":url}
    with httpx.Client(base_url=url,headers=headers,trust_env=False,timeout=50) as c:
        health=c.get("/healthz").raise_for_status().json()
        assert health["mode"]=="public" and health["database"]=="postgres"
        assert c.get("/api/book").status_code==401
        assert c.get("/api/admin/state").status_code==401
        assert c.get("/admin").status_code==c.get("/").status_code==200
        assert "fileFingerprint" in c.get("/static/common.js").raise_for_status().text
        print("Nginx, API, access control OK")
        key=run("api","cat","/var/lib/starplus/admin.key")
        auth={"X-Admin":key}
        stats=c.get("/api/admin/index",headers=auth).raise_for_status().json()
        print("Index",stats["source"],stats["points"],stats["questions"])
        assert stats["ok"] and stats["pending"]==0 and stats["source"].startswith("haystack-pgvector-")
        assert stats["points"]==stats["questions"]==0, "Use a fresh disposable Compose project"
        assert run("redis","redis-cli","ping")=="PONG"
        username="student"+secrets.token_hex(6)
        c.post("/api/account/register",json={"username":username,"password":secrets.token_hex(12)}).raise_for_status()
        assert c.get("/api/me").json()["user"]["username"]==username
        assert "sp_public_session" in c.cookies and "sp_session" not in c.cookies
        def solve(body):
            with c.stream("POST","/api/v2/solve/stream",json=body) as res:
                res.raise_for_status()
                assert "text/event-stream" in res.headers["content-type"]
                events={}
                for line in res.iter_lines():
                    if line.startswith("event: "):
                        event=line[7:]
                    if line.startswith("data: "):
                        events[event]=json.loads(line[6:])
                return events

        events=solve({"stem":"3(x-2)=12","action":"solve","request_id":secrets.token_hex(16)})
        assert "warning" not in events and events["exam_points_ready"]==[]
        assert events["solve_done"]["status"]=="solved"
        assert all(events["llm_chunk"]["solution"][field] for field in ("idea","steps","answer","pitfalls"))
        run_id=events["solve_done"]["solve_id"]
        event=dict(feedback_id=secrets.token_hex(16),solve_id=run_id,step_id="s1",level="understood",revision=1)
        for duplicate in [False,True]:
            saved=c.post("/api/v2/telemetry/step-feedback",json=event).raise_for_status().json()
            assert saved["duplicate"]==duplicate and saved["current"]
        assert c.get("/api/book").json()["stats"]["total"]==0
        print("Empty catalog, direct solution and feedback deduplication OK")
        # Create only the test point needed by the legacy completion and cache checks.
        endpoint="/api/admin/point/publish"
        point=dict(create=True,code="SMOKE01",topic="去括号",name="去括号",
                   tip="将解代入原方程。",pitfall="注意括号。")
        c.post(endpoint,headers=auth,json=point).raise_for_status()
        stats=c.post("/api/admin/index/sync",headers=auth,json={}).raise_for_status().json()
        assert stats["ok"] and stats["pending"]==0 and stats["points"]==1 and stats["questions"]==0
        assert stats["source"].startswith("haystack-pgvector-")
        body={"stem":"3(x-2)=12","attempt":"6","action":"step","request_id":secrets.token_hex(16)}
        c.post("/api/book/save",json=body).raise_for_status()
        events=solve(body)
        assert events["verify_done"]["seq"]==events["verification_done"]["seq"]+1
        assert {k:v for k,v in events["verify_done"].items() if k!="seq"}=={k:v for k,v in events["verification_done"].items() if k!="seq"}
        assert events["verify_done"]["result"]=="passed",events.keys()
        assert events["exam_points_ready"][0]["code"]==point["code"] and events["solve_done"]["status"]=="done"
        sid=events["solve_done"]["solve_id"]
        assert run("redis","redis-cli","get","sp:run:"+sid)=="done"
        assert not run("redis","redis-cli","--scan","--pattern","sp:points:*"), "published content must come from PG"
        c.post("/api/finish",json=dict(body,solve_id=sid)).raise_for_status()
        assert c.get("/api/book").json()["stats"]["total"]==1
        assert c.get("/api/v2/solves/"+sid).json()["status"]=="done"
        print("Student, SSE, SymPy, points, session, book OK")
        original=events["exam_points_ready"][0]
        tip="请逐步检查。"+secrets.token_hex(5)
        c.post(endpoint,headers=auth,json=dict(original,tip=tip)).raise_for_status()
        try:
            points=solve(dict(body,request_id=secrets.token_hex(16)))["exam_points_ready"]
            assert any(p["code"]==point["code"] and p["tip"]==tip for p in points),points
        finally:
            c.post(endpoint,headers=auth,json=original).raise_for_status()
        with c.stream("POST","/api/v2/solve/stream",json=dict(body,request_id=secrets.token_hex(16))) as res:
            for line in res.iter_lines():
                if line.startswith("data: "):
                    current=json.loads(line[6:])["solve_id"]
                    c.post("/api/v2/solves/"+current+"/cancel",json={}).raise_for_status()
                    break
        assert c.get("/api/v2/solves/"+current).json()["status"]=="cancelled"
        assert run("redis","redis-cli","get","sp:run:"+current)=="cancelled"
        print("Point cache refresh, cancellation OK")
        assert int(run("redis","redis-cli","dbsize"))>0
        c.post("/api/account/logout",json={}).raise_for_status()
        assert c.get("/api/book").status_code==401
        print("Redis throttle, logout OK")


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--project",default="starplus_verify")
    p.add_argument("--port",type=int,default=8080)
    args=p.parse_args()
    main(args.project,args.port)
