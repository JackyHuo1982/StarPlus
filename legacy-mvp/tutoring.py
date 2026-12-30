"""Photo and edited-text solutions, alternative methods and follow-up questions."""
import io,json,re
from PIL import Image
import cancellation
from functools import lru_cache
from typing import Annotated
from pydantic import BaseModel,Field
from fastapi import HTTPException
from typing import Literal
import catalog
import media
import backend
import models
import solve_trace
import local_verification
import solution
import store
import prompt_assembler
from question_parts import leaves
from perception_contract import SUBJECTS, QUESTION_TYPES, key_for, is_choice
from models import ModelInterrupted, OutputLimit
from math_checks import math_scope, check_sync
from store import db,model,setting,ROOT

class Stem(BaseModel):
    stem:str=Field(default="",max_length=4000)
    subject:str=Field(default="",max_length=20)
    grade:int|None=Field(default=None,ge=1,le=12)
    question_id:str|None=Field(None,max_length=64)
    asset_id:str|None=Field(None,max_length=64)


class Turn(Stem):
    common_stem:str=Field(default="",max_length=4000)
    sub_questions:list[dict]=Field(default_factory=list,max_length=50)
    part_id:str=Field(default="",max_length=40)
    grade:int|None=Field(default=None,ge=1,le=12)
    school_stage:Literal["primary","junior_high","high_school"]|None=None
    intent:Literal["solve","alternative","followup","edit"]="solve"
    source_revision:int|None=Field(default=None,ge=0)
    _prior_solutions:list[dict]=[]
    _part_context:list[dict]=[]
    _original:bytes|None=None
    _missing_tail:str=""
    attempt:str=Field(default="",max_length=1000)
    model_id:int|None=None
    diagram_id:int|None=None
    exclude_methods:list[Annotated[str,Field(max_length=120)]]=Field(default_factory=list,max_length=8)
    vision_id:int|None=None
    embedding_id:int|None=None
    image:str|None=Field(None,max_length=5800000)
    action:Literal["solve"]="solve"
    request_id:str|None=Field(None,max_length=96)
    parent_solve_id:str|None=Field(None,max_length=64)
    history:list[str]=Field(default_factory=list,max_length=6)
    question_type:str=Field(default="综合题",max_length=50)
    has_diagram:bool=False


def lookup(b):
    """Reuse only a selected publication or a unique approved original image."""
    if b.intent!="solve" or b._missing_tail:
        return None
    if b._original:
        if not b.sub_questions and b.has_diagram:
            match=media.published_original(b._original,b.subject)
            if match and not match.get("sub_questions"):
                from question_parts import split
                if not split(match["stem"]):
                    return match
        return None
    if b.question_id:
        with db() as c:
            row=c.execute("SELECT live FROM questions WHERE id=? AND live IS NOT NULL",(b.question_id,)).fetchone()
        if row:
            item=json.loads(row["live"])
            if (item["stem"].strip(),item["subject"],item["grade"])==(b.stem.strip(),b.subject,b.grade):
                return item
    return None


PROMPTS=ROOT/"prompts"/"guide.md"
STAGES=("小学低段","小学高段","初中","高中")
TYPES=tuple(QUESTION_TYPES.values())


@lru_cache(maxsize=4)
def plugin_map(source):
    """Treat files as inert text. No user input becomes a filename or template."""
    sections={}
    for section in re.split(r"(?m)^## ",source)[1:]:
        name,_,body=section.partition("\n")
        if name in (*STAGES,*TYPES,*SUBJECTS.values(),*prompt_assembler.SLOT_KEYS) and 0<len(body.strip())<=1000:
            sections[name]=body.strip()
    return sections


def plugins():
    try:
        with PROMPTS.open(encoding="utf-8-sig") as f:
            text=f.read(65537)
        if len(text)<=65536:
            return plugin_map(text)
    except (OSError,UnicodeError):
        pass
    return {}


def registered_rules():
    source=(ROOT/"prompts"/"solution.md").read_text(encoding="utf-8-sig")
    rules={**plugins(), **plugin_map(source)}
    # An empty composite routes to the subject and question-type defaults.
    for key in (*prompt_assembler.COMPOSITE_KEYS,"context_solve"):
        rules.setdefault(key,"")
    return rules


