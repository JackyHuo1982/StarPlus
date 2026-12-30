"""Transactional Home Edition import and post-crash verification after Alembic."""
import json
from collections import Counter
import os
from pathlib import Path
import struct
import sys
import time
from uuid import UUID

from sqlalchemy import create_engine, insert, select, text
from sqlalchemy.orm import Session

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent / "app/apps/api"))
from app.db.models import (
    ExamPoint, ExamPointKnowledgeMap, KnowledgeEdge, KnowledgeNode, KnowledgeTextbookRef,
    Question, QuestionExamPoint, QuestionVersion, RetrievalState, TextbookCatalog,
)

catalog = here / "catalog"
VECTOR = struct.Struct("<36s768f")
FLOATS = struct.Struct(">768f")
INDEXES = (
    ("haystack_questions_vec", "question_type", "bank", "qv"),
    ("haystack_exam_points_vec", "code", "points", "pv"),
)


def progress(stage):
    indicator = os.environ.get("STARPLUS_BOOT_PROGRESS")
    if indicator:
        try:
            Path(indicator).write_text(stage, encoding="utf8")
        except OSError:
            pass
    print(f"{time.monotonic()-started:.2f}s {stage}", flush=True)


def check_table(db, model, rows, keys):
    """Compare all imported fields by natural key, including many-to-many mappings."""
    columns = tuple(rows[0])
    expected = {tuple(row[k] for k in keys): row for row in rows}
    if len(expected) != len(rows):
        raise ValueError(f"Duplicate seed rows: {model.__tablename__}")
    query = select(*(getattr(model, k) for k in columns)).execution_options(yield_per=512)
    for row in db.execute(query).mappings():
        if expected.pop(tuple(row[k] for k in keys), None) != dict(row):
            raise ValueError(f"Unexpected rows: {model.__tablename__}")
    if expected:
        raise ValueError(f"Missing rows: {model.__tablename__}")


def load_tables(db, seed, resume):
    def load(model, rows, *keys):
        progress(model.__tablename__)
        if not resume:
            db.execute(insert(model), rows)
        check_table(db, model, rows, keys or ("id",))

    seed_rows(seed, load)


def seed_rows(seed, load):
    extra = seed["extra"]
    levels = {k:(level,grade) for k,level,grade in seed["levels"]}
    load(KnowledgeNode, [
        dict(id=UUID(k), name=name, subject=sub, grade_level=g, code=extra["nodes"][k]["code"],
             node_type=extra["nodes"][k]["type"],node_level=levels[k][0],grade_detail=levels[k][1])
        for k,name,sub,g in seed["nodes"]])
    load(TextbookCatalog, [
        dict(id=UUID(k), sha256=sha, stage=stage, subject=subject, subject_label=label,
             grade=grade, volume=volume, edition=edition, status_label=status,
             is_revised_2022=revised, pages=pages, repo_path="")
        for k,sha,stage,subject,label,grade,volume,edition,status,revised,pages
        in seed["textbooks"]["books"]])
    load(KnowledgeTextbookRef, [
        dict(knowledge_id=UUID(node), textbook_id=UUID(book), chapter_title=title,
             page_no=page, match_method=method, match_score=score)
        for node,book,title,page,method,score in seed["textbooks"]["refs"]],
        "knowledge_id", "textbook_id", "chapter_title")
    load(ExamPoint, [
        dict(id=UUID(k),subject=sub,grade_level=g,name=name,definition_md=definition,
             common_pitfalls=pitfalls,general_tips=tips,syllabus_version="cn-math-taxonomy-2026",
             code=extra["points"][k]["code"],distinguish_hint=extra["points"][k]["hint"],
             content_version=1, status="published")
        for k,sub,g,name,definition,pitfalls,tips in seed["points"]])
    details = {k:(v,h) for k,v,h in seed["detail"]}
    originals = set(extra.get("original_ids", []))
    records = [dict(id=UUID(k),subject=sub,grade_level=g,question_type=kind,stem_md=stem,
                    stem_plain=details[k][0],content_hash=details[k][1],answer_md=answer,
                    solution_md=steps,publish_status="published",difficulty=extra["difficulty"][k],
                    vector_sync_status="synced",license_scope="starplus_original" if k in originals else "open_taxonomy",
                    current_version=1,source_note=extra.get("task_types", {}).get(k))
               for k,sub,g,stem,answer,steps,kind in seed["bank"]]
    load(Question, records)
    load(QuestionVersion, [
        dict(question_id=r["id"],version_no=1,**{k:r[k] for k in
             ("stem_md","stem_plain","content_hash","answer_md","solution_md")}) for r in records],
         "question_id", "version_no")
    load(KnowledgeEdge, [
        dict(source_id=UUID(a),target_id=UUID(b),relation_type=rel,weight=w)
        for (a,b,rel),w in zip(seed["edges"],seed["weights"],strict=True)],
         "source_id", "target_id", "relation_type")
    primary = dict(reversed(seed["map"]))
    load(ExamPointKnowledgeMap, [
        dict(exam_point_id=UUID(a),knowledge_id=UUID(b),is_primary=primary[a]==b) for a,b in seed["map"]],
         "exam_point_id", "knowledge_id")
    positions = Counter()

    def position(q):
        positions[q] += 1
        return positions[q]

    load(QuestionExamPoint, [
        dict(question_id=UUID(a),exam_point_id=UUID(b),question_ver=1,sort_order=position(a)) for a,b in seed["links"]],
         "question_id", "exam_point_id", "question_ver")


