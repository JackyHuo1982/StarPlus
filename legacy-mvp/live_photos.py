"""Opt-in live acceptance. Uses the original files, the configured model profiles and an isolated question bank."""
import argparse, asyncio, contextvars, hashlib, json, os, re, tempfile, threading, time
from pathlib import Path
from collections import Counter, defaultdict
from contextlib import contextmanager
import subprocess,secrets
from playwright.async_api import async_playwright
import uvicorn

ROOT=Path(__file__).resolve().parent
calls=defaultdict(list)
case=contextvars.ContextVar('photo',default='unknown')
started=time.monotonic()
SUBJECTS=("数学","物理","化学","语文","英语","生物","地理","历史","道德与法治")
IMAGE_TYPES={".jpg",".jpeg",".png",".webp"}


def photo_rows(args):
    """Validate the entire selection before accessing Docker or model profiles."""
    photos=args.photos.resolve(strict=True)
    folder=photos if photos.is_dir() else photos.parent
    if args.output.resolve()==folder:
        raise ValueError("请将报告存放在原图目录以外的独立目录。")
    rows=[]
    if args.pack:
        if args.grade is not None or args.subject is not None:
            raise ValueError("使用 --pack 时，年级和学科由题图清单提供。")
        if not photos.is_dir():
            raise ValueError("使用 --pack 时请指定原图目录。")
        from photo_pack import load
        pack=args.pack.resolve(strict=True)
        if pack.is_file() and pack.name=="pack.json":
            pack=pack.parent
        _,items=load(pack,photos)
        for item in items:
            ident=str(int(item["id"]))
            path=next(photos.glob(f"*_{ident}_*.png"))
            # Never pass curated stems, solutions or grading keys to the test.
            rows.append(dict(id=ident,path=path,grade=int(item["grade"]),subject=item["subject"],
                             fingerprint=item["fingerprint"]))
    else:

        paths=sorted(photos.iterdir()) if photos.is_dir() else [photos]
        for path in paths:
            if not path.is_file() or path.suffix.lower() not in IMAGE_TYPES:
                continue
            fingerprint=hashlib.sha256(path.read_bytes()).hexdigest()
            numbers=re.findall(r"(?<=_)[0-9]+(?=_)",path.stem)
            ident=numbers[-1] if numbers else path.stem if path.stem.isascii() and path.stem.isdecimal() else fingerprint[:16]
            rows.append(dict(id=ident,path=path,grade=args.grade,subject=args.subject,fingerprint=fingerprint))
        counts=Counter(row["id"] for row in rows)
        for row in rows:
            if counts[row["id"]]>1:
                row["id"]=hashlib.sha256(row["path"].name.encode("utf8")).hexdigest()[:16]
    if not rows:
        raise ValueError("没有可测试的 JPG、PNG 或 WebP 原图。")
    ids={r["id"] for r in rows}
    if len(ids)!=len(rows):
        raise ValueError("图片编号重复，请调整文件名或单独指定文件。")
    if args.only and set(args.only)-ids:
        raise ValueError("--only 包含不存在的图片编号。")
    pending=[]
    for row in rows:
        if args.only and row["id"] not in args.only:
            continue
        if args.pack and (row["grade"] not in range(1,13) or row["subject"] not in SUBJECTS):
            raise ValueError("请核对清单中的年级和学科。")
        if row["path"].stat().st_size>12_000_000:
            raise ValueError("请使用 12 MB 以内的原图。")
        target=args.output/(row["id"]+".json")
        if target.exists():
            if json.loads(target.read_text("utf8")).get("sha256")!=row["fingerprint"]:
                raise ValueError("输出目录已包含同编号的其他图片，请更换目录。")
            continue
        pending.append(row)
    return pending


@contextmanager
def sandbox_database():
    import psycopg
    def docker(*args,**kw):
        return subprocess.check_output(["docker",*args],text=True,**kw).strip()
    if not docker("context","inspect","--format","{{.Endpoints.docker.Host}}").startswith(("npipe://","unix://")):
        raise RuntimeError("Local Docker only")
    password=secrets.token_hex(24)
    cid=docker("run","-d","--rm","--pull=never","--tmpfs","/var/lib/postgresql/data",
               "-p","127.0.0.1::5432","-e","POSTGRES_PASSWORD","pgvector/pgvector:pg16",
               env=dict(os.environ,POSTGRES_PASSWORD=password))
    try:
        port=int(docker("port",cid,"5432/tcp").split(":")[-1])
        dsn=f"postgresql://postgres:{password}@127.0.0.1:{port}/postgres"
        for _ in range(80):
            try:
                with psycopg.connect(dsn,connect_timeout=2) as c:
                    c.execute("CREATE EXTENSION vector")
                    print("Temporary PG",c.execute("select extversion from pg_extension where extname='vector'").fetchone(),flush=True)
                break
            except psycopg.OperationalError:
                time.sleep(.25)
        else:raise RuntimeError("Temporary PostgreSQL not ready")
        yield dsn
    finally:
        docker("stop","-t","3",cid)

