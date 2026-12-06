"""Retain rendered policy artifacts and section page maps."""

from alembic import op
import sqlalchemy as sa

revision = "0004_policy_source_pdf"
down_revision = "0003_m2_m3_workflows"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("policy_sources", sa.Column("pdf_bytes", sa.LargeBinary()))
    op.add_column("policy_sources", sa.Column("rendered_sha256", sa.String(64)))
    op.add_column("policy_sources", sa.Column("section_pages", sa.JSON()))


def downgrade() -> None:
    op.drop_column("policy_sources", "section_pages")
    op.drop_column("policy_sources", "rendered_sha256")
    op.drop_column("policy_sources", "pdf_bytes")
