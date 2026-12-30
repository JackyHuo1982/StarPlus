"""Approved demonstrations and held-out comparison for solution and step templates."""
import json
from pathlib import Path
import os
import tempfile

TASKS=("solve","explain_deep","explain_hint")


def group(row):
    return (row["subject"],row["school_stage"],row["question_type"],bool(row.get("image")))


def validate(rows,task):
    if task not in TASKS or not rows:
        raise ValueError("请选择解题、深度拆解或关键点拨的已审核样例。")
    for row in rows:
        if row.get("approved") is not True:
            raise ValueError("只可使用审核通过的样例。")
        if not all(isinstance(row.get(k),str) and row[k].strip() for k in ("subject","question_type","stem")):
            raise ValueError("需填写学科、题型和题干。")
        if row.get("school_stage") not in ("primary","junior_high","high_school"):
            raise ValueError("请指定试题学段。")
        if task=="solve":
            for key in ("steps","pitfalls"):
                if not isinstance(row.get(key),list) or not row[key] or not all(isinstance(v,str) and v.strip() for v in row[key]):
                    raise ValueError("步骤和易错点应为非空列表。")
            if not all(isinstance(row.get(k),str) and row[k].strip() for k in ("idea","answer")):
                raise ValueError("解题样例需包含思路与答案。")
        elif not all(isinstance(row.get(k),str) and row[k].strip() for k in ("step","explanation")):
            raise ValueError("单步样例需要当前步骤与讲解参考。")
    return rows


def target(row,task):
    if task=="solve":
        return json.dumps({k:row[k] for k in ("idea","steps","answer","pitfalls")},ensure_ascii=False)
    return row["explanation"]


