"""Exercise the Windows importer against throwaway local SQLite and pgvector."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def exercise(tmp):
    import psycopg
    from live_photos import sandbox_database
    from migrate_desktop import MigrationError, migrate, backend, store
    from vault import transform
    import server
    source = Path(tmp) / "starplus.db"
    with store.db(True) as c:
        for role in ("vision","coach","diagram","embedding"):
            config = json.dumps(dict(name=role, model=role, url="http://127.0.0.1:1/v1"))
            mid = c.execute("INSERT INTO models(config,sealed) VALUES (?,?)",
                            (config, transform(b"dummy", True))).lastrowid
            c.execute("UPDATE settings SET model_id=? WHERE kind=?", (mid,role))
        c.execute("INSERT INTO prompts(id,kind,body) VALUES (99,'vision','retired')")
        c.execute("DELETE FROM prompts WHERE id=99")
        c.execute("UPDATE settings SET draft='custom' WHERE kind='vision'")
        c.execute("INSERT INTO sp_accounts VALUES ('a','student','dummy',9,1,1)")
        c.execute("INSERT INTO sp_sessions VALUES ('session','a',100)")
        c.execute("INSERT INTO sp_illustrations VALUES ('photo',1)")
        c.execute("INSERT INTO sp_photo_index VALUES ('photo','fp')")
        c.execute("INSERT INTO sp_book VALUES ('a','q','数学',9,'','','check','2026-12-31',1)")
        c.execute("UPDATE question_exam_points SET confidence=0.85")
        # Recreate the historical import format in this fresh temporary fixture.
        # New PG-era objects were never part of the desktop migration source.
        assert source.parent==Path(tmp) and store.DATA==Path(tmp)
        for table in ("catalog_preprocessing","catalog_tag_reviews","sp_prompt_changes",
                      "step_feedback_logs","step_explanations","sp_step_requests"):
            assert not c.execute(f"SELECT * FROM {table} LIMIT 1").fetchone()
            c.execute(f"DROP TABLE {table}")
    before = source.read_bytes()
    with sandbox_database() as url:
        # Match the desktop service account's privileges and password-file path.
        password = secrets.token_hex(24)
        password_file = Path(tmp) / "test.password"
        password_file.write_text(password, encoding="ascii")
        with psycopg.connect(url) as admin:
            admin.execute(psycopg.sql.SQL("CREATE ROLE starplus_app LOGIN PASSWORD {}").format(password))
            admin.execute("GRANT USAGE,CREATE ON SCHEMA public TO starplus_app")
            local_url = f"postgresql://starplus_app@127.0.0.1:{admin.info.port}/postgres"
        with patch.dict(os.environ,STARPLUS_DATABASE_URL=local_url,
                        STARPLUS_DATABASE_PASSWORD_FILE=str(password_file)):
            subprocess.run([sys.executable, "-c", "import server"], cwd=ROOT, check=True)
            try:
                migrate(source, "unexpected", apply=True)
                raise AssertionError("wrong database")
            except MigrationError:
                pass
            result = migrate(source,"postgres")
            assert result["mode"]=="dry-run" and result["tables"]["models"]==4
            with store.db() as c:
                assert not c.execute("SELECT * FROM models").fetchone()
            print(migrate(source,"postgres",apply=True))
            print(migrate(source,"postgres",verify_only=True))
            try:
                migrate(source, "postgres", apply=True)
                raise AssertionError("overwrote existing data")
            except MigrationError:
                pass
            with store.db(True) as c:
                assert c.execute("INSERT INTO prompts(kind,body) VALUES ('vision','manual')").lastrowid == 100
                assert c.execute("SELECT draft FROM settings WHERE kind='vision'").fetchone()[0]=="custom"
                assert c.execute("SELECT ai_diagnosis FROM user_mistakes").fetchone()[0]=={"summary":"check"}
                assert store.model(c,4).key=="dummy"
            try:
                with store.db(True) as c:
                    c.execute("UPDATE points SET live=NULL WHERE code='M701'")
                raise AssertionError("trigger not preserved")
            except backend.IntegrityError:
                pass
            backend.shutdown()
    assert source.read_bytes() == before
    print("Windows to PostgreSQL migration PASS")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for name in list(os.environ):
            if name.startswith("STARPLUS_") or name == "REDIS_URL":
                del os.environ[name]
        os.environ["STARPLUS_TEST_SQLITE"]="1"
        os.environ["STARPLUS_DATA"]=tmp
        exercise(tmp)
