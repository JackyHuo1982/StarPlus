"""Open the installed Windows desktop app, starting it once when necessary."""
import http.client
import json
import msvcrt
import os
from pathlib import Path
import subprocess
import sys
import time
import webbrowser

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
URL = "http://127.0.0.1:8765/"


def ready():
    # Windows may take just over two seconds to report a refused local TCP
    # connection. Distinguish a stopped service from a stalled HTTP handler.
    conn = http.client.HTTPConnection("127.0.0.1", 8765, timeout=6)
    try:
        conn.connect()
        conn.sock.settimeout(4)
        conn.request("GET", "/healthz")
        response = conn.getresponse()
        if response.status == 200:
            state = json.loads(response.read(2048))
            if state == {"status": "ok", "mode": "desktop", "database": "postgres"}:
                return True
    except ConnectionRefusedError:
        return False
    except (ValueError, http.client.HTTPException, TimeoutError):
        pass
    finally:
        conn.close()
    raise RuntimeError("本机 8765 端口已被占用，或服务健康检查未通过。请检查现有服务。")


def docker_ready():
    try:
        return subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"],
                              capture_output=True, timeout=5).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def start():
    if not docker_ready():
        desktop = Path(os.environ["ProgramFiles"]) / "Docker/Docker/Docker Desktop.exe"
        if not desktop.is_file():
            raise RuntimeError("请先打开 Docker Desktop，再双击启动脚本。")
        print("正在启动 Docker Desktop…")
        os.startfile(desktop)
        deadline = time.monotonic() + 120
        while not docker_ready():
            if time.monotonic() >= deadline:
                raise RuntimeError("Docker Desktop 尚未就绪，请确认已启用 Linux 容器。")
            time.sleep(2)
    print("正在启动星奕解题，请稍候…")
    log = DATA / "startup.log"
    with log.open("wb") as output:
        process = subprocess.Popen([sys.executable, "-u", "run.py"], cwd=ROOT,
                                   stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
    deadline = time.monotonic() + 180
    while not ready():
        if process.poll() is not None or time.monotonic() >= deadline:
            raise RuntimeError(f"服务未就绪，请查看启动日志 {log}")
        time.sleep(0.5)


def main():
    DATA.mkdir(exist_ok=True)
    with (DATA / "launcher.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            print("已有启动任务在运行，请稍候。")
            return
        if not ready():
            start()
        if not webbrowser.open(URL):
            raise RuntimeError(f"服务已启动，请在浏览器打开 {URL}")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError) as exc:
        print(f"星奕解题 · {exc}")
        sys.exit(1)