def compile_candidate(rows,task,count):
    validate(rows,task)
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP","True")
    os.environ.setdefault("DSPY_CACHEDIR",str(Path(tempfile.gettempdir())/"starplus_dspy"))
    import dspy
    groups={}
    for r in rows:
        groups.setdefault(group(r),[]).append(r)
    if count<len(groups):
        raise ValueError("示例数少于评测分组数，请提高 --count 或按分组分别编译。")
    selected=[]
    for index,(key,batch) in enumerate(groups.items()):
        features=["subject","school_stage","question_type","stem","modality"]
        if task!="solve":
            features.append("step")
        inputs=[dict(r,modality="图文" if key[3] else "文字") for r in batch]
        train=[dspy.Example(**{k:r[k] for k in features},output=target(r,task)).with_inputs(*features) for r in inputs]
        k=min(len(train),count//len(groups)+int(index<count%len(groups)))
        examples=dspy.LabeledFewShot(k=k).compile(dspy.Predict(", ".join(features)+" -> output"),
                                                    trainset=train,sample=True).demos
        for example in examples:
            selected.append(json.dumps({k:example[k] for k in features+["output"]},ensure_ascii=False))
    return "以下为已审核的格式示例。只参考讲解方式，本题结论必须独立推导。\n"+"\n".join(selected)


def evaluate_candidates(task,train,tests,baseline,candidate,judge_id=None,*,plugin=None):
    from optimize import rate
    from store import db,model,setting
    from models import ask
    from step_feedback import GUARD
    import media,tutoring,solution
    validate(train,task)
    validate(tests,task)
    if len(tests)>50:
        raise ValueError("单次评测最多 50 题。")
    known={t["stem"].strip() for t in train}
    for r in tests:
        if r["stem"].strip() in known:
            raise ValueError("评测题不能与示例或其他评测题重复。")
        known.add(r["stem"].strip())
    with db() as c:
        rules={**tutoring.registered_rules(),**tutoring.rule_overrides(c)}
        if plugin:
            if task!="solve" or plugin!=solve_plugin(train+tests)[0]:
                raise ValueError("评测题与目标插件不匹配。")
            if rules.get(plugin)!=baseline:
                raise ValueError("插件版本已变化，请重新评估。")
            instruction=setting(c,"solve")["body"]
        text=setting(c,task)["model_id"] or setting(c,"coach")["model_id"]
        profiles={image:model(c,setting(c,"diagram")["model_id"] if image else text)
                  for image in {group(t)[3] for t in tests}}
        judge=model(c,judge_id or text)
    items=[]
    for i,r in enumerate(tests):
        subject,stage,kind,with_image=group(r)
        encode=tutoring._detail_uri if task=="solve" else media.data_uri
        image=encode(media.jpeg(media.decode(r["image"]))) if with_image else None
        turn=tutoring.Turn(action="solve",stem=r["stem"],subject=subject,school_stage=stage,
                           question_type=kind,grade=None,has_diagram=with_image)
        sample=json.dumps({k:r[k] for k in ("stem","subject","school_stage","question_type","step") if k in r},
                          ensure_ascii=False)
        def run(prompt):
            if task=="solve":
                req=tutoring.compile_request(turn,instruction if plugin else prompt,image,
                                             {**rules,plugin:prompt} if plugin else rules)
                from models import for_solution_role
                answer=ask(for_solution_role(profiles[with_image],req.role),req.messages[0]["content"],req.messages[1]["content"],stream=True,on_delta=solution.SolutionStream(None))
                return target(solution.parse_solution(answer),task)
            content=[{"type":"image_url","image_url":{"url":image}},{"type":"text","text":sample}] if image else sample
            return ask(profiles[with_image],prompt+"\n"+GUARD,content,stream=True)
        results=[run(x) for x in (baseline,candidate)]
        if i%2:
            results.reverse()
        record=rate(judge,sample,*results,reference=target(r,task),require_haystack=True,
                    solution=task=="solve",task=task)
        if i%2:
            record["before_score"],record["after_score"]=record["after_score"],record["before_score"]
        items.append(dict(group=group(r),index=i,**record))
    return dict(task=task,items=items,improved=all(v["after_score"]>0 for v in items)
        and sum(v["after_score"]-v["before_score"] for v in items)>0)


def solve_plugin(rows):
    """Choose a registered composite from one reviewed evaluation cohort."""
    from perception_contract import key_for,SUBJECTS,QUESTION_TYPES
    if len({group(r) for r in rows})!=1:
        raise ValueError("请按学科、学段、题型和模态分组后分别编译解题插件。")
    subject,_,kind,_=group(rows[0])
    a,b=key_for(subject,SUBJECTS),key_for(kind,QUESTION_TYPES)
    if not a or not b:
        raise ValueError("请选择已注册的学科和题型。")
    return f"{a}_{b}",SUBJECTS[a],QUESTION_TYPES[b]


def solve_draft(args,rows,candidate):
    import tutoring
    from store import db
    label,subject,kind=solve_plugin(rows)
    key="rule:"+label
    with db() as c:
        rules={**tutoring.registered_rules(),**tutoring.rule_overrides(c)}
        active=c.execute("SELECT active FROM settings WHERE kind=?",(key,)).fetchone()
        version=active["active"] if active else None
    baseline=rules[label]
    # A composite replaces both general plugins. Preserve their guidance on first creation.
    base=baseline or " ".join((rules[subject],rules[kind]))
    from prompt_assembler import demo_header
    header=demo_header(rows[0]["school_stage"],bool(rows[0].get("image")))
    draft="\n".join((base,header,candidate,"【/DSPy】"))
    if len(draft)>1000:
        raise ValueError("复合插件限 1000 字，请减少示例。")
    if args.benchmark:
        tests=json.loads(args.benchmark.read_text("utf-8-sig"))
        report=evaluate_candidates("solve",rows,tests,baseline,draft,args.judge_id,plugin=label)
        print(json.dumps(report,ensure_ascii=False,indent=2))
        if not report["improved"]:
            raise ValueError("独立评测没有改善，保留原草稿。")
    if args.draft:
        with db(True) as c:
            if version is None:
                initial=c.execute("INSERT INTO prompts(kind,body) VALUES (?,?)",(key,baseline)).lastrowid
                c.execute("INSERT INTO settings(kind,draft,active) VALUES (?,?,?)",(key,draft,initial))
            else:
                updated=c.execute("UPDATE settings SET draft=? WHERE kind=? AND active=? AND draft=?",
                                  (draft,key,version,baseline))
                if updated.rowcount!=1:
                    raise ValueError("版本已变化或存在未发布草稿。")
    print(key,draft)


def offline(args,rows):
    from store import db,setting
    candidate=compile_candidate(rows,args.task,args.count)
    if args.evaluate:
        from haystack.components.evaluators import AnswerExactMatchEvaluator
        expected=[target(r,args.task) for r in rows]
        if args.task=="solve":
            import solution
            actual=[target(solution.parse_solution(v),args.task) for v in expected]
        else:
            limit=250 if args.task=="explain_deep" else 150
            actual=[v if len(v)<=limit else "" for v in expected]
        result=AnswerExactMatchEvaluator().run(ground_truth_answers=expected,predicted_answers=actual)
        if result["score"]!=1:
            raise ValueError("范例格式、公式或单步长度需人工复核。")
    if args.draft or args.benchmark:
        if args.task=="solve":
            return solve_draft(args,rows,candidate)
        with db() as c:
            row=setting(c,args.task)
        draft=row["body"]+"\n"+candidate
        if len(draft)>4000:
            raise ValueError("候选模板太长，请减少样例。")
        if args.benchmark:
            tests=json.loads(args.benchmark.read_text("utf-8-sig"))
            report=evaluate_candidates(args.task,rows,tests,row["body"],draft,args.judge_id)
            print(json.dumps(report,ensure_ascii=False,indent=2))
            if not report["improved"]:
                raise ValueError("独立评测没有改善，保留原草稿。")
        if args.draft:
            with db(True) as c:
                current=setting(c,args.task)
                if current["active"]!=row["active"] or current["draft"]!=current["body"]:
                    raise ValueError("版本已变化或存在未发布草稿。")
                c.execute("UPDATE settings SET draft=? WHERE kind=?",(draft,args.task))
    print(candidate)
