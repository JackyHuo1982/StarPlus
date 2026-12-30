"""Export reviewed teaching fields only. Run outside the build pipeline."""
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"android"))
from build_paths import connect_readonly

out = Path(sys.argv[1])
out.mkdir()
def save(name, obj):
    raw = json.dumps(obj, default=str, ensure_ascii=False, separators=(",",":"), allow_nan=False)
    (out/(name+".json")).write_bytes(raw.encode())
    print(name, len(obj), len(raw.encode()))

with connect_readonly() as db:
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    def rows(query):
        return db.execute(query+" order by 1,2").fetchall()

    q = " from questions q where publish_status='published' and license_scope in ('open_taxonomy','starplus_original') and current_version=1"
    p = " from exam_points p where status='published' and content_version=1 and syllabus_version='cn-math-taxonomy-2026'"
    save("bank", rows("select id,subject,grade_level,stem_md,answer_md,solution_md,question_type"+q))
    save("detail", rows("select id,stem_plain,content_hash"+q))
    save("points", rows("select id,subject,grade_level,name,definition_md,common_pitfalls,general_tips"+p))
    save("nodes", rows("select id,name,subject,grade_level from knowledge_nodes"))
    save("levels", rows("select id,node_level,grade_detail from knowledge_nodes"))
    edges = db.execute("select source_id,target_id,relation_type,weight from knowledge_edges order by 1,2,3").fetchall()
    save("edges",[r[:3] for r in edges])
    save("weights",[float(r[3]) for r in edges])
    save("map",rows("select exam_point_id,knowledge_id from exam_point_knowledge_map where is_primary"))
    save("links",rows("select question_id,exam_point_id from question_exam_points where question_ver=1 and question_id in (select id"+q+")"))
    extra = dict(difficulty={str(k):v for k,v in rows("select id,difficulty"+q)},
        versions={str(k):1 for k, in db.execute("select id"+q+" order by 1")},
        points={str(k):dict(code=c,hint=h) for k,c,h in rows("select id,code,distinguish_hint"+p)},
        nodes={str(k):dict(code=c,type=t,books=[]) for k,c,t in rows("select id,code,node_type from knowledge_nodes")},
        mistakes={},papers=[],pendingVectors=[],
        indexes=[dict(zip(("name","model","dimensions","status"),r)) for r in rows(
            "select index_name,embedding_model,embedding_dim,status from retrieval_state where index_name in ('haystack_questions_vec','haystack_exam_points_vec')")])
    for k,book,status,edition,grade,volume,chapter,page in rows(
            "select knowledge_id,textbook_id,status_label,edition,grade,volume,chapter_title,page_no from knowledge_textbook_refs join textbook_catalog on id=textbook_id"):
        if status=="K12-KGraph 章节索引":
            name=("一二三四五六七八九"[grade-1]+"年级" if grade else "")+volume
            label=f"K12-KGraph {edition} {name} {chapter}"
        else:
            label=" ".join(str(x) for x in (edition,grade,volume,chapter,page) if x)
        extra["nodes"][str(k)]["books"].append(label)
    extra["original_ids"]=[str(r[0]) for r in db.execute("select id"+q+" and license_scope='starplus_original' order by id")]
    for index in extra["indexes"]:
        if not index["model"]:
            raise ValueError("Missing embedding identity. Verify the original model before export.")
        configured=db.execute("select split_part(base_url,'/',3) from model_configs where role_key='embedding' and model_name=%s and enabled",(index["model"],)).fetchone()
        if not configured: raise ValueError("Missing configured embedding provider")
        index["provider"]=configured[0]
    save("textbooks",dict(
        books=db.execute("select id,sha256,stage,subject,subject_label,grade,volume,edition,status_label,is_revised_2022,pages from textbook_catalog where id in (select textbook_id from knowledge_textbook_refs) order by id").fetchall(),
        refs=db.execute("select knowledge_id,textbook_id,chapter_title,page_no,match_method,match_score from knowledge_textbook_refs order by knowledge_id,textbook_id,chapter_title").fetchall()))
    save("extra",extra)
    save("point_text",rows("select v.id,v.content from haystack_exam_points_vec v where v.id in (select id"+p+")"))
    for short,table,where in [("qv","haystack_questions_vec",q),("pv","haystack_exam_points_vec",p)]:
        sql = ("select v.id,vector_send(v.embedding) from "+table+
               " v where content_version=1 and v.id in (select id"+where+") order by 1")
        with db.cursor(name=short) as cur:
            cur.execute(sql)
            count = 0
            chunk = bytearray()
            for i,(uid,raw) in enumerate(cur):
                count += 1
                if raw[:4]!=struct.pack(">hh",768,0):
                    raise ValueError("Unexpected dimensions")
                chunk.extend(str(uid).encode("ascii")+struct.pack("<768f",*struct.unpack(">768f",raw[4:])))
                if (i+1)%5000==0:
                    (out/f"{short}-{i//5000}.bin").write_bytes(chunk)
                    chunk.clear()
            if chunk:
                (out/f"{short}-{i//5000}.bin").write_bytes(chunk)
            expected=len(extra["versions" if short=="qv" else "points"])
            if count==0 or count!=expected:
                raise ValueError(f"Missing vectors for {short}: exported {count}, expected {expected}")
            print(short,count)
