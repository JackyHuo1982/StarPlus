"""Request-local clocks propagated to solve_dispatch workers. Admin-only, one-day retention."""
import base64
from dataclasses import replace
from contextvars import ContextVar
from contextlib import contextmanager
import hashlib
import json
import logging
import threading
import time
import zlib

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel,Field
import vault

class BrowserTiming(BaseModel):
    photo_prepare:float|None=Field(None,ge=0,le=3600000)
    first_event:float|None=Field(None,ge=0,le=3600000)
    perception:float|None=Field(None,ge=0,le=3600000)
    first_content:float|None=Field(None,ge=0,le=3600000)
    complete_answer:float|None=Field(None,ge=0,le=3600000)
    stream_end:float=Field(ge=0,le=3600000)

DDL = [

"""CREATE TABLE IF NOT EXISTS sp_solve_traces(
solve_id TEXT PRIMARY KEY, created INTEGER NOT NULL, status TEXT NOT NULL,
subject TEXT,question_type TEXT,duration_ms REAL,attempts INTEGER,payload TEXT NOT NULL)""",
"CREATE INDEX IF NOT EXISTS sp_trace_created ON sp_solve_traces(created DESC)",
"CREATE TABLE IF NOT EXISTS sp_browser_timings(solve_id TEXT PRIMARY KEY REFERENCES sp_solve_traces(solve_id) ON DELETE CASCADE, metrics TEXT NOT NULL)",
]
arrival=ContextVar("trace_http_start",default=None)
_current=ContextVar("solve_trace",default=None)
_parent=ContextVar("trace_parent",default=None)
logger=logging.getLogger(__name__)

def safe(value):
    if isinstance(value,dict):
        return {k:safe(v) for k,v in value.items()
                if k.lower() not in {"authorization","key","api_key","headers","cookie","access_token"}
                or (k=="headers" and type(v) in (float,int))}
    if isinstance(value,(list,tuple)):
        return [safe(v) for v in value]
    if isinstance(value,str) and value.startswith("data:image/"):
        return {"omitted":"image","uri_sha256":hashlib.sha256(value.encode()).hexdigest()}
    return value

