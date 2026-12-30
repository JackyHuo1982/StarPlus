"""Request ownership, finite SSE event log, replay, review scheduling."""
import asyncio,json,time,secrets,threading
from contextlib import suppress,aclosing
import cancellation,store,step_feedback
import identity,solve_dispatch,load_metrics,solve_trace
from solve_dispatch import worker
from datetime import date
from typing import Literal
from fastapi import Depends, HTTPException, Request
from fastapi.sse import EventSourceResponse,ServerSentEvent
from pydantic import BaseModel,Field
from store import db
from identity import student_id,throttle,digest
from tutoring import Stem,Turn,_direct as lesson,lookup
from solution import math_stem
from algebra import equation,guide
import catalog,media,retrieval,question_parts
from perception_contract import QUESTION_TYPES

DDL=[
"""CREATE TABLE IF NOT EXISTS sp_runs(id TEXT PRIMARY KEY,uid TEXT,rid TEXT,fingerprint TEXT,
    stem TEXT,subject TEXT,grade INTEGER,asset TEXT,created INTEGER,state TEXT,events TEXT,
    UNIQUE(uid,rid))""",
"""CREATE TABLE IF NOT EXISTS sp_book(uid TEXT,stem TEXT,subject TEXT,grade INTEGER,question_id TEXT,asset_id TEXT,
    diagnosis TEXT,due TEXT,stage INTEGER,PRIMARY KEY(uid,subject,grade,stem))""",
"""CREATE TABLE IF NOT EXISTS sp_attempts(id TEXT PRIMARY KEY,uid TEXT,stem TEXT,subject TEXT,grade INTEGER,
    correct INTEGER,assisted INTEGER,created INTEGER)""",
"""CREATE TABLE IF NOT EXISTS sp_feedback(id TEXT PRIMARY KEY,uid TEXT,run_id TEXT,category TEXT,note TEXT,closed INTEGER)""",
"CREATE INDEX IF NOT EXISTS sp_attempt_owner ON sp_attempts(uid)",
"CREATE TABLE IF NOT EXISTS sp_migrations(id TEXT PRIMARY KEY)"]


def initialize():
    with db(True) as c:
        for sql in DDL+step_feedback.DDL+solve_trace.DDL:
            c.execute(sql)
        if not c.execute("SELECT id FROM sp_migrations WHERE id='guest-v1'").fetchone():
            c.execute("INSERT INTO sp_migrations VALUES ('guest-v1')")
            c.execute("""INSERT INTO sp_book(uid,stem,subject,grade,question_id,asset_id,diagnosis,due,stage)
                         SELECT 'desktop-guest',stem,'数学',7,'','','',due,stage FROM book""")
            for r in c.execute("SELECT * FROM attempts").fetchall():
                c.execute("INSERT INTO sp_attempts VALUES (?,?,?,?,?,?,?,?)",
                    ("legacy-"+str(r["id"]),"desktop-guest",r["stem"],"数学",7,int(r["correct"]),int(r["assisted"]),0))


def expire():
    with db(True) as c:
        step_feedback.expire(c)
        c.execute('DELETE FROM sp_solve_traces WHERE created<?',(int(time.time())-86400,))
        c.execute("DELETE FROM sp_runs WHERE created<?",(int(time.time())-86400,))
    media.expire()


def new_id():
    return secrets.token_hex(16)


def owned(uid,sid):
    with db() as c:
        r=c.execute("SELECT * FROM sp_runs WHERE id=? AND uid=? AND created>?",(sid,uid,int(time.time())-86400)).fetchone()
    if not r:
        raise HTTPException(404,"练习已过期或无权访问。")
    return dict(r)


def cache_run(sid,state):
    if identity.redis:
        with suppress(Exception):
            identity.redis.setex("sp:run:"+sid,300,state)


def still_running(uid,sid):
    # Called only for the request already authorized by prepare(). No student content in Redis.
    if identity.redis:
        with suppress(Exception):
            status=identity.redis.get("sp:run:"+sid)
            if status and status!=b"running":
                return False
    return owned(uid,sid)["state"]=="running"


STAGES={"primary":-1,"junior_high":-2,"high_school":-3}
ACTIVE={}


def revision(events):
    return 1+sum(name=="llm_reset" for name,_ in events)


