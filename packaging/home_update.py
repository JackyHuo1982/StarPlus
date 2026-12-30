"""Apply one signed-off HomeEdition delta to a stopped current-user installation."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import sys
import zipfile

ROOT = Path(sys.executable).resolve().parents[2]
HERE = Path(__file__).resolve().parent
MIGRATION = "app/apps/api/migrations/versions/20261230_0008_high_school_index.py"


def require(ok, description):
    if not ok:
        raise RuntimeError(description)


def sha(path):
    if not path.is_file():
        return None
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def copy_atomic(source, dest):
    dest.parent.mkdir(exist_ok=True,parents=True)
    tmp = dest.with_name(dest.name+".starplus-catalog4-tmp")
    with tmp.open("wb") as target, source.open("rb") as src:
        shutil.copyfileobj(src,target)
        target.flush()
        os.fsync(target.fileno())
    os.replace(tmp,dest)


def prepare(archive, files, backup, newer, rollback):
    for name,(old,new) in files.items():
        current = ROOT/name
        require(current.resolve()==current.absolute() and (backup/name).resolve()==(backup/name).absolute(), "Linked file")
        require(sha(current)==(new if rollback else old), "Unrecognized installation: "+name)
        if old==new and not name.startswith("launcher/catalog/"):
            continue
        prior = backup/name
        if old:
            if not rollback and sha(prior)!=old:
                copy_atomic(current,prior)
            require(sha(prior)==old,"Invalid rollback file")
        dest = newer/name
        dest.parent.mkdir(exist_ok=True,parents=True)
        if old==new or rollback:
            shutil.copyfile(current,dest)
        elif name+".rows" in archive.namelist():
            shutil.copyfile(prior,dest)
            with dest.open("r+b") as f:
                for offset,row in json.loads(archive.read(name+".rows")):
                    f.seek(offset)
                    f.write(bytes.fromhex(row))
        else:
            dest.write_bytes(archive.read(name))
        require(sha(dest)==new,"Damaged update")


def activate(files, backup, newer, target):
    for name,pair in files.items():
        old,new = pair
        if old==new:
            continue
        path = ROOT/name
        present = sha(path)
        require(present in pair,"Unexpected local change")
        if present==pair[target]:
            continue
        src = (newer if target else backup)/name
        if pair[target] is None:
            path.unlink()
        else:
            require(sha(src)==pair[target],"Rollback data damaged")
            copy_atomic(src,path)
        require(sha(path)==pair[target],"Incomplete replacement")


def table_snapshot(importer, data):
    result = {}
    def collect(model, rows, *columns):
        fields = columns or ("id",)
        entries = {tuple(r[k] for k in fields):r for r in rows}
        require(len(rows)==len(entries), "Duplicate rows")
        result[model.__table__] = entries
    importer.seed_rows(data,collect)
    return result


def merge(db, importer, a, b, reverse, receipt):
    """Apply only catalog additions and compare-and-swap edits. Protect user submissions."""
    from sqlalchemy import and_, insert, delete, update, text, select
    old = table_snapshot(importer,a)
    new = table_snapshot(importer,b)
    additions = {"textbook_catalog", "knowledge_textbook_refs", "knowledge_edges",
                 "question_exam_points", "exam_point_knowledge_map"}
    for table in (reversed(list(old)) if reverse else old):
        before,after = old[table],new[table]
        require(before.keys()<=after.keys(),"Unexpected seed removals")
        added = [after[k] for k in after.keys()-before.keys()]
        if added:
            require(table.name in additions,"Unsupported table change")
            if reverse:
                # Use the same insertion fields for matching. Never cascade from
                # seeded rows into records added later by a family.
                for row in added:
                    predicates = [table.c[k]==v for k,v in row.items()]
                    if table.name=="question_exam_points":
                        predicates.extend([table.c.tagged_by=="haystack_ai",table.c.reviewer_id.is_(None),
                                           table.c.confidence==1.])
                    if table.name=="textbook_catalog":
                        require(not db.scalar(text("select exists(select 1 from knowledge_textbook_refs where textbook_id=:id)"),{"id":row["id"]}),"New textbook references")
                        predicates.extend([table.c.platform_url.is_(None),table.c.toc_synced_at.is_(None),
                                           table.c.source_name=="",table.c.bytes==0])
                    require(db.execute(delete(table).where(*predicates)).rowcount==1,"Modified additions")
            else:
                db.execute(insert(table),added)
        for k,src in before.items():
            dst = after[k]
            if src==dst:
                continue
            require(table.name in {"questions","question_versions"}, "Unsupported mutation: "+table.name)
            if reverse:
                src,dst = dst,src
            changes = {name:v for name,v in dst.items() if src[name]!=v and name!="source_note"}
            if changes:
                guard = and_(*(table.c[name]==v for name,v in src.items() if name not in {"source_note","vector_sync_status"}))
                require(db.execute(update(table).where(guard).values(**changes)).rowcount==1,"Modified question")
        if table.name=="questions":
            # Batch the optional labels, preserving local notes in either direction.
            labels = b["extra"].get("task_types",{})
            if reverse:
                labels = {key:labels[key] for key in receipt["labels"]}
            if labels:
                sql = """UPDATE questions q SET source_note={value}
                         FROM jsonb_each_text(CAST(:labels AS jsonb)) t
                         WHERE q.id=CAST(t.key AS uuid) AND q.current_version=1 AND {guard}
                         RETURNING q.id"""
                stmt = sql.format(value="NULL" if reverse else "t.value",
                                  guard="q.source_note=t.value" if reverse else "q.source_note IS NULL")
                ids = db.scalars(text(stmt),{"labels":json.dumps(labels)}).all()
                if not reverse:
                    receipt["labels"] = [str(uid) for uid in ids]


def vectors(db, importer, a, b, old_dir, new_dir):
    from sqlalchemy import text
    for name,field,group,filename in importer.INDEXES:
        left = importer.vector_rows(a,group,filename,old_dir)
        right = importer.vector_rows(b,group,filename,new_dir)
        for (src,x),(dst,y) in zip(left,right,strict=True):
            if src==dst and x==y:
                continue
            require(src[:3]==dst[:3] and src[4]==dst[4],"Unexpected vector identity")
            sql = f"""UPDATE {name} SET content=:body, {field}=:kind, embedding=CAST(:vec AS vector)
                    WHERE id=:uid AND content=:old AND {field}=:prev AND content_version=1
                    AND embedding=CAST(:oldvec AS vector)"""
            result = db.execute(text(sql),dict(uid=src[0],old=src[5],prev=src[3],kind=dst[3],
                                               body=dst[5],vec=str(y),oldvec=str(x)))
            require(result.rowcount==1,"User-modified vector")


def save(path, record):
    tmp = path.with_suffix(".tmp")
    with tmp.open("wb") as stream:
        stream.write(json.dumps(record).encode())
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp,path)


def apply(db, profile, files, old, new, reverse):
    from sqlalchemy import text
    import import_examples as importer
    receipt_file = old/"receipt.json"
    journal = old/"active.json"
    migration = runpy.run_path(str(new/MIGRATION))
    require(Path(db.scalar(text("SHOW data_directory"))).samefile(profile/"pgdata"),"Wrong cluster")
    version = db.scalar(text("select version_num from alembic_version"))
    current = migration["revision"]
    prior = migration["down_revision"]
    if journal.exists():
        # In the event of interrupted file replacement the PostgreSQL transaction
        # is either committed or rolled back. Its schema revision is the witness.
        require(version in (prior,current),"Unexpected interrupted schema")
        activate(files,old,new,int(version==current))
        journal.unlink()
        if version==(prior if reverse else current):
            return
    require(version==(current if reverse else prior),"Unsupported schema")
    before,after = old/"launcher/catalog",new/"launcher/catalog"
    a,b = importer.read_seed(before), importer.read_seed(after)
    receipt = json.loads(receipt_file.read_bytes()) if reverse else {"labels":[]}
    if not reverse:
        db.execute(text(migration["constraints"](True)))
    merge(db,importer,a,b,reverse,receipt)
    if reverse:
        vectors(db,importer,b,a,after,before)
        db.execute(text(migration["constraints"](False)))
    else:
        vectors(db,importer,a,b,before,after)
        save(receipt_file,receipt)
    db.execute(text("update alembic_version set version_num=:v"),{"v":prior if reverse else current})
    save(journal,{"reverse":reverse})
    try:
        activate(files,old,new,int(not reverse))
    except Exception:
        activate(files,old,new,int(reverse))
        journal.unlink()
        raise


def main(profile, reverse):
    require(profile.is_dir() and (profile/"pgdata/PG_VERSION").is_file() and (profile/".env").is_file(),
            "Complete first start before updating")
    require(not (profile/"pgdata/postmaster.pid").exists() and not (profile/"pg-bootstrap.pending").exists(),
            "Close the running service")
    require(not (ROOT/"seed").exists() and not (ROOT/"launcher/family_keys.py").exists(),"Wrong edition")
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None,False,"Local\\StarPlus10LauncherMutex")
    require(mutex and kernel.GetLastError()!=183,"Close the tray application")
    old = profile/"home-rollback-catalog.3"
    newer = HERE/"incoming"
    old.mkdir(exist_ok=True)
    journal = old/"active.json"
    with zipfile.ZipFile(HERE/"update.zip") as package:
        files = json.loads(package.read("hashes.json"))
        if journal.exists():
            # Recreate incoming files from their hashes and immutable rollback
            # copies even if power was lost while updating the installed files.
            interrupted = json.loads(journal.read_bytes())["reverse"]
            require(interrupted==reverse,"Retry the interrupted operation first")
            for name,(prior,new) in files.items():
                if prior!=new:
                    require(sha(ROOT/name) in (prior,new),"Unrecognized file")
                    if prior is not None:
                        require(sha(old/name)==prior,"Damaged rollback copy")
            activate(files,old,newer,0)
            prepare(package,files,old,newer,False)
        else:
            prepare(package,files,old,newer,reverse)
    os.environ["STARPLUS_DATA_ROOT"] = str(profile)
    sys.path[:0] = [str(ROOT/"launcher"), str(ROOT/"app/apps/api")]
    import starplus_launcher as launcher
    sys.path.insert(0,str(newer/"launcher"))
    from sqlalchemy import create_engine
    service = launcher.StarPlusService()
    # Older launchers probe ports with SO_REUSEADDR. Never reuse that probe
    # here, even during rollback. Only the verified local cluster is eligible.
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        probe.bind(("127.0.0.1",0))
        service.pg_port = probe.getsockname()[1]
    try:
        service._start_postgres_process()
        url = service._build_api_env({})["STARPLUS_DATABASE_SYNC_URL"]
        engine = create_engine(url)
        try:
            with engine.begin() as db:
                apply(db,profile,files,old,newer,reverse)
            journal.unlink(missing_ok=True)
        finally:
            engine.dispose()
    finally:
        service._stop_postgres_process()


if __name__=="__main__":
    profile = Path(sys.argv[1]).resolve()
    try:
        main(profile,sys.argv[2]=="ROLLBACK")
    except Exception as exc:
        if profile.is_dir():
            reason = str(exc) if type(exc) is RuntimeError else type(exc).__name__
            (profile/"home-update.log").write_text("Update stopped: "+reason,encoding="utf8")
        raise SystemExit(1)
