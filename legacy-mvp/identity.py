import hashlib,os,secrets,time,threading
from collections import Counter
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from store import db

PUBLIC = os.getenv("STARPLUS_PUBLIC") == "1"
# Browsers share cookies across all ports on the same host.
COOKIE = "sp_public_session" if PUBLIC else "sp_session"
LIFE = 7 * 86400
passwords = PasswordHasher()
counts = Counter()
lock = threading.Lock()
redis = None
if os.getenv("REDIS_URL"):
    from redis import Redis
    redis = Redis.from_url(os.environ["REDIS_URL"], socket_timeout=1, socket_connect_timeout=1)


def throttle(key, limit):
    window = int(time.time()) // 60
    if redis:
        try:
            bucket = f"sp:{window}:{key}"
            count = redis.pipeline().incr(bucket).expire(bucket, 75).execute()[0]
        except Exception:
            raise HTTPException(503, "限流服务暂时不可用。") from None
    else:
        with lock:
            if counts and next(iter(counts))[0] != window:
                counts.clear()
            counts[window,key] += 1
            count = counts[window,key]
    if count > limit:
        raise HTTPException(429, "操作过于频繁，请稍后重试。")


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def account(request):
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    with db() as c:
        row = c.execute("""SELECT a.id,a.username,a.grade FROM sp_accounts a JOIN sp_sessions s
             ON s.uid=a.id WHERE s.token=? AND s.expires>? AND a.enabled=1""",
             (digest(token), int(time.time()))).fetchone()
    return dict(row) if row else None


def student_id(request: Request):
    user = account(request)
    if user:
        return user["id"]
    if PUBLIC or request.cookies.get(COOKIE):
        raise HTTPException(401, "请先登录学生账号。")
    return "desktop-guest"


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[\w-]{2,32}$")
    password: str = Field(min_length=8,max_length=128)
    grade: int = Field(default=7, ge=1, le=12)


class Toggle(BaseModel):
    enabled: bool


def install(app, admin_only):
    with db(True) as c:
        c.execute("CREATE TABLE IF NOT EXISTS sp_accounts(id TEXT PRIMARY KEY,username TEXT UNIQUE,secret TEXT,grade INTEGER,enabled INTEGER,created INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS sp_sessions(token TEXT PRIMARY KEY,uid TEXT,expires INTEGER)")
        c.execute("CREATE INDEX IF NOT EXISTS session_owner ON sp_sessions(uid)")

    @app.get("/api/me")
    def me(request: Request, response: Response):
        user = account(request)
        if not user and request.cookies.get(COOKIE):
            response.delete_cookie(COOKIE)
        return dict(user=user, require_login=PUBLIC)

    @app.post("/api/account/logout")
    def logout(request: Request, response: Response):
        with db(True) as c:
            c.execute("DELETE FROM sp_sessions WHERE token=?", (digest(request.cookies.get(COOKIE,"")),))
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.post("/api/account/{action}")
    def login(action:str, body: Credentials, request:Request, response:Response):
        throttle("login:"+request.client.host,20)
        name = body.username.casefold()
        if action == "register":
            hashed = passwords.hash(body.password)
            uid = secrets.token_hex(16)
            with db(True) as c:
                c.execute("""INSERT INTO sp_accounts VALUES (?,?,?,?,1,?) ON CONFLICT(username) DO NOTHING""",
                          (uid,name,hashed,body.grade,int(time.time())))
                if not c.execute("SELECT 1 FROM sp_accounts WHERE id=?", (uid,)).fetchone():
                    raise ValueError("该用户名已使用。")
        elif action != "login":
            raise HTTPException(404)
        with db() as c:
            user = c.execute("SELECT * FROM sp_accounts WHERE username=? AND enabled=1",(name,)).fetchone()
        try:
            if not user or not passwords.verify(user["secret"],body.password):
                raise VerifyMismatchError()
        except VerifyMismatchError:
            raise HTTPException(401,"账号或密码错误，或账号不可用。") from None
        token = secrets.token_urlsafe(32)
        with db(True) as c:
            now = int(time.time())
            c.execute("DELETE FROM sp_sessions WHERE expires<=? OR token=?", (now,digest(request.cookies.get(COOKIE,""))))
            c.execute("INSERT INTO sp_sessions VALUES (?,?,?)",(digest(token),user["id"],now+LIFE))
        response.set_cookie(COOKIE,token,httponly=True,secure=request.url.scheme=="https" or
                            (PUBLIC and request.url.hostname not in ("localhost","127.0.0.1","testserver")),
                            samesite="strict",max_age=LIFE)
        return {"ok":True}

    @app.get("/api/admin/students",dependencies=[Depends(admin_only)])
    def students():
        with db() as c:
            return [dict(row) for row in c.execute("SELECT id,username,grade,enabled,created FROM sp_accounts ORDER BY created DESC")]

    @app.post("/api/admin/students/{uid}",dependencies=[Depends(admin_only)])
    def toggle(uid:str, body:Toggle):
        with db(True) as c:
            c.execute("UPDATE sp_accounts SET enabled=? WHERE id=?",(int(body.enabled),uid))
            if not body.enabled:
                c.execute("DELETE FROM sp_sessions WHERE uid=?",(uid,))
                c.execute("DELETE FROM step_explanations WHERE uid=?",(uid,))
                c.execute("UPDATE step_feedback_logs SET current_flag=0 WHERE uid=?",(uid,))
                c.execute("UPDATE sp_runs SET state='cancelled' WHERE uid=? AND state='running'",(uid,))
        return {"ok":True}
