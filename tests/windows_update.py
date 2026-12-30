"""Compile the real upgrade logic with a disposable LocalAppData substitution."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run(target, compiler):
    build = target / "build"
    app = target / "Programs/StarPlus"
    profile = target / "StarPlus"
    shutil.copytree(ROOT / "windows/bundle", build / "bundle")
    source = (ROOT / "windows/update13.iss").read_text("utf-8-sig")
    assert "{localappdata}" in source and "Uninstallable=no" in source
    assert not any(section in source for section in ("[Registry]", "[Run]", "[Icons]", "[InstallDelete]"))
    assert not any(char in str(target) for char in "'{}")
    template = build / "test.iss"
    template.write_text(source.replace("{localappdata}", str(target)), "utf-8-sig")
    subprocess.run([compiler, "/Q", template], check=True)
    installer, = (build / "Output").glob("*.exe")
    files = re.findall(r'^Source: "bundle\\([^"]+)"',source,re.M)
    assert files and all(".." not in f and not Path(f).is_absolute() for f in files)
    for name in files:
        if name in ("VERSION", "launcher\\seed_check.py"):
            continue
        path = app / name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(subprocess.check_output(["git","show","4e115849f0c34c4b7c82fe0c595f4e70046688cb:windows/bundle/"+Path(name).as_posix()],cwd=ROOT))
    keep = [profile/"pgdata/PG_VERSION", profile/".env", profile/"admin_code.local.txt",
            profile/"media/item", app/"launcher/family_keys.py", app/"runtime/python/pythonw.exe"]
    for path in keep:
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(b"test sentinel")
    def attempt():
        return subprocess.run([installer,"/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART","/SP-",
                               "/DIR="+str(app)],timeout=90).returncode
    marker = profile/"family-key-import.pending"
    marker.touch()
    assert attempt()!=0 and not (app/"VERSION").exists()
    marker.unlink()
    assert attempt()==0
    assert all((app/f).read_bytes()==(build/"bundle"/f).read_bytes() for f in files)
    assert attempt()!=0
    assert all(path.read_bytes()==b"test sentinel" for path in keep)
    print("PASS pending setup refused, 1.0.12 update, repeat refused, profile and runtime retained")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--iscc",type=Path,required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=ROOT.parent,prefix="update-test-") as folder:
        run(Path(folder),args.iscc.resolve())
