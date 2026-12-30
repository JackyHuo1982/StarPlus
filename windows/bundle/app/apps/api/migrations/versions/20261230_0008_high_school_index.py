"""Allow undated high school chapter indexes without inventing a grade or page."""
from alembic import op

revision = "20261230_0008"
down_revision = "20261224_0007"
branch_labels = None
depends_on = None

OLD_STAGE = "stage IN ('primary', 'junior_high')"
OLD_GRADE = "grade BETWEEN 1 AND 12"
HIGH = "(stage = 'high_school' AND grade = 0 AND pages = 0 AND status_label = 'K12-KGraph 章节索引')"


def constraints(newer):
    return f"""ALTER TABLE textbook_catalog
        DROP CONSTRAINT chk_textbook_catalog_stage,
        DROP CONSTRAINT chk_textbook_catalog_grade,
        ADD CONSTRAINT chk_textbook_catalog_stage CHECK ({OLD_STAGE}{" OR "+HIGH if newer else ""}),
        ADD CONSTRAINT chk_textbook_catalog_grade CHECK ({OLD_GRADE}{" OR "+HIGH if newer else ""})"""


def upgrade():
    op.execute(constraints(True))


def downgrade():
    op.execute(constraints(False))
