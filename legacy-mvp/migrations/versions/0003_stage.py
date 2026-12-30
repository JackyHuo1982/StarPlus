"""Preserve grades, backfill both vector stores, and journal publication changes."""
from alembic import op

revision = "0003_stage"
down_revision = "0002_reviews"


def upgrade():
    connection = op.get_bind()
    tables = ("points", "questions", "question_exam_points", "exam_point_knowledge_map")

    def counts():
        return tuple(connection.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar_one()
                     for table in tables)

    before = counts()
    op.execute("""
        CREATE FUNCTION starplus_stage(n integer) RETURNS text LANGUAGE sql IMMUTABLE STRICT AS $$
            SELECT CASE WHEN n BETWEEN 1 AND 6 THEN 'primary'
                        WHEN n BETWEEN 7 AND 9 THEN 'junior_high'
                        WHEN n BETWEEN 10 AND 12 THEN 'high_school' END
        $$;
        ALTER TABLE points ADD COLUMN school_stage text GENERATED ALWAYS AS
            (CASE WHEN live IS NOT NULL THEN starplus_stage(coalesce((live::jsonb->>'grade')::integer,7)) END) STORED;
        ALTER TABLE questions ADD COLUMN school_stage text GENERATED ALWAYS AS (starplus_stage(grade)) STORED;
        ALTER TABLE knowledge_nodes ADD COLUMN school_stage text GENERATED ALWAYS AS (starplus_stage(grade)) STORED;
        CREATE INDEX points_stage ON points((coalesce(published->>'subject','数学')), school_stage)
            WHERE live IS NOT NULL;
        CREATE INDEX questions_stage ON questions(subject,school_stage) WHERE live IS NOT NULL;
        CREATE OR REPLACE VIEW exam_points AS
            SELECT id,code,published->>'name' AS name,
                   coalesce(published->>'subject','数学') AS subject,
                   coalesce((published->>'grade')::integer,7) AS grade_level,
                   coalesce(published->>'syllabus','通用版') AS syllabus_version,
                   common_pitfalls,general_tips,school_stage
            FROM points WHERE live IS NOT NULL;

        CREATE TABLE retrieval_pending(
            kind text NOT NULL, entity text NOT NULL, event_id uuid NOT NULL DEFAULT gen_random_uuid(),
            attempts integer NOT NULL DEFAULT 0, created timestamptz DEFAULT now(),
            PRIMARY KEY(kind,entity)
        );
        CREATE FUNCTION starplus_queue_document() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE key text;
        BEGIN
            IF TG_OP='UPDATE' AND NEW.live IS NOT DISTINCT FROM OLD.live THEN RETURN NEW; END IF;
            IF TG_OP='INSERT' AND NEW.live IS NULL THEN RETURN NEW; END IF;
            IF TG_TABLE_NAME='points' THEN key=NEW.code; ELSE key=NEW.id; END IF;
            INSERT INTO retrieval_pending(kind,entity) VALUES(TG_TABLE_NAME,key)
                ON CONFLICT(kind,entity) DO UPDATE SET event_id=gen_random_uuid(), attempts=0,created=now();
            RETURN NEW;
        END $$;
        CREATE TRIGGER queue_points AFTER INSERT OR UPDATE OF live ON points
            FOR EACH ROW EXECUTE FUNCTION starplus_queue_document();
        CREATE TRIGGER queue_questions AFTER INSERT OR UPDATE OF live ON questions
            FOR EACH ROW EXECUTE FUNCTION starplus_queue_document();
        CREATE FUNCTION starplus_queue_mapping() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE key text;
        BEGIN
            IF TG_OP='DELETE' THEN key=OLD.point_code; ELSE key=NEW.point_code; END IF;
            INSERT INTO retrieval_pending(kind,entity)
                SELECT 'points',key UNION ALL
                SELECT 'questions',question_id FROM question_exam_points WHERE point_code=key
                ON CONFLICT(kind,entity) DO UPDATE SET event_id=gen_random_uuid(),attempts=0,created=now();
            RETURN NULL;
        END $$;
        CREATE TRIGGER queue_mapping AFTER INSERT OR DELETE ON exam_point_knowledge_map
            FOR EACH ROW EXECUTE FUNCTION starplus_queue_mapping();
        CREATE TABLE retrieval_previous(encoder text NOT NULL, saved timestamptz DEFAULT now());
    """)
    for table, source, key in (("haystack_questions_vec", "questions", "business_id"),
                               ("haystack_exam_points_vec", "points", "id")):
        if not connection.exec_driver_sql(f"SELECT to_regclass('{table}')").scalar_one():
            continue
        # The embedding is unchanged. Populate the filter before making the
        # migration visible to readers. Stale revisions are rebuilt on sync.
        op.execute(f"""
            UPDATE {table} v
            SET meta=jsonb_set(v.meta,'{{school_stage}}',to_jsonb(b.school_stage),true)
            FROM {source} b
            WHERE b.{key}::text=v.id AND b.live IS NOT NULL AND b.school_stage IS NOT NULL
        """)
        missing = connection.exec_driver_sql(f"""
            SELECT count(*) FROM {table} v JOIN {source} b ON b.{key}::text=v.id
            WHERE b.live IS NOT NULL AND v.meta->>'school_stage' IS DISTINCT FROM b.school_stage
        """).scalar_one()
        if missing:
            raise RuntimeError("向量学段迁移核验失败。")
    if counts() != before:
        raise RuntimeError("迁移中题库或关联数量发生变化。")
    if connection.exec_driver_sql("""
        SELECT count(*) FROM question_exam_points a
        LEFT JOIN questions q ON a.question_id=q.id AND a.version=q.version
        LEFT JOIN points p ON p.code=a.point_code
        WHERE q.live IS NULL OR p.live IS NULL
    """).scalar_one():
        raise RuntimeError("已发布题目和考点的关联版本不完整。")


def downgrade():
    raise RuntimeError("Restore the pre-migration backup to downgrade.")