def rule_overrides(c):
    frozen=store.frozen_rules()
    if frozen is not None:
        return frozen
    return {r["kind"][5:]:r["body"] for r in c.execute("""SELECT s.kind,p.body FROM settings s
            JOIN prompts p ON s.active=p.id WHERE s.kind LIKE 'rule:%'""")}


def ask(*args,**kwargs):
    return models.ask(*args,**kwargs)


def assessment(stem,scope,candidate,corrected=False):
    if backend.dsn():
        from verification import verify_candidate
        passed=verify_candidate(stem,candidate)
    else:
        passed=check_sync(stem,candidate)
    return {"scope":scope,"result":{True:"passed",False:"failed",None:"unavailable"}[passed],
            "corrected":corrected and passed is True}


def _verification_scope(b):
    if len(leaves(b.sub_questions))>1:
        return None
    if key_for(b.subject,SUBJECTS)!="math" or is_choice(b.question_type):
        return None
    return math_scope(solution.math_stem(b.stem))


def compile_request(b,instruction,image_uri=None,overrides=None):
    with solve_trace.span("prompt_compile",retry_reason="") as s:
        request=prompt_assembler.assemble(b,instruction,image_uri,registered_rules(),overrides,
                                         exact_answer=bool(_verification_scope(b)))
        return s.compiled(request)


def compile_solution_prompt(b,instruction,has_image,overrides=None):
    request=compile_request(b,instruction,"preview" if has_image else None,overrides)
    return request.messages[0]["content"]


def _solution_result(b, topic, content, source, report=None, **meta):
    result = dict(stem=b.stem, current="", topic=topic, status="solved", source=source,
                  message=content["idea"], solution=content, method=solution.method_summary(content), **meta)
    if report:
        result["verification"] = report
    return result


def _check_answer(stem, scope, content, corrected=False):
    if not scope:
        return None
    try:
        candidate = solution.answer_value(content["answer"], scope)
    except ValueError:
        report=local_verification.math_checks.local_math(stem,content["answer"])
        report["corrected"]=bool(corrected and report["result"]=="passed")
        return report
    return assessment(stem, scope, candidate, corrected)


def _detail_uri(raw):
    """Keep the entire diagram and its surrounding text in the same image."""
    with Image.open(io.BytesIO(raw)) as im:
        longest=max(im.size)
        if longest>=1800:
            return media.data_uri(raw)
        scale=min(4,1800/longest)
        size=tuple(round(x*scale) for x in im.size)
        return media.data_uri(media.jpeg(im.resize(size,Image.Resampling.LANCZOS)))


def completion_budget(cfg, b, exhausted=False):
    """Never infer a model's token budget from subject, stem or retry text."""
    return cfg.max_tokens


def extended_answer(b):
    statements=(b.subject=="数学" and prompt_assembler.stage_rule(b)=="高中"
                and len(re.findall(r"[①-⑳]|[（(]\d+[）)]",b.stem))>=3
                and re.search("命题|结论|存在|任意",b.stem))
    return bool(statements or len(leaves(b.sub_questions))>1)



