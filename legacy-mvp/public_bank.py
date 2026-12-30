"""Moderated contributions. Only immutable, owner-bound snapshots enter the queue."""
from difflib import SequenceMatcher
import json
import logging
import re
import time
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
import catalog
import media
import personal_bank
import question_parts
import retrieval
import solution
from store import db

log = logging.getLogger(__name__)


def init():
    with db(True) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS sp_contributions(
            id TEXT PRIMARY KEY, uid TEXT NOT NULL, personal_id TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('pending','linked','published','rejected')),
            reason TEXT NOT NULL DEFAULT '', question_id TEXT, created INTEGER NOT NULL,
            reviewed INTEGER, UNIQUE(uid,personal_id))""")
        c.execute("CREATE INDEX IF NOT EXISTS sp_contribution_queue ON sp_contributions(status,created)")


def statuses(uid,keys,c=None):
    if not keys:
        return {}
    if c is None:
        with db() as cx:
            return statuses(uid,keys,cx)
    rows=c.execute(f"""SELECT id,personal_id,status,question_id,reason FROM sp_contributions
                       WHERE uid=? AND personal_id IN ({','.join('?'*len(keys))})""",(uid,*keys))
    return {r["personal_id"]:dict(submission_id=r["id"],status=r["status"],
                                  question_id=r["question_id"],reason=r["reason"]) for r in rows}


class Fields(BaseModel):
    idea:str
    steps:list[str]
    answer:str
    pitfalls:list[str]
    parts:list[dict]|None=None
    sub_questions:list[dict]|None=None


class Review(BaseModel):
    common_stem:str|None=Field(None,max_length=4000)
    sub_questions:list[dict]|None=None
    part_codes:dict[str,list[str]]|None=None
    stem:str|None=Field(None,max_length=4000)
    grade:int|None=Field(None,ge=1,le=12)
    subject:str|None=None
    question_type:str|None=None
    difficulty:int|None=Field(None,ge=1,le=5)
    codes:list[str]|None=Field(None,max_length=10)
    solution:Fields|None=None
    image_indices:list[int]|None=Field(None,max_length=5)
    question_id:str=""
    reason:str=Field("",max_length=500)


def _defaults(item,images):
    if not item.get("has_diagram"):
        return []
    return list(range(1,min(6,len(images)))) or ([0] if images else [])


def _scope(item):
    stage=retrieval.school_stage(item.get("grade")) or item.get("school_stage")
    if stage not in ("primary","junior_high","high_school") or item["subject"] not in catalog.SUBJECTS:
        raise ValueError("请核对题目的学科与学段。")
    return stage


def _exact(c,item,images):
    # Never merge a shared diagram caption by text alone. Compare the actual
    # published illustration bytes, not the transient/private media URLs.
    stage=_scope(item)
    for row in c.execute("""SELECT id,live,grade FROM questions WHERE live IS NOT NULL
                          AND subject=? AND stem_plain=? ORDER BY id""",
                         (item["subject"],catalog.plain(item["stem"]))):
        if retrieval.school_stage(row["grade"])!=stage:
            continue
        urls=json.loads(row["live"]).get("media_urls",[])
        if len(urls)!=len(images):
            continue
        if all(re.fullmatch(r"/api/illustrations/[a-f0-9]{40}",u) and
               media.illustration(u.rsplit('/',1)[1],True)==raw for u,raw in zip(urls,images)):
            return row["id"]
    return None


def _fields(content):
    ordered={k:content.get(k) for k in ("idea","steps","answer","pitfalls")}
    return solution.parse_solution(catalog.encode(ordered))


def submit(uid,key):
    with db(True) as c:
        catalog.lock(c)
        item=personal_bank.get_item(c,uid,key)
        prior=statuses(uid,[key],c).get(key)
        if prior and prior["status"]!="rejected":
            return dict(prior,id=prior["submission_id"])
        _scope(item)
        if item.get("sub_questions"):
            catalog.validated_parts(item["solution"],item["sub_questions"],item["subject"])
        else:
            _fields(item["solution"])
        images=personal_bank.images(c,uid,key) if item.get('has_diagram') else []
        if item.get('has_diagram') and not images:
            raise ValueError("请补充完整配图后再投稿。")
        match=_exact(c,item,[images[i] for i in _defaults(item,images)])
        # An editor may have selected the full photo instead of the default
        # crops. Compare the original as well, never just a diagram caption.
        if not match and len(images)>1:
            match=_exact(c,item,images[:1])
        now=int(time.time())
        # Give a resubmission a new ID: stale reviewer tabs cannot act on it.
        c.execute("""INSERT INTO sp_contributions(id,uid,personal_id,status,question_id,created,reviewed)
                     VALUES (?,?,?,?,?,?,?) ON CONFLICT(uid,personal_id) DO UPDATE SET
                     id=excluded.id,status=excluded.status,reason='',question_id=excluded.question_id,
                     created=excluded.created,reviewed=excluded.reviewed""",
                  (uuid4().hex,uid,key,"linked" if match else "pending",match,now,now if match else None))
        saved=statuses(uid,[key],c)[key]
        return dict(saved,id=saved["submission_id"])


def _row(c,sid):
    r=c.execute("SELECT * FROM sp_contributions WHERE id=?",(sid,)).fetchone()
    if not r:
        raise HTTPException(404,"找不到投稿。")
    return r


def _summary(row,item):
    return {**{k:row[k] for k in ("id","status","question_id","reason","created","reviewed")},
            **{k:item.get(k) for k in ("subject","grade","school_stage","question_type","stem","has_diagram")}}


def listing(status,page,uid=None):
    filters,params=[],[]
    if status!="all":
        filters.append("s.status=?")
        params.append(status)
    if uid is not None:
        filters.append("s.uid=?")
        params.append(uid)
    sql=""" FROM sp_contributions s JOIN sp_personal_questions p
            ON p.id=s.personal_id AND s.uid=p.uid"""
    if filters:
        sql+=" WHERE "+" AND ".join(filters)
    with db() as c:
        n=c.execute("SELECT count(*)"+sql,tuple(params)).fetchone()[0]
        rows=c.execute("SELECT s.*,p.body"+sql+" ORDER BY s.created DESC,s.id LIMIT 20 OFFSET ?",
                       (*params,min(max(page-1,0)*20,n)))
        items=[_summary(r,json.loads(r["body"])) for r in rows]
        return dict(items=items,total=n)


def candidates(item):
    stage=_scope(item)
    stem=catalog.plain(item["stem"])
    try:
        hits=retrieval.search(stem,item["subject"],stage,limit=10,allow_external=True,expand=False)
        scores={q['id']:q.get('vector_score',0) for q in hits["questions"]} if hits["source"].endswith("-embedding") else {}
    except Exception as exc:
        log.warning("Contribution duplicate search fell back to text (%s)",type(exc).__name__)
        scores={}
    # Score only stems, then fetch full published answers for the shortlist.
    first,last={"primary":(1,6),"junior_high":(7,9),"high_school":(10,12)}[stage]
    with db() as c:
        rows=c.execute("""SELECT id,stem_plain FROM questions
                          WHERE subject=? AND grade BETWEEN ? AND ? AND live IS NOT NULL""",
                       (item["subject"],first,last)).fetchall()
    found=[]
    # A shared subquestion suggests review, never automatic whole-question linking.
    parts=[("".join(n["number"] for n in q.get("ancestors",[]))+q["number"],catalog.plain(q["content"]))
           for q in question_parts.leaves(item.get("sub_questions") or [])]
    overlaps={}
    for row in rows:
        vector=scores.get(row["id"],0)
        other=row["stem_plain"]
        shared=[label for label,body in parts if len(body)>=8 and body in other]
        ratio=SequenceMatcher(None,stem,other)
        if not shared and vector<catalog.MIN_DUPLICATE_COSINE and ratio.quick_ratio()<catalog.MIN_DUPLICATE_TEXT:
            continue
        score=ratio.ratio()
        if not shared and score<catalog.MIN_DUPLICATE_TEXT and vector<catalog.MIN_DUPLICATE_COSINE:
            continue
        overlaps[row["id"]]=shared
        semantic=vector>=catalog.MIN_DUPLICATE_COSINE and vector>score
        found.append((row['id'],round(vector if semantic else score,3),"semantic" if semantic else "text"))
    if not found:
        return []
    shortlist=sorted(found,key=lambda q:(-q[1],q[0]))[:10]
    ids=[q[0] for q in shortlist]
    with db() as c:
        live={r['id']:r['live'] for r in c.execute(
            f"""SELECT id,live FROM questions WHERE subject=? AND grade BETWEEN ? AND ?
                AND live IS NOT NULL AND id IN ({','.join('?'*len(ids))})""",
            (item["subject"],first,last,*ids))}
    return [dict(**catalog.student_view(live[key]),answer=json.loads(live[key]).get('answer',''),
                 score=score,method=method,shared_parts=overlaps[key]) for key,score,method in shortlist if key in live]


def detail(sid):
    with db() as c:
        row=_row(c,sid)
        item=personal_bank.get_item(c,row["uid"],row["personal_id"])
        urls=[f"/api/admin/submissions/{sid}/images/{i}" for i in range(len(item['media_urls']))]
        public=dict(_summary(row,item),difficulty=3,codes=item.get('codes',[]),media_urls=urls,
                    image_indices=_defaults(item,urls),solution=item['solution'])
        public.update({k:item[k] for k in ("common_stem","sub_questions","part_codes") if k in item})
    # No open DB transaction when the remote embedder runs.
    public['candidates']=candidates(item) if row["status"]=="pending" else []
    return public


def _publish(c,row,item,body,created):
    merged={**item,**body.model_dump(exclude_none=True)}
    if not merged.get("grade"):
        raise ValueError("请核对并补齐年级。")
    structure={}
    if item.get("sub_questions"):
        questions=catalog.question_tree(merged["sub_questions"])
        def structure_keys(tree):
            return [(q["id"],q["number"]) for q in question_parts.nodes(tree)]
        if structure_keys(questions)!=structure_keys(item["sub_questions"]):
            raise ValueError("不可遗漏小问或改变小问顺序。")
        # Direct review clients may edit a shared condition without resending
        # the full OCR text. Rebuild the stem before exact matching in that case.
        old=question_parts.nodes(item["sub_questions"])
        current=question_parts.nodes(questions)
        if (merged.get("common_stem")!=item.get("common_stem")
                or any(a["content"]!=b["content"] for a,b in zip(old,current))):
            lines=[merged.get("common_stem") or "",*(q["number"]+" "+q["content"] for q in current)]
            merged["stem"]="\n".join(line.strip() for line in lines if line.strip())
        fields=catalog.validated_parts(merged["solution"],questions,merged["subject"],merged.get("common_stem"),True)
        structure=dict(common_stem=merged.get("common_stem",""),sub_questions=questions,
                       part_codes=merged.get("part_codes",{}))
        if not merged.get("codes"):
            merged["codes"]=list(dict.fromkeys(code for codes in structure["part_codes"].values() for code in codes))[:10]
    else:
        fields=_fields(merged["solution"])
        issue=solution.review_issue(merged['stem'],merged['subject'],merged['question_type'],fields)
        if issue:
            raise ValueError(issue)
    if not merged.get("codes"):
        raise ValueError("请至少选择一个已发布的考点。")
    images=personal_bank.images(c,row["uid"],row["personal_id"])
    indices=body.image_indices if body.image_indices is not None else _defaults(item,images)
    if (len(indices)!=len(set(indices)) or any(i<0 or i>=len(images) for i in indices)
            or (item.get("has_diagram") and not indices)):
        raise ValueError("请核对配图。图题须至少保留一张。")
    chosen=[images[i] for i in indices]
    if structure:
        # Crop i in perception corresponds to private image i+1. The original
        # (index 0) may replace one or more crops after editorial review.
        def remap_images(tree):
            for q in tree:
                if "images" in q:
                    mapped=[indices.index(i+1) for i in q["images"] if i+1 in indices]
                    if not mapped and q["images"] and 0 in indices:
                        mapped=[indices.index(0)]
                    q["images"]=mapped
                if q.get("children"):
                    remap_images(q["children"])
        remap_images(structure["sub_questions"])
    match=_exact(c,merged,chosen)
    if match:
        return "linked",match
    q=catalog.Question(subject=merged["subject"],grade=merged["grade"],stem=merged["stem"].strip(),
                       question_type=merged["question_type"],difficulty=body.difficulty or 3,
                       codes=merged["codes"],answer=fields['answer'],solution="\n".join(fields['steps']),
                       structured_solution=fields,source="学生投稿（已审核）",**structure)
    for raw in chosen:
        key=media.save(None,raw,illustration=True,conn=c,
                       fingerprint=media.photo_digest(raw) if indices==[0] else None)
        created.append(key)
        q.media_urls.append("/api/illustrations/"+key)
    return "published",catalog.save(c,q,True)


def moderate(sid,action,body):
    created=[]
    try:
        with db(True) as c:
            catalog.lock(c)
            row=_row(c,sid)
            if row['status']!='pending':
                raise HTTPException(409,"该投稿已审核，请刷新列表。")
            item=personal_bank.get_item(c,row["uid"],row["personal_id"])
            qid=None
            reason=""
            if action=="reject":
                status="rejected"
                reason=body.reason.strip()
                if not reason:
                    raise ValueError("请填写退回原因。")
            elif action=="link":
                target=c.execute("SELECT subject,grade FROM questions WHERE id=? AND live IS NOT NULL",
                                 (body.question_id,)).fetchone()
                if (not target or target['subject']!=item['subject'] or
                        retrieval.school_stage(target['grade'])!=_scope(item)):
                    raise ValueError("只能关联同学科、同学段已发布的题目。")
                status,qid="linked",body.question_id
            elif action=="publish":
                status,qid=_publish(c,row,item,body,created)
            else:
                raise ValueError("未知操作。")
            c.execute("UPDATE sp_contributions SET status=?,question_id=?,reason=?,reviewed=? WHERE id=?",
                      (status,qid,reason,int(time.time()),sid))
    except Exception:
        for key in created:
            media.remove(key)
        raise
    if status=="published":
        retrieval.schedule_sync()
    return dict(id=sid,status=status,question_id=qid,reason=reason)


def install(app,student_id,admin_only):
    @app.post("/api/v2/my-questions/{key}/submit")
    def contribute(key:str,uid:str=Depends(student_id)):
        return submit(uid,key)

    @app.get("/api/v2/submissions")
    def mine(page:int=1,uid:str=Depends(student_id)):
        return listing("all",page,uid)

    router=APIRouter(prefix="/api/admin/submissions",dependencies=[Depends(admin_only)])

    @router.get("")
    def queue(status:Literal["all","pending","published","rejected","linked"]="pending",page:int=1):
        return listing(status,page)

    @router.get("/{sid}")
    def view(sid:str):
        return detail(sid)

    @router.get("/{sid}/images/{index}")
    def picture(sid:str,index:int):
        with db() as c:
            row=_row(c,sid)
            images=personal_bank.images(c,row["uid"],row["personal_id"])
            if not 0<=index<len(images):
                raise HTTPException(404,"找不到配图。")
            raw=images[index]
        return Response(raw,media_type=media.content_type(raw),
                        headers={"Cache-Control":"private, no-store"})

    @router.post("/{sid}/{action}")
    def review(sid:str,action:Literal["publish","link","reject"],body:Review):
        return moderate(sid,action,body)

    app.include_router(router)
