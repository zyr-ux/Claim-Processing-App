"""Support due dates on evidence requests."""

from alembic import op
import sqlalchemy as sa

revision = "0005_evidence_request_due_date"
down_revision = "0004_policy_source_pdf"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("evidence_requests", sa.Column("due_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("evidence_requests", "due_at")
