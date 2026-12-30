"""Locate the selected installation and verify its live local database."""
import json
import os
from pathlib import Path

ANDROID = Path(__file__).resolve().parent


def install_root():
    value = os.environ.get("STARPLUS_INSTALL_ROOT")
    return Path(value) if value else Path(os.environ["ProgramFiles"]) / "StarPlus"


def data_root():
    value = os.environ.get("STARPLUS_DATA_ROOT")
    return Path(value) if value else Path(os.environ["LOCALAPPDATA"]) / "StarPlus"


def active_port(profile, service="pg"):
    state = profile / "runtime_state.json"
    runtime = json.loads(state.read_text("utf-8-sig")) if state.exists() else {}
    port = runtime.get(service + "_port")
    if service == "pg":
        pid = (profile / "pgdata" / "postmaster.pid").read_bytes().splitlines()
        if len(pid) < 4 or not pid[3].isdigit():
            raise RuntimeError("Invalid PostgreSQL process information")
        actual = int(pid[3])
        if port is not None and port != actual:
            raise RuntimeError("Runtime and PostgreSQL port disagree. Restart the selected installation.")
        port = actual
    if type(port) is not int or not 1 <= port <= 65535:
        raise RuntimeError("Missing or invalid runtime port")
    return port


def connect_readonly(profile=None):
    import psycopg
    profile = profile or data_root()
    connection = psycopg.connect(dbname="starplus", user="starplus", host="127.0.0.1",
                                 port=active_port(profile), connect_timeout=5,
                                 options="-c default_transaction_read_only=on")
    try:
        directory = connection.execute("show data_directory").fetchone()[0]
        if Path(directory).resolve() != (profile / "pgdata").resolve():
            raise RuntimeError("Unexpected PostgreSQL data directory")
        connection.rollback()
        return connection
    except Exception:
        connection.close()
        raise
