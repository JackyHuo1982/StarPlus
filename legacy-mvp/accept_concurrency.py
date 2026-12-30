"""Windows test runner. Disposable PostgreSQL + Redis, two local API processes.
python accept_concurrency.py [--live] [--count 50] --output PATH
Live mode bills the existing model accounts. Never write student data to the source DB.
"""
import argparse, asyncio, base64, hashlib, json, os, re, secrets, socket, subprocess, sys, tempfile, time
from contextlib import contextmanager, ExitStack
from pathlib import Path
import httpx, psycopg
from live_photos import sandbox_database

def serve(port,mode):
    import server, models, retrieval, catalog, uvicorn
    # No offline jobs in this snapshot of the published index.
    retrieval.schedule_sync=catalog.schedule_preprocessing=lambda:None
    if mode=="mock":
        def ask(cfg,system,content,**opts):
            if system.endswith(models.GUARDS["vision"]):
                time.sleep(.25)
                return json.dumps(dict(is_question=True,subject="math",grade="high_school",
                    question_type="calc",stem_md="已知等差数列首项为3，公差为2，求第十项。",has_diagram=False,boxes=[],uncertain=[]))
            time.sleep(.4)
            return json.dumps(dict(idea="用等差数列通项公式。",steps=["从第一项到第十项有九次递增。","代入得 $3+9\\times 2=21$。"],answer="21",pitfalls=["注意下标。"]))
        def embed(url,payload,*args):
            time.sleep(.8)
            return json.dumps(dict(data=[dict(index=i,embedding=[1]*768) for i,_ in enumerate(json.loads(payload)["input"])]))
        models._ask=ask
        retrieval._embedding_http=embed
        retrieval.warm_embedding_connection=lambda:None
    uvicorn.run(server.app,host="127.0.0.1",port=port,access_log=False,log_level="warning")

@contextmanager
def cache():
    cid=subprocess.check_output(["docker","run","--rm","--pull=never","-d","-p","127.0.0.1::6379","redis:7-alpine"],text=True).strip()
    try:
        port=int(subprocess.check_output(["docker","port",cid,"6379/tcp"],text=True).strip().split(":")[-1])
        yield f"redis://127.0.0.1:{port}/0"
    finally:
        subprocess.run(["docker","stop","-t","1",cid],stdout=subprocess.DEVNULL,check=True)

def seed(directory,pg,redis,n):
    import windows_runtime,backend
    windows_runtime.configure()
    source=psycopg.connect(backend.dsn(),options="-c default_transaction_read_only=on")
    assert pg!=backend.dsn()
    for k in list(os.environ):
        if k.startswith("STARPLUS_"):del os.environ[k]
    os.environ.update(STARPLUS_DATA=directory,STARPLUS_DATABASE_URL=pg,STARPLUS_PUBLIC="1",REDIS_URL=redis)
    import server,backend_vector
    assert server.DATA.resolve()==Path(directory).resolve()
    for kind in backend_vector.TABLES:
        backend_vector.update(kind,[],[],None,False)
    tokens=[secrets.token_hex(32) for _ in range(n)]
    with source,psycopg.connect(pg) as c:
        assert not c.execute("select count(*) from models").fetchone()[0]
        c.execute("truncate questions cascade")
        for row in source.execute("select id,config,sealed from models where id in (select model_id from settings)"):
            c.execute("insert into models(id,config,sealed) values (%s,%s,%s)",row)
        for k,m,b in source.execute("select s.kind,s.model_id,p.body from settings s left join prompts p on p.id=s.active"):
            pid=c.execute("insert into prompts(kind,body) values(%s,%s) returning id",(k,b)).fetchone()[0] if b else None
            c.execute("""insert into settings(kind,model_id,active,draft) values(%s,%s,%s,%s)
               on conflict(kind) do update set model_id=excluded.model_id,active=excluded.active,draft=excluded.draft""",(k,m,pid,b))
        assert c.execute("select count(*) from models").fetchone()[0]==4
        for table in ("points","questions","knowledge_nodes","exam_point_knowledge_map","retrieval_config",*backend_vector.TABLES.values()):
            cols=[r[0] for r in c.execute("select column_name from information_schema.columns where table_schema='public' and table_name=%s and is_generated='NEVER' order by ordinal_position",(table,))]
            names=",".join('"'+x+'"' for x in cols)
            c.execute("truncate "+table+" cascade")
            where=" where live is not null" if table in ("points","questions") else ""
            with source.cursor().copy(f"COPY (SELECT {names} FROM {table}{where}) TO STDOUT") as out,c.cursor().copy(f"COPY {table} ({names}) FROM STDIN") as dest:
                for block in out:dest.write(block)
            c.execute("analyze "+table)
        for t in tokens:
            uid=secrets.token_hex(16)
            c.execute("insert into sp_accounts values(%s,%s,'!',7,1,%s)",(uid,uid,int(time.time())))
            c.execute("insert into sp_sessions values(%s,%s,%s)",(hashlib.sha256(t.encode()).hexdigest(),uid,int(time.time())+1800))
    backend.shutdown()
    return tokens

