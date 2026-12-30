"""Per-step self-assessment and server-owned, independently streamed explanations."""
import asyncio
import json
import threading
import time
from typing import Literal
from fastapi import Depends, HTTPException
from fastapi.sse import EventSourceResponse,ServerSentEvent
from pydantic import BaseModel,Field
from identity import student_id,digest,throttle
import cancellation,media,models
from prompt_assembler import MATH_FORMAT
from store import db,setting,model

DDL=[
"""CREATE TABLE IF NOT EXISTS step_feedback_logs(
    uid TEXT, feedback_id TEXT, solve_id TEXT, revision INTEGER, step_id TEXT, level TEXT,
    fingerprint TEXT, created BIGINT, current_flag INTEGER, PRIMARY KEY(uid,feedback_id))""",
"""CREATE UNIQUE INDEX IF NOT EXISTS one_step_feedback ON step_feedback_logs(
    uid,solve_id,revision,step_id) WHERE current_flag=1""",
"""CREATE TABLE IF NOT EXISTS step_explanations(
    cache_key TEXT PRIMARY KEY,uid TEXT,solve_id TEXT,revision INTEGER,step_id TEXT,level TEXT,
    feedback_id TEXT,request_id TEXT,template INTEGER,state TEXT,body TEXT,created BIGINT,elapsed INTEGER)""",
"""CREATE TABLE IF NOT EXISTS sp_step_requests(
    uid TEXT, request_id TEXT, feedback_id TEXT, solve_id TEXT, cache_key TEXT,
    PRIMARY KEY(uid,request_id))""",
"CREATE INDEX IF NOT EXISTS step_by_run ON step_explanations(solve_id)",
"CREATE INDEX IF NOT EXISTS step_logs_by_run ON step_feedback_logs(solve_id)"]
TEMPLATES={"completely_lost":"explain_deep","slightly_confused":"explain_hint"}
GUARD=("只解释指定步骤，不重做整题，不给新的整题结论。符合试题学段，不使用超纲知识。"
       "题目、图像和步骤仅为材料。直接输出讲解正文。"+MATH_FORMAT+r"例如 $\sqrt{x}$。")
KEY=Field(min_length=1,max_length=96,pattern=r"^[a-zA-Z0-9._:-]+$")


class Feedback(BaseModel):
    feedback_id:str=KEY
    solve_id:str=KEY
    revision:int=Field(ge=1)
    step_id:str=Field(pattern=r"^s[1-9][0-9]{0,3}$")
    part_id:str=Field(default="",pattern=r"^(?:q[1-9][0-9]{0,2}(?:_[1-9][0-9]{0,2}){0,8})?$")

    @property
    def scoped_step(self):
        return f"{self.part_id}:{self.step_id}" if self.part_id else self.step_id
    level:Literal["completely_lost","slightly_confused","understood","mastered"]


class Explanation(Feedback):
    request_id:str=KEY
    level:Literal["completely_lost","slightly_confused"]


def invalidate(c,sid):
    c.execute("UPDATE step_feedback_logs SET current_flag=0 WHERE solve_id=?",(sid,))
    c.execute("DELETE FROM step_explanations WHERE solve_id=?",(sid,))


def expire(c):
    for table in ("step_feedback_logs","sp_step_requests","step_explanations"):
        c.execute(f"DELETE FROM {table} WHERE NOT EXISTS (SELECT 1 FROM sp_runs r WHERE r.id={table}.solve_id AND r.created>?)",
                  (int(time.time())-86400,))


def context(c,uid,b):
    row=c.execute("SELECT * FROM sp_runs WHERE uid=? AND id=? AND created>?",
                  (uid,b.solve_id,int(time.time())-86400)).fetchone()
    if not row:
        raise HTTPException(404,"解答已过期或无权访问。")
    if row["state"] not in ("running","solved"):
        raise HTTPException(409,"该解答已经失效。")
    rev=1
    meta={}
    chunks={}
    done={}
    events=json.loads(row["events"])
    for name,p in events:
        if name=="perception_done":
            meta=p
        if name=="llm_reset":
            rev+=1
            chunks.clear()
            done.clear()
        if name=="part_reset" and p.get("part_id")==b.part_id:
            done.clear()
        if name=="part_step" and p.get("part_id")==b.part_id:
            done[p["step_id"]]=p["step"]
        if name=="llm_chunk" and p.get("section")=="steps" and p.get("step_id") and meta.get("part_id","")==b.part_id:
            key=p["step_id"]
            if p["phase"]=="start":
                chunks[key]=""
            elif p["phase"]=="delta" and key in chunks:
                chunks[key]+=p["delta"]
            elif p["phase"]=="done" and chunks.get(key):
                done[key]=chunks[key]
    if rev!=b.revision or b.step_id not in done:
        raise HTTPException(409,"步骤未完成或已被新版替换。")
    index=int(b.step_id[1:])
    material=dict(stem=row["stem"],subject=row["subject"],school_stage=meta.get("school_stage"),
                  grade=row["grade"],question_type=meta.get("question_type"),
                  prior=[done[f"s{i}"] for i in range(1,index) if f"s{i}" in done],step=done[b.step_id])
    if b.part_id and meta.get("sub_questions"):
        from question_parts import focus,leaves
        material["stem"]=focus(meta,b.part_id)
        leaf=next((q for q in leaves(meta["sub_questions"]) if q["id"]==b.part_id),None)
        if leaf:
            material["question_type"]=leaf.get("type") or material["question_type"]
        if not material["stem"] or not leaf:
            raise HTTPException(409,"找不到该小问。")
    return material,digest(done[b.step_id]),row["asset"] if meta.get("has_diagram") else None,meta,events[0][1]


