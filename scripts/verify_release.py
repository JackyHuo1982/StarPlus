"""Validate the private draft or release before executing any reviewed installer."""
from pathlib import Path
import argparse
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from edition import ROOT, CFG, EXE, UPDATE, APK, TAG, SUMS, FILES, REPO, NOTES, URL, SBOM, sha

sys.path.insert(0,str(ROOT/"packaging"))
import catalog


def gh(*args):
    return subprocess.check_output(["gh",*args],cwd=ROOT).decode().strip()


def check(ok,msg):
    if not ok:raise ValueError(msg)


def previous(folder,kind):
    name,key=(APK,"previous_apk") if kind=="android" else (EXE,"previous_installer")
    gh("release","download",CFG["previous"],"-R",REPO,"-p",name,"-D",str(folder))
    check(sha(folder/name)==CFG[key],"previous build digest")


def fetch(folder,draft):
    check(gh("repo","view",REPO,"--json","isPrivate","--jq",".isPrivate")=="true","private repository required")
    release=json.loads(gh("release","view",TAG,"-R",REPO,"--json","tagName,assets,body,isDraft,targetCommitish"))
    check(release["tagName"]==TAG and release["isDraft"]==draft,"release state")
    if draft:
        check(release["targetCommitish"]==subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT).decode().strip(),"draft commit")
    assets={a["name"]:a for a in release["assets"]}
    check(set(assets)==set(FILES+[SUMS]),"wrong attachment list")
    for name,a in assets.items():
        link=f"{URL}/releases/download/{TAG}/{name}"
        check(link in release["body"] and (draft or a["url"]==link),"invalid link "+name)
        check(a["state"].lower()=="uploaded","unfinished "+name)
        if not (folder/name).is_file():
            asset_id=a["apiUrl"].rsplit("/",1)[-1]
            check(asset_id.isdecimal() and a["apiUrl"]==f"https://api.github.com/repos/{REPO}/releases/assets/{asset_id}","invalid asset URL")
            with (folder/name).open("xb") as dest:
                subprocess.run(["gh","api",f"repos/{REPO}/releases/assets/{asset_id}","-H","Accept: application/octet-stream"],stdout=dest,check=True)
        check(a["size"]==(folder/name).stat().st_size and a["digest"]=="sha256:"+sha(folder/name),name)
    check(release["body"].strip().replace("\r","")==(folder/NOTES).read_text("utf8").strip(),"release notes")


def validate(folder):
    frozen=json.loads((ROOT/"release/checksums.json").read_bytes())
    check(frozen["tag"]==TAG and set(frozen["sha256"])==set(FILES+[SUMS]),"review manifest")
    for name,digest in frozen["sha256"].items():
        check(sha(folder/name)==digest,"unreviewed artifact "+name)
    lines=(folder/SUMS).read_text("utf-8-sig").splitlines()
    check(len(lines)==len(FILES) and set(lines)=={sha(folder/n)+"  "+n for n in FILES},"checksum file")
    check(json.loads((folder/SBOM).read_bytes())==json.loads((ROOT/"SBOM.spdx.json").read_bytes()),"inventory")
    for name in [EXE,UPDATE]:
        with (folder/name).open("rb") as f:
            check(f.read(2)==b"MZ","executable format")
            f.seek(60)
            f.seek(int.from_bytes(f.read(4),"little"))
            check(f.read(4)==bytes.fromhex("50450000"),"PE signature")
    with TemporaryDirectory() as tmp:
        dest=Path(tmp)/"catalog"
        catalog.stage(dest,True)
        subprocess.run([sys.executable,"-B",ROOT/"tests/public_examples.py",folder/APK,dest],check=True)
    print("PASS",TAG,"reviewed executables, teaching snapshot, SBOM and digests")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--local",type=Path)
    parser.add_argument("--tag",default=TAG,choices=[TAG])
    parser.add_argument("--draft",action="store_true")
    parser.add_argument("--offline",action="store_true")
    parser.add_argument("--previous",choices=["android","windows"])
    args=parser.parse_args()
    with TemporaryDirectory() as tmp:
        folder=args.local or Path(tmp)
        folder.mkdir(exist_ok=True)
        if args.previous:previous(folder,args.previous)
        else:
            if not args.offline:fetch(folder,args.draft)
            validate(folder)
