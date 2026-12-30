import asyncio
import solve_trace,time
from contextlib import asynccontextmanager
import os
import json
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from perception_contract import SUBJECTS, QUESTION_TYPES
from prompt_assembler import OPTIONAL_KEYS, COMPOSITE_KEYS, RETRY_KEYS, retry_request, extend_turn
import identity, media, sessions, catalog, retrieval, backend, tutoring
import personal_bank, public_bank
from models import TEXT_SOLVE_DEFAULT_TOKENS, for_solution_role, DEFAULTS, GUARDS, LEGACY_SOLVE, Model, ask, improve
from store import EXPLANATIONS, DATA, ROOT, TOPICS, db, initialize, model, setting
from vault import transform

initialize()


def migrate_defaults():
    # Only update untouched stock prompts. Leave all authored drafts and versions intact.
    legacy = {
        "vision":"只转录图片中清晰的单道一元一次方程。使用 x、括号、数字及半角四则符号，保留每个负号。多题或题意不全时留空。",
        "coach":"面向七年级学生，沿用核验器给出的方向。用一个短问题提示学生自己完成下一步，语言友好具体，不要给出最后答案。"
    }
    with db(True) as c:
        for kind,old in legacy.items():
            r=setting(c,kind)
            if r["body"]==old and r["draft"]==old and c.execute("SELECT count(*) FROM prompts WHERE kind=?",(kind,)).fetchone()[0]==1:
                pid=c.execute("INSERT INTO prompts(kind,body) VALUES (?,?)",(kind,DEFAULTS[kind])).lastrowid
                c.execute("UPDATE settings SET draft=?,active=? WHERE kind=?",(DEFAULTS[kind],pid,kind))


migrate_defaults()


@asynccontextmanager
async def lifespan(app):
    async def cleanup():
        while True:
            try:
                await asyncio.to_thread(sessions.expire)
            except Exception:
                import logging
                logging.exception("Expired data cleanup failed")
            await asyncio.sleep(600)
    if backend.dsn():
        await asyncio.to_thread(retrieval.warmup)
    preheat=asyncio.create_task(asyncio.to_thread(retrieval.warm_embedding_connection)) if backend.dsn() else None
    cleaner=asyncio.create_task(cleanup())
    retrieval.schedule_sync()
    catalog.schedule_preprocessing()
    try:
        yield
    finally:
        cleaner.cancel()
        await asyncio.gather(cleaner,return_exceptions=True)
        await asyncio.to_thread(catalog.stop_preprocessing)
        if preheat is not None:
            await preheat
        if backend.dsn():
            await asyncio.to_thread(retrieval.shutdown)


app = FastAPI(lifespan=lifespan,docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=os.getenv("STARPLUS_HOSTS","127.0.0.1,localhost,testserver").split(","))
Kind = Literal["solve", "vision", "coach", "diagram", "explain_deep","explain_hint"]


@app.middleware("http")
async def local_only(request: Request, next_call):
    if request.url.path in ("/api/v2/solve/stream","/api/v2/solve/text/stream"):
        solve_trace.arrival.set(time.monotonic())
    if request.method not in ("GET", "HEAD"):
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"detail": "仅允许本机同源操作。"}, 403)
        if request.headers.get("x-starplus") != "1":
            return JSONResponse({"detail": "请从本机页面提交。"}, 403)
        image_routes = ("/api/read", "/api/v2/assets", "/api/v2/solve/stream", "/api/admin/illustrations",
                        "/api/admin/prompt/vision/compare", "/api/admin/prompt/diagram/compare",
                        "/api/admin/prompt/solve/compare")
        limit = 6_000_000 if (request.url.path in image_routes or request.url.path.startswith("/api/admin/rules/") and request.url.path.endswith("/compare") or request.url.path.startswith("/api/admin/models/") and request.url.path.endswith("/test") or request.url.path.startswith("/api/admin/prompt/explain_") and request.url.path.endswith("/compare")) else (2_000_000 if request.url.path=="/api/admin/questions/import" else 64000)
        if (request.url.path in ("/api/admin/questions/publish","/api/admin/questions/draft")
                or request.url.path.startswith("/api/admin/submissions/") and request.url.path.endswith("/publish")):
            limit=524288
        size = request.headers.get("content-length", "0" if request.method == "DELETE" else "")
        if not size.isdigit() or int(size) > limit:
            return JSONResponse({"detail": "内容过大，请缩小图片或文字。"}, 413)
    response = await next_call(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                                                   "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
    return response


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"detail": "请检查输入长度、数字范围、模型 ID 和接口地址。远程接口需使用 HTTPS。"}, 422)