def parent_context(b,uid):
    sid=b.parent_solve_id
    previous=[]
    while sid:
        parent=owned(uid,sid)
        events=json.loads(parent["events"])
        if not events:
            raise HTTPException(409,"原解答尚未就绪。")
        meta=dict(events).get("perception_done",{})
        start=events[0][1]
        if not previous:
            if b.source_revision is not None and b.source_revision!=revision(events):
                raise HTTPException(409,"原解答已更新，请刷新。")
            if b.intent=="edit":
                for field in ("subject","grade","school_stage","question_type"):
                    if field not in b.model_fields_set and field in meta:
                        setattr(b,field,meta[field])
            if b.intent in ("alternative","followup"):
                if b.stem and b.stem.strip()!=parent["stem"].strip():
                    raise HTTPException(409,"题干已变化，请使用修订题干。")
                b.stem=parent["stem"]
                b.subject,b.grade=parent["subject"],parent["grade"]
                b.school_stage=meta.get("school_stage")
                b.question_type=meta.get("question_type") or "综合题"
                if not b.part_id and meta.get("sub_questions"):
                    b.common_stem=meta.get("common_stem","")
                    b.sub_questions=meta["sub_questions"]
                b.question_id=start.get("question_id")
                b.has_diagram=bool(meta.get("has_diagram"))
            if b.has_diagram:
                b.asset_id=parent["asset"]
            else:
                b.asset_id=None
            if b.intent=="edit" or b.stem!=parent["stem"]:
                b.exclude_methods,b.history,b.question_id=[],[],None
                break
        solution=dict(events).get("llm_chunk",{})
        if parent["state"]!="solved" or not solution.get("solution"):
            if not previous and b.intent in ("alternative","followup"):
                raise HTTPException(409,"请先完成原题解答。")
            break
        detail=solution["solution"]
        if b.part_id:
            if detail.get("parts"):
                selected=next((x for x in detail["parts"] if x["id"]==b.part_id),None)
                stem=question_parts.focus(meta,b.part_id)
                if not stem or not selected or selected["status"]!="solved":
                    raise HTTPException(409,"请选取已完成的小问。")
                b.stem=stem
                branch=b.part_id.rpartition("_")[0]
                b._part_context=[]
                for prior in detail["parts"]:
                    if prior["id"]==b.part_id:break
                    if branch and prior["id"].rpartition("_")[0]==branch and prior.get("status")=="solved":
                        b._part_context.append({k:prior.get(k,"") for k in ("id","number","answer")})
                if b.has_diagram and not b.asset_id and b.question_id:
                    with db() as c:
                        published=c.execute("SELECT live FROM questions WHERE id=? AND live IS NOT NULL",
                                            (b.question_id,)).fetchone()
                    if published:
                        urls=json.loads(published["live"]).get("media_urls",[])
                        url=next((u for u in urls if u.startswith("/api/illustrations/")),None)
                        if url:
                            raw=media.illustration(url.rsplit("/",1)[1])
                            b.asset_id=media.save(uid,raw,True)
                b.question_id=None
                leaf=next((node for node in question_parts.leaves(meta.get("sub_questions",[]))
                           if node["id"]==b.part_id),{})
                b.question_type=leaf.get("type") or selected.get("type") or "解答题"
                b._focused_content=leaf.get("content") or selected.get("content") or b.stem
                detail=selected
            elif start.get("part_id")!=b.part_id:
                raise HTTPException(409,"追问与原小问不一致。")
        previous.append(dict(detail,method={} if detail.get("id") else solution.get("method") or {}))
        if start.get("intent")=="edit":
            break
        sid=start.get("parent_solve_id")
    if previous:
        b._prior_solutions=previous
        b.history=[json.dumps(s,ensure_ascii=False)[:1800] for s in previous[:2]]
        if b.intent=="alternative":
            b.exclude_methods=[(s["method"].get("name") or s["idea"])[:120] for s in previous]


def prepare(b,uid,request):
    throttle("solve:"+uid,120)
    b.common_stem,b.sub_questions="",[]
    if b.part_id and (not b.parent_solve_id or b.intent not in ("alternative","followup")):
        raise ValueError("请从原题选择要继续解答的小问。")
    if b.image:
        b.subject,b.grade,b.school_stage,b.question_id="",None,None,None
        b.stem,b.has_diagram,b.asset_id,b.question_type="",False,None,"综合题"
        b.history,b.exclude_methods=[],[]
    if b.intent in ("alternative","followup") and not b.parent_solve_id:
        raise ValueError("请指定原解答。")
    if b.parent_solve_id:
        parent_context(b,uid)
    if b.asset_id:
        raw,needed=media.get(uid,b.asset_id)
        if not b.stem.strip():
            b.image=media.data_uri(raw)
            b.grade,b.subject,b.school_stage=None,"",None
        else:
            b.has_diagram=b.has_diagram or needed or media.references_diagram(b.stem)
    if b.question_id and not b.image and (not b.stem.strip() or b.intent=="solve"):
        with db() as c:
            row=c.execute("SELECT live FROM questions WHERE id=? AND live IS NOT NULL",(b.question_id,)).fetchone()
        if not row:
            raise HTTPException(404,"未找到已发布的题目。")
        item=json.loads(row["live"])
        if not b.stem.strip():
            b.stem,b.subject,b.grade=item["stem"],item["subject"],item["grade"]
            b.question_type=item.get("question_type","综合题")
            b.has_diagram=bool(item.get("media_urls"))
        if b.stem==item["stem"] and item.get("sub_questions"):
            b.common_stem,b.sub_questions=item.get("common_stem",""),item["sub_questions"]
    if b.subject and b.grade:
        catalog.validate_scope(b.subject,b.grade)
    fingerprint=digest(b.model_dump_json())
    rid=b.request_id or request.headers.get("idempotency-key") or new_id()
    if len(rid)>100:
        raise ValueError("请求号过长。")
    b.request_id=rid
    sid=new_id()
    with db(True) as c:
        c.execute("""INSERT INTO sp_runs VALUES (?,?,?,?,?,?,?,?,?,'running','[]')
                     ON CONFLICT(uid,rid) DO NOTHING""",(sid,uid,rid,fingerprint,b.stem,b.subject,b.grade,b.asset_id,int(time.time())))
        row=c.execute("SELECT * FROM sp_runs WHERE uid=? AND rid=?",(uid,rid)).fetchone()
        if row["fingerprint"]!=fingerprint:
            raise HTTPException(409,"同一请求号不能提交不同题目。")
        if row["created"]<=int(time.time())-86400:
            raise HTTPException(410,"原解答已过期，请重新开始。")
        if row["id"]==sid and b.parent_solve_id and b.intent=="edit":
            step_feedback.invalidate(c,b.parent_solve_id)
        return row["id"],row["id"]!=sid


