"""Multi-user Windows entry point, loopback behind the site's HTTPS reverse proxy."""
import os
import uvicorn

def main():
    from windows_runtime import startup
    startup()
    os.environ["STARPLUS_PUBLIC"]="1"
    if not os.getenv("REDIS_URL"):
        raise RuntimeError("多进程模式需要 Redis。")
    workers=int(os.getenv("STARPLUS_WORKERS","2"))
    if not 1<=workers<=4:
        raise ValueError("本机多用户模式支持 1 至 4 个进程。")
    uvicorn.run("server:app",host="127.0.0.1",port=8766,workers=workers,access_log=False,
                timeout_graceful_shutdown=480)

if __name__=="__main__":
    main()
