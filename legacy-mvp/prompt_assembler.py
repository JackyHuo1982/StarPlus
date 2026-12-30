"""Compile an immutable selection of published prompt rules for one solve."""
from dataclasses import dataclass, replace
import hashlib
import json
import re
from models import DEFAULTS, LEGACY_SOLVE, SOLUTION_SCHEMA, MULTI_SCHEMA
from perception_contract import SUBJECTS, QUESTION_TYPES, STAGES, key_for, stage_for, type_key
import solution
from question_parts import leaves


COMPOSITE_KEYS=tuple(f"{subject}_{kind}" for subject in SUBJECTS for kind in QUESTION_TYPES)
OPTIONAL_KEYS=frozenset((*COMPOSITE_KEYS,"context_solve"))
STAGE_SUBJECT_KEYS=("primary_math","junior_high_math")
RETRY_KEYS=("retry_length","retry_interrupt","retry_format","retry_review","retry_verify",
            "retry_conflict","retry_repeated","retry_multi","retry_multi_verify")
SLOT_KEYS=(*QUESTION_TYPES.values(),*RETRY_KEYS,"propositions","part_focus","part_context","part_ancestors","base_kernel","primary",*STAGE_SUBJECT_KEYS,"stage_unknown",*COMPOSITE_KEYS,"text_only",
           "diagram_guardrail","context_solve","context_alternative",
           "context_followup","partial_question","exact_answer")
MATH_FORMAT=(
    r'正文中每个数学式完整使用 LaTeX，行内 $...$，独立 $$...$$。'
    r'根式用 \sqrt{x}，分数用 \frac{a}{b}，上下标用花括号，三角函数与几何符号用命令。')
PROTOCOL=(MATH_FORMAT+
    r'只返回 JSON，反斜线双写，如 "$\\sqrt{x}$"。严格依次给出四项。'
    '{"idea":"解题思路","steps":["详细步骤，每一步单独一项"],'
    '"answer":"最终答案","pitfalls":["本题易错点"]}。'
    '如必要条件不足，answer 写“缺少条件”并在 idea 指出要补充的内容，不得猜测。')


@dataclass(frozen=True)
class Request:
    role: str
    messages: list[dict]
    schema: dict
    plugin_versions: list[str]
    layers: tuple[dict,...] = ()
    compile_id: str | None = None
    retry_templates: tuple[tuple[str,str],...] = ()


def _plugin(name,content,template=None):
    version=_version(name,template if template is not None else content)
    return dict(name=name,version=version.rsplit(":",1)[1],content=content)


def stage_rule(b):
    stage=b.school_stage or stage_for(b.grade)
    if stage=="primary":
        if b.grade and b.grade<=6:
            return "小学低段" if b.grade<=3 else "小学高段"
        return "primary"
    return STAGES.get(stage,"stage_unknown")


def stage_rules(b):
    stage=b.school_stage or stage_for(b.grade)
    boundary=f"{stage}_{key_for(b.subject,SUBJECTS)}"
    return [stage_rule(b),boundary] if boundary in STAGE_SUBJECT_KEYS else [stage_rule(b)]


def _version(key,text):
    return f"{key}:v{hashlib.sha256(text.encode('utf-8')).hexdigest()[:12]}"


def scoped_examples(text,stage,has_image):
    """Only generated, explicitly scoped DSPy example sections are conditional."""
    if "【DSPy " not in text:
        return text
    allowed={demo_header(g,m) for g in STAGES for m in (False,True)}
    selected=[]
    lines=iter(text.splitlines())
    for line in lines:
        if line not in allowed:
            selected.append(line)
            continue
        block=[]
        for content in lines:
            if content=="【/DSPy】":
                if line==demo_header(stage,has_image):
                    selected.extend(block)
                break
            block.append(content)
        else:
            # An incomplete manual edit is literal text, not an instruction to truncate.
            selected.extend([line,*block])
    return "\n".join(selected)


