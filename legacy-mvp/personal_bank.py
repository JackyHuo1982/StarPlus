"""Private, immutable copies of completed student solutions.

Run events, not a second upload or a browser-provided answer, are the source.
The snapshot deliberately has no foreign key to the 24-hour run/asset tables.
"""
import hashlib
import json
import secrets
import time

from fastapi import Depends, HTTPException, Query, Response

import catalog
import media
import question_parts
import retrieval
from store import db


def init():
    with db(True) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS sp_personal_questions(
            id TEXT PRIMARY KEY, uid TEXT NOT NULL, solve_id TEXT NOT NULL,
            fingerprint TEXT NOT NULL, stem TEXT NOT NULL, created BIGINT NOT NULL,
            body TEXT NOT NULL, UNIQUE(uid,solve_id), UNIQUE(uid,fingerprint))""")
        c.execute("""CREATE INDEX IF NOT EXISTS personal_owner_date
                     ON sp_personal_questions(uid,created DESC,id DESC)""")
        c.execute("""CREATE TABLE IF NOT EXISTS sp_personal_media(
            question_id TEXT NOT NULL REFERENCES sp_personal_questions(id) ON DELETE CASCADE,
            position INTEGER NOT NULL, raw BYTEA NOT NULL,
            PRIMARY KEY(question_id,position))""")


def get_item(c,uid,key):
    row=c.execute("SELECT body FROM sp_personal_questions WHERE uid=? AND id=?",(uid,key)).fetchone()
    if not row:
        raise HTTPException(404,"未找到这道个人题目。")
    return json.loads(row[0])


def images(c,uid,key):
    get_item(c,uid,key)
    return [bytes(r[0]) for r in c.execute(
        "SELECT raw FROM sp_personal_media WHERE question_id=? ORDER BY position",(key,))]


def _points(c,items,subject,stage):
    codes=list(dict.fromkeys(p["code"] for p in items if p.get("code")))[:3]
    if not codes:
        return []
    rows=c.execute("SELECT code,live FROM points WHERE live IS NOT NULL AND code IN ("+
                   ",".join("?" for _ in codes)+")",tuple(codes))
    current={row["code"]:json.loads(row["live"]) for row in rows}
    result=[]
    for code in codes:
        p=current.get(code)
        if not p or p.get("subject","数学")!=subject:
            continue
        if stage and stage!=retrieval.school_stage(p.get("grade",7)):
            continue
        result.append(dict(code=code,name=p["name"],tip=p.get("tip",""),pitfall=p.get("pitfall","")))
    return result


def _solution(events):
    final=None
    for event,part in events:
        if event=="llm_reset":
            final=None
        if event=="llm_chunk" and part.get("status"):
            final=part
    if not final or final.get("status")!="solved" or final.get("partial"):
        raise HTTPException(409,"请在完整解答生成后再加入题库。")
    data=final.get("solution") or {}
    if data.get("parts") is not None:
        meta=dict(events).get("perception_done",{})
        return catalog.validated_parts(data,meta.get("sub_questions"),meta.get("subject"))
    def valid(x):
        return isinstance(x,str) and bool(x.strip())
    if (not all(valid(data.get(k)) for k in ("idea","answer"))
            or not all(isinstance(data.get(k),list) and data[k] and all(map(valid,data[k]))
                       for k in ("steps","pitfalls"))):
        raise HTTPException(409,"当前解答不完整，无法加入题库。")
    return {k:data[k] for k in ("idea","steps","answer","pitfalls")}


def _edited_photo(uid,start):
    # A text correction deliberately omits the original from the solver request.
    # Recover it only for the owner's library, never from a client-supplied URL.
    if start.get("intent")!="edit" or not start.get("parent_solve_id"):
        return []
    with db() as c:
        parent=c.execute("SELECT asset FROM sp_runs WHERE id=? AND uid=? AND created>?",
                         (start["parent_solve_id"],uid,int(time.time())-86400)).fetchone()
    if parent and parent["asset"]:
        try:
            return [media.get(uid,parent["asset"])[0]]
        except (HTTPException,FileNotFoundError):
            pass
    return []


def _files(uid,run,meta,events):
    # Read bytes before entering the write transaction. The private copy and
    # question are committed together; no signed or temporary URLs survive.
    output=[]
    if run["asset"]:
        try:
            output.append(media.get(uid,run["asset"])[0])
            for url in events.get("diagram_ready",meta).get("cropped_diagrams",[]):
                output.append(media.get(uid,url.removeprefix("/api/assets/"))[0])
        except (HTTPException,FileNotFoundError) as exc:
            raise HTTPException(409,"原题图片已失效，请重新上传后保存。") from exc
    elif meta.get("has_diagram"):
        raise HTTPException(409,"缺少必要配图，请重新上传原题。")
    else:
        return _edited_photo(uid,events.get("solve_started",{}))
    return output


def save(uid,solve_id):
    with db() as c:
        existing=c.execute("SELECT body FROM sp_personal_questions WHERE uid=? AND solve_id=?",
                           (uid,solve_id)).fetchone()
        if existing:
            return json.loads(existing[0])
        run=c.execute("SELECT * FROM sp_runs WHERE uid=? AND id=? AND created>?",
                      (uid,solve_id,int(time.time())-86400)).fetchone()
    if not run:
        raise HTTPException(404,"解答已过期或无权访问。")
    log=json.loads(run["events"])
    events=dict(log)
    meta=events.get("perception_done",{})
    start=events.get("solve_started",{})
    if (run["state"]!="solved" or events.get("solve_done",{}).get("status")!="solved"
            or events.get("verification_done",{}).get("result")=="failed"
            or start.get("intent") not in ("solve","edit","alternative")
            or not run["stem"].strip() or meta.get("is_question") is not True
            or meta.get("partial_note")):
        raise HTTPException(409,"仅可保存已完成的完整试题解答。")
    solution=_solution(log)
    if meta.get("sub_questions") and len(question_parts.leaves(meta["sub_questions"]))>1 and not solution.get("parts"):
        raise HTTPException(409,"请在全部小问生成后保存。")
    stage=meta.get("school_stage") or retrieval.school_stage(run["grade"])
    files=_files(uid,run,meta,events)
    has_diagram=bool(meta.get("has_diagram"))
    # Photo compression and camera angle need not match for text-only questions.
    hashes=[hashlib.sha256(files[0]).hexdigest()] if has_diagram else []
    fingerprint=catalog.digest(run["stem"],run["subject"],stage,hashes)
    key=secrets.token_hex(16)
    with db(True) as c:
        points=_points(c,events.get("exam_points_ready",[]),run["subject"],stage)
        item=dict(id=key,solve_id=solve_id,stem=run["stem"],subject=run["subject"],grade=run["grade"],
                  school_stage=stage,question_type=meta.get("question_type") or "综合题",
                  has_diagram=has_diagram,solution=solution,points=points,codes=[p["code"] for p in points],
                  media_urls=[f"/api/v2/my-questions/{key}/images/{i}" for i in range(len(files))],
                  created=int(time.time()),fingerprint=fingerprint)
        if solution.get("parts"):
            received={v["part_id"]:v.get("points",[]) for event,v in log if event=="part_exam_points"}
            groups={q["id"]:_points(c,received.get(q["id"],[]),run["subject"],stage)
                    for q in question_parts.nodes(meta["sub_questions"])}
            item.update(common_stem=meta.get("common_stem") or "",sub_questions=catalog.question_tree(meta["sub_questions"]),
                        part_points=groups,part_codes={key:[p["code"] for p in pts] for key,pts in groups.items()})
        cur=c.execute("""INSERT INTO sp_personal_questions(id,uid,solve_id,fingerprint,stem,created,body)
                         VALUES (?,?,?,?,?,?,?) ON CONFLICT DO NOTHING""",
                      (key,uid,solve_id,fingerprint,item["stem"],item["created"],json.dumps(item,ensure_ascii=False)))
        if not cur.rowcount:
            # A duplicate click must not replace a reviewed solution or its media.
            row=c.execute("""SELECT body FROM sp_personal_questions
                             WHERE uid=? AND (solve_id=? OR fingerprint=?)""",
                          (uid,solve_id,fingerprint)).fetchone()
            return json.loads(row[0])
        for index,raw in enumerate(files):
            c.execute("INSERT INTO sp_personal_media(question_id,position,raw) VALUES (?,?,?)",(key,index,raw))
        return item


def install(app,student_id,statuses):
    def annotate(uid,items):
        links=statuses(uid,[item["id"] for item in items]) if items else {}
        for item in items:
            item.update(status="private",question_id=None,reason="")
            item.update(links.get(item["id"],{}))
        return items

    @app.post("/api/v2/my-questions/{solve_id}")
    def collect(solve_id:str,uid:str=Depends(student_id)):
        return annotate(uid,[save(uid,solve_id)])[0]

    @app.get("/api/v2/my-questions")
    def listing(q:str=Query("",max_length=256),page:int=Query(1,ge=1,le=1000000),uid:str=Depends(student_id)):
        where=" FROM sp_personal_questions WHERE uid=?"
        args=(uid,)
        if q.strip():
            where+=" AND lower(stem) LIKE lower(?) ESCAPE '!'"
            args+=( "%"+q.strip().replace("!","!!").replace("%","!%").replace("_","!_")+"%", )
        with db() as c:
            total=c.execute("SELECT count(*)"+where,args).fetchone()[0]
            rows=c.execute("SELECT body"+where+" ORDER BY created DESC,id DESC LIMIT 20 OFFSET ?",
                           (*args,(page-1)*20))
            items=[json.loads(row[0]) for row in rows]
        return dict(items=annotate(uid,items),total=total)

    @app.get("/api/v2/my-questions/{key}")
    def detail(key:str,uid:str=Depends(student_id)):
        with db() as c:
            item=get_item(c,uid,key)
        return annotate(uid,[item])[0]

    @app.get("/api/v2/my-questions/{key}/images/{position}")
    def image(key:str,position:int,uid:str=Depends(student_id)):
        with db() as c:
            row=c.execute("""SELECT m.raw FROM sp_personal_media m
                         JOIN sp_personal_questions q ON q.id=m.question_id
                         WHERE q.uid=? AND q.id=? AND m.position=?""",(uid,key,position)).fetchone()
        if not row:
            raise HTTPException(404,"未找到该题图片。")
        raw=bytes(row[0])
        return Response(raw,media_type=media.content_type(raw),headers={"Cache-Control":"private, no-store"})