@app.exception_handler(ValueError)
async def fail(request, exc):
    return JSONResponse({"detail": str(exc)}, 400)


@app.get("/")
def home():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/admin")
def admin_page():
    return FileResponse(ROOT / "web" / "admin.html")


@app.get("/static/{name:path}")
def asset(name: str):
    base=(ROOT / "web").resolve()
    path=(base/name).resolve()
    if not path.is_relative_to(base) or not path.is_file() or path.suffix not in {".js",".css",".woff",".woff2",".ttf",".svg",".png"}:
        raise HTTPException(404)
    return FileResponse(path)


@app.get("/healthz")
def health():
    with db() as c:
        c.execute("SELECT 1").fetchone()
    return {"status":"ok","mode":"public" if identity.PUBLIC else "desktop",
            "database":"postgres" if backend.dsn() else "test"}


def admin_only(request: Request):
    expected = (DATA / "admin.key").read_text(encoding="ascii").strip()
    if not expected or not secrets.compare_digest(request.headers.get("x-admin", "").encode(), expected.encode()):
        identity.throttle("admin:"+request.client.host,12)
        raise HTTPException(401, "请输入启动窗口中的管理码。")


admin = APIRouter(prefix="/api/admin", dependencies=[Depends(admin_only)])


@admin.get("/load")
def load_snapshot():
    import load_metrics
    try:
        return load_metrics.snapshot()
    except Exception:
        raise HTTPException(503, "并发监控数据暂不可用。") from None


def tag_editor(request:Request):
    token=DATA/"tag-editor.key"
    supplied=request.headers.get("x-admin","").encode()
    if token.is_file():
        expected=token.read_bytes().strip()
        if expected and secrets.compare_digest(supplied,expected):
            return True
    admin_only(request)
    return False


@app.get("/api/admin/state")
def state(editorial_only:bool=Depends(tag_editor)):
    with db() as c:
        if editorial_only is True:
            points=[dict(json.loads(row["live"]),live=True,changed=False)
                    for row in c.execute("SELECT live FROM points WHERE live IS NOT NULL ORDER BY code")]
            return dict(editorial_only=True,points=points,models=[],roles={},versions=[],topics=[])
        models = [dict(id=r["id"], has_key=bool(r["sealed"]), **json.loads(r["config"]))
                  for r in c.execute("SELECT * FROM models ORDER BY id")]
        points = [dict(**json.loads(r["draft"]), live=r["live"] is not None, changed=r["draft"] != r["live"])
                  for r in c.execute("SELECT * FROM points ORDER BY code")]
        roles = {k: dict(setting(c, k)) for k in {**DEFAULTS,**EXPLANATIONS}}
        # Match the compiler's exact factory-template migration without
        # rewriting the historical version or any authored text.
        for field in ("body","draft"):
            if roles["solve"][field]==LEGACY_SOLVE:
                roles["solve"][field]=DEFAULTS["solve"]
                roles["solve"]["legacy_default"]=True
        roles["embedding"]={"model_id":embedding_id(c)}
        for label,body in tutoring.registered_rules().items():
            key="rule:"+label
            roles[key]={"active":None,"draft":body,"body":body}
        for row in c.execute("""SELECT s.kind,s.draft,s.active,p.body FROM settings s
                JOIN prompts p ON s.active=p.id WHERE s.kind LIKE 'rule:%'"""):
            if row["kind"] in roles:
                roles[row["kind"]]=dict(row)
        versions = [dict(r) for r in c.execute("""SELECT p.*,a.editor,a.evidence FROM prompts p
                     LEFT JOIN sp_prompt_changes a ON p.id=a.pid AND a.action='publish' ORDER BY p.id DESC""")]
    scopes={"rule:"+s+"_"+q:dict(subject=subject,question_type=kind)
            for s,subject in SUBJECTS.items() for q,kind in QUESTION_TYPES.items()
            if s+"_"+q in COMPOSITE_KEYS}
    return dict(models=models, text_solve_default_tokens=TEXT_SOLVE_DEFAULT_TOKENS, points=points, roles=roles, versions=versions, topics=TOPICS,
                question_types=list(QUESTION_TYPES.values()),
                composite_scopes=scopes, optional_rules=["rule:"+k for k in sorted(OPTIONAL_KEYS)])


