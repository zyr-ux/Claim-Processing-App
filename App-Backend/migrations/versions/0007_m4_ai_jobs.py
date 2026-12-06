"""Extend the durable job queue for AI work."""

from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006_immutable_reference_and_assessment_rows"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "reference_import_jobs",
        sa.Column("claim_id", sa.String(36), nullable=True),
    )
    op.add_column(
        "reference_import_jobs",
        sa.Column("claim_revision", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_reference_import_jobs_claim_id_claims",
        "reference_import_jobs",
        "claims",
        ["claim_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_reference_import_jobs_claim_id", "reference_import_jobs", ["claim_id"]
    )
    op.create_check_constraint(
        "ck_reference_job_revision",
        "reference_import_jobs",
        "claim_revision IS NULL OR claim_revision >= 1",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_reference_job_revision", "reference_import_jobs", type_="check"
    )
    op.drop_index("ix_reference_import_jobs_claim_id", table_name="reference_import_jobs")
    op.drop_constraint(
        "fk_reference_import_jobs_claim_id_claims",
        "reference_import_jobs",
        type_="foreignkey",
    )
    op.drop_column("reference_import_jobs", "claim_revision")
    op.drop_column("reference_import_jobs", "claim_id")