def vector_rows(seed, group, filename, source=catalog):
    details = {k:v for k,v,_ in seed["detail"]}
    point_text = dict(seed["point_text"])
    with (source / filename).open("rb") as stream:
        for sid, subject, grade, *fields in seed[group]:
            uid,*vec = VECTOR.unpack(stream.read(VECTOR.size))
            if uid.decode() != sid:
                raise ValueError("Mismatched catalog vector")
            if group == "bank":
                key = fields[-1]
                content = (details[sid]+" "+key).strip()[:2000]
            else:
                key = seed["extra"]["points"][sid]["code"]
                content = point_text[sid]
            yield (sid, subject, grade, key, 1, content), vec
        if stream.read(1):
            raise ValueError("Unexpected catalog vector")


def load_vectors(db, seed, resume):
    indexes = {r["name"]:r for r in seed["extra"]["indexes"]}
    states = []
    con = db.connection().connection.driver_connection
    for name, field, group, filename in INDEXES:
        if not resume:
            progress("COPY " + name)
            db.execute(text(f"""CREATE TABLE IF NOT EXISTS {name} (
                id UUID PRIMARY KEY, subject VARCHAR(64) NOT NULL, grade_level VARCHAR(32) NOT NULL,
                {field} VARCHAR(64) NOT NULL, content_version INTEGER NOT NULL,
                content TEXT NOT NULL, embedding vector(768) NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"""))
            with con.cursor() as cur:
                with cur.copy(f"COPY {name} (id,subject,grade_level,{field},content_version,content,embedding) FROM STDIN") as cp:
                    for values, vec in vector_rows(seed, group, filename):
                        cp.write_row((*values, "["+",".join(format(x,".9g") for x in vec)+"]"))
        # Do not clear the bootstrap marker after a crash unless *every* vector and
        # its version and metadata still agree with the accepted catalog.
        progress("VERIFY " + name)
        with con.cursor(name="check_"+filename) as cur:
            cur.itersize = 512
            cur.execute(f"""SELECT id::text,subject,grade_level,{field},content_version,
                                   content,vector_send(embedding)
                            FROM {name} ORDER BY id""")
            for row, (values, vec) in zip(cur, vector_rows(seed,group,filename), strict=True):
                if row[:-1] != values or row[-1] != struct.pack(">HH", len(vec), 0) + FLOATS.pack(*vec):
                    raise ValueError("Catalog vector verification failed: " + name)
        state = dict(index_name=name, active_table_name=name, embedding_dim=768,
                     embedding_model=indexes[name]["model"], indexed_count=len(seed[group]), status="ready")
        states.append(state)
        if not resume:
            db.merge(RetrievalState(**state))
    check_table(db, RetrievalState, states, ("index_name",))


def read_seed(directory):
    return {key: json.loads((directory/key).read_bytes()) for key in
            "bank points nodes edges weights map links extra detail levels point_text textbooks".split()}


def initialize():
    profile = Path(os.environ["STARPLUS_ENV_FILE"]).resolve().parent
    if (profile/"pg-bootstrap.pending").read_text("ascii") != "empty":
        raise RuntimeError("Only a new empty profile can be initialized")
    progress("Reading catalog")
    seed = read_seed(catalog)
    with Session(create_engine(os.environ["STARPLUS_DATABASE_SYNC_URL"])) as db, db.begin():
        if not Path(db.scalar(text("SHOW data_directory"))).samefile(profile/"pgdata"):
            raise RuntimeError("Unexpected database")
        resume = db.scalar(select(Question.id).limit(1)) is not None
        progress("Verify existing catalog" if resume else "Initialize catalog")
        load_tables(db, seed, resume)
        load_vectors(db, seed, resume)
    progress("Catalog verified")


if __name__ == "__main__":
    started = time.monotonic()
    try:
        initialize()
    except Exception as exc:
        # Never forward data-bearing SQL parameters into the launcher log.
        print(type(exc).__name__, file=sys.stderr)
        sys.exit(1)
