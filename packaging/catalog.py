"""Validate the reviewed teaching snapshot and stage the same bytes for both platforms."""
from pathlib import Path
import hashlib
from graphlib import TopologicalSorter
import json
import math
import shutil
import struct
import sys
from uuid import UUID

DATA = Path(__file__).resolve().parents[1]/"data"
if __name__=="__main__" and sys.argv[1:2]==["--check-dir"]:
    DATA=Path(sys.argv[2]).resolve()
    del sys.argv[1:3]
from review_snapshot import manifest as measure
REVIEW=json.loads((DATA/"manifest.json").read_bytes())
RESOURCES=REVIEW.get("resources",{})
COMMON = "bank points nodes edges links map extra".split()
DESKTOP = "detail levels weights point_text textbooks".split()
COUNTS = REVIEW["counts"]
VECTOR = struct.Struct("<36s768f")


def require(ok, name):
    if not ok:
        raise ValueError("Invalid teaching snapshot: "+name)


def validate():
    require(measure(DATA)==REVIEW,"reviewed manifest or content digest")
    files=list(REVIEW["sha256"])
    require(set(COUNTS)==set("bank points nodes edges links map".split()) and all(type(v) is int and v>0 for v in COUNTS.values()),"counts")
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
    require(set(extra)==set("difficulty versions points nodes mistakes papers pendingVectors indexes original_ids content_groups homonyms task_types".split())
            and extra["mistakes"]=={} and extra["papers"]==extra["pendingVectors"]==[], "metadata")
    for key in ("points","nodes","difficulty","versions"):
        require(set(extra[key])==groups.get(key,groups["bank"]),key)
    require({i["name"] for i in extra["indexes"] if i["dimensions"]==768 and i["status"]=="ready"}
            =={"haystack_questions_vec","haystack_exam_points_vec"},"indexes")
    require(len(extra["indexes"])==2 and all(
        i["model"]=="qwen3.7-text-embedding-flash" and i["provider"]=="cn-beijing.maas.qianwenaiapi.com"
        for i in extra["indexes"]), "embedding space")
    require(len(set(extra["original_ids"]))==RESOURCES["originals"] and set(extra["original_ids"])<=groups["bank"],"original ids")
    require(len({h for _,_,h in data["detail"]})==COUNTS["bank"],"duplicate content")
    require({p for q,p in data["links"]}==groups["points"],"untagged exam point")
    scope={r[0]:r[1:3] for group in ("points","bank") for r in data[group]}
    scope.update({r[0]:r[2:] for r in data["nodes"]})
    require(all(scope[x]==scope[y] for x,y in data["links"]+data["map"]),"cross-scope mapping")
    require(set(extra["task_types"])==groups["bank"] and set(extra["task_types"].values())<=set(
        "choice fill equation calculation proof application solution general".split()),"task labels")
    import re
    def duplicates(rows,key):
        by={}
        for row in rows:by.setdefault(key(row),[]).append(row[0])
        return {uid:min(ids) for ids in by.values() if len(ids)>1 for uid in ids}
    require(extra["content_groups"]==duplicates(data["bank"],lambda row:re.sub(r"\s","",row[3])),"cross-subject content")
    require(extra["homonyms"]==duplicates(data["nodes"],lambda row:tuple(row[1:])),"homonyms")
    linked={y for x,y in data["map"]}
    adjacency={k:set() for k in groups["nodes"]}
    dag=TopologicalSorter()
    for x,y,rel in data["edges"]:
        require(x!=y,"self edge")
        adjacency[x].add(y)
        adjacency[y].add(x)
        if rel=="PREREQUISITE":
            dag.add(y,x)
    dag.prepare()
    evidence=json.loads((DATA/"topic-evidence.json").read_bytes())
    pairs={(x,y) for x,y,r in data["edges"] if r=="RELATED"}
    require(len(evidence)==len({x for x,*_ in evidence})==RESOURCES["topics"] and
            all((x,y) in pairs and section and title and scope[x]==scope[y]
                for x,y,section,title in evidence),"teaching topics")
    stack=list(linked)
    while stack:
        neighbors=adjacency[stack.pop()]-linked
        stack.extend(neighbors)
        linked.update(neighbors)
    require(linked==groups["nodes"],f"{len(groups['nodes']-linked)} knowledge nodes lack paths to exam points")
    books=data["textbooks"]
    catalog={r[0]:r for r in books["books"] if len(r)==11}
    require(len(catalog)==len(books["books"])==RESOURCES["books"] and len(books["refs"])==RESOURCES["refs"],"textbooks")
    require(all(k in groups["nodes"] and book in catalog for k,book,*_ in books["refs"]),"textbook refs")
    require(len({(k,b,t) for k,b,t,*_ in books["refs"]})==RESOURCES["refs"],"duplicate textbook mapping")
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
    for prefix,group in (("pv","points"),("qv","bank")):
        n=(COUNTS[group]+4999)//5000
        with (dest/prefix).open("wb") as stream:
            for i in range(n):
                with (DATA/f"{prefix}-{i}.bin").open("rb") as src:
                    shutil.copyfileobj(src,stream)


if __name__=="__main__":
    validate()
    if len(sys.argv)>1:
        stage(Path(sys.argv[1]),"--desktop" in sys.argv)
