"""Expose review metadata without recoding free-text diagnoses or student IDs."""
from alembic import op

revision = "0002_reviews"
down_revision = "0001_catalog"


def upgrade():
    # Fresh installations run catalog migrations before sessions.install.
    op.execute("""
        CREATE TABLE IF NOT EXISTS sp_book(
            uid text, stem text, subject text, grade integer, question_id text, asset_id text,
            diagnosis text, due text, stage integer, PRIMARY KEY(uid,subject,grade,stem));
        CREATE FUNCTION starplus_diagnosis(raw text) RETURNS jsonb LANGUAGE sql IMMUTABLE AS $$
            SELECT CASE WHEN coalesce(raw,'') = '' THEN '{}'::jsonb
                        ELSE jsonb_build_object('summary',raw) END
        $$;
        ALTER TABLE sp_book
            ADD COLUMN ai_diagnosis jsonb GENERATED ALWAYS AS (starplus_diagnosis(diagnosis)) STORED,
            ADD COLUMN id uuid DEFAULT gen_random_uuid() NOT NULL UNIQUE;
        CREATE INDEX sp_book_due ON sp_book(uid,due);
        CREATE VIEW user_mistakes AS
            SELECT id,uid AS user_id,question_id,stem,subject,grade,asset_id,ai_diagnosis,
                   stage AS mastery_level, due::date AS next_review_at
            FROM sp_book
    """)


def downgrade():
    raise RuntimeError("Restore a pre-upgrade backup to downgrade.")
