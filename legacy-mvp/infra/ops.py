"""Cross-platform binary backup and fresh-project restore for Compose."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DUMP = ["pg_dump", "--format=custom", "--no-privileges"]
RESTORE = ["pg_restore", "--single-transaction", "--schema=public", "--no-owner",
           "--no-privileges", "--role=starplus_app"]
EXEC = ["exec", "-T", "postgres"]
APP = ["run", "--rm", "-T", "--no-deps", "api", "python", "-c"]
ARCHIVE = """import tarfile,sys,os
with tarfile.open(fileobj=sys.stdout.buffer,mode='w|gz') as t:
    t.add(os.environ['STARPLUS_DATA'],arcname='.')
"""
EXTRACT = """import tarfile,sys,os,pathlib
root=pathlib.Path(os.environ['STARPLUS_DATA'])
if list(root.iterdir()):
    raise RuntimeError('Restore requires an empty volume')
with tarfile.open(fileobj=sys.stdin.buffer,mode='r|gz') as t:
    t.extractall(root, filter='data')
for name in ('admin.key','tag-editor.key','vault.key'):
    if (root/name).exists():
        (root/name).chmod(0o600)
"""


def checksums(path):
    result = {}
    for name in ("public.dump", "files.tar.gz"):
        with (path / name).open("rb") as data:
            result[name] = hashlib.file_digest(data, "sha256").hexdigest()
    return result


def run(args):
    project, path = args.project, args.path.resolve()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project):
        raise SystemExit("Compose 项目名无效。")

    def compose(cmd, **kwargs):
        return subprocess.run(["docker", "compose", "-p", project, *cmd],
                              cwd=ROOT, check=True, **kwargs)

    if args.action == "backup":
        # The operator stops writers, but postgres stays up. No automatic disruption.
        if compose(["ps", "-q", "api"], capture_output=True).stdout.strip():
            raise SystemExit("请在维护窗口执行 docker compose stop nginx api，数据库保持运行。")
        path.mkdir(parents=True, exist_ok=False, mode=0o700)
        with (path / "public.dump").open("xb") as out:
            compose([*EXEC, *DUMP, "-U", "postgres", "-d", "starplus"], stdout=out)
        with (path / "files.tar.gz").open("xb") as out:
            compose([*APP, ARCHIVE], stdout=out)
        (path / "checksums.json").write_text(json.dumps(checksums(path)), encoding="ascii")
    else:
        if project == "starplus":
            raise SystemExit("请使用 --project 指定全新恢复项目，禁止覆盖默认实例。")
        if json.loads((path / "checksums.json").read_text("ascii")) != checksums(path):
            raise SystemExit("校验失败，恢复已取消。")
        if compose(["ps", "-aq"], capture_output=True).stdout.strip():
            raise SystemExit("恢复项目已有容器，请使用新名称。")
        volumes = subprocess.run(["docker", "volume", "ls", "-q", "--filter",
                                  f"label=com.docker.compose.project={project}"],
                                 check=True, capture_output=True)
        if volumes.stdout.strip():
            raise SystemExit("恢复项目已有数据卷，请使用新名称。")
        compose(["build", "api"])
        compose(["up", "-d", "--wait", "postgres"])
        with (path / "public.dump").open("rb") as data:
            compose([*EXEC, *RESTORE, "-U", "postgres", "-d", "starplus"], stdin=data)
        with (path / "files.tar.gz").open("rb") as data:
            compose([*APP, EXTRACT], stdin=data)
    print(f"{args.action} OK ({project})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["backup", "restore"])
    parser.add_argument("path", type=Path)
    parser.add_argument("--project", default="starplus")
    run(parser.parse_args())
