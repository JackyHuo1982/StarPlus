"""Stage only tracked app files and a pinned, separately supplied Windows runtime."""
import argparse
import hashlib
import json
import zipfile
from pathlib import Path
import shutil
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
lock = Path(__file__).with_name("runtime.sha256")


def fingerprint(tree):
    digest = hashlib.sha256()
    for f in sorted(tree.rglob("*"), key=lambda p: p.as_posix()):
        if f.is_symlink() or getattr(f, "is_junction", lambda: False)():
            raise ValueError("Linked runtime path")
        if f.is_dir():
            continue
        name = f.relative_to(tree)
        if name.parts[0] not in ("pgsql", "python") or f.name in (".env","admin_code.local.txt","family.bin") or f.suffix in (".dump",".spx",".key"):
            raise ValueError(f"Unexpected runtime input {name}")
        digest.update(name.as_posix().encode() + b"\0")
        with f.open("rb") as fh:
            digest.update(hashlib.file_digest(fh, "sha256").digest())
    return digest.hexdigest()


def stage(runtime, target):
    if target.is_relative_to(root) or target.is_relative_to(runtime):
        raise ValueError("Use a new directory outside the repository and runtime")
    target.mkdir()
    bundle = target / "bundle"
    files = subprocess.check_output(["git","ls-files","-z","windows/bundle"], cwd=root)
    for name in files.decode().strip("\0").split("\0"):
        rel = Path(name).relative_to("windows/bundle")
        if rel.parts[0] not in ("app","assets","launcher","VERSION","install_prefs.json","README_INSTALL.txt"):
            raise ValueError(name)
        dest = bundle / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((root / name).read_bytes())
    (bundle/"install_prefs.json").write_bytes(b'{"allow_lan":false}\n')
    (bundle/"README_INSTALL.txt").write_bytes("全新空库安装。管理码位于 %LOCALAPPDATA%\\StarPlus\\admin_code.local.txt。请由家长在后台配置服务。\n".encode())
    shutil.copyfile(root/"LICENSE", bundle/"LICENSE.txt")
    shutil.copytree(runtime, bundle/"runtime", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    if fingerprint(bundle/"runtime") != lock.read_text().strip():
        raise ValueError("Runtime fingerprint differs from reviewed version")
    subprocess.run([sys.executable,"-B",root/"windows/prepare.py","--bundle",bundle],check=True)
    shutil.copyfile(root/"packaging/clean.iss",target/"clean.iss")
    print("PASS staged clean Windows bundle")


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def edition(bundle):
    directory = bundle / "launcher"
    files = [directory/"import_examples.py", *(directory/"catalog").iterdir()]
    release = json.loads((root/"release/edition.json").read_bytes())
    info = {"edition":"HomeEdition", "release":release["catalog"],
            "files":{f.relative_to(directory).as_posix():sha(f) for f in sorted(files)}}
    (bundle/"HomeEdition.json").write_bytes(json.dumps(info,sort_keys=True).encode())


def patch(previous, target):
    """Ship only changed program/data files. Never embed old unreviewed files."""
    bundle = target / "bundle"
    if (previous/"HomeEdition.json").exists() or not (previous/"launcher/catalog/qv").is_file():
        raise ValueError("Expected a clean catalog.3 stage")
    hashes = {}
    with zipfile.ZipFile(target/"update.zip","w") as archive:
        for path in sorted(f for f in bundle.rglob("*") if f.is_file()):
            rel = path.relative_to(bundle)
            if rel.parts[0]=="runtime":
                continue
            src = previous/rel
            old = sha(src) if src.is_file() else None
            new = sha(path)
            name = rel.as_posix()
            hashes[name] = [old,new]
            if old!=new:
                if name == "launcher/catalog/qv" and old and path.stat().st_size==src.stat().st_size:
                    # Preserve unchanged rows byte for byte on the target computer.
                    rows = []
                    with src.open("rb") as f, path.open("rb") as g:
                        while chunk := g.read(3108):
                            if chunk != f.read(3108):
                                rows.append([g.tell()-len(chunk),chunk.hex()])
                    archive.writestr(name+".rows", json.dumps(rows))
                else:
                    archive.write(path,name)
        archive.writestr("hashes.json", json.dumps(hashes,sort_keys=True))
    shutil.copyfile(root/"packaging/home_update.py",target/"home_update.py")
    recipe = (root/"packaging/home_update.iss").read_text("utf-8-sig")
    recipe = recipe.replace("#PYTHON_SHA#",sha(bundle/"runtime/python/python.exe"))
    (target/"update.iss").write_bytes(recipe.encode("utf-8-sig"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("runtime",type=Path)
    parser.add_argument("target",type=Path)
    parser.add_argument("--home",action="store_true")
    parser.add_argument("--previous",type=Path,help="Optional catalog.3 staged bundle for upgrade")
    args = parser.parse_args()
    stage(args.runtime.resolve(),args.target.resolve())
    if args.home:
        launcher = args.target / "bundle/launcher"
        subprocess.run([sys.executable,"-B",root/"packaging/catalog.py",launcher/"catalog","--desktop"],check=True)
        shutil.copyfile(root/"packaging/import_examples.py",launcher/"import_examples.py")
        (args.target/"bundle/README_INSTALL.txt").write_bytes(
            "星奕辅导 Windows 家庭版。首次安装含公共教学库，不含个人数据。请家长在后台配置模型。".encode())
        iss = args.target / "clean.iss"
        recipe = iss.read_text("utf-8-sig").replace("StarPlus-Clean-{#ReleaseVersion}-x64",
            "StarPlus-V1.1.0-HomeEdition-Installer-x64").replace("空库安装包","Windows 家庭版安装包")
        iss.write_text(recipe,encoding="utf-8-sig")

        edition(args.target/"bundle")
        if args.previous:
            patch(args.previous,args.target)