def find(b,q,topic):
    # A verified published ID has an authoritative tag list. It does not need
    # an external encoder call, which can otherwise arrive after the cached answer.
    if b.question_id and b.intent=="solve" and not b.image:
        with db() as c:
            rows=c.execute("""SELECT q.live AS item,p.live AS point FROM questions q
                LEFT JOIN question_exam_points a ON a.question_id=q.id AND a.version=q.version
                LEFT JOIN points p ON p.code=a.point_code AND p.live IS NOT NULL
                WHERE q.id=? AND q.subject=? AND q.live IS NOT NULL ORDER BY a.position""",
                (b.question_id,b.subject)).fetchall()
        if rows:
            item=json.loads(rows[0]["item"])
            if item["stem"].strip()==b.stem.strip() and item["grade"]==b.grade:
                points=[]
                allowed=set(item["codes"])
                for tags in (item.get("part_codes") or {}).values():
                    allowed.update(tags)
                for row in rows:
                    if row["point"]:
                        point=json.loads(row["point"])
                        if (point["code"] in allowed and point.get("subject","数学")==item["subject"]
                                and retrieval.school_stage(point.get("grade",7))==retrieval.school_stage(item["grade"])):
                            points.append(dict(point,common_pitfalls=[point["pitfall"]],general_tips=[point["tip"]]))
                if b.sub_questions and item.get("part_codes"):
                    mapped={pt["code"]:pt for pt in points}
                    return [mapped[code] for code in item["codes"] if code in mapped][:3],[],{k:[mapped[code] for code in codes if code in mapped]
                                            for k,codes in item["part_codes"].items()}
                return points[:3],[]
    if not topic and b.subject=="数学":
        with suppress(ValueError):
            topic=guide(math_stem(b.stem))["topic"]
    meta={"common_stem":b.common_stem,"sub_questions":b.sub_questions}
    queries={x["id"]:question_parts.focus(meta,x["id"]) for x in question_parts.nodes(b.sub_questions)}
    return retrieval.for_solution(b.stem,b.subject,b.school_stage or b.grade,topic=topic,
            **({"part_queries":queries} if queries else {}),
            question_type=b.question_type,question_id=b.question_id,
            allow_external=b.embedding_id or False,cancelled=cancellation.stop_event.get())


def step_frame(i,phase,delta=None):
    result=dict(section="steps",index=i,step_id=f"s{i+1}",phase=phase)
    if delta is not None:
        result["delta"]=delta
    return result


class Published:
    """Reconcile validated final values with visible fragments without replacing frozen nodes."""
    def __init__(self):
        self.idea=""
        self.steps={}
        self.completed=set()

    def observe(self,p):
        if isinstance(p,str):
            self.idea+=p
        elif p.get("section")=="steps":
            i=p["index"]
            self.steps[i]=self.steps.get(i,"")+p.get("delta","")
            if p["phase"]=="done":
                self.completed.add(i)

    def conflicts(self,answer):
        sol=answer.get("solution")
        if not sol:
            return self.steps or (self.idea and not answer["message"].startswith(self.idea))
        if not sol["idea"].startswith(self.idea):
            return True
        return any(i>=len(sol["steps"]) or not sol["steps"][i].startswith(old) or
                   (i in self.completed and old!=sol["steps"][i]) for i,old in self.steps.items())

    def remaining(self,sol):
        rest=sol["idea"][len(self.idea):]
        if rest:
            yield {"section":"idea","delta":rest}
        for i,step in enumerate(sol["steps"]):
            if i in self.completed:
                continue
            if i not in self.steps:
                yield step_frame(i,"start")
            rest=step[len(self.steps.get(i,"")):]
            if rest:
                yield step_frame(i,"delta",rest)
            yield step_frame(i,"done")
        yield {"section":"answer","delta":sol["answer"]}
        for i,text in enumerate(sol["pitfalls"]):
            yield {"section":"pitfalls","index":i,"delta":text}


