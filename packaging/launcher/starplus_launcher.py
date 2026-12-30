"""StarPlus V1.0-Dev Build (星奕辅导) Windows 桌面一键启动器与系统托盘管理程序。

职责（零 Docker / 零 WSL2 / 零终端黑框）：
1. 单实例互斥：已在运行时再次双击桌面图标，直接打开学生端页面。
2. 首次运行自动初始化：
   - 在 %LOCALAPPDATA%\\StarPlus 初始化便携 PostgreSQL 16 + pgvector 数据目录；
   - 自动导入种子数据库（公共题库、标准考点星云、知识星河与教材目录）；
   - 若种子包附带本地媒体文件，则同步到用户数据目录；
   - 自动生成随机高熵 STARPLUS_SECRET_KEY 与管理员口令 admin_code.local.txt；
   - 根据安装向导勾选的「允许局域网访问」偏好写入 STARPLUS_HOST（0.0.0.0 或 127.0.0.1）。
3. 端口冲突自动规避（默认 18765 / 55436）。
4. 后台静默拉起 PostgreSQL 与 FastAPI，就绪后自动弹出独立窗口或浏览器。
5. 原生 Win32 系统托盘菜单（打开学生端、管理后台、查看局域网平板访问地址、管理员口令、安全退出）与关机自动优雅停库。
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

# ---------------------------------------------------------------------------
# 路径与常量定义
# ---------------------------------------------------------------------------

APP_NAME = "星奕辅导 (StarPlus V1.0-Dev Build)"
DEFAULT_API_PORT = 18765
DEFAULT_PG_PORT = 55436
CREATE_NO_WINDOW = 0x08000000

# launcher/starplus_launcher.py -> 上级即安装根目录
INSTALL_ROOT = Path(__file__).resolve().parent.parent
APP_API_DIR = INSTALL_ROOT / "app" / "apps" / "api"
PG_BIN_DIR = INSTALL_ROOT / "runtime" / "pgsql" / "bin"
PY_EXE = INSTALL_ROOT / "runtime" / "python" / "python.exe"
SEED_DUMP = INSTALL_ROOT / "seed" / "starplus_seed.dump"
SEED_MEDIA_DIR = INSTALL_ROOT / "seed" / "media"
ICON_PATH = INSTALL_ROOT / "assets" / "starplus.ico"
INSTALL_PREFS_FILE = INSTALL_ROOT / "install_prefs.json"

DATA_ROOT = Path(
    os.environ.get("STARPLUS_DATA_ROOT")
    or (Path(os.environ.get("LOCALAPPDATA", Path.home())) / "StarPlus")
)
PG_DATA_DIR = DATA_ROOT / "pgdata"
MEDIA_DIR = DATA_ROOT / "media"
LOGS_DIR = DATA_ROOT / "logs"
ENV_FILE = DATA_ROOT / ".env"
ADMIN_CODE_FILE = DATA_ROOT / "admin_code.local.txt"
LAUNCHER_LOG = LOGS_DIR / "launcher.log"
PG_LOG = LOGS_DIR / "postgres.log"
API_STDOUT_LOG = LOGS_DIR / "api.log"
API_STDERR_LOG = LOGS_DIR / "api.err.log"
RUNTIME_STATE_FILE = DATA_ROOT / "runtime_state.json"

# ---------------------------------------------------------------------------
# 日志与通用工具
# ---------------------------------------------------------------------------


def log(msg: str) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}\n"
    try:
        with LAUNCHER_LOG.open("a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def msgbox(title: str, text: str, flags: int = 0x40) -> int:
    # 0x40 = MB_ICONINFORMATION, 0x10 = MB_ICONERROR, 0x30 = MB_ICONWARNING
    return ctypes.windll.user32.MessageBoxW(None, text, title, flags)


def run_hidden(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 180,
) -> subprocess.CompletedProcess[str]:
    log(f"RUN: {' '.join(cmd)}")
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )
    if proc.returncode != 0:
        log(f"EXIT={proc.returncode} STDOUT={proc.stdout[-500:]} STDERR={proc.stderr[-500:]}")
    return proc


def is_port_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def pick_port(preferred: int, span: int = 20) -> int:
    for p in range(preferred, preferred + span):
        if is_port_free(p):
            return p
    return preferred


def get_lan_ips() -> list[str]:
    ips: list[str] = []
    try:
        # 通过 UDP 探测默认出口网卡 IP（不发真实外网包）
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("223.5.5.5", 80))
            primary = s.getsockname()[0]
            if primary and not primary.startswith("127."):
                ips.append(primary)
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0])
            if ip and not ip.startswith("127.") and not ip.startswith("169.254.") and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    return ips


def open_app_window(url: str) -> None:
    """优先使用 Chrome / Edge 的独立桌面窗口模式打开，找不到则回落默认浏览器。"""
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Microsoft" / "Edge" / "Application" / "msedge.exe",
    ]
    for browser in candidates:
        if browser.exists():
            try:
                subprocess.Popen([str(browser), f"--app={url}"])
                return
            except Exception:
                pass
    webbrowser.open(url)


def read_install_prefs() -> dict[str, object]:
    if INSTALL_PREFS_FILE.exists():
        try:
            return json.loads(INSTALL_PREFS_FILE.read_text(encoding="utf-8-sig"))
        except Exception:
            pass
    return {"allow_lan": False}


def parse_env_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.exists():
        return data
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip()
    return data


def ensure_env_and_admin_code(pg_port: int, api_port: int) -> tuple[dict[str, str], bool]:
    """确保用户目录 .env 与管理员口令文件存在，返回 (配置字典, 是否首次初始化)。"""
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    is_first_run = not ENV_FILE.exists()
    prefs = read_install_prefs()
    allow_lan = bool(prefs.get("allow_lan", False))

    if is_first_run:
        secret_key = secrets.token_hex(32)
        admin_token = f"SP-{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}"
        host = "0.0.0.0" if allow_lan else "127.0.0.1"
        env_text = (
            "# StarPlus 1.0 本地桌面运行配置（自动生成，请勿泄露给他人）\n"
            "STARPLUS_ENV=development\n"
            "STARPLUS_APP_NAME=StarPlus 1.0\n"
            f"STARPLUS_HOST={host}\n"
            f"STARPLUS_PORT={api_port}\n"
            "STARPLUS_LOG_LEVEL=INFO\n"
            "STARPLUS_MOCK_MODE=false\n"
            f"STARPLUS_DATABASE_URL=postgresql+asyncpg://starplus@127.0.0.1:{pg_port}/starplus\n"
            f"STARPLUS_DATABASE_SYNC_URL=postgresql+psycopg://starplus@127.0.0.1:{pg_port}/starplus\n"
            "STARPLUS_REQUIRE_POSTGRES=true\n"
            "STARPLUS_REDIS_URL=memory://\n"
            "STARPLUS_REDIS_FALLBACK_MEMORY=true\n"
            f"STARPLUS_MEDIA_ROOT={MEDIA_DIR.as_posix()}\n"
            "STARPLUS_MEDIA_TTL_HOURS=0\n"
            f"STARPLUS_SECRET_KEY={secret_key}\n"
            f"STARPLUS_ADMIN_TOKEN={admin_token}\n"
        )
        ENV_FILE.write_text(env_text, encoding="utf-8")
        ADMIN_CODE_FILE.write_text(
            f"星奕辅导 (StarPlus 1.0) 管理后台登录口令\n"
            f"管理后台地址：http://127.0.0.1:{api_port}/admin\n"
            f"管理员口令：{admin_token}\n\n"
            f"提示：首次使用请打开管理后台 ->「1. 模型与密钥管理」，填入您的大模型 API Key 并保存。\n",
            encoding="utf-8",
        )
        log("首次运行：已生成 .env 与 admin_code.local.txt")

    cfg = parse_env_file(ENV_FILE)
    return cfg, is_first_run


# ---------------------------------------------------------------------------
# 服务生命周期管理（PostgreSQL + FastAPI）
# ---------------------------------------------------------------------------


class StarPlusService:
    def __init__(self) -> None:
        self.pg_port: int = DEFAULT_PG_PORT
        self.api_port: int = DEFAULT_API_PORT
        self.host: str = "127.0.0.1"
        self.api_proc: subprocess.Popen[bytes] | None = None
        self.is_first_run: bool = False
        self._lock = threading.Lock()
        self._stopping = False

    def _pg_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env["PGCLIENTENCODING"] = "UTF8"
        env["PATH"] = f"{PG_BIN_DIR};{env.get('PATH', '')}"
        return env

    def _pg_is_running(self) -> bool:
        pg_ctl = PG_BIN_DIR / "pg_ctl.exe"
        if not (PG_DATA_DIR / "PG_VERSION").exists():
            return False
        res = run_hidden([str(pg_ctl), "-D", str(PG_DATA_DIR), "status"], env=self._pg_env(), timeout=15)
        return res.returncode == 0

    def _init_and_seed_postgres(self) -> None:
        initdb = PG_BIN_DIR / "initdb.exe"
        pg_ctl = PG_BIN_DIR / "pg_ctl.exe"
        psql = PG_BIN_DIR / "psql.exe"
        pg_restore = PG_BIN_DIR / "pg_restore.exe"

        # 拷贝初始错题原图
        if SEED_MEDIA_DIR.exists():
            log("正在拷贝初始错题原图到用户数据目录...")
            for src in SEED_MEDIA_DIR.rglob("*"):
                if src.is_file():
                    rel = src.relative_to(SEED_MEDIA_DIR)
                    dst = MEDIA_DIR / rel
                    if not dst.exists():
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, dst)

        if (PG_DATA_DIR / "PG_VERSION").exists():
            return

        log("首次运行：正在初始化便携 PostgreSQL 16 数据目录...")
        if PG_DATA_DIR.exists():
            shutil.rmtree(PG_DATA_DIR, ignore_errors=True)
        PG_DATA_DIR.mkdir(parents=True, exist_ok=True)

        res = run_hidden(
            [
                str(initdb),
                "-D", str(PG_DATA_DIR),
                "-U", "starplus",
                "--encoding=UTF8",
                "--locale=C",
                "--auth=trust",
            ],
            env=self._pg_env(),
            timeout=120,
        )
        if res.returncode != 0:
            raise RuntimeError(f"初始化 PostgreSQL 失败：\n{res.stderr or res.stdout}")

        # 临时启动以创建数据库、启用 pgvector 并恢复种子库
        self._start_postgres_process()
        try:
            res = run_hidden(
                [
                    str(psql), "-h", "127.0.0.1", "-p", str(self.pg_port),
                    "-U", "starplus", "-d", "postgres", "-v", "ON_ERROR_STOP=1",
                    "-c", "CREATE DATABASE starplus ENCODING 'UTF8';",
                ],
                env=self._pg_env(),
                timeout=30,
            )
            if res.returncode != 0:
                raise RuntimeError(f"创建 starplus 数据库失败：\n{res.stderr}")

            res = run_hidden(
                [
                    str(psql), "-h", "127.0.0.1", "-p", str(self.pg_port),
                    "-U", "starplus", "-d", "starplus", "-v", "ON_ERROR_STOP=1",
                    "-c", "CREATE EXTENSION IF NOT EXISTS vector;",
                ],
                env=self._pg_env(),
                timeout=30,
            )
            if res.returncode != 0:
                raise RuntimeError(f"启用 pgvector 扩展失败：\n{res.stderr}")

            if SEED_DUMP.exists():
                log(f"正在导入种子数据库 ({SEED_DUMP.name})...")
                res = run_hidden(
                    [
                        str(pg_restore),
                        "-h", "127.0.0.1", "-p", str(self.pg_port),
                        "-U", "starplus", "-d", "starplus",
                        "--no-owner", "--no-privileges",
                        str(SEED_DUMP),
                    ],
                    env=self._pg_env(),
                    timeout=300,
                )
                # pg_restore 可能对已存在的 vector extension 发出非致命 warning，校验核心表行数确认导入成功
                chk = run_hidden(
                    [
                        str(psql), "-h", "127.0.0.1", "-p", str(self.pg_port),
                        "-U", "starplus", "-d", "starplus", "-t", "-A",
                        "-c", "SELECT count(*) FROM questions;",
                    ],
                    env=self._pg_env(),
                    timeout=30,
                )
                q_cnt = (chk.stdout or "").strip()
                log(f"种子库导入后题目总数 = {q_cnt}")
                if chk.returncode != 0 or not q_cnt.isdigit():
                    raise RuntimeError(f"种子数据库恢复失败：\n{res.stderr}")
        except Exception:
            self._stop_postgres_process()
            raise

    def _start_postgres_process(self) -> None:
        if self._pg_is_running():
            log("PostgreSQL 已在运行中。")
            return
        pg_ctl = PG_BIN_DIR / "pg_ctl.exe"
        cmd = [
            str(pg_ctl),
            "-D", str(PG_DATA_DIR),
            "-l", str(PG_LOG),
            "-o", f"-h 127.0.0.1 -p {self.pg_port}",
            "-w", "-t", "60",
            "start",
        ]
        log(f"RUN (detached-stdio): {' '.join(cmd)}")
        # 注意：Windows 下 pg_ctl start 派生的 postgres.exe 会继承 stdout/stderr 管道，
        # 若使用 capture_output=True 会导致 subprocess.run 永久等待管道 EOF；
        # 因此必须重定向到 DEVNULL，日志统一由 -l postgres.log 记录。
        res = subprocess.run(
            cmd,
            env=self._pg_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            timeout=90,
            creationflags=CREATE_NO_WINDOW,
        )
        if res.returncode != 0:
            pg_tail = ""
            try:
                pg_tail = PG_LOG.read_text(encoding="utf-8", errors="replace")[-500:]
            except Exception:
                pass
            raise RuntimeError(f"启动 PostgreSQL 失败（端口 {self.pg_port}，exit={res.returncode}）：\n{pg_tail}")
        log(f"PostgreSQL 已启动 (127.0.0.1:{self.pg_port})")

    def _stop_postgres_process(self) -> None:
        pg_ctl = PG_BIN_DIR / "pg_ctl.exe"
        if not (PG_DATA_DIR / "PG_VERSION").exists():
            return
        if self._pg_is_running():
            log("正在优雅关闭 PostgreSQL...")
            run_hidden(
                [str(pg_ctl), "-D", str(PG_DATA_DIR), "-m", "fast", "-w", "-t", "20", "stop"],
                env=self._pg_env(),
                timeout=30,
            )

    def _build_api_env(self, cfg: dict[str, str]) -> dict[str, str]:
        env = os.environ.copy()
        env["STARPLUS_ENV_FILE"] = str(ENV_FILE)
        env["STARPLUS_HOST"] = self.host
        env["STARPLUS_PORT"] = str(self.api_port)
        env["STARPLUS_DATABASE_URL"] = f"postgresql+asyncpg://starplus@127.0.0.1:{self.pg_port}/starplus"
        env["STARPLUS_DATABASE_SYNC_URL"] = f"postgresql+psycopg://starplus@127.0.0.1:{self.pg_port}/starplus"
        env["STARPLUS_REDIS_URL"] = cfg.get("STARPLUS_REDIS_URL", "memory://") or "memory://"
        env["STARPLUS_REDIS_FALLBACK_MEMORY"] = "true"
        env["STARPLUS_MEDIA_ROOT"] = str(MEDIA_DIR)
        env["STARPLUS_MEDIA_TTL_HOURS"] = cfg.get("STARPLUS_MEDIA_TTL_HOURS", "0")
        env["PYTHONUTF8"] = "1"
        env["PYTHONPATH"] = str(APP_API_DIR)
        return env

    def _run_migrations(self, api_env: dict[str, str]) -> None:
        log("执行 Alembic 数据库迁移检查...")
        res = run_hidden(
            [str(PY_EXE), "-m", "alembic", "upgrade", "head"],
            cwd=APP_API_DIR,
            env=api_env,
            timeout=120,
        )
        if res.returncode != 0:
            log(f"Alembic 迁移警告（不阻断启动）：{res.stderr[-300:]}")

    def start(self) -> None:
        with self._lock:
            self.pg_port = pick_port(DEFAULT_PG_PORT)
            self.api_port = pick_port(DEFAULT_API_PORT)
            cfg, self.is_first_run = ensure_env_and_admin_code(self.pg_port, self.api_port)
            self.host = cfg.get("STARPLUS_HOST", "127.0.0.1") or "127.0.0.1"

            self._init_and_seed_postgres()
            self._start_postgres_process()

            api_env = self._build_api_env(cfg)
            self._run_migrations(api_env)

            # 启动 FastAPI
            LOGS_DIR.mkdir(parents=True, exist_ok=True)
            stdout_f = API_STDOUT_LOG.open("ab")
            stderr_f = API_STDERR_LOG.open("ab")
            cmd = [
                str(PY_EXE), "-m", "uvicorn",
                "app.main:app",
                "--host", self.host,
                "--port", str(self.api_port),
            ]
            log(f"启动 FastAPI: {' '.join(cmd)}")
            self.api_proc = subprocess.Popen(
                cmd,
                cwd=str(APP_API_DIR),
                env=api_env,
                stdout=stdout_f,
                stderr=stderr_f,
                creationflags=CREATE_NO_WINDOW,
            )

            # 等待 /healthz 就绪
            health_url = f"http://127.0.0.1:{self.api_port}/healthz"
            ready = False
            for _ in range(90):
                if self.api_proc.poll() is not None:
                    break
                try:
                    with urllib.request.urlopen(health_url, timeout=1.5) as resp:
                        if resp.status == 200:
                            ready = True
                            break
                except Exception:
                    time.sleep(0.5)

            if not ready:
                err_tail = ""
                try:
                    err_tail = API_STDERR_LOG.read_text(encoding="utf-8", errors="replace")[-600:]
                except Exception:
                    pass
                self.stop()
                raise RuntimeError(f"星奕辅导后端启动超时或异常退出。\n\n最近错误日志：\n{err_tail}")

            RUNTIME_STATE_FILE.write_text(
                json.dumps(
                    {"api_port": self.api_port, "pg_port": self.pg_port, "host": self.host},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            log(f"StarPlus 1.0 启动成功：http://127.0.0.1:{self.api_port}/ (host={self.host})")

    def stop(self) -> None:
        with self._lock:
            if self._stopping:
                return
            self._stopping = True
            try:
                if self.api_proc and self.api_proc.poll() is None:
                    log("正在关闭 FastAPI 服务...")
                    self.api_proc.terminate()
                    try:
                        self.api_proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        self.api_proc.kill()
                self.api_proc = None
                self._stop_postgres_process()
                try:
                    RUNTIME_STATE_FILE.unlink(missing_ok=True)
                except Exception:
                    pass
                log("StarPlus 1.0 已安全退出。")
            finally:
                self._stopping = False

    def restart(self) -> None:
        self.stop()
        self.start()

    @property
    def student_url(self) -> str:
        return f"http://127.0.0.1:{self.api_port}/"

    @property
    def admin_url(self) -> str:
        return f"http://127.0.0.1:{self.api_port}/admin"

    def lan_summary(self) -> str:
        if self.host != "0.0.0.0":
            return (
                "当前未开启局域网访问（仅本机可用）。\n\n"
                f"如需让孩子平板访问，请编辑配置文件：\n{ENV_FILE}\n"
                "将 STARPLUS_HOST=127.0.0.1 改为 STARPLUS_HOST=0.0.0.0 后重启服务。"
            )
        ips = get_lan_ips()
        if not ips:
            return f"已开启局域网访问，但未检测到局域网 IP。\n本机端口：{self.api_port}"
        lines = [f"  • http://{ip}:{self.api_port}/" for ip in ips]
        return (
            "已开启局域网访问！\n"
            "孩子在同一 Wi-Fi 下的平板/手机浏览器（或 WebToApp 打包的 App）中输入以下地址即可使用：\n\n"
            + "\n".join(lines)
            + "\n\n建议在家里路由器中为本电脑绑定固定局域网 IP，防止重启后地址变化。"
        )


# ---------------------------------------------------------------------------
# 原生 Win32 系统托盘图标与菜单（无第三方依赖）
# ---------------------------------------------------------------------------

WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_QUERYENDSESSION = 0x0011
WM_ENDSESSION = 0x0016
WM_USER = 0x0400
WM_TRAY = WM_USER + 20
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040
TPM_LEFTALIGN = 0x0000
TPM_BOTTOMALIGN = 0x0020
MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800

ID_OPEN_STUDENT = 1001
ID_OPEN_ADMIN = 1002
ID_SHOW_LAN = 1003
ID_OPEN_ADMIN_CODE = 1004
ID_OPEN_DATA_DIR = 1005
ID_RESTART = 1006
ID_EXIT = 1007

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", wt.HICON),
        ("szTip", wt.WCHAR * 128),
        ("dwState", wt.DWORD),
        ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256),
        ("uVersion", wt.UINT),
        ("szInfoTitle", wt.WCHAR * 64),
        ("dwInfoFlags", wt.DWORD),
    ]


class TrayApp:
    def __init__(self, service: StarPlusService) -> None:
        self.service = service
        self.hwnd: int = 0
        self.hicon: int = 0
        self._wndproc_ref = WNDPROC(self._wndproc)

    def _load_icon(self) -> int:
        user32 = ctypes.windll.user32
        if ICON_PATH.exists():
            h = user32.LoadImageW(
                None, str(ICON_PATH), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
            )
            if h:
                return h
        # 兜底系统默认应用图标 IDI_APPLICATION = 32512
        return user32.LoadIconW(None, ctypes.c_wchar_p(32512))

    def _tray_nid(self, flags: int, tip: str = APP_NAME, info: str = "", title: str = "") -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = flags
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = self.hicon
        nid.szTip = tip[:127]
        if info:
            nid.szInfo = info[:255]
            nid.szInfoTitle = title[:63]
            nid.dwInfoFlags = 0x00000001  # NIIF_INFO
        return nid

    def _show_menu(self) -> None:
        user32 = ctypes.windll.user32
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, MF_STRING, ID_OPEN_STUDENT, "打开 星奕辅导 (学生端)")
        user32.AppendMenuW(menu, MF_STRING, ID_OPEN_ADMIN, "打开 管理后台 (/admin)")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, ID_SHOW_LAN, "查看局域网平板访问地址...")
        user32.AppendMenuW(menu, MF_STRING, ID_OPEN_ADMIN_CODE, "查看管理员口令文件")
        user32.AppendMenuW(menu, MF_STRING, ID_OPEN_DATA_DIR, "打开学习数据与日志目录")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, ID_RESTART, "重启星奕辅导服务")
        user32.AppendMenuW(menu, MF_STRING, ID_EXIT, "安全退出星奕辅导")

        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)
        user32.TrackPopupMenu(menu, TPM_LEFTALIGN | TPM_BOTTOMALIGN, pt.x, pt.y, 0, self.hwnd, None)
        user32.DestroyMenu(menu)

    def _on_command(self, cmd_id: int) -> None:
        if cmd_id == ID_OPEN_STUDENT:
            open_app_window(self.service.student_url)
        elif cmd_id == ID_OPEN_ADMIN:
            webbrowser.open(self.service.admin_url)
        elif cmd_id == ID_SHOW_LAN:
            threading.Thread(
                target=lambda: msgbox("局域网平板访问地址", self.service.lan_summary()),
                daemon=True,
            ).start()
        elif cmd_id == ID_OPEN_ADMIN_CODE:
            if ADMIN_CODE_FILE.exists():
                os.startfile(str(ADMIN_CODE_FILE))
            else:
                msgbox(APP_NAME, f"未找到口令文件：{ADMIN_CODE_FILE}", 0x30)
        elif cmd_id == ID_OPEN_DATA_DIR:
            os.startfile(str(DATA_ROOT))
        elif cmd_id == ID_RESTART:
            def _do_restart() -> None:
                try:
                    self.service.restart()
                    nid = self._tray_nid(
                        NIF_INFO,
                        info=f"服务已重启，地址：{self.service.student_url}",
                        title=APP_NAME,
                    )
                    ctypes.windll.shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
                except Exception as exc:
                    msgbox(APP_NAME, f"重启失败：{exc}", 0x10)
            threading.Thread(target=_do_restart, daemon=True).start()
        elif cmd_id == ID_EXIT:
            ctypes.windll.user32.DestroyWindow(self.hwnd)

    def _wndproc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == WM_TRAY:
            if lparam == WM_LBUTTONDBLCLK:
                open_app_window(self.service.student_url)
            elif lparam == WM_RBUTTONUP:
                self._show_menu()
            return 0
        if msg == WM_COMMAND:
            self._on_command(wparam & 0xFFFF)
            return 0
        if msg == WM_QUERYENDSESSION:
            return 1
        if msg == WM_ENDSESSION:
            if wparam:
                self.service.stop()
            return 0
        if msg == WM_DESTROY:
            nid = self._tray_nid(0)
            ctypes.windll.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            self.service.stop()
            ctypes.windll.user32.PostQuitMessage(0)
            return 0
        return ctypes.windll.user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        shell32 = ctypes.windll.shell32

        user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        user32.DefWindowProcW.restype = ctypes.c_ssize_t

        hinstance = kernel32.GetModuleHandleW(None)
        class_name = "StarPlusTrayHiddenWindow"
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinstance
        wc.lpszClassName = class_name
        user32.RegisterClassW(ctypes.byref(wc))

        self.hwnd = user32.CreateWindowExW(
            0, class_name, APP_NAME, 0, 0, 0, 0, 0, None, None, hinstance, None
        )
        self.hicon = self._load_icon()
        nid = self._tray_nid(
            NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_INFO,
            tip=f"{APP_NAME} 运行中 (端口 {self.service.api_port})",
            info="星奕辅导已在后台就绪，右键托盘图标可查看局域网地址或安全退出。",
            title=APP_NAME,
        )
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))


# ---------------------------------------------------------------------------
# 入口：单实例检查 + 启动 + 首次引导弹窗
# ---------------------------------------------------------------------------


def main() -> int:
    # 单实例互斥锁
    kernel32 = ctypes.windll.kernel32
    mutex = kernel32.CreateMutexW(None, False, "Local\\StarPlus10LauncherMutex")
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        port = DEFAULT_API_PORT
        if RUNTIME_STATE_FILE.exists():
            try:
                state = json.loads(RUNTIME_STATE_FILE.read_text(encoding="utf-8"))
                port = int(state.get("api_port", DEFAULT_API_PORT))
            except Exception:
                pass
        open_app_window(f"http://127.0.0.1:{port}/")
        return 0

    service = StarPlusService()
    try:
        service.start()
    except Exception as exc:
        log(f"启动失败: {exc}")
        msgbox(
            f"{APP_NAME} 启动失败",
            f"启动过程中发生错误：\n\n{exc}\n\n详细日志见：{LAUNCHER_LOG}",
            0x10,
        )
        return 1

    # 自动打开学生端界面
    open_app_window(service.student_url)

    # 首次运行弹窗提示家长填 API Key 与局域网信息
    if service.is_first_run:
        lan_note = ""
        if service.host == "0.0.0.0":
            ips = get_lan_ips()
            if ips:
                lan_note = f"\n\n【平板局域网访问地址】\nhttp://{ips[0]}:{service.api_port}/"
        first_msg = (
            "星奕辅导初始化完成！题库、考点星云、知识星河与错题本已就绪。\n\n"
            "【家长首次配置（仅需 1 次）】\n"
            f"1. 打开管理后台：{service.admin_url}\n"
            f"2. 登录口令已保存至：{ADMIN_CODE_FILE}\n"
            "3. 在「1. 模型与密钥管理」中填入您的大模型 API Key 并保存，即可开始 AI 拍照解题。"
            f"{lan_note}\n\n"
            "提示：关闭浏览器窗口不会停止服务，可随时在右下角系统托盘右键「安全退出」。"
        )
        threading.Thread(
            target=lambda: msgbox(f"欢迎使用 {APP_NAME}", first_msg, 0x40),
            daemon=True,
        ).start()

    tray = TrayApp(service)
    tray.run()
    if mutex:
        kernel32.CloseHandle(mutex)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