class Trace:
    def __init__(self,sid):
        self.sid=sid
        self.zero=arrival.get() or time.monotonic()
        self.created=int(time.time()-(time.monotonic()-self.zero))
        self.lock=threading.RLock()
        self.spans=[]
        self.calls=0
        self.closed=False
        self.origin=_current.set(self)
        self.point("request_ready",start=0)

    def now(self):
        return round((time.monotonic()-self.zero)*1000,4)

    def point(self,name,start=None,**attrs):
        stamp=self.now()
        with self.lock:
            self.spans.append(dict(name=name,start_ms=stamp if start is None else start,
                                   end_ms=stamp,marks={},attrs=attrs))

    def close(self,status,subject,question_type):
        with self.lock:
            self.closed=True
            duration=self.now()
            for item in self.spans:
                if item["end_ms"] is None:
                    item["end_ms"]=duration
                    item["attrs"]["detached"]=True
            self.row=(self.sid,self.created,status,subject or "",question_type or "",duration,self.calls)
        _current.reset(self.origin)

    def save(self):
        from store import db
        try:
            raw=json.dumps(safe(self.spans),ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
            data=base64.b64encode(vault.transform(zlib.compress(raw,1),True)).decode()
            with db(True) as c:
                c.execute("INSERT INTO sp_solve_traces VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(solve_id) DO NOTHING",
                          (*self.row,data))
        except Exception as exc:
            logger.warning("Trace persistence failed (%s)",type(exc).__name__)

class Entry:
    def __init__(self,trace,name,attrs):
        self.trace=trace
        if trace is None:return
        with trace.lock:
            if trace.closed:
                self.trace=None
                return
            self.index=len(trace.spans)
            if name=="prompt_compile":
                attrs["compile_id"]=f"{trace.sid}-compile-{self.index}"
            if name=="model_call":
                trace.calls+=1
                attrs["attempt_id"]=f"{trace.sid}-{trace.calls}"
                # Follow this attempt's context only. Concurrent recall must never
                # inherit the solver prompt, even during HTTP fallback or backoff.
                parent=_parent.get()
                if attrs.get("role") in ("coach","diagram") and parent is not None:
                    while 0<=parent<self.index:
                        ancestor=trace.spans[parent]
                        if ancestor["name"]=="solver_attempt":
                            link=ancestor["attrs"].get("compile_id")
                            if link:
                                attrs["compile_id"]=link
                            break
                        parent=ancestor.get("parent")
                        if parent is None:
                            break
            self.data=dict(name=name,start_ms=trace.now(),end_ms=None,marks={},attrs=attrs,
                           index=self.index,parent=_parent.get())
            trace.spans.append(self.data)

    def compiled(self,request,**attrs):
        if not self.trace:
            return request
        self.update(plugin_versions=request.plugin_versions,role=request.role,layers=request.layers,**attrs)
        return replace(request,compile_id=self.data["attrs"]["compile_id"])

    def mark(self,name):
        if self.trace:
            with self.trace.lock:
                if not self.trace.closed:self.data["marks"].setdefault(name,self.trace.now())

    def update(self,**fields):
        if self.trace:
            with self.trace.lock:
                if not self.trace.closed:self.data["attrs"].update(fields)

@contextmanager
def span(name,**attrs):
    item=Entry(_current.get(),name,attrs)
    if not item.trace:
        yield item
        return
    token=_parent.set(item.index)
    try:
        yield item
    except BaseException as exc:
        item.update(exception=type(exc).__name__)
        raise
    finally:
        _parent.reset(token)
        with item.trace.lock:
            if not item.trace.closed:item.data["end_ms"]=item.trace.now()

def install(app,admin_only):
    from store import db
    from identity import student_id

    @app.post("/api/v2/solves/{solve_id}/timings")
    def timing(solve_id:str,body:BrowserTiming,uid:str=Depends(student_id)):
        with db(True) as c:
            c.execute("""INSERT INTO sp_browser_timings(solve_id,metrics)
                SELECT t.solve_id,? FROM sp_solve_traces t JOIN sp_runs r ON r.id=t.solve_id
                WHERE t.solve_id=? AND r.uid=? AND t.created>?
                ON CONFLICT(solve_id) DO NOTHING""",
                (body.model_dump_json(exclude_none=True),solve_id,uid,int(time.time())-86400))
        return {"ok":True}

    def fields(row):
        return {k:row[k] for k in ("solve_id","created","status","subject","question_type","duration_ms","attempts")}

    @app.get("/api/admin/traces",dependencies=[Depends(admin_only)])
    def recent(limit:int=Query(30,ge=1,le=100)):
        with db() as c:
            rows=c.execute("""SELECT solve_id,created,status,subject,question_type,duration_ms,attempts
                FROM sp_solve_traces WHERE created>? ORDER BY created DESC,solve_id LIMIT ?""",
                (int(time.time())-86400,limit))
            return {"items":[fields(r) for r in rows]}

    @app.get("/api/admin/traces/{solve_id}",dependencies=[Depends(admin_only)])
    def detail(solve_id:str):
        with db() as c:
            row=c.execute("SELECT t.*,b.metrics FROM sp_solve_traces t LEFT JOIN sp_browser_timings b ON t.solve_id=b.solve_id WHERE t.solve_id=? AND t.created>?",
                          (solve_id,int(time.time())-86400)).fetchone()
        if not row:raise HTTPException(404,"记录不存在或已过期。")
        try:
            spans=json.loads(zlib.decompress(vault.transform(base64.b64decode(row["payload"]),False)))
        except Exception:
            raise HTTPException(503,"暂时无法读取记录。") from None
        return dict(fields(row),spans=spans,client=json.loads(row["metrics"]) if row["metrics"] else None)