SEARCH_BUDGET = 5.0
LEXICAL_BUDGET = .5
SEARCH_TAIL = 1.0


async def pipeline(b,uid,sid,stats,mark):
    photo=bool(b.image)
    crops=None
    if photo:
        with solve_trace.span("perception"):
            p=await worker("vision",media.perceive,media.Photo(image=b.image,model_id=b.vision_id),uid,defer_crops=True,defer_original=True)
        b.image=None
        crops=p.pop("_pending_crops",None)
        b._original=p.pop("_original",None)
        b.stem,b.asset_id,b.has_diagram=p["stem"],p["asset_id"],p["has_diagram"]
        b.subject,b.grade,b.question_type=p["subject"],p["grade"],p["question_type"]
        b.school_stage=p.get("school_stage")
        b._missing_tail=media.incomplete_tail(b.stem,p["uncertain"]) or ""
        if b._missing_tail:
            p["partial_note"]=b._missing_tail
    else:
        if not b.stem.strip():
            raise ValueError("请输入题干。")
        if media.references_diagram(b.stem):
            b.has_diagram=True
        p=dict(stem=b.stem,stem_md=b.stem,subject=b.subject,grade=b.grade,school_stage=b.school_stage,
               is_question=True,question_type=b.question_type,has_diagram=b.has_diagram,
               asset_id=b.asset_id,cropped_diagrams=[],uncertain=[])
    if not b.part_id:
        if b.sub_questions:
            p.update(common_stem=b.common_stem,sub_questions=question_parts.normalize_tree(b.sub_questions))
        elif not p.get("sub_questions"):
            p.update(question_parts.split(b.stem))
        b.common_stem=p.get("common_stem","")
        b.sub_questions=p.get("sub_questions",[])
    if b.part_id:
        p["part_id"]=b.part_id
    if not photo:
        key=question_parts.classify_task(
            b.question_type,
            getattr(b,"_focused_content",p.get("common_stem",b.stem)),b.sub_questions)
        b.question_type=QUESTION_TYPES[key]
        p.update(question_type=b.question_type)
    mark("perception_ready")
    cancellation.check()
    if p.get("is_question") is False:
        yield "perception_done",p
        yield "warning","图片中没有识别到试题，请上传含题目的照片。"
        return
    if p.get("is_question",True) is None or (p["uncertain"] and not b._missing_tail):
        if b._original:
            await worker("io",media.save,uid,b._original,b.has_diagram,key=b.asset_id)
        yield "perception_done",p
        yield "needs_confirmation",p
        return
    if b.has_diagram and b.diagram_id:
        b.model_id=b.diagram_id
    if b.has_diagram and not (b.asset_id or b.question_id):
        yield "perception_done",p
        yield "needs_confirmation",dict(p,uncertain=["题目依赖原图，请补充图片后重试。"])
        return
    bus=asyncio.Queue(maxsize=96)
    loop=asyncio.get_running_loop()
    flags={k:threading.Event() for k in ("solve","search","crop")}
    def on_delta(text):
        cancellation.check()
        if not text:
            return
        future=asyncio.run_coroutine_threadsafe(bus.put(("delta",text)),loop)
        try:
            future.result(timeout=5)
        except TimeoutError:
            future.cancel()
            raise ValueError("等待接收超时。") from None

    def solve():
        with solve_trace.span("lookup") as hit:
            q=lookup(b)
            hit.update(matched=bool(q))
        # A publication is local to this branch. Never mutate the B-lane
        # perception snapshot while retrieval is already reading it.
        turn=b
        if q and b._original:
            turn=b.model_copy(update={"stem":q["stem"],"grade":q["grade"],"question_id":q["id"],
                "school_stage":retrieval.school_stage(q["grade"]),"question_type":q["question_type"]})
        cancellation.check()
        if b.model_id and not q:
            cfg=store._frozen.get()[1].get(b.model_id)
            if cfg:
                stats.update(model_used=cfg.model,modality="multimodal" if b.has_diagram else "text")
        return lesson(turn,uid,q,"",on_delta)

    def call(label,fn):
        mark(label+"_started")
        try:
            cancellation.check()
            with solve_trace.span(label):
                return fn()
        finally:
            # An HTTP worker may outlive the caller after cancellation. The
            # online search completes at fallback/expiry, not worker exit.
            if label!="search":
                mark(label+"_finished")

    async def run(label,fn,seconds):
        nonlocal tail_deadline
        cancellation.stop_event.set(flags[label])
        details={}
        if label=="search":
            retrieval.observe_search(details)
            reserve=LEXICAL_BUDGET if b.embedding_id else 0
            seconds=max(0,search_deadline-loop.time()-reserve)
        try:
            value=await asyncio.wait_for(worker(label,call,label,fn),seconds)
            if label=="search" and details.get("retrieval_error") in ("timeout","unavailable"):
                stats["retrieval_status"]=details["retrieval_error"]
                stats["retrieval_fallback"]="lexical"
        except TimeoutError:
            value=None
            if label=="search":
                stats["retrieval_status"]="timeout"
                flags[label].set()
                remaining=min(LEXICAL_BUDGET,search_deadline-loop.time(),tail_deadline-loop.time())
                if b.embedding_id and remaining>0:
                    # Do not let the detached encoder or this second worker
                    # mutate each other's diagnostic fields or stop signals.
                    fallback_stop=threading.Event()
                    cancellation.stop_event.set(fallback_stop)
                    local_details={}
                    retrieval.observe_search(local_details)
                    try:
                        local=b.model_copy(update={"embedding_id":None})
                        value=await asyncio.wait_for(worker("fallback",find,local,None,""),remaining)
                        stats["retrieval_fallback"]="lexical"
                        details={**details, **local_details}
                    except Exception:
                        stats["retrieval_fallback"]="failed"
                    finally:
                        fallback_stop.set()
            elif label=="solve":
                stats["failure_reason"]="solver_timeout"
        except Exception as exc:
            value=None
            if label=="solve":
                stats["failure_reason"]=type(exc).__name__
        finally:
            flags[label].set()
            if label=="solve":
                tail_deadline=loop.time()+SEARCH_TAIL
            elif label=="search":
                stats.update(details)
                mark("search_finished")
        await bus.put((label,value))

    def submit(label,fn,seconds):
        mark(label+"_submitted")
        return asyncio.create_task(run(label,fn,seconds))

    search_deadline=loop.time()+SEARCH_BUDGET
    tail_deadline=float("inf")
    # Match the model's longer reasoning budget only for complex prompts.
    from tutoring import extended_answer
    solve_budget=180 if extended_answer(b) else 118
    jobs={"solve":submit("solve",solve,solve_budget),
          "search":submit("search",lambda:find(b,None,""),SEARCH_BUDGET)}
    if crops:
        jobs["crop"]=submit("crop",crops,5)
    # Route the bytes already owned by this request. The solver does not
    # wait for an object-store put followed by a redundant get.
    async def save_original():
        with solve_trace.span("image_save"):
            await worker("io",media.save,uid,b._original,b.has_diagram,key=b.asset_id)
    original=asyncio.create_task(save_original()) if b._original else None
    pending=set(jobs)
    visible=Published()
    sent=set()
    def part_event(frame):
        data=dict(frame)
        event=data.pop("event")
        key=data["part_id"]
        sub=next((s for s in question_parts.leaves(b.sub_questions) if s["id"]==key),{})
        data.update(number=sub.get("number",key),content=sub.get("content",""))
        if sub:
            data.update(type=sub.get("type"))
        if event=="part_step":
            data["step_id"]="s"+str(data["index"]+1)
        if event=="part_reset":
            sent.discard(key)
        if event=="part_done":
            sent.add(key)
        return event,data
    try:
        yield "perception_done",p
        if b._missing_tail:
            yield "warning",b._missing_tail
        while pending:
            try:
                if "solve" in pending:
                    branch,result=await asyncio.wait_for(bus.get(),.35)
                elif not bus.empty():
                    branch,result=bus.get_nowait()
                else:
                    # All answer frames have already been sent. Do not restart
                    # the grace period when another branch (e.g. crops) finishes.
                    remaining=min(search_deadline,tail_deadline)-loop.time()
                    if "search" not in pending:
                        remaining=min(.08,remaining)
                    branch,result=await asyncio.wait_for(bus.get(),max(0,remaining))
            except TimeoutError:
                if "solve" not in pending:
                    if "search" in pending:
                        stats["retrieval_status"]="timeout" if loop.time()>=search_deadline else "cancelled"
                        yield "exam_points_ready",[]
                    break
                if not await worker("io",still_running,uid,sid):
                    raise asyncio.CancelledError()
                continue
            # The original must be readable by the time the first step is actionable.
            if original and (branch=="solve" or (branch=="delta" and isinstance(result,dict)
                                                   and result.get("phase")=="done")):
                await original
                original=None
            if branch=="delta":
                if isinstance(result,dict) and result.get("event","").startswith("part_"):
                    yield part_event(result)
                elif isinstance(result,dict) and result.get("reset"):
                    sent.clear()
                    visible=Published()
                    yield "llm_reset",{}
                else:
                    visible.observe(result)
                    yield "llm_chunk",result if isinstance(result,dict) else dict(delta=result,section="idea")
                continue
            pending.remove(branch)
            if branch=="crop":
                if result:
                    yield "diagram_ready",{"cropped_diagrams":result}
            elif branch=="search":
                if result is None:
                    if stats["retrieval_status"]!="timeout":
                        stats["retrieval_status"]="unavailable"
                    yield "warning","考点检索暂不可用，仍可查看解答。"
                elif stats["retrieval_status"] not in ("timeout","unavailable"):
                    stats["retrieval_status"]="ok" if result[0] else "empty"
                yield "exam_points_ready",result[0] if result else []
                if result and len(result)>2:
                    for key,points in result[2].items():
                        yield "part_exam_points",dict(part_id=key,points=points)
                if result and result[1]:
                    yield "related_questions",result[1]
            else:
                if not result:
                    result=dict(stem=b.stem,current="",topic="",status="unavailable",
                         message="求解超时，请重试。" if stats.get("failure_reason")=="solver_timeout" else
                         "暂时未能生成完整解答，请核对题目后重试。",source="暂未解出")
                answer=result
                solution=answer.get("solution")
                parts=(solution or {}).get("parts",[])
                if not parts and (visible.conflicts(answer) or (visible.idea and not solution)):
                    visible=Published()
                    yield "llm_reset",{}
                report=answer.pop("verification",None)
                if report:
                    stats["verification_status"]=report.get("result","unknown")
                    yield "verification_done",report
                    yield "verify_done",report
                if solution:
                    answer["book_stem"]=canonical(b.stem)
                    if parts:
                        from multi_solution import frames
                        for part in parts:
                            if part["id"] not in sent:
                                for frame in frames(part):
                                    yield part_event(frame)
                    else:
                        for frame in visible.remaining(solution):
                            yield "llm_chunk",frame
                if answer.get("needs_confirmation"):
                    yield "needs_confirmation",dict(p,uncertain=[answer["message"]])
                else:
                    yield "llm_chunk",answer
    finally:
        for label,task in jobs.items():
            flags[label].set()
            task.cancel()
        if original:
            original.cancel()
        await asyncio.gather(*jobs.values(),*([original] if original else []),return_exceptions=True)