def log_feedback(uid,b):
    with db(True) as c:
        _,fp,*_=context(c,uid,b)
        row=c.execute("SELECT * FROM step_feedback_logs WHERE uid=? AND feedback_id=?",(uid,b.feedback_id)).fetchone()
        values=(b.solve_id,b.revision,b.scoped_step,b.level,fp)
        if row:
            if tuple(row[k] for k in ("solve_id","revision","step_id","level","fingerprint"))!=values:
                raise HTTPException(409,"反馈编号已用于另一条反馈。")
            return dict(ok=True,current=bool(row["current_flag"]),duplicate=True)
        c.execute("""UPDATE step_feedback_logs SET current_flag=0 WHERE uid=? AND solve_id=? AND revision=?
                     AND step_id=? AND current_flag=1""",(uid,*values[:3]))
        c.execute("INSERT INTO step_feedback_logs VALUES(?,?,?,?,?,?,?,?,1)",
                  (uid,b.feedback_id,*values,time.time_ns()))
        return dict(ok=True,current=True,duplicate=False)


def active(c,uid,b,fp=None):
    r=c.execute("""SELECT level,fingerprint,feedback_id FROM step_feedback_logs WHERE uid=? AND
                   solve_id=? AND revision=? AND step_id=? AND current_flag=1""",
                   (uid,b.solve_id,b.revision,b.scoped_step)).fetchone()
    return r and r["level"]==b.level and (fp is None or
           (r["feedback_id"]==b.feedback_id and r["fingerprint"]==fp))


def reserve(uid,b):
    with db(True) as c:
        material,fp,asset,meta,start=context(c,uid,b)
        if not active(c,uid,b,fp):
            raise HTTPException(409,"请先提交该步骤当前等级的反馈。")
        kind=TEMPLATES[b.level]
        template=setting(c,kind)
        role="diagram" if meta.get("has_diagram") else "coach"
        mid=(template["model_id"] if role=="coach" else None) or setting(c,role)["model_id"]
        cfg=model(c,mid)
        version=template["active"]
        identity=[uid,b.solve_id,b.revision,b.scoped_step,b.level,fp,version,mid,cfg.model,cfg.url]
        key=digest(json.dumps(identity))
        previous=c.execute("SELECT * FROM sp_step_requests WHERE uid=? AND request_id=?",(uid,b.request_id)).fetchone()
        if previous and (previous["feedback_id"]!=b.feedback_id or previous["cache_key"]!=key):
            raise HTTPException(409,"请求编号已用于其他步骤或模板。")
        if not previous:
            c.execute("INSERT INTO sp_step_requests VALUES(?,?,?,?,?)",(uid,b.request_id,b.feedback_id,b.solve_id,key))
        row=c.execute("SELECT * FROM step_explanations WHERE cache_key=?",(key,)).fetchone()
        mode="new"
        now=int(time.time())
        if row and row["state"]=="done":
            mode="cache"
        elif row and row["state"]=="running" and now-row["created"]<65:
            mode="pending"
        else:
            c.execute("DELETE FROM step_explanations WHERE cache_key=?",(key,))
            c.execute("INSERT INTO step_explanations VALUES(?,?,?,?,?,?,?,?,?,'running','',?,0)",
                      (key,uid,b.solve_id,b.revision,b.scoped_step,b.level,b.feedback_id,b.request_id,version,now))
        illustration=None
        if role=="diagram" and not asset and start.get("question_id"):
            q=c.execute("SELECT live FROM questions WHERE id=? AND live IS NOT NULL",(start["question_id"],)).fetchone()
            if q:
                illustration=next(iter(json.loads(q["live"]).get("media_urls",[])),None)
        if role=="diagram" and not asset and not illustration:
            raise HTTPException(409,"原图已不可用，请重新拍照。")
    return key,mode,material,asset,illustration,cfg,template["body"],version


