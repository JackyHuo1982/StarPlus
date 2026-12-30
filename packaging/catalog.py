"""Validate the reviewed teaching snapshot and stage the same bytes for both platforms."""
from pathlib import Path
import hashlib
import json
import math
import shutil
import struct
import sys
from uuid import UUID

DATA = Path(__file__).resolve().parents[1]/"data"
COMMON = "bank points nodes edges links map extra".split()
DESKTOP = "detail levels weights point_text".split()
COUNTS = dict(bank=14220, points=3767, nodes=12100, edges=14598, links=14220, map=3767)
VECTOR = struct.Struct("<36s768f")


def require(ok, name):
    if not ok:
        raise ValueError("Invalid teaching snapshot: "+name)


def validate():
    files = [s+".json" for s in COMMON+DESKTOP]+["NOTICE.txt"]
    files += ["qv-0.bin","qv-1.bin","qv-2.bin","pv-0.bin"]
    manifest = json.loads((DATA/"manifest.json").read_bytes())
    require(manifest["counts"]==COUNTS and set(manifest["sha256"])==set(files),"manifest")
    for name in files:
        require(hashlib.sha256((DATA/name).read_bytes()).hexdigest()==manifest["sha256"][name],name)
    data = {s:json.loads((DATA/(s+".json")).read_bytes()) for s in COMMON+DESKTOP}
    for k,n in COUNTS.items():
        require(len(data[k])==n,k)
    groups = {}
    for k,width in (("bank",7),("points",7),("nodes",4)):
        groups[k] = {str(UUID(r[0])) for r in data[k] if len(r)==width}
        require(len(groups[k])==COUNTS[k],k)
    for k,left,right in (("links","bank","points"),("edges","nodes","nodes"),("map","points","nodes")):
        require(len(set(map(tuple,data[k])))==COUNTS[k] and
                all(r[0] in groups[left] and r[1] in groups[right] for r in data[k]), k)
        if k!="edges":
            require({r[0] for r in data[k]}==groups[left],k)
    for key,group in (("detail","bank"),("levels","nodes"),("point_text","points")):
        require([r[0] for r in data[key]]==[r[0] for r in data[group]],key)
    require(len(data["weights"])==COUNTS["edges"],"weights")
    require(all(all(row[3:6]) for row in data["bank"]),"question content")
    extra = data["extra"]
    require(set(extra)==set("difficulty versions points nodes mistakes papers pendingVectors indexes".split())
            and extra["mistakes"]=={} and extra["papers"]==extra["pendingVectors"]==[], "metadata")
    for key in ("points","nodes","difficulty","versions"):
        require(set(extra[key])==groups.get(key,groups["bank"]),key)
    require({i["name"] for i in extra["indexes"] if i["dimensions"]==768 and i["status"]=="ready"}
            =={"haystack_questions_vec","haystack_exam_points_vec"},"indexes")
    for prefix,group in (("qv","bank"),("pv","points")):
        ids = []
        for name in files:
            if name.startswith(prefix+"-"):
                for uid,*vec in VECTOR.iter_unpack((DATA/name).read_bytes()):
                    require(any(vec) and all(map(math.isfinite,vec)),name)
                    ids.append(uid.decode("ascii"))
        require(ids==[r[0] for r in data[group]],prefix)
    print("Verified",COUNTS,"vectors",COUNTS["bank"]+COUNTS["points"])


def stage(dest,desktop):
    dest.mkdir()
    for key in COMMON+(DESKTOP if desktop else []):
        shutil.copyfile(DATA/(key+".json"),dest/key)
    shutil.copyfile(DATA/"NOTICE.txt",dest/"NOTICE.txt")
    for prefix,n in (("pv",1),("qv",3)):
        with (dest/prefix).open("wb") as stream:
            for i in range(n):
                with (DATA/f"{prefix}-{i}.bin").open("rb") as src:
                    shutil.copyfileobj(src,stream)


if __name__=="__main__":
    validate()
    if len(sys.argv)>1:
        stage(Path(sys.argv[1]),"--desktop" in sys.argv)
