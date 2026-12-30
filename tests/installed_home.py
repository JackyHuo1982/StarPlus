"""Run with a disposable installation's embedded interpreter. Never use its live profile."""
from pathlib import Path
import json
import psycopg
import os
import socket
import sys
import tempfile
import subprocess
from urllib.request import urlopen


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]


bundle=Path(sys.executable).resolve().parents[2]
if not (bundle/"launcher/catalog/NOTICE.txt").is_file():
    raise SystemExit("HomeEdition installer required")
assert (bundle/"LICENSE.txt").read_text()==(Path(__file__).resolve().parents[1]/"LICENSE").read_text()
with tempfile.TemporaryDirectory(prefix="starplus-test-", dir=os.environ["LOCALAPPDATA"]) as folder:
    # An elevated CI runner may own the temporary directory via Administrators.
    # PostgreSQL drops the admin group. Grant only this test account access.
    if os.environ.get("GITHUB_ACTIONS")=="true":
        account=subprocess.check_output(["whoami"],text=True).strip()
        subprocess.run(["icacls",folder,"/grant",account+":(OI)(CI)F"],check=True)
    profile=Path(folder)/"isolated"
    os.environ["STARPLUS_DATA_ROOT"]=str(profile)
    sys.path.insert(0,str(bundle/"launcher"))
    import starplus_launcher as launcher
    assert launcher.INSTALL_ROOT==bundle and launcher.DATA_ROOT==profile
    launcher.DEFAULT_PG_PORT=port()
    launcher.DEFAULT_API_PORT=port()
    original_run=launcher.run_hidden

    def diagnostic_run(cmd, **options):
        result=original_run(cmd, **options)
        if result.returncode and Path(cmd[0]).name.lower()=="initdb.exe":
            print("initdb exit", hex(result.returncode & 0xffffffff))
            print(result.stdout[-1200:], result.stderr[-1200:])
        return result

    launcher.run_hidden=diagnostic_run
    service=launcher.StarPlusService()
    for run in range(2):
        try:
            service.start()
            assert service.host=="127.0.0.1"
            with urlopen(f"http://127.0.0.1:{service.api_port}/healthz",timeout=15) as res:
                health=json.load(res)
            assert health["db_ok"] and health["pgvector_enabled"] and health["app_version"]=="1.1.0"
            baseline=json.loads((Path(__file__).resolve().parents[1]/"data/manifest.json").read_bytes())["counts"]
            assert health["schema_ok"] and health["question_count"]==baseline["bank"] and health["exam_point_count"]==baseline["points"]
            with psycopg.connect(dbname="starplus",user="starplus",host="127.0.0.1",port=service.pg_port) as db:
                assert Path(db.execute("SHOW data_directory").fetchone()[0]).samefile(profile/"pgdata")
                assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0]=="20261230_0008"
            assert not (profile/"pg-bootstrap.pending").exists()
            print("HomeEdition installed package verified",run+1)
        finally:
            service.stop()
