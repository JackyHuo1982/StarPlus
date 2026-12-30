"""One model request for ordered subquestions. Only checked parts can leave this module."""
import json
import re

import cancellation
import solve_trace
import local_verification
import solution
from question_parts import leaves
from models import SolutionRejected, MULTI_SCHEMA, ModelInterrupted, ModelNetworkError, OutputLimit

PROTOCOL=(
    r'只输出一个 JSON 对象，反斜线双写。顶层唯一字段 parts 数组，逐问严格按顺序输出：'
    '{"parts":[{"id":"q1","status":"solved","idea":"本问思路","steps":["逐步推导，一步一项"],'
    '"answer":"本问结论","pitfalls":["本问易错点"]}]}。'
    '每项 id 必须逐字复制 sub_questions 的 id，不要用试卷上的题号 number 代替。禁止漏问、合并或重复。'
    '已解答的每一项必须给出至少一个非空步骤和一个具体易错点。条件不足的项 status 写 missing，idea 说明缺什么，'
    'steps 和 pitfalls 可以为空数组，answer 写缺少条件；继续解决其他问。')


def project(parts,tree=None):
    """Flat fields are compatibility views; the original part boundaries remain authoritative."""
    by_id={q["id"]:q for q in leaves(tree)} if tree else {}
    def label(p):
        leaf=by_id.get(p["id"],p)
        return "".join(str(item.get("number") or item["id"]) for item in [*leaf.get("ancestors",[]),leaf])
    def summary(key):
        return "\n".join(label(p)+" "+p[key] for p in parts)
    answers="\n".join(label(p)+" "+(
        p["idea"] if p.get("status")=="missing" else p["answer"]) for p in parts)
    result=dict(parts=parts,idea=summary("idea"),steps=[s for p in parts for s in p["steps"]],
                answer=answers,pitfalls=[s for p in parts for s in p["pitfalls"]])
    if tree:
        result["sub_questions"]=tree
    return result


def frames(part):
    base={"part_id":part["id"]}
    yield dict(base,event="part_start")
    yield dict(base,event="part_idea",idea=part["idea"])
    for index,step in enumerate(part["steps"]):
        yield dict(base,event="part_step",step=step,index=index)
    yield dict(base,event="part_answer",answer=part["answer"])
    yield dict(base,event="part_pitfalls",pitfalls=part["pitfalls"])
    yield dict(base,event="part_done",part=part)


class ReviewIssue(SolutionRejected):
    """Only engine-authored guidance can enter the retry system prompt."""


class LocalMismatch(ReviewIssue):
    pass


def verify_part(b,meta,clean,reports):
    stem="\n".join(filter(None,[b.common_stem,*(a["content"] for a in meta.get("ancestors",[])),meta["content"]]))
    k=meta["id"]
    report,issue=local_verification.verify(stem,b.subject,meta["type"],clean,part_id=k,
                                          corrected=reports.get(k,{}).get("result")=="failed")
    reports[k]=report
    if issue:
        raise LocalMismatch(issue)


def check_reference(b,parts):
    reports={}
    try:
        for meta,part in zip(leaves(b.sub_questions),parts):
            if part.get("status")=="solved":
                verify_part(b,meta,part,reports)
    except LocalMismatch:
        pass
    return local_verification.summarize(parts,reports)


def checked(b,expected,raw,reports=None,*,validate=True):
    if not isinstance(raw,dict) or raw.get("id")!=expected["id"]:
        raise ValueError("小问编号与原题不一致。")
    meta={k:expected.get(k,"") for k in ("id","number","type","content")}
    if expected.get("ancestors"):
        meta["ancestors"]=expected["ancestors"]
    missing_tail=b._missing_tail and expected==leaves(b.sub_questions)[-1]
    if raw.get("status")=="missing" or missing_tail:
        note=b._missing_tail if missing_tail else solution.visible(raw.get("idea"))
        return dict(meta,status="missing",idea=note,steps=[note],answer="缺少条件",
                    pitfalls=["请补全本问的条件后再解答。"])
    if raw.get("status")!="solved":
        raise ValueError("缺少分问状态。")
    clean=solution.parse_solution(json.dumps({k:raw.get(k) for k in solution.SOLUTION_FIELDS},ensure_ascii=False))
    if not validate:
        return dict(meta,status="solved",**clean)
    stem="\n".join([b.common_stem,*(a["content"] for a in meta.get("ancestors",[])),meta["content"]])
    with solve_trace.span("verification",kind="review",part_id=expected["id"]) as s:
        issue=solution.review_issue(stem,b.subject,meta["type"],clean)
        s.update(result="failed" if issue else "passed")
    if issue:
        raise ReviewIssue(issue)
    verify_part(b,meta,clean,reports if reports is not None else {})
    return dict(meta,status="solved",**clean)


