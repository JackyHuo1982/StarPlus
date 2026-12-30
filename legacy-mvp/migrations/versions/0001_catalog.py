"""Preserve legacy snapshots and backfill native, indexed catalogue metadata."""
from uuid import NAMESPACE_URL, uuid5

from alembic import op
import sqlalchemy as sa


revision = "0001_catalog"
down_revision = None


def upgrade():
    # Use the same UUIDs that earlier releases used for Haystack Document.id.
    connection = op.get_bind()
    op.execute("ALTER TABLE points ADD COLUMN id uuid")
    codes = connection.exec_driver_sql("SELECT code FROM points").scalars().all()
    if codes:
        connection.execute(sa.text("UPDATE points SET id=:id WHERE code=:code"), [
            {"code": code, "id": uuid5(NAMESPACE_URL, "starplus:point:" + code)} for code in codes
        ])
    op.execute("""
        CREATE FUNCTION starplus_point_list(raw text, label text)
        RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$
          SELECT CASE WHEN raw::jsonb ->> label IS NULL THEN '[]'::jsonb
                      ELSE jsonb_build_array(raw::jsonb ->> label) END
        $$;
        ALTER TABLE points
            ALTER COLUMN id SET DEFAULT gen_random_uuid(),
            ALTER COLUMN id SET NOT NULL,
            ADD UNIQUE (id),
            ADD COLUMN published jsonb GENERATED ALWAYS AS (live::jsonb) STORED,
            ADD COLUMN common_pitfalls jsonb GENERATED ALWAYS AS
                (starplus_point_list(live, 'pitfall')) STORED,
            ADD COLUMN general_tips jsonb GENERATED ALWAYS AS
                (starplus_point_list(live, 'tip')) STORED;
        CREATE INDEX points_published_gin ON points USING gin(published jsonb_path_ops);
        CREATE VIEW exam_points AS
            SELECT id,code,published->>'name' AS name,
                   coalesce(published->>'subject','数学') AS subject,
                   coalesce((published->>'grade')::integer,7) AS grade_level,
                   coalesce(published->>'syllabus','通用版') AS syllabus_version,
                   common_pitfalls,general_tips
              FROM points WHERE live IS NOT NULL;
        ALTER TABLE questions
            ADD COLUMN business_id uuid GENERATED ALWAYS AS
                (CASE WHEN id ~* '^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$'
                     THEN id::uuid ELSE md5('starplus:question:' || id)::uuid END) STORED UNIQUE,
            ADD COLUMN published jsonb GENERATED ALWAYS AS (live::jsonb) STORED,
            ADD COLUMN grade_level integer GENERATED ALWAYS AS (grade) STORED,
            ADD COLUMN question_type text GENERATED ALWAYS AS (live::jsonb->>'question_type') STORED,
            ADD COLUMN difficulty smallint GENERATED ALWAYS AS ((live::jsonb->>'difficulty')::smallint) STORED,
            ADD COLUMN stem_md text GENERATED ALWAYS AS (live::jsonb->>'stem') STORED,
            ADD COLUMN answer_md text GENERATED ALWAYS AS (live::jsonb->>'answer') STORED,
            ADD COLUMN solution_md text GENERATED ALWAYS AS (live::jsonb->>'solution') STORED,
            ADD COLUMN media_urls jsonb GENERATED ALWAYS AS
                (coalesce(live::jsonb->'media_urls', '[]'::jsonb)) STORED;
        CREATE INDEX questions_published_gin ON questions USING gin(published jsonb_path_ops);
        CREATE INDEX questions_live_scope ON questions(subject,grade,business_id) WHERE live IS NOT NULL;
        ALTER TABLE knowledge_nodes ADD COLUMN id uuid DEFAULT gen_random_uuid() NOT NULL UNIQUE,
            ADD COLUMN node_level smallint DEFAULT 3 NOT NULL;
        ALTER TABLE knowledge_edges ADD COLUMN weight real NOT NULL DEFAULT 1 CHECK(weight>0);
        ALTER TABLE exam_point_knowledge_map ADD COLUMN is_primary boolean NOT NULL DEFAULT false;
        CREATE INDEX knowledge_reverse ON knowledge_edges(target,relation);
        CREATE INDEX point_map_by_node ON exam_point_knowledge_map(node_code);
        ALTER TABLE question_exam_points
            ADD COLUMN confidence real DEFAULT 1.0 NOT NULL CHECK(confidence BETWEEN 0 AND 1),
            ADD COLUMN tagged_by text DEFAULT 'editor' NOT NULL;
    """)


def downgrade():
    raise RuntimeError("This additive migration retains original columns. Restore the pre-upgrade backup to downgrade.")
