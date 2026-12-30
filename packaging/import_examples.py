"""One transactional import for a new Home Edition profile, after Alembic."""
import json
import struct
import os
from pathlib import Path
import sys
from uuid import UUID

from sqlalchemy import create_engine, insert, select, text
from sqlalchemy.orm import Session

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent/"app/apps/api"))
from app.db.models import (Question, QuestionVersion, QuestionExamPoint, ExamPoint,
                           KnowledgeNode, KnowledgeEdge, ExamPointKnowledgeMap, RetrievalState)

catalog = here/"catalog"
seed = {key: json.loads((catalog/key).read_bytes()) for key in
        "bank points nodes edges weights map links extra detail levels point_text".split()}


def restore_vectors(db, extra):
    details = {k:v for k,v,_ in seed["detail"]}
    point_text = dict(seed["point_text"])
    vector = struct.Struct("<36s768f")
    indexes = {r["name"]:r for r in extra["indexes"]}
    for name, field, group, filename in (
        ("haystack_questions_vec","question_type","bank","qv"),
        ("haystack_exam_points_vec","code","points","pv"),
    ):
        db.execute(text(f"""CREATE TABLE IF NOT EXISTS {name} (
            id UUID PRIMARY KEY, subject VARCHAR(64) NOT NULL, grade_level VARCHAR(32) NOT NULL,
            {field} VARCHAR(64) NOT NULL, content_version INTEGER NOT NULL,
            content TEXT NOT NULL, embedding vector(768) NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"""))
        with db.connection().connection.driver_connection.cursor() as cur, (catalog/filename).open("rb") as stream:
            with cur.copy(f"COPY {name} (id,subject,grade_level,{field},content_version,content,embedding) FROM STDIN") as cp:
                for sid, subject, grade, *fields in seed[group]:
                    uid,*vec = vector.unpack(stream.read(vector.size))
                    if uid.decode()!=sid:
                        raise ValueError("Mismatched catalog vector")
                    if group=="bank":
                        key = fields[-1]
                        content = (details[sid]+" "+key).strip()[:2000]
                    else:
                        key = extra["points"][sid]["code"]
                        content = point_text[sid]
                    cp.write_row((sid,subject,grade,key,1,content,
                                  "["+",".join(format(x,".9g") for x in vec)+"]"))
                if stream.read(1):
                    raise ValueError("Unexpected catalog vector")
        db.merge(RetrievalState(index_name=name,active_table_name=name,embedding_dim=768,
                                embedding_model=indexes[name]["model"],indexed_count=len(seed[group]),status="ready"))


profile = Path(os.environ["STARPLUS_ENV_FILE"]).resolve().parent
if (profile/"pg-bootstrap.pending").read_text("ascii") != "empty":
    raise RuntimeError("Only a new empty profile can be initialized")
with Session(create_engine(os.environ["STARPLUS_DATABASE_SYNC_URL"])) as db, db.begin():
    if not Path(db.scalar(text("SHOW data_directory"))).samefile(profile/"pgdata"):
        raise RuntimeError("Unexpected database")
    existing = set(db.scalars(select(Question.id)))
    if existing:
        if existing == {UUID(q[0]) for q in seed["bank"]}:
            sys.exit(0)
        raise RuntimeError("Nonempty database")
    extra = seed["extra"]
    levels = {k:(level,grade) for k,level,grade in seed["levels"]}
    db.execute(insert(KnowledgeNode), [
        dict(id=UUID(k), name=name, subject=sub, grade_level=g, code=extra["nodes"][k]["code"],
             node_type=extra["nodes"][k]["type"],node_level=levels[k][0],grade_detail=levels[k][1])
        for k,name,sub,g in seed["nodes"]])
    db.execute(insert(ExamPoint), [
        dict(id=UUID(k),subject=sub,grade_level=g,name=name,definition_md=definition,
             common_pitfalls=pitfalls,general_tips=tips,syllabus_version="cn-math-taxonomy-2026",
             code=extra["points"][k]["code"],distinguish_hint=extra["points"][k]["hint"])
        for k,sub,g,name,definition,pitfalls,tips in seed["points"]])
    details = {k:(v,h) for k,v,h in seed["detail"]}
    records = [dict(id=UUID(k),subject=sub,grade_level=g,question_type=kind,stem_md=stem,
                    stem_plain=details[k][0],content_hash=details[k][1],answer_md=answer,
                    solution_md=steps,publish_status="published",difficulty=extra["difficulty"][k],
                    vector_sync_status="synced",license_scope="open_taxonomy")
               for k,sub,g,stem,answer,steps,kind in seed["bank"]]
    db.execute(insert(Question),records)
    db.execute(insert(QuestionVersion), [
        dict(question_id=r["id"],version_no=1,**{k:r[k] for k in
             ("stem_md","stem_plain","content_hash","answer_md","solution_md")}) for r in records])
    db.execute(insert(KnowledgeEdge), [
        dict(source_id=UUID(a),target_id=UUID(b),relation_type=rel,weight=w)
        for (a,b,rel),w in zip(seed["edges"],seed["weights"],strict=True)])
    db.execute(insert(ExamPointKnowledgeMap), [
        dict(exam_point_id=UUID(a),knowledge_id=UUID(b),is_primary=True) for a,b in seed["map"]])
    db.execute(insert(QuestionExamPoint), [
        dict(question_id=UUID(a),exam_point_id=UUID(b)) for a,b in seed["links"]])
    restore_vectors(db, extra)