def trace(role,fun):
    def wrapped(*args,**kwargs):
        entry=dict(role=role,ok=False)
        calls[case.get()].append(entry)
        now=time.monotonic()
        entry["at"]=round(now-started,4)
        try:
            result=fun(*args,**kwargs)
            entry["ok"]=True
            if role=="search":
                entry["source"]=result["source"]
                entry["ranks"]=[[r["code"],r["lexical_score"],r["vector_score"]] for r in result["points"]]
            if role=="embedding":entry["items"]=len(result)
            if role=="resolve":entry["hit"]=bool(result)
            if role in ("vision","text","diagram"):entry["model"]=args[0].model
            return result
        except Exception as e:
            entry["error"]=type(e).__name__
            if isinstance(e,ValueError):entry["detail"]=str(e)[:140]
            if e.__cause__ or e.__context__:entry["cause"]=type(e.__cause__ or e.__context__).__name__
            raise
        finally:
            entry["sec"]=round(time.monotonic()-now,2)
    return wrapped

def install(directory,pg,normal=False):
    import psycopg,windows_runtime,backend
    windows_runtime.configure()
    source=psycopg.connect(backend.dsn(),connect_timeout=4)
    source.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    if not pg or pg==backend.dsn():
        raise RuntimeError("Disposable PostgreSQL instance required")
    for key in list(os.environ):
        if key.startswith("STARPLUS_") or key=="REDIS_URL":del os.environ[key]
    os.environ["STARPLUS_DATA"]=directory
    if pg:os.environ["STARPLUS_DATABASE_URL"]=pg
    import server,media,tutoring,retrieval,sessions,backend
    from store import db,DATA
    assert DATA.resolve()==Path(directory).resolve() and DATA.resolve()!=(ROOT/'data').resolve()
    with db(True) as c:
        if backend.dsn()!=pg or c.execute("SELECT count(*) FROM models").fetchone()[0]:
            raise RuntimeError("Expected empty test DB")
        c.execute("TRUNCATE questions CASCADE")
        c.executemany("INSERT INTO models(id,config,sealed) VALUES (?,?,?)",source.execute("SELECT id,config,sealed FROM models"))
        for role,mid,text in source.execute("SELECT s.kind,s.model_id,p.body FROM settings s LEFT JOIN prompts p ON p.id=s.active"):
            pid=c.execute("INSERT INTO prompts(kind,body) VALUES (?,?)",(role,text)).lastrowid if text else None
            c.execute("INSERT INTO settings(kind,model_id,active,draft) VALUES (?,?,?,?) ON CONFLICT(kind) DO UPDATE SET model_id=excluded.model_id,active=excluded.active,draft=excluded.draft",(role,mid,pid,text))
        c.executemany("INSERT INTO points(code,draft,live) VALUES (?,?,?) ON CONFLICT(code) DO UPDATE SET live=excluded.live",
                      source.execute("SELECT code,live,live FROM points WHERE live IS NOT NULL"))
        assert not c.execute('SELECT count(*) FROM questions').fetchone()[0]
        assert not c.execute('SELECT count(*) FROM sp_photo_index').fetchone()[0]
        names={k:json.loads(raw)['model'] for k,raw in c.execute('select kind,config from settings join models on model_id=id')}
    print('Models',names,flush=True)
    source.close()
    if pg:
        status=retrieval.rebuild()
        print("PG index",status,flush=True)
        assert status["ok"] and status["source"]=="haystack-pgvector-embedding" and not status["questions"]
    @server.app.middleware('http')
    async def trace_case(request,call_next):
        case.set(request.headers.get('x-photo-case','unknown'))
        return await call_next(request)
    if not normal:
        # Exercise the real query encoder even when the disposable catalog is empty.
        retrieval._has_published=lambda c: True
    media.ask=trace("vision",media.ask)
    original=tutoring.ask
    def solve(cfg,prompt,payload,**kw):
        return trace('diagram' if isinstance(payload,list) else 'text',original)(cfg,prompt,payload,**kw)
    tutoring.ask=solve
    parse=tutoring.solution.parse_solution
    def check_solution(reply):
        try:
            return parse(reply)
        except ValueError as exc:
            calls[case.get()].append(dict(role="validation",ok=False,error=type(exc).__name__,
                detail=str(exc)[:80] if type(exc)==ValueError else ""))
            raise
    tutoring.solution.parse_solution=check_solution
    sessions.lookup=trace("resolve",sessions.lookup)
    retrieval._embeddings=trace("embedding",retrieval._embeddings)
    retrieval.search=trace("search",retrieval.search)
    return server.app