@admin.post("/models/{mid}")
def save_model(mid: int, cfg: Model):
    if not cfg.name.strip() or any(ord(ch) < 33 or ord(ch) > 126 for ch in cfg.key):
        raise ValueError("请检查名称及密钥中是否含有空格或非法字符。")
    with db(True) as c:
        old = c.execute("SELECT * FROM models WHERE id=?", (mid,)).fetchone()
        if mid and not old:
            raise ValueError("模型不存在，请刷新。")
        if cfg.clear and cfg.key:
            raise ValueError("请在清除密钥和填写新密钥之间选择一项。")
        sealed = transform(cfg.key.encode(), True)
        if old and not cfg.key and not cfg.clear:
            if old["sealed"] and json.loads(old["config"])["url"] != cfg.url:
                raise ValueError("变更接口地址时须重新填写密钥，或勾选清除。")
            sealed = old["sealed"]
        raw = cfg.model_dump_json(exclude={"max_tokens"} if "max_tokens" not in cfg.model_fields_set else set())
        if old:
            c.execute("UPDATE models SET config=?,sealed=? WHERE id=?", (raw,sealed,mid))
        else:
            mid = c.execute("INSERT INTO models(config,sealed) VALUES (?,?)", (raw,sealed)).lastrowid
        sync=embedding_id(c)==mid
    if sync:
        retrieval.schedule_sync()
    return {"id": mid}


@admin.delete("/models/{mid}")
def delete_model(mid: int):
    with db(True) as c:
        if c.execute("SELECT 1 FROM settings WHERE model_id=?", (mid,)).fetchone():
            raise ValueError("请先解除此模型的任务分配。")
        c.execute("DELETE FROM models WHERE id=?", (mid,))
    return {"ok": True}


class Probe(BaseModel):
    image:str=Field(default="",max_length=5_800_000)


@admin.post("/models/{mid}/test")
def test_model(mid: int,body:Probe|None=None):
    with db() as c:
        cfg = model(c, mid)
        is_vector=embedding_id(c)==mid
    if is_vector:
        retrieval._embeddings(["考点连接测试"],cfg)
        return {"message":"向量模型已响应，维数检查通过。"}
    if body and body.image:
        uri=media.data_uri(media.jpeg(media.decode(body.image)))
        result=ask(cfg,media.vision_prompt(DEFAULTS["vision"]),
                   [{"type":"image_url","image_url":{"url":uri}},
                    {"type":"text","text":"请识别样图，返回指定 JSON。"}])
        try:
            obj=json.loads(result)
            if not isinstance(obj,dict) or "is_question" not in obj or not isinstance(obj.get("stem_md"),str):
                raise ValueError()
        except ValueError:
            raise ValueError("图像请求已响应，但未通过感知 JSON 字段校验。") from None
        return {"message":"样图请求已响应，感知 JSON 字段检查通过。"}
    ask(cfg, "仅回答 OK。", "连接测试")
    return {"message": "文本接口已响应。图片能力需用样图单独验证。"}


class Assignment(BaseModel):
    explain_deep:int|None=None
    explain_hint:int|None=None
    embedding: int | None = None
    diagram: int | None = None
    vision: int | None
    coach: int | None


@admin.post("/assign")
def assign(body: Assignment):
    with db(True) as c:
        for k, mid in body.model_dump(exclude_unset=True).items():
            if mid is not None:
                model(c, mid)
            c.execute("UPDATE settings SET model_id=? WHERE kind=?", (mid,k))
    if "embedding" in body.model_fields_set:
        retrieval.schedule_sync()
    return {"ok": True}


