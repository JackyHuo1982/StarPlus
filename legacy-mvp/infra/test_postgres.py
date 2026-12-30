"""Run a Python test with an isolated local PostgreSQL cluster and empty app data."""
import argparse
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bin", type=Path, required=True, help="PostgreSQL bin directory (pgvector installed)")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    bindir = args.bin.resolve()
    with tempfile.TemporaryDirectory(prefix="starplus_pg_") as tmp:
        home = Path(tmp)
        password = secrets.token_urlsafe(24)
        (home / "auth").write_text(password, encoding="ascii")
        pgdata = home / "pg"
        subprocess.run([bindir / "initdb", "-D", pgdata, "--no-locale", "-E", "UTF8",
                        "-U", "starplus", "-A", "scram-sha-256", "--pwfile", home / "auth"],
                       check=True, stdout=subprocess.DEVNULL)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        cmd = [bindir / "pg_ctl", "-D", pgdata, "-w"]
        subprocess.run(cmd + ["-o", f"-h 127.0.0.1 -p {port}", "-l", home / "pg.log", "start"], check=True)
        try:
            url = f"postgresql://starplus_app:{password}@127.0.0.1:{port}/postgres"
            env = dict(os.environ, STARPLUS_DATABASE_URL=url, STARPLUS_DATA=str(home / "app"),
                       HAYSTACK_TELEMETRY_ENABLED="false", STARPLUS_TEST_POSTGRES="1")
            env.pop("STARPLUS_DATABASE_PASSWORD_FILE", None)
            import psycopg
            with psycopg.connect(url, user="starplus", autocommit=True) as c:
                c.execute(psycopg.sql.SQL("CREATE ROLE starplus_app LOGIN PASSWORD {}").format(password))
                c.execute("CREATE DATABASE restored")
                for database in ("postgres", "restored"):
                    with psycopg.connect(url, user="starplus", dbname=database) as admin:
                        admin.execute("CREATE EXTENSION vector")
                        admin.execute("GRANT USAGE, CREATE ON SCHEMA public TO starplus_app")
                print(c.execute("SELECT version(), extversion FROM pg_extension WHERE extname='vector'").fetchone())
            command = args.command or ["test_storage.py"]
            status = subprocess.run([sys.executable] + command, cwd=Path(__file__).resolve().parents[1],
                                    env=env).returncode
            if not status and not args.command:
                from ops import DUMP, RESTORE
                auth = dict(os.environ, PGPASSWORD=password, PGUSER="starplus", PGHOST="127.0.0.1",
                            PGPORT=str(port))
                archive = home / "public.dump"
                subprocess.run([bindir / DUMP[0], *DUMP[1:], "-d", "postgres", "-f", archive],
                               check=True, env=auth)
                subprocess.run([bindir / RESTORE[0], *RESTORE[1:], "-d", "restored", archive],
                               check=True, env=auth)
                with psycopg.connect(url) as source, psycopg.connect(url, dbname="restored") as restored:
                    for table in ("points", "questions", "retrieval_state", "haystack_questions_vec",
                                  "haystack_exam_points_vec"):
                        sql = f"SELECT count(*) FROM {table}"
                        assert source.execute(sql).fetchone() == restored.execute(sql).fetchone()
                print("PostgreSQL backup/restore OK")
            return status
        finally:
            subprocess.run(cmd + ["-m", "fast", "stop"], check=True)


if __name__ == "__main__":
    sys.exit(main())