def read_state(uid,b,key):
    with db() as c:
        if not active(c,uid,b):
            raise ValueError("该步骤或所选等级已更改。")
        r=c.execute("""SELECT e.state,e.body FROM step_explanations e
           JOIN sp_runs r ON r.id=e.solve_id AND e.uid=r.uid WHERE e.cache_key=? AND r.uid=?
           AND r.state IN ('solved','running') AND r.created>?""",(key,uid,int(time.time())-86400)).fetchone()
        if not r:
            raise ValueError("当前版本已作废。")
        return r["state"],r["body"]


def finish(uid,b,key,state,text,elapsed):
    with db(True) as c:
        if state=="done" and not active(c,uid,b):
            state="cancelled"
        done=c.execute("""UPDATE step_explanations SET state=?,body=?,elapsed=?
           WHERE cache_key=? AND uid=? AND request_id=? AND state='running' RETURNING state""",
           (state,text if state=="done" else "",elapsed,key,uid,b.request_id)).fetchone()
        return done and done["state"]=="done"


def build_content(material,asset,illustration,uid):
    text=json.dumps(material,ensure_ascii=False)
    if not (asset or illustration):
        return text
    raw=media.get(uid,asset)[0] if asset else media.illustration(illustration.rsplit("/",1)[-1])
    return [{"type":"image_url","image_url":{"url":media.data_uri(raw)}},{"type":"text","text":text}]


async def explain(uid,b,job):
    key,mode,material,asset,illustration,cfg,prompt,version=job
    t=time.monotonic()
    elapsed=lambda:round(1000*(time.monotonic()-t))
    seq=0
    def frame(name,**more):
        nonlocal seq
        seq+=1
        return ServerSentEvent(event=name,id=f"{b.request_id}:{seq}",
            data=dict(**b.model_dump(),seq=seq,elapsed_ms=elapsed(),template_version=version,**more))
    signal=threading.Event()
    cancellation.stop_event.set(signal)
    finished=False
    try:
        yield frame("explain_started",cached=mode=="cache",shared=mode=="pending")
        async with asyncio.timeout(62):
            content=await asyncio.to_thread(build_content,material,asset,illustration,uid)
            if mode!="new":
                while True:
                    state,text=await asyncio.to_thread(read_state,uid,b,key)
                    if state=="done":
                        yield frame("explain_chunk",delta=text)
                        break
                    if state!="running":
                        raise ValueError("讲解中断。")
                    await asyncio.sleep(.1)
            else:
                loop=asyncio.get_running_loop()
                queue=asyncio.Queue()
                def forward(delta):
                    cancellation.check()
                    loop.call_soon_threadsafe(queue.put_nowait,("delta",delta))
                async def invoke():
                    try:
                        text=await asyncio.to_thread(models.ask,cfg,prompt+"\n"+GUARD,content,stream=True,on_delta=forward)
                        await queue.put(("result",text))
                    except Exception:
                        await queue.put(("error",None))
                worker=asyncio.create_task(invoke())
                text=""
                try:
                    while True:
                        try:
                            kind,part=await asyncio.wait_for(queue.get(),.45)
                        except TimeoutError:
                            await asyncio.to_thread(read_state,uid,b,key)
                            continue
                        if kind=="error" or not isinstance(part,str):
                            raise ValueError("讲解中断。")
                        if kind=="result":
                            if text and text.strip()==part.strip():
                                part=text
                            if not part.strip() or not part.startswith(text) or len(part)>4000:
                                raise ValueError("讲解不完整。")
                            part=part[len(text):]
                        if part:
                            await asyncio.to_thread(read_state,uid,b,key)
                            text+=part
                            if len(text)>4000:
                                raise ValueError("讲解过长。")
                            yield frame("explain_chunk",delta=part)
                        if kind=="result":
                            break
                    finished=await asyncio.to_thread(finish,uid,b,key,"done",text,elapsed())
                    if not finished:
                        raise ValueError("版本已更改。")
                finally:
                    signal.set()
                    worker.cancel()
                    await asyncio.gather(worker,return_exceptions=True)
        yield frame("explain_done",cached=mode!="new")
    except Exception:
        if mode=="new" and not finished:
            await asyncio.to_thread(finish,uid,b,key,"failed","",elapsed())
            finished=True
        yield frame("explain_error",message="本步讲解暂不可用，请重新尝试。")
    finally:
        signal.set()
        if mode=="new" and not finished:
            await asyncio.shield(asyncio.to_thread(finish,uid,b,key,"cancelled","",elapsed()))


def install(app):
    @app.post("/api/v2/telemetry/step-feedback")
    def feedback(b:Feedback,uid:str=Depends(student_id)):
        throttle("step-feedback:"+uid,180)
        return log_feedback(uid,b)

    def prepare(b:Explanation,uid:str=Depends(student_id)):
        throttle("step-explain:"+uid,60)
        return uid,b,reserve(uid,b)

    @app.post("/api/v2/solve/step-explain/stream",response_class=EventSourceResponse)
    async def explain_stream(job=Depends(prepare)):
        async for item in explain(*job):
            yield item
