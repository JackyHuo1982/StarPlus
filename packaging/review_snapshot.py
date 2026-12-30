"""Build and verify an isolated release snapshot. Never connects to a database."""
import argparse
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"data"
EDITION=json.loads((ROOT/"release/edition.json").read_bytes())
STATIC=["NOTICE.txt","topic-evidence.json","quality-evidence.json"]
TABLES="bank points nodes edges links map detail levels weights point_text textbooks extra".split()


def read(path):
    return json.loads(path.read_bytes())


def manifest(folder):
    tables={name:read(folder/(name+".json")) for name in TABLES}
    counts={key:len(tables[key]) for key in "bank points nodes edges links map".split()}
    books=tables["textbooks"]
    extra=tables["extra"]
    other={"books":len(books["books"]),"refs":len(books["refs"]),"originals":len(extra["original_ids"]),
           "topics":len(read(folder/"topic-evidence.json"))}
    files=[x+".json" for x in TABLES]+STATIC
    for kind,table in [("qv","bank"),("pv","points")]:
        files.extend(f"{kind}-{i}.bin" for i in range((counts[table]+4999)//5000))
    if set(folder.glob("*.bin"))!={folder/f for f in files if f.endswith(".bin")}:
        raise ValueError("Unexpected or incomplete vector shards")
    return {"catalog":EDITION["catalog"],"counts":counts,"resources":other,
            "sha256":{name:hashlib.sha256((folder/name).read_bytes()).hexdigest() for name in files}}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("folder",type=Path)
    parser.add_argument("--evidence",type=Path)
    parser.add_argument("--approve-counts",help="Exact reviewed counts, e.g. bank=...,points=..., including resources")
    args=parser.parse_args()
    folder=args.folder.resolve()
    if args.evidence:
        if folder==DATA: raise ValueError("Prepare exported data outside source snapshot")
        for file in STATIC:
            shutil.copyfile(args.evidence/file,folder/file)
        metadata=read(args.evidence/"extra.json")
        extra=read(folder/"extra.json")
        for field in ("content_groups","homonyms","task_types"):
            extra[field]=metadata[field]
        (folder/"extra.json").write_bytes(json.dumps(extra,ensure_ascii=False,separators=(",",":")).encode())
    doc=manifest(folder)
    counts={**doc["counts"],**doc["resources"]}
    old=read(DATA/"manifest.json")
    print("baseline",old["counts"],old.get("resources",{}))
    print(",".join(f"{k}={v}" for k,v in counts.items()))
    print("changed",[name for name,value in doc["sha256"].items() if old["sha256"].get(name)!=value])
    if not args.approve_counts:return
    if dict(part.split("=") for part in args.approve_counts.split(","))!={k:str(v) for k,v in counts.items()}:
        raise ValueError("Counts differ from reviewed list")
    target=folder/"manifest.json"
    before=target.read_bytes() if target.exists() else None
    try:
        target.write_bytes((json.dumps(doc,indent=2)+"\n").encode())
        subprocess.run([sys.executable,"-B",ROOT/"packaging/catalog.py","--check-dir",folder],check=True)
    except BaseException:
        if before is None:target.unlink(missing_ok=True)
        else:target.write_bytes(before)
        raise


if __name__=="__main__":
    main()