def record(sid,events,state):
    name,payload=events[-1]
    with db(True) as c:
        if name=="part_reset":
            scope=payload["part_id"]+":%"
            c.execute("UPDATE step_feedback_logs SET current_flag=0 WHERE solve_id=? AND step_id LIKE ?",(sid,scope))
            c.execute("DELETE FROM step_explanations WHERE solve_id=? AND step_id LIKE ?",(sid,scope))
        if name=="perception_done":
            c.execute("""UPDATE sp_runs SET stem=?,subject=?,grade=?,asset=?
                         WHERE id=? AND state='running'""",
                (payload["stem"],payload["subject"],payload["grade"],payload.get("asset_id"),sid))
        if name=="llm_reset" or state in ("failed","cancelled","unavailable","needs_confirmation"):
            step_feedback.invalidate(c,sid)
        c.execute("UPDATE sp_runs SET events=?,state=? WHERE id=? AND state='running'",
                  (json.dumps(events,ensure_ascii=False,separators=(",",":")),state,sid))
        saved=c.execute("SELECT state FROM sp_runs WHERE id=?",(sid,)).fetchone()["state"]
    if saved!="running" or len(events)==2:
        cache_run(sid,saved)
    return saved


def wire(sid,rev,idx,event):
    return ServerSentEvent(event=event[0],data=event[1],id=f"{sid}:{rev}:{idx}")


