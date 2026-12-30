"""StarPlus Windows 桌面一键启动器与系统托盘管理程序。

职责（零 Docker / 零 WSL2 / 零终端黑框）：
1. 单实例互斥：已在运行时再次双击桌面图标，通知托盘唤醒学生端。
2. 首次运行自动初始化：
   - 在 %LOCALAPPDATA%\\StarPlus 初始化便携 PostgreSQL 16 + pgvector 数据目录；
   - 自动导入种子数据库（含公共题库、考点星云、知识星河、8 道错题与 100 道草稿）；
   - 自动拷贝错题原图到用户数据目录；
   - 自动生成随机高熵 STARPLUS_SECRET_KEY 与管理员口令 admin_code.local.txt；
   - 根据安装向导勾选的「允许局域网访问」偏好写入 STARPLUS_HOST（0.0.0.0 或 127.0.0.1）。
3. 端口冲突自动规避（默认 18765 / 55436）。
4. 后台静默拉起 PostgreSQL 与 FastAPI，就绪后自动弹出独立窗口或浏览器。
5. 原生 Win32 系统托盘菜单（打开学生端、管理后台、查看手机拍照连接说明、管理员口令、安全退出）与关机自动优雅停库。
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import secrets
import filecmp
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

VERSION = (Path(__file__).resolve().parents[1] / "VERSION").read_text(encoding="ascii").strip()
APP_NAME = f"星奕辅导 (StarPlus {VERSION})"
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
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def pick_port(preferred: int, span: int = 20) -> int:
    for p in range(preferred, preferred + span):
        if is_port_free(p):
            return p
    raise RuntimeError("本机服务端口均被占用，请关闭冲突的程序后重试。")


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


# Chrome/Edge use a shared browser process. Only operate on the individual
# app window that Windows associates with the local student URL.
import uuid

class _PropertyKey(ctypes.Structure):
    _fields_ = [('fmtid', ctypes.c_byte * 16), ('pid', wt.DWORD)]

def _app_properties(hwnd):
    ole = ctypes.windll.ole32
    shell = ctypes.windll.shell32
    guid = lambda s: (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(s).bytes_le)
    iid = guid('886d8eeb-8cf2-4446-8d02-cdba1dbdcf99')
    fmt = guid('9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3')
    store = ctypes.c_void_p()
    result = {}
    init = ole.CoInitializeEx(None, 2)
    try:
        if shell.SHGetPropertyStoreForWindow(wt.HWND(hwnd), ctypes.byref(iid), ctypes.byref(store)) != 0:
            return result
        table = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        release = ctypes.WINFUNCTYPE(wt.ULONG,ctypes.c_void_p)(table[2])
        get = ctypes.WINFUNCTYPE(ctypes.c_long,ctypes.c_void_p,ctypes.POINTER(_PropertyKey),ctypes.c_void_p)(table[5])
        try:
            for index in (2, 5):
                key = _PropertyKey(fmt, index)
                value = (ctypes.c_uint64 * 3)()
                if get(store,ctypes.byref(key),ctypes.byref(value)) == 0:
                    try:
                        if value[0] & 0xffff == 31 and value[1]:
                            result[index] = ctypes.wstring_at(value[1])
                    finally:
                        ole.PropVariantClear(ctypes.byref(value))
        finally:
            release(store)
    finally:
        if init in (0,1):
            ole.CoUninitialize()
    return result

def _browser_windows():
    user = ctypes.windll.user32
    found = []
    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def visit(hwnd, unused):
        name = ctypes.create_unicode_buffer(128)
        h = wt.HWND(hwnd)
        if user.IsWindowVisible(h) and user.GetClassNameW(h,name,len(name)) and name.value == 'Chrome_WidgetWin_1':
            title = ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(h,title,len(title))
            found.append((hwnd,title.value))
        return True
    user.EnumWindows(visit,0)
    return found

_STUDENT_TITLE = f"星奕辅导 · StarPlus V{VERSION}"
_TRAY_CLASS = "StarPlusTrayHiddenWindow"
_WINDOW_MARK = "StarPlus.Student." + str(os.getpid())
_user = ctypes.windll.user32
_user.GetPropW.restype = wt.HANDLE
_user.FindWindowW.restype = wt.HWND
_user.GetForegroundWindow.restype = wt.HWND

def _is_student_app(handle, title):
    if title not in (_STUDENT_TITLE, "星奕辅导 · StarPlus V1.0"):
        return False
    model = _app_properties(handle).get(5, "")
    # Regular tabs share the generic browser app ID, even if their title matches.
    return model.startswith(("Chrome.", "MSEdge.", "MicrosoftEdge.")) and ".127.0.0.1_/" in model

def _legacy_students(url):
    """One-time adoption on upgrade, only for a matching --app process."""
    candidates = []
    for handle,title in _browser_windows():
        if not _is_student_app(handle,title):
            continue
        pid = wt.DWORD()
        _user.GetWindowThreadProcessId(wt.HWND(handle),ctypes.byref(pid))
        candidates.append((handle,pid.value))
    if not candidates:
        return []
    # Use the process command line only to disambiguate old app windows.
    # A browser PID alone is never the target of a close request.
    ids = ",".join(str(pid) for _,pid in candidates)
    script = ("Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='msedge.exe'\" | "
              "Where-Object { $_.ProcessId -in @(" + ids + ") -and "
              "($_.CommandLine -split '\"|\\s+') -contains '--app=" + url + "' } | "
              "Select-Object -ExpandProperty ProcessId")
    try:
        ps = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        data = subprocess.run([str(ps),'-NoProfile','-NonInteractive','-Command',script],
                              capture_output=True,timeout=5,creationflags=CREATE_NO_WINDOW)
        matches = {int(x) for x in data.stdout.split() if x.isdigit()}
        return [h for h,pid in candidates if pid in matches]
    except (OSError,subprocess.TimeoutExpired):
        return []

def _activate_student(handle):
    h = wt.HWND(handle)
    if _user.IsIconic(h):
        _user.ShowWindowAsync(h,9)  # SW_RESTORE
    _user.BringWindowToTop(h)
    if not _user.SetForegroundWindow(h):
        _user.FlashWindow(h,True)

class StudentWindows:
    """Only the tray's message loop owns the window list and pending launch."""
    def __init__(self):
        self.windows = []
        self.pending = None
        self.initial = True
        self._icons = {}
        self._icon_pending = {}

    def _set_icons(self, h):
        # Chrome app windows upscale a tiny favicon. Use the matching ICO frames.
        hwnd = wt.HWND(h)
        if _user.GetPropW(hwnd, _WINDOW_MARK) != 1:
            return
        dpi = getattr(_user, 'GetDpiForWindow', lambda _: 96)(hwnd) or 96
        for kind, logical in enumerate((16, 32)):
            size = round(logical * dpi / 96)
            if size not in self._icons:
                load = _user.LoadImageW
                load.restype = wt.HANDLE
                self._icons[size] = load(None, str(ICON_PATH), IMAGE_ICON, size, size, LR_LOADFROMFILE)
            icon = self._icons[size]
            if icon:
                _user.SendMessageTimeoutW(hwnd, 0x0080, kind, wt.LPARAM(icon), 2, 150, None)


    def _track(self,h):
        if _user.SetPropW(wt.HWND(h),_WINDOW_MARK,wt.HANDLE(1)):
            self.windows.append(h)
            self._icon_pending[h] = [time.monotonic()+3, time.monotonic()+0.5]
            log(f'学生端窗口已关联 hwnd={h}')
            return True
        log('无法关联学生端窗口')
        return False

    def _valid(self):
        self.windows = [h for h in self.windows if _user.GetPropW(wt.HWND(h),_WINDOW_MARK)==1]
        return self.windows

    def poll(self):
        for h, times in list(self._icon_pending.items()):
            if time.monotonic() >= times[-1]:
                times.pop()
                if not times:
                    del self._icon_pending[h]
                self._set_icons(h)
        if not self.pending:
            return
        before,deadline = self.pending
        for h,title in _browser_windows():
            if h not in before and _is_student_app(h,title) and self._track(h):
                self.pending = None
                try:
                    import winsound
                    winsound.PlaySound(str(ICON_PATH.with_name('welcome.wav')),
                                       winsound.SND_ASYNC | winsound.SND_FILENAME | winsound.SND_NODEFAULT)
                    log('启动音已提交播放')
                except Exception as exc:
                    log('启动音不可用 ' + type(exc).__name__)
                return
        if time.monotonic() > deadline:
            log('等待学生端独立窗口超时')
            self.pending = None

    def open(self,url):
        if self.initial:
            self.initial = False
            for h in (_legacy_students(url) or _legacy_students(url+"#starplus-start")):
                self._track(h)
        self.poll()
        if self._valid():
            _activate_student(self.windows[0])
            return
        if self.pending:
            return
        before = {h for h,_ in _browser_windows()}
        if _launch_student(url):
            self.pending = (before,time.monotonic()+15)

    def close(self):
        until = time.monotonic()+4
        while self.pending and time.monotonic()<until:
            self.poll()
            if self.pending:
                time.sleep(.05)
        for h in self._valid():
            _user.PostMessageW(wt.HWND(h),0x0010,0,0)  # WM_CLOSE
        until = time.monotonic()+2
        while self._valid() and time.monotonic()<until:
            time.sleep(.04)
        if self.windows:
            log('浏览器仍在等待窗口关闭确认，未强制终止进程')


