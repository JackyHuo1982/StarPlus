"""One transactional import for a new Home Edition profile, after Alembic."""
import json
import os
from pathlib import Path
import sys
from uuid import UUID

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent/"app/apps/api"))
from app.db.models import (Question, QuestionVersion, QuestionExamPoint, ExamPoint,
                           KnowledgeNode, KnowledgeEdge, ExamPointKnowledgeMap, IndexOutbox)

seed = json.loads((here/"examples.json").read_text(encoding="utf8"))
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
    for sid, name, subject, grade in seed["nodes"]:
        db.add(KnowledgeNode(id=UUID(sid), code=extra["nodes"][sid]["code"], name=name,
                             subject=subject, grade_level=grade))
    for sid, subject, grade, name, definition, pitfalls, tips in seed["points"]:
        db.add(ExamPoint(id=UUID(sid), code=extra["points"][sid]["code"], subject=subject,
                         grade_level=grade, name=name, definition_md=definition,
                         common_pitfalls=pitfalls, general_tips=tips))
    for sid, subject, grade, stem, answer, steps, kind in seed["bank"]:
        db.add(Question(id=UUID(sid), subject=subject, grade_level=grade, question_type=kind,
                        stem_md=stem, stem_plain=stem, answer_md=answer, solution_md=steps,
                        publish_status="published", difficulty=extra["difficulty"][sid]))
    db.flush()
    for sid, _, _, stem, answer, steps, _ in seed["bank"]:
        db.add(QuestionVersion(question_id=UUID(sid), version_no=1, stem_md=stem,
                               stem_plain=stem, answer_md=answer, solution_md=steps))
    for a,b,rel in seed["edges"]:
        db.add(KnowledgeEdge(source_id=UUID(a), target_id=UUID(b), relation_type=rel))
    for a,b in seed["map"]:
        db.add(ExamPointKnowledgeMap(exam_point_id=UUID(a), knowledge_id=UUID(b)))
    for a,b in seed["links"]:
        db.add(QuestionExamPoint(question_id=UUID(a), exam_point_id=UUID(b)))
    for group, kind in (("bank","question"),("points","exam_point")):
        for row in seed[group]:
            db.add(IndexOutbox(entity_type=kind, entity_id=UUID(row[0]), entity_version=1, op_type="upsert"))