async def produce(uid,b,sid,out):
    trace=solve_trace.Trace(sid)
    events=[]
    rev=1
    status="invalid"
    stats=dict(model_used="local",modality="text",retrieval_status="skipped",verification_status="skipped")
    clock=time.monotonic()
    times={}
    def mark(key):
        if key=="first_content" and key not in times:
            trace.point("first_visible")
        times.setdefault(key,round((time.monotonic()-clock)*1000,1))

    async def emit(name,data,state="running"):
        nonlocal rev
        if name=="llm_reset":
            rev+=1
            data["revision"]=rev
        if isinstance(data,dict):
            data=dict(data,seq=len(events)+1,revision=rev,solve_id=sid)
        events.append([name,data])
        if await worker("io",record,sid,events,state)=="cancelled":
            events.pop()
            raise asyncio.CancelledError()
        out.put_nowait(wire(sid,rev,len(events),events[-1]))

    signal=threading.Event()
    cancellation.stop_event.set(signal)
    try:
        with solve_trace.span("configuration"):
            snapshot=await worker("io",store.configuration)
        store._frozen.set(snapshot)
        roles,models,_=snapshot
        if b.image:
            for key,role in (("vision_id","vision"),("model_id","coach"),("diagram_id","diagram"),("embedding_id","embedding")):
                if key not in b.model_fields_set:
                    setattr(b,key,roles[role]["model_id"])
        route={k:{"id":r["model_id"],"version":r["active"]} for k,r in roles.items()}
        await emit("solve_started",dict(request_id=b.request_id,parent_solve_id=b.parent_solve_id,
             source_revision=b.source_revision,intent=b.intent,part_id=b.part_id,question_id=b.question_id,roles=route))
        mark("submitted")
        with solve_trace.span("queue"):
            wait=await solve_dispatch.acquire(sid,emit,lambda:still_running(uid,sid))
        stats["queue_wait_ms"]=wait
        load_metrics.record("started",wait)
        if events[-1][0]=="solve_queued":
            await emit("solve_admitted",dict(wait_ms=wait))
        mark("started")
        async with asyncio.timeout(210):
            async with aclosing(pipeline(b,uid,sid,stats,mark)) as seq:
                async for name,payload in seq:
                    if name=="perception_done" and payload.get("is_question") is False:
                        status="non_question"
                    elif name=="needs_confirmation":
                        status="needs_confirmation"
                    elif name=="part_idea":
                        mark("first_content")
                    elif name=="llm_chunk":
                        if payload.get("delta","").strip():
                            mark("first_content")
                        if "status" in payload:
                            status=payload["status"]
                            if payload.get("solution"):trace.point("completed_answer")
                            for key in ("model_used","modality","plugin_versions","method"):
                                if key in payload:
                                    stats[key]=payload[key]
                    await emit(name,payload)
    except asyncio.CancelledError:
        status="cancelled"
    except Exception as e:
        status="failed"
        if isinstance(e,solve_dispatch.Busy):
            stats["failure_reason"]="overload"
        if any(k=="llm_chunk" for k,_ in events):
            await emit("llm_reset",{})
        message="解题等待超时，请稍后重试。" if isinstance(e,TimeoutError) else (
                  str(e) if isinstance(e,ValueError) else "暂时无法完成本轮，请稍后重试。")
        await emit("warning",message)
    finally:
        signal.set()
        mark("finished")
        try:
            if status=="cancelled":
                await worker("io",terminate_run,uid,sid)
            else:
                await emit("solve_done",dict(status=status,state=status,timing_ms=dict(times),**stats),status)
        except asyncio.CancelledError:
            status="cancelled"
        finally:
            if status=="cancelled":
                out.put_nowait(wire(sid,rev,len(events)+1,["solve_done",dict(solve_id=sid,status=status,
                                    state=status,revision=rev,seq=len(events)+1)]))
            load_metrics.record("rejected" if stats.get("failure_reason")=="overload" else
                                "failed" if status in ("unavailable","invalid") else status)
            ACTIVE.pop(sid,None)
            await asyncio.shield(solve_dispatch.release(sid))
            trace.point("final_event",retrieval_status=stats.get("retrieval_status"),model_used=stats.get("model_used"))
            trace.close(status,b.subject,b.question_type)
            try:
                await worker("io",trace.save)
            finally:
                out.put_nowait(None)