class Draft(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    sample: str = Field(default="", max_length=4000)
    image: str = Field(default="", max_length=5_800_000)
    judge_id: int | None = None
    evidence:str=Field(default="",max_length=500)
    subject:str=Field(default="数学",max_length=20)
    school_stage:Literal["primary","junior_high","high_school"]|None=None
    question_type:str=Field(default="综合题",max_length=50)
    has_diagram:bool=False


class RuleDraft(Draft):
    text:str=Field(max_length=1000)
    sample:str=Field(default="",max_length=4000)


def checked_rule(label,text):
    if label not in tutoring.registered_rules():
        raise ValueError("请选择已注册的解题规则。")
    if not text and label not in OPTIONAL_KEYS:
        raise ValueError("此规则内容不能为空。")
    if len(text)>1000:
        raise ValueError("解题规则最多 1000 字。")
    return text


class Preview(BaseModel):
    selected_kind:str|None=Field(default=None,max_length=80)
    subject:str=Field(max_length=20)
    school_stage:Literal["primary","junior_high","high_school"]|None=None
    question_type:str=Field(max_length=50)
    has_diagram:bool=False
    stem:str=Field(default="",max_length=4000)
    draft_kind:str|None=Field(default=None,max_length=80)
    draft_text:str=Field(default="",max_length=4000)


@admin.post("/rules/preview")
def preview(body:Preview):
    from question_parts import split
    fields=body.model_dump(exclude={"draft_kind","draft_text","selected_kind"})
    fields["stem"]=body.stem.strip() or ("请解答图中的题目。" if body.has_diagram else "")
    key=(body.draft_kind or body.selected_kind or "").removeprefix("rule:")
    if key=="part_focus":
        fields.update(intent="followup",part_id="q1")
    elif key=="context_alternative":
        fields.update(intent="alternative")
    elif key=="context_followup":
        fields.update(intent="followup")
    else:
        fields.update(split(fields["stem"]))
    turn=tutoring.Turn(**fields,grade=None,action="solve")
    with db() as c:
        instruction=setting(c,"solve")["body"]
        overrides=tutoring.rule_overrides(c)
        if body.draft_kind is not None:
            text=body.draft_text.strip()
            if body.draft_kind=="solve" and text:
                instruction=text
            elif body.draft_kind.startswith("rule:"):
                label=body.draft_kind[5:]
                overrides={**overrides,label:checked_rule(label,text)}
            else:
                raise ValueError("请选择有效的解题草稿。")
        request=tutoring.compile_request(turn,instruction,"preview" if body.has_diagram else None,overrides)
        if key in RETRY_KEYS:
            multi=key.startswith("retry_multi")
            if multi!=("parts" in request.schema["json_schema"]["schema"]["properties"]):
                raise ValueError("请为多问重试输入含小问的完整题干，为单问重试输入单问题干。")
            if multi:
                request=extend_turn(request,key,dict(request.retry_templates)[key])
            else:
                request=retry_request(request,key.removeprefix("retry_"),"{issue}")
        mid=setting(c,request.role)["model_id"]
        name=model(c,mid).model if mid else "未绑定"
    return dict(prompt=request.messages[0]["content"],role=request.role,model=name,
                user_content=request.messages[1]["content"],plugin_versions=request.plugin_versions)


def log_change(c,pid,action,evidence=""):
    c.execute("INSERT INTO sp_prompt_changes(pid,editor,action,evidence) VALUES(?,?,?,?)",
              (pid,"admin",action,evidence.strip()))


def run_candidate(turn,image,instruction,overrides,cfg):
    from solution import parse_solution,SolutionStream
    request=tutoring.compile_request(turn,instruction,image,overrides)
    result=parse_solution(ask(for_solution_role(cfg,request.role),request.messages[0]["content"],request.messages[1]["content"],stream=True,on_delta=SolutionStream(None)))
    return "\n".join(["解题思路",result["idea"],"详细步骤",
           *(f"{i}. {step}" for i,step in enumerate(result["steps"],1)),
           "最终答案",result["answer"],"易错点",*result["pitfalls"]])


@admin.post("/rules/{label}/{action}")
def save_rule(label:str, action:Literal["save","publish","compare"], body:RuleDraft):
    key="rule:"+label
    text=checked_rule(label,body.text.strip())
    if action=="compare":
        if not (body.sample.strip() or body.image):
            raise ValueError("请先提供对照题目。")
        if body.has_diagram and not body.image:
            raise ValueError("图文试跑需要上传题图。")
        image=tutoring._detail_uri(media.jpeg(media.decode(body.image))) if body.image else None
        turn=tutoring.Turn(action="solve",subject=body.subject,grade=None,school_stage=body.school_stage,
              question_type=body.question_type,has_diagram=bool(image),stem=body.sample.strip() or "请解答图中的题目。")
        with db() as c:
            instruction=setting(c,"solve")["body"]
            rules=tutoring.rule_overrides(c)
            preview=tutoring.compile_request(turn,instruction,image,rules)
            candidate=tutoring.compile_request(turn,instruction,image,{**rules,label:text})
            if not any(k.startswith(label+":") for k in preview.plugin_versions+candidate.plugin_versions):
                raise ValueError("当前题型或模态没有命中该插件，请按预览结果调整试题。")
            cfg=model(c,setting(c,preview.role)["model_id"])
        return dict(before=run_candidate(turn,image,instruction,rules,cfg),
                    after=run_candidate(turn,image,instruction,{**rules,label:text},cfg))
    with db(True) as c:
        if not c.execute("SELECT 1 FROM settings WHERE kind=?",(key,)).fetchone():
            original=tutoring.registered_rules().get(label)
            if original is None:
                raise ValueError("基础解题规则不存在，请先检查规则文件。")
            initial=c.execute("INSERT INTO prompts(kind,body) VALUES (?,?)",(key,original)).lastrowid
            c.execute("INSERT INTO settings(kind,draft,active) VALUES (?,?,?)",(key,text,initial))
        c.execute("UPDATE settings SET draft=? WHERE kind=?",(text,key))
        if action=="publish":
            active=c.execute("INSERT INTO prompts(kind,body) VALUES (?,?)",(key,text)).lastrowid
            c.execute("UPDATE settings SET active=? WHERE kind=?",(active,key))
            log_change(c,active,"publish",body.evidence)
    return {"ok":True}


@admin.post("/prompt/{kind}/{action}")
def prompt(kind: Kind, action: Literal["save","publish","improve","compare","optimize","assess"], body: Draft):
    text = body.text.strip()
    if not text:
        raise ValueError("提示词不能为空。")
    from step_feedback import GUARD
    guard=GUARD if kind in EXPLANATIONS else GUARDS[kind]
    if action=="improve":
        if kind in EXPLANATIONS:
            return {"text":text if GUARD in text else text+"\n"+GUARD}
        return improve(kind,text)
    with db(action in ("save","publish")) as c:
        row = setting(c, kind)
        if action in ("save","publish"):
            c.execute("UPDATE settings SET draft=? WHERE kind=?", (text,kind))
            if action == "publish":
                pid = c.execute("INSERT INTO prompts(kind,body) VALUES (?,?)", (kind,text)).lastrowid
                c.execute("UPDATE settings SET active=? WHERE kind=?", (pid,kind))
                log_change(c,pid,"publish",body.evidence)
            return {"ok": True}
        mid = row["model_id"]
        if kind=="solve":
            mid=setting(c,"diagram" if body.image else "coach")["model_id"]
            overrides=tutoring.rule_overrides(c)
        elif kind in EXPLANATIONS:
            mid=setting(c,"diagram")["model_id"] if body.image else mid or setting(c,"coach")["model_id"]
        elif action=="optimize" or (kind=="diagram" and not mid):
            mid = setting(c,"coach")["model_id"]
        cfg = model(c, mid)
        if action=="assess":
            if kind not in ("coach","solve",*EXPLANATIONS) or body.image:
                raise ValueError("请选择文字题目进行评审。")
            judge=model(c,body.judge_id or mid)
    if action == "optimize":
        edited = ask(cfg, "你是教育提示词编辑。仅返回修订后的中文提示词，不要解题。保持原目标，增加明确约束与质量自检。",
                     json.dumps({"task":kind, "prompt":text, "constraints":guard},ensure_ascii=False))
        return {"text": edited}
    if not body.sample.strip() and not body.image:
        raise ValueError("请输入测试材料。")
    if body.image and kind=="coach":
        raise ValueError("请在图文辅导中测试图片。")
    if kind=="solve" and body.has_diagram and not body.image:
        raise ValueError("图文试跑需要上传题图。")
    encode=tutoring._detail_uri if kind=="solve" else media.data_uri
    image = encode(media.jpeg(media.decode(body.image))) if body.image else None
    def run(p):
        if kind in EXPLANATIONS:
            stem,_,step=body.sample.partition("|")
            sample=json.dumps(dict(stem=stem,step=step or stem),ensure_ascii=False)
            content=[{"type":"image_url","image_url":{"url":image}},
                     {"type":"text","text":sample}] if image else sample
            return ask(cfg,p+"\n"+guard,content,stream=True)
        if kind=="solve":
            turn=tutoring.Turn(action="solve",stem=body.sample.strip() or "请解答图中的题目。",
                   has_diagram=bool(image),grade=None,school_stage=body.school_stage,subject=body.subject,
                   question_type=body.question_type)
            return run_candidate(turn,image,p,overrides,cfg)
        if image:
            content = [{"type":"image_url","image_url":{"url": image}},
                       {"type":"text","text":body.sample.strip() or ("转录单题。" if kind=="vision" else "请完整解答。")}]
            return ask(cfg, media.vision_prompt(p) if kind=="vision" else p + "\n" + GUARDS[kind], content)[:2000]
        if kind in ("coach","diagram"):
            return ask(cfg,p+"\n"+GUARDS[kind],body.sample)
        return ask(cfg, p + "\n" + GUARDS[kind], "模拟题面文字，非图片测试：" + body.sample)[:300]
    comparison={"before":run(row["body"]), "after":run(text)}
    if action=="assess":
        from optimize import rate
        try:
            comparison.update(rate(judge,body.sample,**comparison,solution=kind=="solve",task=kind))
        except Exception:
            raise ValueError("评审失败，请检查评审模型配置与 JSON 响应。") from None
    return comparison


@admin.post("/restore/{pid}")
def restore(pid: int):
    with db(True) as c:
        old = c.execute("SELECT * FROM prompts WHERE id=?", (pid,)).fetchone()
        if not old:
            raise ValueError("找不到该版本。")
        c.execute("UPDATE settings SET active=?,draft=? WHERE kind=?", (pid,old["body"],old["kind"]))
        log_change(c,pid,"restore")
    return {"ok":True}


class Point(BaseModel):
    subject:str="数学"
    grade:int=Field(default=7,ge=1,le=12)
    syllabus:str=Field(default="通用版",max_length=60)
    chapter:str=Field(default="",max_length=100)
    create: bool = Field(default=False,exclude=True)
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")
    topic: str = Field(min_length=1,max_length=80)
    name: str = Field(min_length=1,max_length=50)
    tip: str = Field(min_length=1,max_length=240)
    pitfall: str = Field(min_length=1,max_length=240)


@admin.post("/point/{action}")
def save_point(action: Literal["draft","publish"], p: Point):
    catalog.validate_scope(p.subject,p.grade)
    if any(not s.strip() for s in (p.topic,p.name,p.tip,p.pitfall,p.syllabus)):
        raise ValueError("请填写完整考点。")
    with db(True) as c:
        raw = p.model_dump_json()
        if p.create and c.execute("SELECT 1 FROM points WHERE lower(code)=lower(?)",(p.code,)).fetchone():
            raise ValueError("该编码已存在，请换用其他编码。")
        c.execute("""INSERT INTO points(code,draft) VALUES (?,?)
                     ON CONFLICT(code) DO UPDATE SET draft=excluded.draft""", (p.code,raw))
        if action == "publish":
            catalog.record_point(c,p.model_dump())
            c.execute("UPDATE points SET live=? WHERE code=?", (raw,p.code))
    if action=="publish":
        retrieval.schedule_sync()
    return {"ok":True}


@admin.get("/index")
def index_health():
    return retrieval.health()


@admin.post("/index/{action}")
def sync_index(action:Literal["sync","rebuild"]):
    return retrieval.rebuild() if action=="rebuild" else retrieval.sync()


app.include_router(admin)
identity.install(app,admin_only)
catalog.init_catalog()
catalog.install(app,admin_only,identity.student_id,tag_editor)
media.install(app,admin_only)
sessions.install(app,admin_only)
personal_bank.init()
public_bank.init()
personal_bank.install(app,identity.student_id,public_bank.statuses)
public_bank.install(app,identity.student_id,admin_only)
if backend.dsn():
    backend.migrate_reviews()


def embedding_id(c):
    row=c.execute("SELECT model_id FROM settings WHERE kind='embedding'").fetchone()
    return row["model_id"] if row else None


@app.get("/api/options")
def options():
    with db() as c:
        return {**{k: setting(c,k)["model_id"] for k in ("vision","coach","diagram")},"embedding":embedding_id(c)}