def _launch_student(url: str) -> bool:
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
                subprocess.Popen([str(browser), f"--app={url}#starplus-start"])
                return True
            except Exception:
                pass
    webbrowser.open(url)
    return False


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
            "# StarPlus 本地桌面运行配置（自动生成，请勿泄露给他人）\n"
            "STARPLUS_ENV=development\n"
            f"STARPLUS_APP_NAME=StarPlus {VERSION}\n"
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
            f"{APP_NAME} 管理后台登录口令\n"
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
        self._lock = threading.RLock()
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
        pending = DATA_ROOT / "pg-bootstrap.pending"
        family = DATA_ROOT / "family-key-import.pending"
        if (PG_DATA_DIR / "PG_VERSION").is_file() and not pending.exists():
            # An existing cluster is never a target for automatic seed replay.
            return
        if not (PG_DATA_DIR / "PG_VERSION").is_file() and PG_DATA_DIR.exists() and any(PG_DATA_DIR.iterdir()):
            raise RuntimeError("pgdata 非空但缺少 PG_VERSION，已保留原目录。请检查备份后恢复。")
        seed_id = "empty"
        if SEED_DUMP.is_file() or family.exists() or (INSTALL_ROOT / "seed/manifest.json").exists():
            from seed_check import verify_seed
            seed_id = verify_seed(INSTALL_ROOT, DATA_ROOT, family.is_file())
        if pending.exists():
            if pending.read_text(encoding="ascii") != seed_id:
                raise RuntimeError("初始化中断，种子与上次不一致。已停止恢复。")
        else:
            pending.write_text(seed_id, encoding="ascii")

        if not (PG_DATA_DIR / "PG_VERSION").is_file():
            res = run_hidden(
                [str(PG_BIN_DIR / "initdb.exe"), "-D", str(PG_DATA_DIR), "-U", "starplus",
                 "--encoding=UTF8", "--locale=C", "--auth=trust"],
                env=self._pg_env(), timeout=120,
            )
            if res.returncode:
                raise RuntimeError("初始化 PostgreSQL 失败，请检查启动日志。")

        self._start_postgres_process()
        connection = ["-h", "127.0.0.1", "-p", str(self.pg_port), "-U", "starplus"]

        def sql(query: str, database: str = "starplus") -> str:
            result = run_hidden(
                [str(PG_BIN_DIR / "psql.exe"), *connection, "-d", database,
                 "-XAt", "-v", "ON_ERROR_STOP=1", "-c", query],
                env=self._pg_env(), timeout=120,
            )
            if result.returncode:
                raise RuntimeError("数据库初始化检查失败，请检查启动日志。")
            return result.stdout.strip()

        if sql("SELECT 1 FROM pg_database WHERE datname='starplus'", "postgres") != "1":
            sql("CREATE DATABASE starplus ENCODING 'UTF8'", "postgres")
        if seed_id != "empty":
            # A successful transaction followed by a crash needs validation, never re-import.
            if sql("SELECT count(*) FROM pg_tables WHERE schemaname='public'") == "0":
                result = run_hidden(
                    [str(PG_BIN_DIR / "pg_restore.exe"), *connection, "-d", "starplus",
                     "--single-transaction", "--exit-on-error", "--no-owner", "--no-privileges",
                     str(SEED_DUMP)],
                    env=self._pg_env(), timeout=900,
                )
                if result.returncode:
                    raise RuntimeError("恢复种子数据库失败，已停止启动。")
            from seed_check import verify_tables
            verify_tables(INSTALL_ROOT, sql)
            for src in SEED_MEDIA_DIR.rglob("*"):
                if src.is_file():
                    dst = MEDIA_DIR / src.relative_to(SEED_MEDIA_DIR)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    if not dst.exists():
                        staged = dst.with_name(dst.name + ".starplus-new")
                        shutil.copy2(src, staged)
                        staged.rename(dst)
                    if not filecmp.cmp(src, dst, shallow=False):
                        raise RuntimeError("媒体文件与种子不一致，已保留原文件并停止初始化。")
        sql("CREATE EXTENSION IF NOT EXISTS vector")

    def _start_postgres_process(self) -> None:
        if self._pg_is_running():
            # pg_ctl status has confirmed the cluster in this application's data directory.
            pid_lines = (PG_DATA_DIR / "postmaster.pid").read_bytes().splitlines()
            if len(pid_lines) < 4 or not pid_lines[3].isdigit() or not 1 <= int(pid_lines[3]) <= 65535:
                raise RuntimeError("无法确认星奕辅导数据库的实际监听端口。")
            self.pg_port = int(pid_lines[3])
            self._pg_acquired = True
            log(f"复用已运行的 PostgreSQL (127.0.0.1:{self.pg_port})")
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
        self._pg_acquired = True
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
        env["STARPLUS_DESKTOP_SINGLE_STUDENT"] = "1"
        env["STARPLUS_APP_VERSION"] = VERSION
        env["STARPLUS_APP_NAME"] = f"StarPlus {VERSION}"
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
            raise RuntimeError("Alembic 迁移失败，已停止启动。请检查日志和数据库备份。")

    def _initialize_catalog(self, api_env: dict[str, str]) -> None:
        pending = DATA_ROOT / "pg-bootstrap.pending"
        if not pending.exists():
            return
        launcher = INSTALL_ROOT / "launcher"
        importer, catalog = launcher / "import_examples.py", launcher / "catalog"
        if (INSTALL_ROOT / "HomeEdition.json").is_file() or importer.is_file() or catalog.exists():
            if not importer.is_file() or not catalog.is_dir():
                raise RuntimeError("公共教学库安装文件不完整，已保留数据和初始化标记。")
            edition = INSTALL_ROOT / "HomeEdition.json"
            if edition.is_file():
                import hashlib
                manifest = json.loads(edition.read_bytes())
                if manifest.get("edition") != "HomeEdition" or not manifest.get("files"):
                    raise RuntimeError("教学库版本信息无效。请从原安装包修复。")
                for name, expected in manifest["files"].items():
                    with (launcher / name).open("rb") as handle:
                        if hashlib.file_digest(handle, "sha256").hexdigest() != expected:
                            raise RuntimeError("教学库校验失败，已保留原有资料。请从原安装包修复。")
            # Allow as much time as restoring a family seed, plus an allowance for
            # slow-disk COPY and readback. This does not change model timeouts.
            size = sum(p.stat().st_size for p in catalog.iterdir() if p.is_file())
            budget = 900 + size // (128 * 1024)
            started = time.monotonic()
            log(f"公共教学库导入与核验开始：{size} 字节，时限 {budget} 秒")
            try:
                result = run_hidden([str(PY_EXE), "-B", str(importer)], cwd=APP_API_DIR,
                                    env=api_env, timeout=budget)
            except subprocess.TimeoutExpired as exc:
                if exc.stdout:
                    log(str(exc.stdout[-500:]))
                raise RuntimeError("公共教学库初始化超时，已保留数据。请检查磁盘空间后重启重试。") from exc
            finally:
                log(f"公共教学库导入与核验耗时 {time.monotonic() - started:.2f} 秒")
            if result.returncode:
                raise RuntimeError("公共教学库初始化或核验失败，已保留数据和初始化标记。请查看启动日志。")
            log(result.stdout.strip())
        pending.unlink()

    def start(self) -> None:
        with self._lock:
            try:
                self._start_locked()
            except Exception:
                self.stop()
                raise

    def _start_locked(self) -> None:
        self.pg_port = pick_port(DEFAULT_PG_PORT)
        self.api_port = pick_port(DEFAULT_API_PORT)
        if PG_DATA_DIR.is_dir() and any(PG_DATA_DIR.iterdir()) and not ENV_FILE.is_file():
            if not (DATA_ROOT / "pg-bootstrap.pending").exists():
                raise RuntimeError("发现已有数据库但缺少原 .env ，请恢复匹配的配置后再启动。")
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        self._init_and_seed_postgres()
        cfg, self.is_first_run = ensure_env_and_admin_code(self.pg_port, self.api_port)
        self.host = cfg.get("STARPLUS_HOST", "127.0.0.1") or "127.0.0.1"
        self._start_postgres_process()

        api_env = self._build_api_env(cfg)
        self._run_migrations(api_env)
        progress = DATA_ROOT / "boot-stage.txt"
        if (INSTALL_ROOT / "HomeEdition.json").is_file() and (DATA_ROOT / "pg-bootstrap.pending").exists():
            api_env["STARPLUS_BOOT_PROGRESS"] = str(progress)
        self._initialize_catalog(api_env)
        api_env.pop("STARPLUS_BOOT_PROGRESS", None)
        marker = DATA_ROOT / "family-key-import.pending"
        if marker.is_file():
            helper = INSTALL_ROOT / "launcher" / "family_keys.py"
            result = run_hidden([str(PY_EXE), str(helper), str(self.pg_port)],
                                cwd=APP_API_DIR, env=api_env, timeout=45)
            if result.returncode != 0:
                raise RuntimeError("家庭模型密钥恢复失败，请检查当前 Windows 账户。")
            marker.unlink()

        # 启动 FastAPI
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(PY_EXE), "-m", "uvicorn",
            "app.main:app",
            "--no-proxy-headers", "--ws-max-size", "2048", "--ws-max-queue", "4", "--host", self.host,
            "--port", str(self.api_port),
        ]
        log(f"启动 FastAPI: {' '.join(cmd)}")
        with API_STDOUT_LOG.open("ab") as stdout_f, API_STDERR_LOG.open("ab") as stderr_f:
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
                    if resp.status == 200 and json.load(resp).get("db_ok") is True:
                        ready = True
                        break
            except Exception:
                pass
            time.sleep(0.5)

        if not ready:
            err_tail = ""
            try:
                err_tail = API_STDERR_LOG.read_text(encoding="utf-8", errors="replace")[-600:]
            except Exception:
                pass
            raise RuntimeError(f"星奕辅导后端启动超时或异常退出。\n\n最近错误日志：\n{err_tail}")

        RUNTIME_STATE_FILE.write_text(
            json.dumps(
                {"api_port": self.api_port, "pg_port": self.pg_port, "host": self.host},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        log(f"{APP_NAME} 启动成功：http://127.0.0.1:{self.api_port}/ (host={self.host})")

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
                if getattr(self, "_pg_acquired", False):
                    self._stop_postgres_process()
                    self._pg_acquired = False
                try:
                    RUNTIME_STATE_FILE.unlink(missing_ok=True)
                except Exception:
                    pass
                log(f"{APP_NAME} 已安全退出。")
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
        return (
            "手机和电脑请连接同一可信家庭 Wi-Fi。\n"
            "在电脑学生端首页点击「手机拍照」，用手机扫描二维码。\n"
            "手机只负责上传，题目和讲解会在电脑端显示。\n\n"
            "如果无法连接，请确认 Windows 防火墙允许本应用使用专用网络。"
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



def _parent_prompt():
    """Windows native password dialog. No password gets saved to Credential Manager."""
    class Info(ctypes.Structure):
        _fields_ = [('cbSize', wt.DWORD), ('hwndParent', wt.HWND),
                    ('pszMessageText', wt.LPCWSTR), ('pszCaptionText', wt.LPCWSTR),
                    ('hbmBanner', wt.HANDLE)]
    info = Info(ctypes.sizeof(Info), None, '请在密码栏输入星奕辅导管理码。', '星奕辅导 · 家长验证', None)
    name = ctypes.create_unicode_buffer('家长', 514)
    password = ctypes.create_unicode_buffer(256)
    save = wt.BOOL(False)
    try:
        rc = ctypes.windll.credui.CredUIPromptForCredentialsW(
            ctypes.byref(info), 'StarPlus.Parent', None, 0, name, len(name),
            password, len(password), ctypes.byref(save), 0x40000 | 0x80 | 0x02 | 0x100000)
        if rc == 1223:
            return None
        if rc:
            raise OSError(rc)
        return password.value.strip()
    finally:
        ctypes.memset(password, 0, ctypes.sizeof(password))

_parent_prompt_lock = threading.Lock()

def _open_parent(service):
    if not _parent_prompt_lock.acquire(False):
        return
    try:
        code = _parent_prompt()
        if code is None:
            return
        expected = parse_env_file(ENV_FILE).get('STARPLUS_ADMIN_TOKEN', '')
        if not expected or not secrets.compare_digest(code.encode(), expected.encode()):
            msgbox(APP_NAME, '管理码不正确，未打开家长后台。', 0x30)
            return
        if service.api_proc is None or service.api_proc.poll() is not None:
            raise RuntimeError('not running')
        import http.client
        connection = http.client.HTTPConnection('127.0.0.1', service.api_port, timeout=5)
        try:
            connection.request('POST','/api/admin/desktop-ticket',body=b'',headers={'X-Admin-Token':code})
            resp = connection.getresponse()
            if resp.status != 200:
                raise RuntimeError('ticket unavailable')
            ticket = json.loads(resp.read())['ticket']
        finally:
            connection.close()
        if not webbrowser.open(service.admin_url+'#parent='+ticket):
            raise RuntimeError('browser unavailable')
    except Exception:
        msgbox(APP_NAME, '无法完成家长验证，请从学生端打开家长后台并输入管理码。', 0x30)
    finally:
        _parent_prompt_lock.release()


class TrayApp:
    def __init__(self, service: StarPlusService) -> None:
        self.service = service
        self.students = StudentWindows()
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
        user32.AppendMenuW(menu, MF_STRING, ID_OPEN_ADMIN, "家长后台（验证管理码）")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, ID_SHOW_LAN, "手机拍照连接说明…")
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
            self.students.open(self.service.student_url)
        elif cmd_id == ID_OPEN_ADMIN:
            threading.Thread(target=_open_parent, args=(self.service,), daemon=True).start()
        elif cmd_id == ID_SHOW_LAN:
            threading.Thread(
                target=lambda: msgbox("手机拍照连接说明", self.service.lan_summary()),
                daemon=True,
            ).start()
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
        if msg == 0x0113 and wparam == 42:  # WM_TIMER
            self.students.poll()
            return 0
        if msg == WM_TRAY:
            if lparam == WM_LBUTTONDBLCLK:
                self.students.open(self.service.student_url)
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
            _user.KillTimer(wt.HWND(hwnd),42)
            self.students.close()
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
        class_name = _TRAY_CLASS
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
            info="星奕辅导已在后台就绪，右键托盘图标可查看手机拍照连接说明或安全退出。",
            title=APP_NAME,
        )
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

        if not self.hwnd:
            self.service.stop()
            raise RuntimeError("无法创建托盘窗口")
        user32.SetTimer(wt.HWND(self.hwnd),42,180,None)
        self.students.open(self.service.student_url)
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))


