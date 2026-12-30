"""Windows integration. Only uses an isolated, automatically removed data directory."""
import argparse
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import urllib.request


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def run(runtime, data):
    bundle = Path(__file__).resolve().parents[1] / "windows/bundle"
    if (bundle / "seed").exists():
        raise RuntimeError("Requires clean checkout without seed")
    sys.path.insert(0, str(bundle / "launcher"))
    for key in list(os.environ):
        if key.startswith(("PG", "STARPLUS_")):
            del os.environ[key]
    os.environ.update(STARPLUS_DATA_ROOT=str(data), STARPLUS_MOCK_MODE="true", PYTHONDONTWRITEBYTECODE="1")
    import starplus_launcher as launch
    launch.PG_BIN_DIR = runtime / "pgsql/bin"
    launch.PY_EXE = runtime / "python/python.exe"
    launch.DEFAULT_PG_PORT = free_port()
    launch.DEFAULT_API_PORT = free_port()
    launch.INSTALL_PREFS_FILE = data / "prefs.json"
    assert launch.DATA_ROOT == data
    service = launch.StarPlusService()
    try:
        service.start()
        assert service.host == "127.0.0.1"
        actual_port = service.pg_port
        service.pg_port = free_port()
        service._start_postgres_process()
        assert actual_port == service.pg_port
        url = f"http://127.0.0.1:{service.api_port}"
        with urllib.request.urlopen(url + "/healthz", timeout=10) as response:
            health = json.load(response)
        assert all(health[k] for k in ("db_ok", "connection_ok", "schema_ok", "business_ok",
                                       "pgvector_enabled", "clean_empty_db", "mock_mode")), health
        assert health["app_version"] == launch.VERSION
        print("PASS cold start, database port reuse, clean health", flush=True)
        if Path(__file__).with_name("windows_api.py").is_file():
            import windows_api
            windows_api.run(url, data, service.pg_port)
        private_files = [launch.ENV_FILE, launch.ADMIN_CODE_FILE]
        before = [p.read_bytes() for p in private_files]
        service.stop()
        service.start()
        assert before == [p.read_bytes() for p in private_files]
        print("PASS restart and unchanged settings", flush=True)
    except Exception:
        for log in (launch.LAUNCHER_LOG, launch.PG_LOG):
            if log.exists():
                print(log.read_text(encoding="utf8", errors="replace")[-1200:])
        raise
    finally:
        service.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="starplus-test-") as temp:
        run(args.runtime.resolve(), Path(temp))