async def batch(args,rows,url):
    out=args.output
    out.mkdir(exist_ok=True,parents=True)
    gate=asyncio.Semaphore(args.workers)
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(channel="msedge",headless=True,chromium_sandbox=True)
        async def run(row):
            num=str(row['id'])
            target=out/(num+'.json')
            if target.exists():return
            async with gate:
                start=time.monotonic()
                photo=row["path"]
                page=await browser.new_page(extra_http_headers={'X-Photo-Case':num},viewport={"width":1260,"height":900})
                rec=dict(id=num,original=photo.name,sha256=row["fingerprint"],errors=[],calls=calls[num])
                page.on('pageerror',lambda err:rec["errors"].append(str(err)[:160]))
                page.set_default_timeout(12000)
                try:
                    await page.goto(url)
                    await page.locator('#photo').wait_for(state='attached')
                    async with page.expect_response('**/api/v2/solve/stream',timeout=30000) as pending:
                        await page.set_input_files('#photo',str(photo))
                    response=await pending.value
                    data=response.request.post_data_json
                    rec['upload']=bool(data.get('image'))
                    rec['matched']=bool(data.get('question_id'))
                    if rec['matched']:
                        assert getattr(args,'normal',False) and not rec['upload']
                    else:
                        assert rec['upload'] and not any(data.get(k) for k in ('stem','attempt','question_id','subject','grade','school_stage'))
                    rec['http']=response.status
                    rec['events']=[]
                    raw=await asyncio.wait_for(response.text(),timeout=165)
                    for line in raw.splitlines():
                        if line.startswith("event: "):name=line[7:]
                        elif line.startswith("data: "):
                            val=json.loads(line[6:])
                            rec["events"].append(name)
                            if name=="llm_chunk":
                                if 'status' in val:rec['result']=val
                            elif name in ('perception_done','verify_done','warning','solve_done','exam_points_ready'):
                                rec[name]=val
                    rec['status']=rec.get('solve_done',{}).get('status','http_error')
                    if rec['status']=='solved':
                        await page.wait_for_selector('#finalAnswer')
                        rec['render']={k:await page.locator('#'+k).inner_text() for k in ('idea','steps','finalAnswer','pitfalls')}
                        rec['math_errors']=await page.locator('#solution .katex-error,#solution .formula-fallback,#problem .formula-fallback').count()
                        assert all(rec['render'].values()) and not await page.locator('#submit,#answer').count()
                    await page.wait_for_timeout(240)
                    rec['toast']=await page.locator('#toast').inner_text()
                    if args.screenshots:
                        await page.screenshot(path=str(out/(num+'.png')),full_page=True,timeout=12000)
                except Exception as exc:
                    rec['errors'].append(type(exc).__name__+' '+str(exc)[:160])
                finally:
                    rec['sec']=round(time.monotonic()-start,1)
                    await page.close()
                    target.write_text(json.dumps(rec,ensure_ascii=False,indent=2),encoding="utf8")
                    print(num,rec.get("status"),rec["sec"],rec['errors'],rec.get('result',{}).get('solution',{}).get('answer','')[:65],flush=True)
        await asyncio.gather(*(run(r) for r in rows))
        await browser.close()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("photos",type=Path,help="原图目录或单张 JPG、PNG、WebP 文件")
    p.add_argument("output",type=Path)
    p.add_argument("--pack",type=Path,help="可选的 pack.json 文件或其所在目录")
    p.add_argument("--grade",type=int,choices=range(1,13))
    p.add_argument("--subject",choices=SUBJECTS)
    p.add_argument("--only",nargs="+",help="只测指定编号。普通图片按数字文件名、_编号_ 或哈希前 16 位编号。")
    p.add_argument("--workers",type=int,choices=range(1,6),default=4)
    p.add_argument("--normal",action="store_true",help="在隔离库启用正常题图匹配，可用 --bank 指定审核包")
    p.add_argument("--bank",type=Path,help="仅导入本轮临时库的审核包")
    p.add_argument("--screenshots",action="store_true")
    p.add_argument("--live",action="store_true",required=True)
    p.add_argument("--pg",action="store_true",help="Compatibility flag. Always uses disposable loopback pgvector.")
    args=p.parse_args()
    try:
        rows=photo_rows(args)
    except (ValueError,KeyError,TypeError,OSError) as exc:
        p.error(str(exc))
    if not rows:
        print("已存在对应测试结果，未调用模型。")
        return
    with tempfile.TemporaryDirectory() as tmp,sandbox_database() as pg:
        app=install(tmp,pg,args.normal)
        if args.bank:
            if not args.normal:
                p.error("--bank 需配合 --normal 使用")
            from photo_pack import load,import_rows
            spec,bank=load(args.bank,args.photos)
            import_rows(spec,bank)
        service=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=0,log_level="error"))
        thread=threading.Thread(target=service.run,daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if service.started:break
                time.sleep(.05)
            asyncio.run(batch(args,rows,'http://127.0.0.1:'+str(service.servers[0].sockets[0].getsockname()[1])))
        finally:
            service.should_exit=True
            thread.join(12)
if __name__=='__main__':main()