def demo_header(stage,has_image):
    modality="图文" if has_image else "文字"
    return f"【DSPy {stage} {modality}】"


def is_joint_verdict(stem):
    """A single joint verdict, not separate numbered tasks or a list of givens."""
    if re.search(r"从.{0,8}条件.{0,80}(?:选择|选取|任选)|备选条件|补充条件",stem,re.S):
        return False
    markers=re.findall(r"[①-⑳]|(?<![A-Za-z_])[（(][1-9][）)](?![.,，。=])",stem)
    if len(set(markers))<2 or not re.search(r"命题|结论|说法|陈述|判断正误",stem):
        return False
    if not re.search(r"正确|错误|成立|为真|为假|真假|正误|不符合",stem):
        return False
    return True



def _task(subject,kind,stem,rules,stage,has_image):
    # Only canonical vocabulary may appear in the system message.
    # The upstream mapper has already resolved the task. Never reinterpret
    # quotations or a prior proof in the text as a new request.
    kind=type_key(kind) or "mixed"
    category=QUESTION_TYPES.get(kind,QUESTION_TYPES["mixed"])
    composite=f"{subject}_{kind}"
    subject_rule=SUBJECTS.get(subject,"学科待定")
    if rules.get(composite):
        rules[composite]=scoped_examples(rules[composite],stage,has_image)
    selected=[composite] if rules.get(composite) else [subject_rule,category]
    if subject in ("math","physics","chemistry","biology") and is_joint_verdict(stem):
        selected.append("propositions")
    return category,selected


def _leaf_rules(questions,subject,rules,stage,has_image):
    # Group identical instructions once, with an explicit, limited list of target paths.
    targets={}
    headings=[]
    for position,part in enumerate(questions,1):
        title,keys=_task(subject,part.get("type",""),
                         part.get("content",""),rules,stage,has_image)
        path=part.get("id","")
        if not re.fullmatch(r"q[0-9]+(?:_[0-9]+)*",path):
            path=f"第{position}个叶问"
        headings.append(path+" "+title)
        for key in keys:
            targets.setdefault(key,[]).append(path)
    return "；".join(headings),targets

