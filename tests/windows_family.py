"""Disposable Windows-only family transfer using synthetic credentials; no production DB."""
import argparse
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile

from windows_pg import free_port

ROOT = Path(__file__).resolve().parents[1] / "windows"

SYNTHETIC = """
import os
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from app.db.models import (KnowledgeNode, KnowledgeEdge, ExamPoint, ExamPointKnowledgeMap,
                           Question, QuestionExamPoint, ModelConfig)
from app.core.security import SecretCipher

with Session(create_engine(os.environ["STARPLUS_DATABASE_SYNC_URL"])) as session:
    args = dict(subject="math", grade_level="primary")
    a, b = (KnowledgeNode(code=s, name=s, **args) for s in ("a","b"))
    ep = ExamPoint(code="ep", name="ep", **args)
    q = Question(stem_md="1+1", stem_plain="1+1", answer_md="2", solution_md="2",
                 question_type="calc", difficulty=1, **args)
    session.add_all([a,b,ep,q])
    session.flush()
    session.add_all([KnowledgeEdge(source_id=a.id,target_id=b.id),
                     ExamPointKnowledgeMap(exam_point_id=ep.id, knowledge_id=a.id),
                     QuestionExamPoint(question_id=q.id, exam_point_id=ep.id)])
    session.execute(text("CREATE TABLE haystack_exam_points_vec(id uuid PRIMARY KEY, embedding vector(768))"))
    for table, row in (("haystack_questions_vec",q),("haystack_exam_points_vec",ep)):
        session.execute(text("INSERT INTO "+table+" (id,embedding) VALUES (:id, array_fill(1.0::real, ARRAY[768])::vector)"), {"id":row.id})
    cipher = SecretCipher(prefer_dpapi=False)
    for role in ("vision","coach","diagram","embedding"):
        session.add(ModelConfig(role_key=role,model_name="dummy",api_key_encrypted=cipher.encrypt("synthetic")))
    session.execute(text("UPDATE speech_config SET api_key_encrypted=:key"), {"key":cipher.encrypt("dummy")})
    session.commit()
"""


def test(root, runtime, iscc):
    bundle = root / "bundle"
    profile = root / "profile13"
    if (ROOT / "bundle/seed").exists() or (ROOT / "bundle/runtime").exists():
        raise RuntimeError("Requires a clean checkout")
    shutil.copytree(ROOT / "bundle", bundle)
    shutil.copytree(ROOT / "family-overlay", bundle, dirs_exist_ok=True)
    shutil.copy2(ROOT / "mobile.iss", root)
    os.environ["STARPLUS_DATA_ROOT"] = str(root / "temporary-cluster")
    sys.path.insert(0, str(bundle / "launcher"))
    import starplus_launcher as launch
    launch.PG_BIN_DIR = runtime / "pgsql/bin"
    launch.PY_EXE = runtime / "python/python.exe"
    launch.INSTALL_PREFS_FILE = root / "unused"
    assert launch.DATA_ROOT == root / "temporary-cluster"
    service = launch.StarPlusService()
    service.pg_port = free_port()
    try:
        cfg, _ = launch.ensure_env_and_admin_code(service.pg_port, free_port())
        service._init_and_seed_postgres()
        api_env = service._build_api_env(cfg)
        service._run_migrations(api_env)
        subprocess.run([launch.PY_EXE, "-B", "-"], input=SYNTHETIC, text=True, check=True,
                       cwd=launch.APP_API_DIR, env=api_env)
        (bundle / "seed").mkdir()
        subprocess.run([launch.PG_BIN_DIR / "pg_dump.exe", "-h", "127.0.0.1",
                        "-p", str(service.pg_port), "-U", "starplus", "-Fc",
                        "-f", launch.SEED_DUMP, "starplus"], check=True)
    finally:
        service.stop()
    profile.mkdir()
    for item in (launch.ENV_FILE, launch.ADMIN_CODE_FILE):
        shutil.copy2(item, profile)
    (profile / "family-key-import.pending").write_text("1")
    cmd = [sys.executable, "-B", ROOT / "prepare.py", "--bundle", bundle,
           "--runtime", runtime, "--profile", profile]
    subprocess.run([*cmd, "--record-seed"], check=True)
    subprocess.run(cmd, check=True)
    if iscc:
        shutil.copytree(runtime, bundle / "runtime", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        subprocess.run([iscc, "/Q", root / "mobile.iss"], check=True, cwd=root,
                       env=dict(os.environ, SP_BUILD_PASSWORD=secrets.token_hex(32)))
        assert list((root / "Output").glob("StarPlus-Family-*-x64.exe"))
        print("PASS synthetic encrypted family installer compile")
    # Recreate a new Windows account's first launch in a second, independent directory.
    for key in ("DATA_ROOT", "PG_DATA_DIR", "LOGS_DIR", "MEDIA_DIR", "ENV_FILE", "ADMIN_CODE_FILE",
                "LAUNCHER_LOG", "PG_LOG", "API_STDOUT_LOG", "API_STDERR_LOG", "RUNTIME_STATE_FILE"):
        setattr(launch, key, profile / getattr(launch, key).relative_to(root / "temporary-cluster"))
    launch.DEFAULT_PG_PORT = free_port()
    launch.DEFAULT_API_PORT = free_port()
    service = launch.StarPlusService()
    try:
        service.start()
        assert not (profile / "family-key-import.pending").exists()
        assert not (profile / "pg-bootstrap.pending").exists()
        check = subprocess.check_output([launch.PG_BIN_DIR / "psql.exe", "-XAt", "-h", "127.0.0.1",
            "-p", str(service.pg_port), "-U", "starplus", "-d", "starplus", "-c",
            "SELECT count(*) FROM (SELECT api_key_encrypted FROM model_configs UNION ALL "
            "SELECT api_key_encrypted FROM speech_config) a WHERE api_key_encrypted LIKE 'dpapi:v1:%'"])
        assert check.strip() == b"5"
        print("PASS synthetic seed launch, four model slots and speech rebound")
    finally:
        service.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--iscc", type=Path)
    opts = parser.parse_args()
    for name in list(os.environ):
        if name.startswith(("STARPLUS_", "PG")):
            del os.environ[name]
    os.environ.update(PYTHONDONTWRITEBYTECODE="1", STARPLUS_MOCK_MODE="true")
    with tempfile.TemporaryDirectory(prefix="sp-test-", dir=ROOT.parent.parent) as tmp:
        test(Path(tmp), opts.runtime.resolve(), opts.iscc.resolve() if opts.iscc else None)
