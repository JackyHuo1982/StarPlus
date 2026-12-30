"""Import a curated question/photo pack. Run without --apply to validate in an isolated database."""
from pathlib import Path
import argparse
import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile

def load(pack, photos):
    spec=json.loads((pack/"pack.json").read_text("utf-8"))
    rows=[item for file in spec["files"] for item in json.loads((pack/file).read_text("utf-8"))]
    if len(set(r["id"] for r in rows))!=len(rows) or len(rows)!=spec["count"]:
        raise ValueError("题图编号重复或题量与清单不一致。")
    for row in rows:
        ident=int(row["id"])
        files=list(photos.glob(f"*_{ident}_*.png"))
        if len(files)!=1:
            raise ValueError(f"请核对 {ident} 的原图文件。")
        raw=files[0].read_bytes()
        row["fingerprint"]=hashlib.sha256(raw).hexdigest()
        if spec.get("sha256",{}).get(str(ident),row["fingerprint"])!=row["fingerprint"]:
            raise ValueError(f"{ident} 图片与清单不一致。")
        row["raw"]=raw
    return spec,rows

def import_rows(spec,rows,verify_hints=False):
    import server,media,catalog,retrieval
    from store import db
    from fastapi.testclient import TestClient
    client=TestClient(server.app,headers={"x-starplus":"1"})
    prepared=[]
    with db() as c:
        known={r[0] for r in c.execute("""SELECT fingerprint FROM sp_photo_index i
                WHERE EXISTS (SELECT 1 FROM questions q WHERE q.draft LIKE '%' || i.illustration || '%'
                              OR q.live LIKE '%' || i.illustration || '%')""")}
    for item in rows:
        if item["fingerprint"] in known:
            continue
        im=media.decode("data:image/png;base64,"+base64.b64encode(item["raw"]).decode())
        data=media.jpeg(im)
        photo=media.save(None,data,illustration=True,fingerprint=item["fingerprint"])
        prepared.append((item,photo))
    created={}
    with db(True) as c:
        catalog.lock(c)
        for r,key in prepared:
            num=r["id"]
            code=spec["prefix"]+str(num)
            scope=dict(subject=r["subject"],grade=r["grade"])
            point=server.Point(**scope,chapter=r["chapter"],topic=r["topic"],name=r["topic"],
                               tip=r["hint"],pitfall=r["mistake"],code=code)
            raw=point.model_dump_json()
            c.execute("INSERT INTO points(code,draft,live) VALUES (?,?,?)",(code,raw,raw))
            catalog.record_point(c,point.model_dump())
            catalog.save_node(c,catalog.Node(**scope,name=r["topic"],code="K"+code,codes=[code]))
            publish=num not in spec["drafts"]
            url="/api/illustrations/"+key
            q=catalog.Question(**scope,stem=r["stem"],answer=r["answer"],solution=r["solution"],
                  question_type=r["question_type"],media_urls=[url],codes=[code],
                  source=f"{spec['source']} {num}"+(" · "+r["note"] if r.get("note") else ""))
            qid=catalog.save(c,q,publish)
            created[num]=(qid,publish,url)
        if prepared:
            for a,b,rel in spec.get("edges",[]):
                catalog.save_edge(c,catalog.Edge(source="K"+spec["prefix"]+str(a),
                         target="K"+spec["prefix"]+str(b),relation=rel))
    stats=retrieval.sync()
    if not stats.get("ok") or stats.get("pending"):
        raise RuntimeError("索引待同步，请在管理后台检查。")
    if os.environ.get("STARPLUS_DATABASE_URL"):
        with db() as c:
            for qid,live,url in created.values():
                record=c.execute("SELECT live FROM questions WHERE id=?",(qid,)).fetchone()
                assert (record[0] is not None)==live
                assert media.illustration(url.split("/")[-1],admin=not live).startswith(b"\xff\xd8")
        print("Verified",len(created),"new illustrations",stats["source"],stats["points"],stats["questions"])
        return
    index=client.get("/api/photo-index").raise_for_status().json()
    for row in rows:
        number=row["id"]
        if number not in created:
            continue
        qid,live,url=created[number]
        q=client.get("/api/questions/"+qid)
        img=client.get(url)
        if live:
            assert q.status_code==img.status_code==200 and "answer" not in q.json()
            assert index[row["fingerprint"]]==qid
            assert q.json()["stem"]==row["stem"] and img.content.startswith(b"\xff\xd8")
            if not verify_hints:
                continue
            result=client.post("/api/v2/solve/stream",json={**q.json(),"question_id":qid,"action":"hint"})
            assert result.status_code==200 and "event: exam_points_ready" in result.text and "event: solve_done" in result.text,number
        else:
            assert q.status_code==img.status_code==404 and row["fingerprint"] not in index,number
    print("Imported",len(created),"published",sum(1 for _,live,_ in created.values() if live),
          "held",sorted(i for i,(_,live,_) in created.items() if not live),"unchanged",len(rows)-len(created))

def receive():
    if not os.environ.get("STARPLUS_DATABASE_URL"):
        raise RuntimeError("需要独立的容器数据库。")
    spec,rows=json.load(sys.stdin.buffer)
    for row in rows:
        row["raw"]=base64.b64decode(row["raw"],validate=True)
        if hashlib.sha256(row["raw"]).hexdigest()!=row["fingerprint"]:
            raise ValueError("传输的题图与清单不符。")
    import_rows(spec,rows)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pack",type=Path)
    p.add_argument("photos",type=Path)
    group=p.add_mutually_exclusive_group()
    group.add_argument("--apply",action="store_true",help="Write to the Windows PostgreSQL installation")
    group.add_argument("--compose",metavar="PROJECT",help="Write to a running local StarPlus Compose project")
    args=p.parse_args()
    spec,rows=load(args.pack,args.photos)
    if args.compose:
        if args.compose not in ("starplus","starplus_verify"):
            p.error("Expected starplus or starplus_verify.")
        for row in rows:
            row["raw"]=base64.b64encode(row["raw"]).decode()
        subprocess.run(["docker","compose","-p",args.compose,"exec","-T","api","python","-c",
                        "from photo_pack import receive; receive()"],cwd=Path(__file__).resolve().parent,
                       input=json.dumps([spec,rows]).encode(),check=True)
        return
    if args.apply:
        import windows_runtime
        windows_runtime.require_ready()
        windows_runtime.preflight()
        import_rows(spec,rows)
        return
    for key in list(os.environ):
        if key.startswith("STARPLUS_") or key=="REDIS_URL":
            del os.environ[key]
    from live_photos import sandbox_database
    with tempfile.TemporaryDirectory() as tmp,sandbox_database() as url:
        os.environ["STARPLUS_DATA"]=tmp
        os.environ["STARPLUS_DATABASE_URL"]=url
        import_rows(spec,rows,verify_hints=True)
        import_rows(spec,rows)

if __name__=="__main__":
    main()