class PartStream:
    """Scan JSON object boundaries outside strings. Never forward unparsed fragments."""
    solution_schema=MULTI_SCHEMA

    def __init__(self,b,done,callback,effort,preview=None,reports=None):
        self.reports=reports if reports is not None else {}
        self.rejected=None
        self.b=b
        self.questions=leaves(b.sub_questions)
        self.done=done
        self.callback=callback
        self.reasoning_effort=effort
        self.prefix=""
        self.start=0
        self.depth=0
        self.quoted=self.escaped=self.failed=False
        self.buffer=[]
        self.preview=preview if preview is not None else []
        self.offset=len(done)
        self.replayed=0
        self.string_start=0

    def reset(self):
        if self.preview:
            self.callback(dict(event="part_reset",part_id=self.preview[0]["part_id"]))
            self.preview.clear()

    def _publish(self,events,final=False):
        if not self.callback:
            return
        # Retried prefixes are often identical. Compare only complete fields;
        # never append a step twice or invalidate a different question.
        common=min(len(self.preview),len(events))
        if self.preview[:common]!=events[:common]:
            self.reset()
        for event in events[len(self.preview):]:
            self.callback(event)
            self.preview.append(event)
        if final:
            self.preview.clear()

    def _preview(self):
        if not self.callback or not self.start or len(self.done)>=len(self.questions):
            return
        question=self.questions[len(self.done)]
        if self.b._missing_tail and question==self.questions[-1]:
            return
        # Close just the public prefix after an entire quoted value. No string
        # split on punctuation; braces, escaped quotes and LaTeX remain intact.
        if self.depth not in (3,4) or len(self.buffer)-self.start>32000:
            return
        before="".join(self.buffer[max(self.start,self.string_start-30):self.string_start])
        if self.depth==3 and not re.search(r'"idea"\s*:\s*$',before):
            return
        try:
            raw=solution.read_json("".join(self.buffer[self.start:])+("}" if self.depth==3 else "]}"))
            fields=["id","status","idea"]+(["steps"] if self.depth==4 else [])
            if list(raw)!=fields or raw["id"]!=question["id"] or raw["status"]!="solved":
                return
            idea=solution.visible(raw["idea"])
            steps=solution.parts(raw["steps"],50) if self.depth==4 else []
            if steps and solution.review_issue(self.b.common_stem+"\n"+question["content"],
                    self.b.subject,question["type"],dict(steps=steps,answer="")):
                return
        except (ValueError,RecursionError):
            return
        base=dict(part_id=question["id"])
        events=[dict(base,event="part_start"),dict(base,event="part_idea",idea=idea)]
        events.extend(dict(base,event="part_step",step=s,index=i) for i,s in enumerate(steps))
        self._publish(events)

    def __call__(self,text):
        if self.failed:
            return
        for char in text:
            if len(self.buffer)>=128000:
                self.failed=True
                return
            self.buffer.append(char)
            if self.quoted:
                if self.escaped:
                    self.escaped=False
                elif char=="\\":
                    self.escaped=True
                elif char=='"':
                    self.quoted=False
                    self._preview()
                continue
            if char=='"':
                self.quoted=True
                self.string_start=len(self.buffer)-1
            elif char in "{[":
                if self.depth==2 and char=="{":
                    self.start=len(self.buffer)-1
                    if not self.prefix:
                        self.prefix="".join(self.buffer[:-1])
                        if not re.fullmatch(r'\s*\{\s*"parts"\s*:\s*\[\s*',self.prefix):
                            self.failed=True
                            return
                self.depth+=1
            elif char in "}]":
                self.depth-=1
                if self.depth==2 and char=="}" and self.start:
                    try:
                        raw=solution.read_json("".join(self.buffer[self.start:]))
                        if (self.replayed<self.offset and len(self.done)==self.offset and
                                isinstance(raw,dict) and raw.get("id")==self.done[self.replayed]["id"]):
                            # Providers occasionally echo the complete prefix on
                            # a continuation. It must not overwrite committed data.
                            self.replayed+=1
                        else:
                            self.accept(raw)
                    except LocalMismatch:
                        # A closed part failed a deterministic check. Stop consuming
                        # the provider stream now, preserving only committed parts.
                        self.failed=True
                        raise
                    except (ValueError,RecursionError) as exc:
                        if isinstance(exc,ReviewIssue):
                            self.rejected=exc
                        self.failed=True
                        return
                    self.start=0

    def accept(self,raw):
        if len(self.done)>=len(self.questions):
            raise ValueError("多余的小问。")
        part=checked(self.b,self.questions[len(self.done)],raw,self.reports)
        self.done.append(part)
        self._publish(list(frames(part)),final=True)

    def finish(self,reply,offset):
        if self.rejected:
            raise self.rejected
        raw=solution.read_json(reply.strip().strip(chr(96)).removeprefix("json").strip())
        # Legacy providers may return just the sole answerable part.
        if (self.b._missing_tail and len(self.questions)==2 and not offset
                and isinstance(raw,dict) and "parts" not in raw
                and all(k in raw for k in solution.SOLUTION_FIELDS)):
            raw={"parts":[dict(raw,id=self.questions[0]["id"],status="solved")]}
        if not isinstance(raw,dict) or not isinstance(raw.get("parts"),list):
            raise ValueError("小问结构缺失。")
        if offset and raw["parts"] and isinstance(raw["parts"][0],dict) and raw["parts"][0].get("id")==self.done[0]["id"]:
            repeated=raw["parts"][:offset]
            if [p.get("id") if isinstance(p,dict) else None for p in repeated]!=[p["id"] for p in self.done[:offset]]:
                raise ValueError("重试编号与已完成小问不一致。")
            raw["parts"]=raw["parts"][offset:]
        for j,part in enumerate(raw["parts"],offset):
            if j>=len(self.done):
                self.accept(part)
            elif checked(self.b,self.questions[j],part,validate=False)!=self.done[j]:
                raise ValueError("流式内容不一致。")
        if (self.b._missing_tail and len(self.done)==len(self.questions)-1
                and len(raw["parts"])+offset==len(self.done)):
            # The gateway has independently confirmed a truncated last question.
            self.accept({"id":self.questions[-1]["id"],"status":"missing"})
            return
        if len(raw["parts"])+offset!=len(self.questions):
            raise ValueError("小问数量不匹配。")