# ---------------------------------------------------------------------------
# 入口：单实例检查 + 启动 + 首次引导弹窗
# ---------------------------------------------------------------------------


def show_boot_progress(done: threading.Event) -> None:
    """Transient first-install status. A missing desktop must not block bootstrap."""
    user = ctypes.windll.user32
    create = user.CreateWindowExW
    create.restype = wt.HWND
    width, height = 460, 118
    x, y = (user.GetSystemMetrics(0)-width)//2, (user.GetSystemMetrics(1)-height)//2
    hwnd = create(0x80, "STATIC", "星奕辅导 · 首次启动", 0x90C00001, x, y, width, height,
                  None, None, None, None)
    if not hwnd:
        return
    handle = wt.HWND(hwnd)
    stages = {"Reading catalog": "正在读取公共教学库", "knowledge_nodes": "正在建立知识点",
              "textbook_catalog": "正在载入教材目录", "knowledge_textbook_refs": "正在核对章节",
              "exam_points": "正在导入考点", "questions": "正在导入公共题库",
              "question_versions": "正在核对题目版本", "knowledge_edges": "正在建立知识关系",
              "exam_point_knowledge_map": "正在关联知识点", "question_exam_points": "正在核对考点",
              "Catalog verified": "正在启动星奕辅导"}
    msg = wt.MSG()
    previous = ""
    try:
        while not done.is_set():
            try:
                stage = (DATA_ROOT / "boot-stage.txt").read_text("utf8")
            except OSError:
                stage = ""
            label = stages.get(stage, "正在初始化本地数据库")
            if stage.startswith(("COPY ", "VERIFY ")):
                label = "正在加载向量索引" if stage.startswith("COPY ") else "正在校验教学向量"
            if label != previous:
                user.SetWindowTextW(handle, "星奕辅导 · " + label + "，请勿关闭电脑")
                previous = label
            while user.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                user.TranslateMessage(ctypes.byref(msg))
                user.DispatchMessageW(ctypes.byref(msg))
            done.wait(.15)
    finally:
        user.DestroyWindow(handle)


