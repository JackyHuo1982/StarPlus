"""Run with a disposable HomeEdition's interpreter and test-only profile."""
from pathlib import Path
import hashlib
import json
import socket
import os
import sys
from urllib.request import urlopen

import psycopg

profile = Path(os.environ["STARPLUS_DATA_ROOT"]).resolve()
if not (profile / ".starplus-ci-disposable").is_file() or profile.is_symlink():
    raise SystemExit("Temporary test profile required")
bundle = Path(sys.executable).resolve().parents[2]
sys.path.insert(0,str(bundle/"launcher"))
import starplus_launcher as app

assert app.DATA_ROOT==profile and app.INSTALL_ROOT==bundle
mode = sys.argv[1]
assert mode in ("prepare","upgrade","rollback")
if mode=="prepare":
    assert not (profile/"pgdata").exists()
else:
    assert (profile/"pgdata/PG_VERSION").is_file()
assert (bundle/"HomeEdition.json").exists()==(mode=="upgrade")
with socket.socket() as api, socket.socket() as pg:
    api.bind(("127.0.0.1",0))
    pg.bind(("127.0.0.1",0))
    app.DEFAULT_API_PORT = api.getsockname()[1]
    app.DEFAULT_PG_PORT = pg.getsockname()[1]
service = app.StarPlusService()


def protected(db):
    result = hashlib.sha256()
    for name in [".env","admin_code.local.txt","media/test-learning.txt"]:
        result.update((profile/name).read_bytes())
    for sql in ["SELECT * FROM model_configs ORDER BY role_key",
                "SELECT * FROM speech_config ORDER BY id",
                "SELECT id,source_note FROM questions WHERE source_note='local note'"]:
        result.update(str(db.execute(sql).fetchall()).encode())
    return result.hexdigest()


try:
    service.start()
    with urlopen(service.student_url.rstrip("/")+"/healthz", timeout=20) as response:
        health=json.load(response)
    assert health["db_ok"] and health["schema_ok"] and health["pgvector_enabled"]
    with psycopg.connect(dbname="starplus", user="starplus", host="127.0.0.1", port=service.pg_port) as db:
        assert Path(db.execute("SHOW data_directory").fetchone()[0]).samefile(profile/"pgdata")
        if mode=="prepare":
            (profile/"media/test-learning.txt").write_text("existing media",encoding="utf8")
            db.execute("UPDATE speech_config SET voice='ci-preserve',rate=1.08")
            # Offline sentinels only, no key or external requests.
            db.execute("""UPDATE model_configs SET timeout_sec=79, enabled=false""")
            db.execute("""UPDATE questions SET source_note='local note'
                        WHERE id=(SELECT id FROM questions ORDER BY id LIMIT 1)""")
            (profile/"disposable.sha").write_text(protected(db))
        assert (profile/"disposable.sha").read_text()==protected(db),"Private data changed"
        directory=bundle/"launcher/catalog"
        for table,file in (("questions","bank"),("knowledge_edges","edges"),
                            ("question_exam_points","links"),("knowledge_nodes","nodes"),
                            ("exam_points","points"),("exam_point_knowledge_map","map"),
                            ("knowledge_textbook_refs","textbooks")):
            data=json.loads((directory/file).read_bytes())
            expected=len(data["refs"] if file=="textbooks" else data)
            actual=db.execute("SELECT count(*) FROM "+table).fetchone()[0]
            assert actual==expected,(table,actual,expected)
        assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0]==(
            "20261230_0008" if mode=="upgrade" else "20261224_0007")
        labels=json.loads((directory/"extra").read_bytes()).get("task_types",{})
        for uid, value in db.execute("SELECT id,source_note FROM questions"):
            assert value=="local note" or value==labels.get(str(uid))
        print("Profile, database, application verified",mode)
finally:
    service.stop()