def terminate_run(uid,sid):
    with db(True) as c:
        row=c.execute("SELECT state,events FROM sp_runs WHERE id=? AND uid=?",(sid,uid)).fetchone()
        if row and row["state"]=="running":
            events=json.loads(row["events"])
            events.append(["solve_done",dict(status="cancelled",state="cancelled",solve_id=sid,
                     revision=revision(events),seq=len(events)+1,retrieval_status="cancelled",verification_status="skipped")])
            c.execute("UPDATE sp_runs SET state='cancelled',events=? WHERE id=? AND state='running'",
                      (json.dumps(events,ensure_ascii=False),sid))
            step_feedback.invalidate(c,sid)
            cache_run(sid,"cancelled")
            return True
    return False


async def stream(uid,b,sid,replay,after):
    if replay:
        while True:
            row=await worker("io",owned,uid,sid)
            events=json.loads(row["events"])
            rev=1
            for n,event in enumerate(events,1):
                if event[0]=="llm_reset":
                    rev+=1
                if n>after:
                    yield wire(sid,rev,n,event)
                    after=n
            if row["state"]!="running":
                if not events or events[-1][0]!="solve_done":
                    yield wire(sid,rev,after+1,["solve_done",dict(solve_id=sid,status=row["state"])])
                return
            if time.time()-row["created"]>solve_dispatch.WAIT+solve_dispatch.ACTIVE_TTL:
                await worker("io",terminate_run,uid,sid)
            else:
                await asyncio.sleep(.1)
    # A transport disconnect frees its subscriber. The bounded producer owns the run
    # until explicit cancellation or completion, so reconnects never pay for a new solve.
    out=asyncio.Queue()
    ACTIVE[sid]=asyncio.create_task(produce(uid,b,sid,out))
    while (event:=await out.get()) is not None:
        yield event


class BookItem(Stem):
    grade:int|None=Field(default=None,ge=1,le=12)
    school_stage:Literal["primary","junior_high","high_school"]|None=None
    diagnosis:str|None=Field("",max_length=600)


class Feedback(BaseModel):
    category:str=Field(max_length=60)
    note:str=Field("",max_length=500)


def canonical(stem):
    try:
        return equation(stem)[0]
    except ValueError:
        return stem.strip()


