"""Check a staged Windows runtime. Validate family transfers in a disposable cluster."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "bundle/launcher"))
import seed_check


def run(command, **kwargs):
    result = subprocess.run(command, capture_output=True, encoding="utf8", errors="replace",
                            timeout=900, **kwargs)
    if result.returncode:
        raise RuntimeError(f"{Path(command[0]).name} failed ({result.returncode}). No release produced.")
    return result.stdout.strip()


def runtime_check(runtime):
    py = runtime / "python/python.exe"
    pg = runtime / "pgsql"
    for item in ("python/pythonw.exe", "pgsql/lib/vector.dll",
                 "pgsql/share/extension/vector--1.0.0.sql",
                 *("pgsql/bin/" + name + ".exe" for name in ("psql", "pg_ctl", "initdb", "pg_restore"))):
        if not (runtime / item).is_file():
            raise RuntimeError(f"Missing runtime component {item}")
    if "16.9" not in run([pg / "bin/postgres.exe", "--version"]).split():
        raise RuntimeError("PostgreSQL 16.9 required")
    if "default_version = '1.0.0'" not in (pg / "share/extension/vector.control").read_text():
        raise RuntimeError("pgvector 1.0.0 required")
    if run([py, "-I", "-B", "--version"]) != "Python 3.13.2":
        raise RuntimeError("Python 3.13.2 required")
    packages = (ROOT / "runtime-inventory.txt").read_text(encoding="utf-8-sig").splitlines()
    versions = run([py, "-I", "-B", "-c",
                    "import importlib.metadata as m,sys; "
                    "print(*[k+'=='+m.version(k) for k in sys.argv[1:]],sep=chr(10))",
                    *[p.split("==")[0] for p in packages]])
    missing = set(packages) - set(versions.splitlines())
    if missing:
        raise RuntimeError(f"Runtime mismatch: {sorted(missing)}")
    print(f"PASS runtime, {len(packages)} package versions")


def audit_seed(bundle, profile, runtime, record):
    manifest = bundle / "seed/manifest.json"
    if not record:
        seed_check.verify_seed(bundle, profile, True)
    elif manifest.exists():
        raise RuntimeError("Refusing to replace existing manifest")
    if any(p.name not in {".env","admin_code.local.txt","family-key-import.pending","media"}
           for p in profile.iterdir()):
        raise RuntimeError("Unexpected family profile files")
    for folder in (bundle / "seed", profile):
        if any(p.is_symlink() or p.is_junction() for p in folder.rglob("*")):
            raise RuntimeError("Unexpected link in staging")
    files = seed_check.files(bundle, profile, True)
    media = seed_check.media_files(profile / "media")
    if any(k in files["media"] and files["media"][k] != v for k, v in media.items()):
        raise RuntimeError("Conflicting media")
    env = {k:v for k,v in os.environ.items() if not k.startswith(("PG","STARPLUS_","PYTHON"))}
    env.update(PGCLIENTENCODING="UTF8", STARPLUS_ENV_FILE=str(profile / ".env"),
               PYTHONDONTWRITEBYTECODE="1")
    pg = runtime / "pgsql/bin"
    with tempfile.TemporaryDirectory(prefix="starplus-restore-") as tmp:
        cluster = Path(tmp) / "pgdata"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = str(sock.getsockname()[1])
        conn = ["-h", "127.0.0.1", "-p", port, "-U", "starplus"]
        ctl = [pg / "pg_ctl.exe", "-D", cluster, "-w"]
        run([pg / "initdb.exe", "-D", cluster, "--locale=C", "--encoding=UTF8",
             "-U", "starplus", "--auth=trust"], env=env)
        # postgres inherits pg_ctl's pipe handles on Windows unless explicitly detached.
        subprocess.run([*ctl, "-l", Path(tmp)/"pg.log", "-o", f"-h 127.0.0.1 -p {port}", "start"],
                       env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True, timeout=90, close_fds=True)
        try:
            def query(sql, database="starplus"):
                return run([pg/"psql.exe", *conn, "-XAt", "-v", "ON_ERROR_STOP=1",
                            "-d", database, "-c", sql], env=env)
            query("CREATE DATABASE starplus", "postgres")
            run([pg/"pg_restore.exe", *conn, "-d", "starplus", "--no-owner", "--no-privileges",
                 "--single-transaction", "--exit-on-error", bundle/"seed/starplus_seed.dump"], env=env)
            counts = seed_check.inspect_tables(query, True)
            assets = json.loads(query("""SELECT coalesce(json_object_agg(object_key,sha256_hash),'{}')
                FROM media_assets WHERE deleted_at IS NULL AND expires_at > NOW()"""))
            available = {**files["media"], **media}
            if any(available.get(k) != v for k, v in assets.items()):
                raise RuntimeError("Missing or mismatched active media")
            run([runtime / "python/python.exe", "-B", bundle/"launcher/family_keys.py", port], env=env)
        finally:
            run([*ctl, "-m", "fast", "stop"], env=env)
    result = {"files": files, "profile_media": media, "counts": counts}
    if record:
        with manifest.open("x", encoding="utf8") as output:
            json.dump(result, output, sort_keys=True)
    elif result != json.loads(manifest.read_text(encoding="utf8")):
        raise RuntimeError("Seed mismatch")
    print("PASS isolated family seed, media and Windows account binding")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--record-seed", action="store_true")
    args = parser.parse_args()
    bundle = args.bundle.resolve()
    runtime = (args.runtime or bundle / "runtime").resolve()
    version = (ROOT / "bundle/VERSION").read_text().strip()
    if (bundle / "VERSION").read_text().strip() != version:
        raise RuntimeError("Wrong bundle version")
    for page in ("index.html", "admin.html"):
        if "StarPlus V"+version not in (bundle / "app/apps/web"/page).read_text(encoding="utf8"):
            raise RuntimeError(f"Outdated {page}")
    runtime_check(runtime)
    if args.profile:
        audit_seed(bundle, args.profile.resolve(), runtime, args.record_seed)
    elif args.record_seed or (bundle/"seed").exists() or (bundle/"launcher/family_keys.py").exists():
        raise RuntimeError("Family staging requires --profile")


if __name__ == "__main__":
    main()