def start(stack,mode):
    with socket.socket() as s:
        s.bind(("127.0.0.1",0))
        port=s.getsockname()[1]
    proc=subprocess.Popen([sys.executable,"-B",__file__,"worker",str(port),mode])
    def stop():
        if proc.poll() is None:proc.terminate()
        proc.wait(timeout=12)
    stack.callback(stop)
    url=f"http://127.0.0.1:{port}"
    with httpx.Client(trust_env=False,timeout=2) as client:
        for _ in range(160):
            if proc.poll() is not None:break
            try:
                if client.get(url+"/healthz").json().get("mode")=="public":return url
            except httpx.HTTPError:pass
            time.sleep(.25)
    raise RuntimeError("worker startup failed")

async def batch(urls,tokens,photos,path,admin,overflow=False,reviewed=None):
    rows=[];samples=[]
    async with httpx.AsyncClient(trust_env=False,timeout=480,limits=httpx.Limits(max_connections=160)) as client:
        async def run(i,t):
            num,img=photos[i%len(photos)]
            rid=secrets.token_hex(16)
            row=dict(i=i,photo=num,worker=i%2,launch=round(time.monotonic()-start,4))
            try:
                r=await client.post(urls[i%2]+"/api/v2/solve/stream",headers={"Cookie":"sp_public_session="+t,"X-StarPlus":"1"},
                        json=dict(image=img,action="solve",request_id=rid))
                row["http"]=r.status_code
                r.raise_for_status()
                for line in r.text.splitlines():
                    if line.startswith("event:"):ev=line[6:].strip()
                    if not line.startswith("data:"):continue
                    v=json.loads(line[5:])
                    if ev=="solve_started":
                        assert v["request_id"]==rid
                        row["id"]=v["solve_id"]
                    if ev=="solve_queued":row["queued"]=True
                    if ev=="needs_confirmation":row["concerns"]=v.get("uncertain",[])[:4]
                    if ev=="llm_chunk" and v.get("status")=="unavailable":row["unavailable"]=v.get("message","")[:120]
                    if ev=="warning":row["warning"]=str(v)[:120]
                    if ev=="exam_points_ready":row["points"]=len(v)
                    if ev=="llm_chunk" and v.get("solution"):
                        row["answer"]=bool(v["solution"].get("answer"))
                    if ev=="solve_done":
                        assert v["solve_id"]==row["id"]
                        for k in ("status","failure_reason","model_used","queue_wait_ms","timing_ms","retrieval_status","retrieval_source"):
                            if k in v:row[k]=v[k]
                # Only use a manually checked transcription with the identical original.
                # This exercises the normal student correction route, never supplies an answer.
                if row.get("status")=="needs_confirmation" and reviewed and num in reviewed:
                    row["initial_status"]=row["status"]
                    row["photo_elapsed"]=round(time.monotonic()-start,3)
                    corrected=await client.post(urls[i%2]+"/api/v2/solve/text/stream",
                        headers={"Cookie":"sp_public_session="+t,"X-StarPlus":"1"},
                        json=dict(action="solve",intent="edit",parent_solve_id=row["id"],source_revision=1,
                                  stem=reviewed[num],model_id=2,embedding_id=3,request_id=secrets.token_hex(16)))
                    corrected.raise_for_status()
                    for line in corrected.text.splitlines():
                        if line.startswith("event:"):ev=line[6:].strip()
                        if not line.startswith("data:"):continue
                        v=json.loads(line[5:])
                        if ev=="exam_points_ready":row["points"]=len(v)
                        if ev=="llm_chunk" and v.get("solution"):row["answer"]=bool(v["solution"].get("answer"))
                        if ev=="solve_done":
                            row["corrected_id"]=v["solve_id"]
                            for k in ("status","model_used","retrieval_status","retrieval_source","timing_ms"):
                                if k in v:row[k]=v[k]
            except Exception as exc:row["error"]=type(exc).__name__
            row["elapsed"]=round(time.monotonic()-start,3)
            rows.append(row)
            if len(rows)%10==0 or row.get("status")!="solved":print(len(rows),num,row.get("status"),row.get("warning",""),row.get("error",""),flush=True)
        async def monitor():
            while True:
                try:
                    r=await client.get(urls[0]+"/api/admin/load",headers={"X-Admin":admin},timeout=3)
                    r.raise_for_status()
                    samples.append(dict(sec=round(time.monotonic()-start,2),stats=r.json()))
                except Exception as e:samples.append(dict(error=type(e).__name__))
                if len(rows)==len(tokens):return
                await asyncio.sleep(.5)
        start=time.monotonic()
        await asyncio.gather(monitor(),*(run(i,t) for i,t in enumerate(tokens)))
    path.write_text(json.dumps(dict(rows=rows,samples=samples),ensure_ascii=False),"utf8")
    print("Completed",len(rows),"solved",sum(r.get("status")=="solved" for r in rows),flush=True)
    assert len({r["id"] for r in rows})==len(tokens)
    rejected=[r for r in rows if r.get("failure_reason")=="overload"]
    assert bool(rejected)==overflow
    assert all(r.get("status")=="solved" and r.get("answer") for r in rows if r not in rejected)
    assert all(not r.get("answer") and r["status"]=="failed" and r["warning"] for r in rejected)
    assert samples and all("stats" in s and s["stats"]["queue"]["active"]<=s["stats"]["queue"]["capacity"] for s in samples)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--live",action="store_true")
    ap.add_argument("--count",type=int,choices=range(1,101),default=50)
    ap.add_argument("--output",type=Path,required=True)
    ap.add_argument("--overflow",action="store_true",help="mock only, deliberately limit waiting positions to 5")
    ap.add_argument("--reviewed",type=Path,help="Optional JSON of checked text by original SHA-256")
    a=ap.parse_args()
    if a.live and a.overflow:ap.error("overflow only with mock models")
    files={m[1]:p for p in (Path.home()/"Downloads"/"测试图片").glob("*.png") if (m:=re.search(r"_(\d{3})_",p.name))}
    photos=[(k,"data:image/png;base64,"+base64.b64encode(files[k].read_bytes()).decode()) for k in
            "252 253 254 255 256 260 262 263 269 270 271 277 278 279 280 281 286 287 288 327 329 330 331 332 257".split()]
    approved=json.loads(a.reviewed.read_text("utf8")) if a.reviewed else {}
    reviewed={k:approved[d] for k,_ in photos if (d:=hashlib.sha256(files[k].read_bytes()).hexdigest()) in approved}
    with ExitStack() as stack:
        folder=stack.enter_context(tempfile.TemporaryDirectory())
        pg=stack.enter_context(sandbox_database())
        redis=stack.enter_context(cache())
        tokens=seed(folder,pg,redis,a.count)
        if a.overflow:os.environ["STARPLUS_SOLVE_QUEUE"]="5"
        print("Ready",flush=True)
        urls=[start(stack,"live" if a.live else "mock") for _ in range(2)]
        asyncio.run(batch(urls,tokens,photos,a.output,(Path(folder)/"admin.key").read_text("ascii").strip(),a.overflow,reviewed))

if __name__=="__main__":
    if sys.argv[1:2]==["worker"]:serve(int(sys.argv[2]),sys.argv[3])
    else:main()