def main() -> int:
    # 单实例互斥锁
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = wt.HANDLE
    mutex = kernel32.CreateMutexW(None, False, "Local\\StarPlus10LauncherMutex")
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        # During cold startup the first launcher will create the student window.
        tray = _user.FindWindowW(_TRAY_CLASS,APP_NAME)
        if tray:
            pid = wt.DWORD()
            _user.GetWindowThreadProcessId(wt.HWND(tray),ctypes.byref(pid))
            _user.AllowSetForegroundWindow(pid.value)
            _user.PostMessageW(wt.HWND(tray),WM_COMMAND,ID_OPEN_STUDENT,0)
        return 0

    service = StarPlusService()
    done = threading.Event()
    if (INSTALL_ROOT / "HomeEdition.json").is_file() and (
        not ENV_FILE.exists() or (DATA_ROOT / "pg-bootstrap.pending").exists()
    ):
        try:
            (DATA_ROOT / "boot-stage.txt").unlink(missing_ok=True)
        except OSError:
            pass
        threading.Thread(target=show_boot_progress,args=(done,),daemon=True).start()
    try:
        try:
            service.start()
        finally:
            done.set()
    except Exception as exc:
        log(f"启动失败: {exc}")
        msgbox(
            f"{APP_NAME} 启动失败",
            f"启动过程中发生错误：\n\n{exc}\n\n详细日志见：{LAUNCHER_LOG}",
            0x10,
        )
        return 1


    # 首次运行弹窗提示家长填 API Key 与局域网信息
    if service.is_first_run:
        lan_note = ""
        if service.host == "0.0.0.0":
            ips = get_lan_ips()
            if ips:
                lan_note = "\n\n同一家庭 Wi-Fi 下，在电脑首页点击「手机拍照」后扫码连接。"
        first_msg = (
            "星奕辅导初始化完成！题库、考点星云、知识星河与错题本已就绪。\n\n"
            "【家长首次配置（仅需 1 次）】\n"
            f"1. 打开管理后台：{service.admin_url}\n"
            f"2. 登录口令已保存至：{ADMIN_CODE_FILE}\n"
            "3. 在「1. 模型与密钥管理」中填入您的大模型 API Key 并保存，即可开始 AI 拍照辅导。"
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
        kernel32.CloseHandle(wt.HANDLE(mutex))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