def continuation(payload,remaining,done):
    """Replace the first task, never append a second, conflicting task."""
    def project_text(text):
        material=json.loads(text)
        material["sub_questions"]=remaining
        if done:
            # The full transcript can duplicate the questions already answered.
            material.pop("stem",None)
        material.update(completed=[dict(id=p["id"],answer=p["answer"]) for p in done],
                        remaining_ids=[q["id"] for q in remaining])
        return json.dumps(material,ensure_ascii=False)
    if isinstance(payload,str):
        return project_text(payload)
    return [dict(item,text=project_text(item["text"])) if item["type"]=="text" else item
            for item in payload]


def solve(b,request,cfg,on_delta,trace,ask,budget):
    questions=leaves(b.sub_questions)
    done=[]
    preview=[]
    reports={}
    def complete():
        trace["verification"]=local_verification.summarize(done,reports)
        return project(done,b.sub_questions)
    reason=""
    review=""
    from model_limits import Busy,RateLimited
    for retry in range(2):
        cancellation.check()
        offset=len(done)
        prompt=request.messages[0]["content"]
        payload=request.messages[1]["content"]
        if retry:
            with solve_trace.span("prompt_compile",retry_reason=reason,resumed_parts=offset) as s:
                trace["resumed_parts"]=offset
                if reason!="network" or offset:
                    from prompt_assembler import extend_turn
                    key="retry_multi_verify" if reason=="verify" else "retry_multi"
                    template=dict(request.retry_templates)[key]
                    instruction=template+(" 未完成小问复核意见："+review if review else "")
                    request=extend_turn(request,key,instruction,template=template)
                    prompt=request.messages[0]["content"]
                    payload=continuation(payload,questions[offset:],done)
                    request.messages[1]=dict(request.messages[1],content=payload)
                request=s.compiled(request)
        interrupted=reason in ("interrupt","length")
        effort="high" if interrupted or reason=="verify" else "minimal"
        output=PartStream(b,done,on_delta,effort,preview,reports)
        output.retry_reason=reason
        output.correction=reason=="verify"
        limit=budget(cfg,b,interrupted)
        active=cfg if cfg.max_tokens==limit else cfg.model_copy(update={"max_tokens":limit})
        trace["completion_budget"]=limit
        try:
            with solve_trace.span("solver_attempt",attempt=retry+1,retry_reason=reason,reasoning_effort=effort,
                                  compile_id=request.compile_id,
                                  max_tokens=limit,plugin_versions=request.plugin_versions):
                reply=ask(active,prompt,payload,stream=True,on_delta=output)
            cancellation.check()
            with solve_trace.span("response_parse"):
                output.finish(reply,offset)
            return complete()
        except (Busy,RateLimited):
            output.reset()
            raise
        except (ModelInterrupted,OSError) as exc:
            if len(done)==len(questions):
                return complete()
            reason="network" if isinstance(exc,(ModelNetworkError,OSError)) else "length" if isinstance(exc,OutputLimit) else "interrupt"
        except (ValueError,RecursionError) as exc:
            reason="verify" if isinstance(exc,LocalMismatch) else "review" if isinstance(exc,ReviewIssue) else "format"
            trace["part_validation"]="format"
            if isinstance(exc,ReviewIssue):
                review=str(exc)
                trace["part_validation"]=reason
            if isinstance(exc,ValueError) and str(exc).startswith(("小问","缺少分问","解析","步骤","解答栏目","流式内容")):
                trace["part_validation"]=str(exc)[:70]
            output.reset()
            if len(done)==len(questions):
                raise
    output.reset()
    if any(item["result"]=="failed" for item in reports.values()):
        trace["verification"]=local_verification.summarize(questions,reports)
    raise ValueError("小问未全部完成。")
