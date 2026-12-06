"""Reference imports, rate cards and human review workflow."""

from alembic import op
import sqlalchemy as sa

revision = "0003_m2_m3_workflows"
down_revision = "0002_m2_m3_reference_assessments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("policies", sa.Column("active", sa.Boolean(), server_default="false", nullable=False))
    op.execute(
        """
        WITH ranked_policies AS (
            SELECT id,
                   row_number() OVER (
                       PARTITION BY insurer_id, policy_number
                       ORDER BY effective_from DESC, version DESC
                   ) AS position
            FROM policies
        )
        UPDATE policies
        SET active = (ranked_policies.position = 1)
        FROM ranked_policies
        WHERE policies.id = ranked_policies.id
        """
    )
    op.create_index(
        "uq_active_policy_per_insurer",
        "policies",
        ["insurer_id", "policy_number"],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    op.create_table(
        "rate_card_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("source_name", sa.String(255), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("imported_by", sa.String(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("name", "source_sha256", name="uq_rate_card_source"),
    )
    op.create_table(
        "rate_card_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("version_id", sa.String(36), sa.ForeignKey("rate_card_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_code", sa.String(40), nullable=False),
        sa.Column("component", sa.String(120), nullable=False),
        sa.Column("repair_action", sa.String(40), nullable=False),
        sa.Column("parts_inr", sa.Numeric(12, 2), nullable=False),
        sa.Column("labour_hours", sa.Numeric(8, 2), nullable=False),
        sa.Column("labour_rate_inr_per_hour", sa.Numeric(12, 2), nullable=False),
        sa.UniqueConstraint("version_id", "item_code", name="uq_rate_card_item_code"),
        sa.CheckConstraint("parts_inr >= 0", name="ck_rate_card_parts_nonnegative"),
        sa.CheckConstraint("labour_hours >= 0", name="ck_rate_card_hours_nonnegative"),
        sa.CheckConstraint("labour_rate_inr_per_hour >= 0", name="ck_rate_card_labour_nonnegative"),
    )
    op.create_index("ix_rate_card_items_version_id", "rate_card_items", ["version_id"])
    op.create_index(
        "uq_single_active_rate_card",
        "rate_card_versions",
        [sa.text("(active)")],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    op.create_table(
        "reference_import_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("input_data", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), server_default="queued", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("result", sa.JSON()),
        sa.Column("error_code", sa.String(80)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("actor_id", "kind", "idempotency_key", name="uq_reference_job_idempotency"),
        sa.CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed')", name="ck_reference_job_status"),
        sa.CheckConstraint("attempts >= 0", name="ck_reference_job_attempts"),
    )
    op.create_index("ix_reference_import_jobs_status", "reference_import_jobs", ["status"])
    op.create_table(
        "review_decisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("claim_id", sa.String(36), sa.ForeignKey("claims.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("assessment_id", sa.String(36), sa.ForeignKey("claim_assessments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("expected_revision", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(40), nullable=False),
        sa.Column("rationale", sa.String(2000), nullable=False),
        sa.Column("override_details", sa.String(2000)),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("claim_id", "expected_revision", name="uq_review_decision_revision"),
        sa.CheckConstraint("decision IN ('approve_for_progression', 'return_for_information', 'escalate', 'close')", name="ck_review_decision_value"),
    )
    op.create_index("ix_review_decisions_claim_id", "review_decisions", ["claim_id"])
    op.create_table(
        "claim_notes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("claim_id", sa.String(36), sa.ForeignKey("claims.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("audience", sa.String(20), nullable=False),
        sa.Column("content", sa.String(4000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("audience IN ('internal', 'claimant')", name="ck_claim_note_audience"),
    )
    op.create_index("ix_claim_notes_claim_id", "claim_notes", ["claim_id"])


def downgrade() -> None:
    op.drop_index("ix_claim_notes_claim_id", table_name="claim_notes")
    op.drop_table("claim_notes")
    op.drop_index("ix_review_decisions_claim_id", table_name="review_decisions")
    op.drop_table("review_decisions")
    op.drop_index("ix_reference_import_jobs_status", table_name="reference_import_jobs")
    op.drop_table("reference_import_jobs")
    op.drop_index("ix_rate_card_items_version_id", table_name="rate_card_items")
    op.drop_index("uq_single_active_rate_card", table_name="rate_card_versions")
    op.drop_table("rate_card_items")
    op.drop_table("rate_card_versions")
    op.drop_index("uq_active_policy_per_insurer", table_name="policies")
    op.drop_column("policies", "active")