def install(app,admin_only):
    initialize()
    step_feedback.install(app)
    solve_trace.install(app,admin_only)
    def preflight(body:Turn,request:Request,uid:str=Depends(student_id)):
        if request.url.path.endswith("/text/stream"):
            if body.image or body.has_diagram:
                raise ValueError("文字重解无需重新发送原图。")
            if body.intent=="solve" and body.parent_solve_id:
                body.intent="edit"
            body.asset_id=None
        sid,replay=prepare(body,uid,request)
        return body,uid,sid,replay

    @app.post("/api/v2/solve/text/stream",response_class=EventSourceResponse)
    @app.post("/api/v2/solve/stream",response_class=EventSourceResponse)
    async def solve(request:Request,prepared=Depends(preflight)):
        body,uid,sid,replay=prepared
        last=request.headers.get("last-event-id","").split(":")
        after=int(last[-1]) if replay and len(last) in (2,3) and last[0]==sid and last[-1].isdigit() and len(last[-1])<10 else 0
        async for event in stream(uid,body,sid,replay,after):
            yield event

    @app.get("/api/v2/solves/{sid}")
    def snapshot(sid:str,uid:str=Depends(student_id)):
        r=owned(uid,sid)
        events=json.loads(r["events"])
        return dict(solve_id=sid,status=r["state"],revision=revision(events),seq=len(events),last_seq=len(events),events=events)

    @app.post("/api/v2/solves/{sid}/cancel")
    def cancel(sid:str,uid:str=Depends(student_id)):
        owned(uid,sid)
        if terminate_run(uid,sid) and (job:=ACTIVE.get(sid)):
            job.get_loop().call_soon_threadsafe(job.cancel)
        return {"ok":True}

    @app.post("/api/v2/solves/{sid}/feedback")
    def feedback(sid:str,body:Feedback,uid:str=Depends(student_id)):
        owned(uid,sid)
        throttle("feedback:"+uid,20)
        with db(True) as c:
            c.execute("INSERT INTO sp_feedback VALUES (?,?,?,?,?,0)",(new_id(),uid,sid,body.category,body.note))
        return {"ok":True}

    @app.get("/api/admin/feedback",dependencies=[Depends(admin_only)])
    def reports():
        with db() as c:
            return [dict(r) for r in c.execute("""SELECT f.id,f.closed,f.note,f.category,r.stem FROM sp_feedback f
                 LEFT JOIN sp_runs r ON r.id=f.run_id ORDER BY f.closed,r.created DESC LIMIT 100""")]

    @app.post("/api/admin/feedback/{fid}",dependencies=[Depends(admin_only)])
    def resolve(fid:str):
        with db(True) as c:
            c.execute("UPDATE sp_feedback SET closed=1 WHERE id=?",(fid,))
        return {"ok":True}

    @app.get("/api/book")
    def book(uid:str=Depends(student_id)):
        with db() as c:
            rows=[dict(r,ready=r["due"]<=date.today().isoformat()) for r in c.execute("""
              SELECT b.stem,b.subject,b.grade,b.question_id,b.stage,b.diagnosis,b.due,m.id AS asset_id,
                     (coalesce(b.asset_id,'')<>'' AND m.id IS NULL) AS asset_expired
              FROM sp_book b LEFT JOIN sp_media m ON m.id=b.asset_id AND m.uid=b.uid AND m.expires>?
              WHERE b.uid=? ORDER BY b.due,b.stem""",(int(time.time()),uid))]
            stats=dict(c.execute("""SELECT count(*) AS total, coalesce(sum(CASE WHEN assisted=0 AND correct=1 THEN 1 ELSE 0 END),0)
                   AS independent FROM sp_attempts WHERE uid=?""",(uid,)).fetchone())
        for row in rows:
            if row["grade"]<=0:
                row["school_stage"]=next((k for k,v in STAGES.items() if v==row["grade"]),None)
                row["grade"]=None
        return dict(items=rows,stats=stats)

    @app.get("/api/v2/reviews/today")
    def today(uid:str=Depends(student_id)):
        return [i for i in book(uid)["items"] if i["ready"]]

    @app.post("/api/book/{action}")
    def update(action:Literal["save","remove"],body:BookItem,uid:str=Depends(student_id)):
        if body.grade:
            catalog.validate_scope(body.subject,body.grade)
        stem=canonical(body.stem)
        if not stem:
            raise ValueError("题目不能为空。")
        if body.asset_id and action=="save":
            media.get(uid,body.asset_id)
        args=(uid,stem,body.subject,body.grade or STAGES.get(body.school_stage,0))
        with db(True) as c:
            if action=="save":
                c.execute("""INSERT INTO sp_book(uid,stem,subject,grade,question_id,asset_id,diagnosis,due,stage)
                 VALUES (?,?,?,?,?,?,?,?,0)
                 ON CONFLICT(uid,subject,grade,stem) DO UPDATE SET diagnosis=excluded.diagnosis,
                 question_id=COALESCE(excluded.question_id,sp_book.question_id),
                 asset_id=COALESCE(excluded.asset_id,sp_book.asset_id)""",
                 (*args,body.question_id,body.asset_id,body.diagnosis,date.today().isoformat()))
            else:
                for table in ("sp_book","sp_attempts"):
                    c.execute(f"DELETE FROM {table} WHERE uid=? AND stem=? AND subject=? AND grade=?",args)
        return {"ok":True,"stem":stem}
