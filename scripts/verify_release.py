"""Inspect release files without executing downloaded code. Requires Python 3.11+."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaging"))
import catalog

REPO = "JackyHuo1982/StarPlus-V1.1.0-HomeEdition-Installer"
V = (ROOT / "VERSION").read_text().strip()
APK = f"StarPlus-V{V}-HomeEdition-Android.apk"
EXE = f"StarPlus-V{V}-HomeEdition-Installer-x64.exe"
SUMS = "HomeEdition-SHA256SUMS.txt"


def gh(*args):
    return subprocess.check_output(["gh", *args], cwd=ROOT).decode().strip()


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source,"sha256").hexdigest()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--local",type=Path)
    parser.add_argument("--tag")
    parser.add_argument("--offline",action="store_true")
    args=parser.parse_args()
    if not __debug__:
        raise RuntimeError("Validation requires enabled assertions")
    with TemporaryDirectory() as t:
        tmp=Path(t)
        folder=args.local or tmp
        if not args.offline:
            assert gh("repo","view",REPO,"--json","isPrivate","--jq",".isPrivate")=="true"
            if args.tag:
                assert re.fullmatch(r"v[\w.-]+",args.tag)
            release=json.loads(gh("release","view",*([args.tag] if args.tag else []),"-R",REPO,
                                  "--json","tagName,assets,body,isDraft"))
            tag=release["tagName"]
            assert re.fullmatch(r"v[\w.-]+",tag) and (not args.tag or args.tag==tag)
            assets={a["name"]:a for a in release["assets"]}
            assert set(assets)=={EXE,APK,SUMS}, "unexpected release assets"
            for name,a in assets.items():
                url=f"https://github.com/{REPO}/releases/download/{tag}/{name}"
                assert url in release["body"] and a["url"]==url and a["state"].lower()=="uploaded",name
            if not args.local:
                gh("release","download",tag,"-R",REPO,"--dir",str(folder))
            for name,a in assets.items():
                assert a["digest"]=="sha256:"+digest(folder/name) and a["size"]==(folder/name).stat().st_size,name
            print("Verified remote release links, lengths and digests",tag)
        lines=(folder/SUMS).read_text("utf-8-sig").splitlines()
        assert len(lines)==2 and set(lines)=={digest(folder/n)+"  "+n for n in [EXE,APK]}
        with (folder/EXE).open("rb") as f:
            assert f.read(2)==b"MZ"
            f.seek(60)
            f.seek(int.from_bytes(f.read(4),"little"))
            assert f.read(4)==b"PE\0\0"
        dest=tmp/"catalog"
        catalog.stage(dest, True)
        subprocess.run([sys.executable,"-B",ROOT/"tests/public_examples.py",folder/APK,dest],check=True)
        print("Checksums, executable format and catalog verified")


if __name__=="__main__":
    main()