def assemble(b,instruction,image_uri,defaults,overrides,*,exact_answer=False):
    # Never rewrite parts of a published rule. Only migrate the exact factory
    # instruction, which older databases copied into their initial snapshot.
    if instruction == LEGACY_SOLVE:
        instruction=DEFAULTS["solve"]
    rules=dict(defaults)
    for key,text in (overrides or {}).items():
        if key in defaults and (text.strip() or key in OPTIONAL_KEYS):
            rules[key]=text if text.strip() else ""
    subject=key_for(b.subject,SUBJECTS)
    label=SUBJECTS.get(subject,"学科待定")
    stage=b.school_stage or stage_for(b.grade)
    role,mode=("diagram","diagram_guardrail") if image_uri else ("coach","text_only")
    intent=b.intent
    targets={}
    context=[{"alternative":"context_alternative","followup":"context_followup"}.get(intent,"context_solve")]
    if b._missing_tail:
        context.append("partial_question")
    if exact_answer:
        context.append("exact_answer")
    questions=leaves(getattr(b,"sub_questions",[]))
    multi=len(questions)>1 and not b.part_id and intent in ("solve","edit")
    rules.update(solve=instruction,protocol=PROTOCOL)
    if not multi:
        category,topic=_task(subject,b.question_type,b.stem,
                             rules,stage,bool(image_uri))
    if b.part_id and intent in ("alternative","followup"):
        context.append("part_focus")
    if multi:
        from multi_solution import PROTOCOL as part_protocol
        rules["protocol"]=MATH_FORMAT+part_protocol
        context.append("part_context")
        if any(p.get("ancestors") for p in questions):
            context.append("part_ancestors")
        paths,targets=_leaf_rules(questions,subject,rules,stage,bool(image_uri))
        category=QUESTION_TYPES[type_key(b.question_type) or "mixed"]+"。"+paths
        topic=list(targets)
    modality=[mode]
    slots=[
        ("L1 基础", "", ["solve","base_kernel","protocol"]),
        ("L2 学段", STAGES.get(stage,"学段待定"), stage_rules(b)),
        ("L3 学科与题型", label+"，"+category, topic),
        ("L4 模态", "", modality),
        ("L5 本轮", "", context),
    ]
    versions=[]
    layers=[]
    for title,header,names in slots:
        selected=[k for k in names if k in rules and rules[k]]
        plugins=[_plugin(k,rules[k]) for k in selected]
        versions.extend(f"{p['name']}:{p['version']}" for p in plugins)
        block=""
        if selected or header:
            def render(plugin):
                ids=targets.get(plugin["name"]) if title.startswith("L3 ") else None
                prefix="〔仅"+"、".join(ids)+"〕" if ids else ""
                return prefix+plugin["content"]
            block=f"【{title}】"+(header+"。" if header else "")+" ".join(map(render,plugins))
        slot,label=title.split(" ",1)
        layers.append(dict(id=slot,title=label,content=block,plugins=plugins))
    blocks=[layer["content"] for layer in layers if layer["content"]]
    material={"stem":b.stem}
    if "part_focus" in context and getattr(b,"_part_context",[]):
        material["previous_parts"]=b._part_context
    if multi:
        material={"common_stem":b.common_stem,"sub_questions":[
            {k:q[k] for k in ("id","number","type","content","images","ancestors") if k in q}
            for q in questions]}
        if not b.common_stem and not any(p.get("ancestors") for p in questions):
            material["stem"]=b.stem
        if b._missing_tail:
            material["missing_last"]=b._missing_tail
    if image_uri:
        material["source"]="识别草稿"
    if intent=="alternative":
        methods=[solution.method_summary(item) for item in b._prior_solutions]
        material["exclude_methods"]=methods or b.exclude_methods
        if "part_focus" in context and b._prior_solutions:
            prior=solution.public_solution(b._prior_solutions[0])
            material["previous_solution"]={k:prior[k] for k in ("idea","answer","steps")}
    if intent=="followup":
        material["followup"]=b.attempt
        if b._prior_solutions:
            item=solution.public_solution(b._prior_solutions[0])
            material["history"]=[{key:item.get(key) for key in ("idea","steps","answer")}]
    text=json.dumps(material,ensure_ascii=False)
    content=([{"type":"image_url","image_url":{"url":image_uri}},{"type":"text","text":text}]
             if image_uri else text)
    return Request(role,[{"role":"system","content":"\n".join(blocks)},
                         {"role":"user","content":content}],MULTI_SCHEMA if multi else SOLUTION_SCHEMA,versions,tuple(layers),
                   retry_templates=tuple((k,rules[k]) for k in RETRY_KEYS))

# Retries extend this turn's frozen selection without reloading admin settings.
def retry_request(request,reason,issue=""):
    if reason=="network":
        return request
    template=dict(request.retry_templates)["retry_"+reason]
    system=request.messages[0]["content"]
    separator=" " if "\n【L5 本轮】" in system else "\n【L5 本轮】"
    return extend_turn(request,"retry_"+reason,template.replace("{issue}",issue or ""),separator,template)


def extend_turn(request,name,text,separator=" ",template=None):
    """Keep the first compilation intact, append only the actual retry instruction."""
    suffix=separator+text
    message=dict(role="system",content=request.messages[0]["content"]+suffix)
    plugin=_plugin(name,text,template)
    layers=request.layers
    if layers:
        turn=layers[-1]
        block=turn["content"]+suffix
        layers=(*layers[:-1],dict(turn,content=block.removeprefix("\n"),plugins=[*turn["plugins"],plugin]))
    return replace(request,messages=[message,request.messages[1]],layers=layers,compile_id=None,
                   plugin_versions=[*request.plugin_versions,f"{name}:{plugin['version']}"])