def _direct(b, uid, q, topic, on_delta):
    stem = solution.math_stem(b.stem)
    scope = _verification_scope(b)
    report = None
    trace={}
    def unavailable(message,**fields):
        result = dict(stem=b.stem,current="",topic=topic,status="unavailable",
                      source="暂未解出",message=message,**trace,**fields)
        if report:
            result["verification"] = report
        return result
    # A legacy flat answer cannot fill multiple cards. Keep q for its illustration.
    expected=leaves(b.sub_questions)
    cached=((q or {}).get("structured_solution") or {}).get("parts",[])
    needs_parts=(len(expected)>1 and [p["id"] for p in expected]!=[p["id"] for p in cached])
    if q and not needs_parts and b.intent=="solve" and not b.attempt.strip():
        with db() as c:
            mapped = catalog.points(c)
        reference = solution.reference(q, [mapped[k] for k in q.get("codes",[]) if k in mapped])
        if reference:
            report = _check_answer(stem, scope, reference)
            if reference.get("parts"):
                from multi_solution import check_reference
                report=check_reference(b,reference["parts"])
            else:
                report,_=local_verification.verify(b.stem,b.subject,b.question_type,reference,exact=report)
            if report["result"]!="failed":
                if scope and len(reference["steps"])<3 and len(q["solution"])<80:
                    try:
                        local = solution.exact_solution(stem)
                        reference.update(idea=local["idea"],steps=local["steps"])
                    except ValueError:
                        pass
                return _solution_result(b,topic,reference,"题库解析",report)

    if b.model_id:
        try:
            data=_lesson_image(b,uid,q)
        except (HTTPException,OSError):
            return unavailable("原题图已失效或暂时不可用，请重新上传。",needs_confirmation=True)
        if not data and (b.has_diagram or media.references_diagram(b.stem)):
            return unavailable("缺少解题所需的配图，请上传完整题图。",needs_confirmation=True)
        with db() as c:
            request=compile_request(b,setting(c,"solve")["body"],data,
                                    rule_overrides(c) if c is not None else {})
            bound=setting(c,request.role)["model_id"]
            if request.role=="diagram" and not bound:
                return unavailable("图文解答模型暂时不可用，请稍后重试。")
            if bound!=b.model_id:
                return unavailable("模型配置已更新，请刷新页面后重新解题。")
            cfg=models.for_solution_role(model(c,bound),request.role)
        trace.update(model_used=cfg.model,modality="multimodal" if data else "text",
                     model_role=request.role,plugin_versions=request.plugin_versions)
        prompt=request.messages[0]["content"]
        payload=request.messages[1]["content"]
        if request.schema is models.MULTI_SCHEMA:
            from multi_solution import solve
            try:
                result=solve(b,request,cfg,on_delta,trace,ask,completion_budget)
            except (ValueError,OSError,RecursionError):
                return unavailable("未能完整核对各小问，请重试。")
            partial=any(p["status"]!="solved" for p in result["parts"])
            return _solution_result(b,topic,result,"部分解答" if partial else "AI 解答",
                                    partial=partial,**trace)

        completed=[]
        def check_step(step):
            if b.subject in ("化学","数学"):
                issue=solution.review_issue(b.stem,b.subject,b.question_type,
                                             {"steps":[step],"answer":""})
                if issue:
                    return issue
            completed.append(step)
            return False

        retry_reason=None
        exhausted=False
        issue=""
        prefix=[]
        follow=request
        for retry in range(2):
            cancellation.check()
            if retry_reason:
                with solve_trace.span("prompt_compile",retry_reason=retry_reason) as s:
                    follow=prompt_assembler.retry_request(request,retry_reason,issue)
                    prompt=follow.messages[0]["content"]
                    trace["plugin_versions"]=follow.plugin_versions
                    if retry_reason=="length" and completed and not scope:
                        prefix=completed.copy()
                        extra=json.dumps({"已完成步骤":prefix},ensure_ascii=False)
                        payload=payload+"\n"+extra if isinstance(payload,str) else [*payload,{"type":"text","text":extra}]
                    follow=s.compiled(follow,resumed_steps=len(prefix))
            # A standalone arithmetic step may itself disclose the final answer.
            # Apply the same policy after photo routing to either LLM 2.
            # Escalate for interruption or a confirmed contradiction, never a mere parse error.
            effort="high" if retry_reason in ("interrupt","length","verify") else "minimal"
            output=solution.SolutionStream(on_delta if not scope and not prefix else None,check_step,
                                           reasoning_effort=effort)
            output.retry_reason=retry_reason
            try:
                budget=completion_budget(cfg,b,exhausted)
                trace["completion_budget"]=budget
                with solve_trace.span("solver_attempt",attempt=retry+1,retry_reason=retry_reason or "",
                                      compile_id=follow.compile_id,
                                      reasoning_effort=effort,max_tokens=budget,plugin_versions=trace["plugin_versions"]):
                    reply=ask(cfg,prompt,payload,stream=True,on_delta=output)
            except (models.ModelNetworkError,models.ModelFormatError,OSError) as exc:
                output.reset()
                retry_reason="format" if isinstance(exc,models.ModelFormatError) else "network"
                if retry:
                    break
                continue
            except ModelInterrupted as exc:
                exhausted=isinstance(exc,OutputLimit)
                output.reset()
                if retry:
                    if not scope:
                        return unavailable(str(exc)+"请重试。")
                    break
                retry_reason="length" if exhausted else "interrupt"
                continue
            except (ValueError,OSError):
                output.reset()
                break
            cancellation.check()
            try:
                with solve_trace.span("response_parse"):
                    explanation=solution.parse_solution(reply)
                    if prefix and explanation["steps"][:len(prefix)]!=prefix:
                        explanation["steps"]=prefix+explanation["steps"]
                        if len(explanation["steps"])>50:
                            raise ValueError("续解步骤超出限制。")
            except solution.IncompleteQuestion as exc:
                output.reset()
                return unavailable("请补充题目条件。"+str(exc),needs_confirmation=True)
            except (ValueError,RecursionError):
                output.reset()
                retry_reason="format"
                continue
            with solve_trace.span("verification",kind="review") as s:
                issue=solution.review_issue(b.stem,b.subject,b.question_type,explanation)
                s.update(result="failed" if issue else "passed")
            if issue:
                output.reset()
                if retry:
                    return unavailable("这次推导还存在疑点，暂不能给出可靠结论。"+issue.split("。")[0]+"。")
                retry_reason="review"
                continue
            with solve_trace.span("verification",kind="math") as s:
                report=_check_answer(stem,scope,explanation,bool(retry))
                s.update(result=report["result"] if report else "skipped")
            report,issue=local_verification.verify(b.stem,b.subject,b.question_type,explanation,
                exact=report,corrected=retry_reason in ("verify","review"))
            if issue:
                output.reset()
                retry_reason="verify"
                continue
            if b.intent=="alternative":
                conflict=any(solution.conflicting_answers(explanation,old) for old in b._prior_solutions)
                repeated=any(solution.repeated_method(explanation,old) for old in b._prior_solutions)
                if conflict or repeated or re.search(r"无法提供.{0,8}(不同|另一种)解法",explanation["idea"]):
                    output.reset()
                    if retry:
                        if conflict:
                            return unavailable("两种方法的结论有冲突，需要复核，请先查看已有解答。",
                                               method_status="conflict")
                        return unavailable("暂时没有找到可靠的不同解法，已保留原解答。",method_status="repeated")
                    retry_reason="conflict" if conflict else "repeated"
                    continue
            if b._missing_tail:
                if not re.search(r"缺少|未给|无法确定|不能确定|条件不足",explanation["answer"]):
                    explanation["answer"]+="\n"+b._missing_tail
                return _solution_result(b,topic,explanation,"部分解答",report,partial=True,**trace)
            return _solution_result(b,topic,explanation,"AI 解答",report,**trace)
    if b.intent=="alternative":
        return unavailable("暂时没有找到可靠的不同解法，已保留原解答。")
    if b.attempt.strip():
        return unavailable("暂时无法补充这次解答，请保留原解析并稍后重试。")
    if scope:
        try:
            local = solution.exact_solution(stem)
            report = _check_answer(stem,scope,local,report is not None)
            if report["result"]!="failed":
                return _solution_result(b,topic,local,"本地求解",report,**trace)
        except (ValueError,ZeroDivisionError):
            pass
    if report and report["result"]=="failed":
        return unavailable("结果未通过验算，请核对题目中的数字和符号后重试。")
    return unavailable("暂无完整解答，请检查题目或稍后重试。" if b.model_id else
                       "本地暂无这道题的解析，请稍后再试或联系管理员检查模型配置。")


def _lesson_image(b,uid,q):
    if b.asset_id:
        raw,needed=(b._original,b.has_diagram) if b._original else media.get(uid,b.asset_id)
        if needed or b.has_diagram or media.references_diagram(b.stem):
            return _detail_uri(raw)
    elif b.has_diagram and q:
        for url in q.get("media_urls",[]):
            if re.fullmatch(r"/api/illustrations/[a-f0-9]{40}",url):
                return media.data_uri(media.illustration(url.split("/")[-1]))
    return None
