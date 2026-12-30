import json
import os
from pathlib import Path
import secrets
from contextlib import contextmanager
import backend
from models import DEFAULTS, Model
from contextvars import ContextVar

EXPLANATIONS = {
    "explain_deep":"深度拆解。用通俗语言补足前提和公式，展开省略的中间推理，说明为什么这一步成立。建议 250 字以内。",
    "explain_hint":"关键点拨。只点明这一步最重要的一个条件、符号或变形及其依据。建议 150 字以内。"
}
_frozen = ContextVar("run_configuration",default=None)


def frozen_rules():
    return _frozen.get()[2] if _frozen.get() else None


def configuration():
    import tutoring
    with db() as c:
        rows={k:dict(setting(c,k)) for k in DEFAULTS}
        rows["embedding"]=dict(c.execute("SELECT * FROM settings WHERE kind='embedding'").fetchone())
        models={r["model_id"]:model(c,r["model_id"]) for r in rows.values() if r["model_id"]}
        rules={**tutoring.registered_rules(),**tutoring.rule_overrides(c)}
    return rows,models,rules

from vault import transform, create_secret

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv("STARPLUS_DATA") or ROOT / "data")


def test_database():
    return os.getenv("STARPLUS_TEST_SQLITE")=="1" and not backend.dsn()


if not test_database() and os.name=="nt" and DATA.resolve()==(ROOT/"data").resolve() and not backend.dsn():
    import windows_runtime
    windows_runtime.require_ready()
    windows_runtime.configure()


def using_postgres():
    """Fail closed when PG is missing. Only explicit private test fixtures may opt out."""
    if backend.dsn():
        return True
    if not test_database() or DATA.resolve()==(ROOT/"data").resolve():
        raise RuntimeError("StarPlus 运行库必须连接 PostgreSQL。")
    from test_support import validate_directory
    validate_directory(DATA)
    return False


def use_fixtures():
    # Only isolated test databases may import the example catalog.
    return (DATA.resolve()!=(ROOT/"data").resolve() and
            (test_database() or os.getenv("STARPLUS_TEST_POSTGRES")=="1") and
            os.getenv("STARPLUS_EMPTY_CATALOG")!="1")


TOPICS = ["去括号", "合并同类项", "等式的性质", "系数化为 1", "代入检查", "代入检验"]
POINTS = [
    ("M701", "去括号", "乘法分配律", "括号前的数要乘到括号里的每一项。", "容易只乘第一项，或漏掉常数的负号。"),
    ("M702", "合并同类项", "合并同类项", "先区分含 x 的项和常数项，再合并。", "移项时别忘了改变符号。"),
    ("M703", "等式的性质", "等式的性质", "在等号两边同时加上或减去同一个数，等式仍成立。", "只改动等号的一边会破坏等式。"),
    ("M704", "系数化为 1", "系数化为 1", "两边同时除以未知数的非零系数。", "系数是负数时要保留负号。"),
    ("M705", "代入检查", "代入原方程", "把求得的数放回原式，分别计算等号两边。", "不要只检查最后一步。"),
    ("M706", "代入检验", "解的检验", "等号两侧得到同一个数，说明这个数是原方程的解。", "核对时使用最初的方程。"),
]


@contextmanager
def db(write=False):
    if using_postgres():
        with backend.postgres(write) as con:
            yield con
        return
    from test_support import connection
    with connection(DATA,write) as con:
        yield con


def initialize():
    pg = using_postgres()
    DATA.mkdir(parents=True, exist_ok=True)
    key = DATA / "admin.key"
    create_secret(key, lambda: secrets.token_urlsafe(20).encode("ascii"))
    create_secret(DATA/"tag-editor.key", lambda: secrets.token_urlsafe(24).encode("ascii"))
    with db(True) as c:
        ddl = """
        CREATE TABLE IF NOT EXISTS models(id SERIAL PRIMARY KEY, config TEXT, sealed BYTEA);
        CREATE TABLE IF NOT EXISTS settings(kind TEXT PRIMARY KEY, model_id INTEGER, draft TEXT, active INTEGER);
        CREATE TABLE IF NOT EXISTS prompts(id SERIAL PRIMARY KEY, kind TEXT, body TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS sp_prompt_changes(
            pid INTEGER, editor TEXT, action TEXT, evidence TEXT, changed TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS points(code TEXT PRIMARY KEY, draft TEXT, live TEXT);
        CREATE TABLE IF NOT EXISTS book(stem TEXT PRIMARY KEY, due TEXT, stage INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS attempts(id SERIAL PRIMARY KEY, stem TEXT, correct INTEGER,
            assisted INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS retrieval_state(kind TEXT, entity TEXT, revision TEXT NOT NULL,
            doc_id TEXT UNIQUE NOT NULL, PRIMARY KEY(kind,entity));
        CREATE TABLE IF NOT EXISTS retrieval_config(id INTEGER PRIMARY KEY, encoder TEXT NOT NULL,
            error TEXT NOT NULL DEFAULT '', updated TEXT DEFAULT CURRENT_TIMESTAMP);
        """
        if pg:
            c.executescript(ddl + backend.PROTECT_POINTS)
        else:
            from test_support import initialize as initialize_fixture
            initialize_fixture(c,ddl)
        for kind, body in {**DEFAULTS,**EXPLANATIONS}.items():
            if not c.execute("SELECT 1 FROM settings WHERE kind=?", (kind,)).fetchone():
                pid = c.execute("INSERT INTO prompts(kind,body) VALUES (?,?)", (kind, body)).lastrowid
                c.execute("INSERT INTO settings VALUES (?,NULL,?,?)", (kind, body, pid))
        c.execute("INSERT INTO settings(kind) VALUES ('embedding') ON CONFLICT DO NOTHING")
        if not use_fixtures():
            return
        for code, topic, name, tip, pitfall in POINTS:
            raw = json.dumps(dict(code=code, topic=topic, name=name, tip=tip, pitfall=pitfall), ensure_ascii=False,separators=(",",":"))
            c.execute("INSERT OR IGNORE INTO points(code,draft,live) VALUES (?,?,?)", (code, raw, raw))


def setting(c, kind):
    if _frozen.get() and kind in _frozen.get()[0]:
        return _frozen.get()[0][kind]
    row = c.execute("""SELECT s.*, p.body FROM settings s JOIN prompts p ON p.id=s.active
                       WHERE s.kind=?""", (kind,)).fetchone()
    if not row:
        raise ValueError("配置类型无效。")
    return row


def model(c, mid):
    if _frozen.get() and mid in _frozen.get()[1]:
        return _frozen.get()[1][mid].model_copy()
    row = c.execute("SELECT * FROM models WHERE id=?", (mid,)).fetchone()
    if not row:
        raise ValueError("请先添加并指定模型。")
    cfg = Model.model_validate_json(row["config"])
    cfg.key = transform(row["sealed"], False).decode()
    return cfg


def public_points(c, topic):
    points = (json.loads(r[0]) for r in c.execute("SELECT live FROM points WHERE live IS NOT NULL ORDER BY code"))
    return [p for p in points if p["topic"] == topic]
