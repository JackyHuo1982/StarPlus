"""Windows host application, private persistent PostgreSQL/pgvector and Redis."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from vault import create_secret

ROOT=Path(__file__).resolve().parent
DATA=ROOT/"data"
LOCAL=DATA/"windows-pg"
RECEIPT=LOCAL/"ready.json"
URL="postgresql://starplus_app@127.0.0.1:55435/starplus"
COMPOSE=["docker","compose","-p","starplus10-windows","-f",str(ROOT/"compose.windows.yaml")]


def ensure_services():
    endpoint=subprocess.check_output(["docker","context","inspect","--format","{{.Endpoints.docker.Host}}"],text=True).strip()
    if not endpoint.startswith(("npipe://","unix://")) or os.environ.get("DOCKER_HOST","").startswith(("tcp:","ssh:")):
        raise RuntimeError("请使用本机 Docker Desktop。")
    LOCAL.mkdir(parents=True,exist_ok=True)
    files=[LOCAL/x for x in ("admin.password","app.password","redis.conf")]
    if RECEIPT.exists() and not all(f.is_file() and f.stat().st_size for f in files):
        raise RuntimeError("数据库连接文件缺失，请从备份恢复 data/windows-pg。")
    for f in files[:2]:
        create_secret(f,lambda:secrets.token_hex(32).encode("ascii"))
    create_secret(files[2],lambda:("appendonly yes\nmaxmemory 128mb\nmaxmemory-policy allkeys-lru\nrequirepass "+secrets.token_hex(32)+"\n").encode("ascii"))
    subprocess.run([*COMPOSE,"up","-d","--wait","--wait-timeout","90"],check=True,cwd=ROOT)


def configure():
    """Set process-local database binding before importing the application."""
    password=(LOCAL/"redis.conf").read_text("ascii").split("requirepass ")[1].strip()
    os.environ.update(STARPLUS_DATABASE_URL=URL,STARPLUS_DATABASE_PASSWORD_FILE=str(LOCAL/"app.password"),
                      STARPLUS_DATA=str(DATA),STARPLUS_PUBLIC="0",HAYSTACK_TELEMETRY_ENABLED="false",
                      REDIS_URL=f"redis://:{password}@127.0.0.1:56385/0")


def preflight():
    import backend, psycopg
    from redis import Redis
    configure()
    with psycopg.connect(backend.dsn(),connect_timeout=4) as c:
        if not c.execute("SELECT 1 FROM pg_extension WHERE extname='vector'").fetchone():
            raise RuntimeError("缺少 pgvector。")
        exists=c.execute("SELECT to_regclass('public.settings') IS NOT NULL").fetchone()[0]
        if RECEIPT.exists() and not exists:
            raise RuntimeError("已完成迁移的数据库不可用，请恢复原卷，不能启动空库。")
    with Redis.from_url(os.environ["REDIS_URL"],socket_timeout=3) as r:
        r.ping()


def require_ready():
    if not RECEIPT.is_file() and (DATA/"starplus.db").exists():
        raise RuntimeError("检测到尚未完成迁移的 SQLite 数据。请先执行 Windows 数据迁移。")


def mark_ready():
    import retrieval
    status=retrieval.health()
    if not status["ok"] or status.get("pending") or not status["source"].startswith("haystack-pgvector-"):
        raise RuntimeError("pgvector 索引尚未就绪。")
    create_secret(RECEIPT,lambda:json.dumps({"database":"starplus","storage":"postgres","port":55435}).encode())
    print({k:status[k] for k in ("backend","source","points","questions","pending")})


def startup():
    require_ready()
    ensure_services()
    preflight()
    if not RECEIPT.is_file():
        import server, retrieval
        if not retrieval.sync()["ok"]:
            raise RuntimeError("初始化 Haystack 索引失败。")
        mark_ready()


if __name__=="__main__":
    if sys.argv[1:]==["prepare"]:
        ensure_services()
        preflight()
        import server
        print("Windows PostgreSQL + pgvector + Redis ready")
    elif sys.argv[1:]==["index"]:
        preflight()
        import retrieval
        status=retrieval.sync()
        if not status["ok"]:
            raise RuntimeError(status["error"])
        mark_ready()
    else:
        raise SystemExit("windows_runtime.py prepare | index")

