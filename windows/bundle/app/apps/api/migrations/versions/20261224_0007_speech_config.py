"""Isolated single-row speech settings. Existing model rows are not touched."""
from alembic import op
import sqlalchemy as sa

revision = "20261224_0007"
down_revision = "20261222_0006"
branch_labels = None
depends_on = None


def upgrade():
    table = op.create_table(
        "speech_config",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("voice", sa.String(128), nullable=False),
        sa.Column("rate", sa.Float(), nullable=False),
        sa.Column("autoplay", sa.Boolean(), nullable=False),
        sa.Column("cache_enabled", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("api_key_encrypted", sa.Text(), nullable=False),
        sa.CheckConstraint("id = 1", name="chk_speech_singleton"),
    )
    op.bulk_insert(table, [dict(id=1, enabled=True, voice="longanhuan_v3.1", rate=1.0,
                               autoplay=False, cache_enabled=True, version=1, api_key_encrypted="")])


def downgrade():
    op.drop_table("speech_config")
