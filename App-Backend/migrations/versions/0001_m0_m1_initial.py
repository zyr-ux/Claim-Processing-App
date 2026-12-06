"""Initial PostgreSQL foundation and claim workflow schema."""

from alembic import op
import sqlalchemy as sa

revision = "0001_m0_m1_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("full_name", sa.String(120), nullable=False),
        sa.Column("password_hash", sa.String(512), nullable=False),
        sa.Column("role", sa.String(30), nullable=False),
        sa.Column("insurer_id", sa.String(80)),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('claimant', 'adjuster', 'supervisor', 'reference_admin')",
            name="ck_user_role",
        ),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_insurer_id", "users", ["insurer_id"])
    op.create_index("ix_users_role", "users", ["role"])
    op.create_table(
        "login_throttles",
        sa.Column("principal_hash", sa.LargeBinary(32), primary_key=True),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("blocked_until", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "policies",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("insurer_id", sa.String(80), nullable=False),
        sa.Column("policy_number", sa.String(40), nullable=False),
        sa.Column("vehicle_registration", sa.String(20), nullable=False),
        sa.Column("named_insured", sa.String(120), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=False),
        sa.Column("version", sa.String(40), nullable=False),
        sa.Column("voluntary_excess_paise", sa.Integer(), nullable=False),
        sa.Column("young_driver_excess", sa.Boolean(), nullable=False),
        sa.Column("use_type", sa.String(30), nullable=False),
        sa.Column("period_limit_paise", sa.Integer(), nullable=False),
        sa.UniqueConstraint(
            "policy_number", "version", name="uq_policy_number_version"
        ),
        sa.CheckConstraint("effective_from <= effective_to", name="ck_policy_period"),
        sa.CheckConstraint(
            "voluntary_excess_paise >= 0", name="ck_policy_excess_nonnegative"
        ),
        sa.CheckConstraint(
            "period_limit_paise >= 0", name="ck_policy_limit_nonnegative"
        ),
    )
    op.create_index("ix_policies_insurer_id", "policies", ["insurer_id"])
    op.create_index(
        "ix_policies_vehicle_registration", "policies", ["vehicle_registration"]
    )
    op.create_index("ix_policies_policy_number", "policies", ["policy_number"])
    op.create_table(
        "sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("token_hash", sa.LargeBinary(32), nullable=False),
        sa.Column("csrf_hash", sa.LargeBinary(32), nullable=False),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_sessions_expires_at", "sessions", ["expires_at"])
    op.create_index("ix_sessions_token_hash", "sessions", ["token_hash"], unique=True)
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_table(
        "claims",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "claimant_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "policy_id",
            sa.String(36),
            sa.ForeignKey("policies.id", ondelete="RESTRICT"),
        ),
        sa.Column("policy_number", sa.String(40), nullable=False),
        sa.Column("vehicle_registration", sa.String(20), nullable=False),
        sa.Column("incident_date", sa.Date(), nullable=False),
        sa.Column(
            "incident_type", sa.String(20), server_default="collision", nullable=False
        ),
        sa.Column("incident_time", sa.Time(), nullable=False),
        sa.Column("incident_description", sa.Text(), nullable=False),
        sa.Column("incident_location", sa.String(300), nullable=False),
        sa.Column("driver_name", sa.String(120), nullable=False),
        sa.Column("driver_license_number", sa.String(80)),
        sa.Column("third_party_involved", sa.Boolean(), nullable=False),
        sa.Column(
            "police_report_required",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column("third_party_contact", sa.String(300)),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("review_flags", sa.JSON(), nullable=False),
        sa.Column("assigned_adjuster_id", sa.String(36), sa.ForeignKey("users.id")),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("revision >= 1", name="ck_claim_revision_positive"),
        sa.CheckConstraint(
            """status IN ('draft', 'submitted', 'validating', 'pending_information', 'under_assessment', 'pending_review', 'approved_for_progression', 'returned_for_information', 'escalated', 'closed')""",
            name="ck_claim_status",
        ),
    )
    op.create_index("ix_claims_policy_id", "claims", ["policy_id"])
    op.create_index(
        "ix_claims_assigned_adjuster_id", "claims", ["assigned_adjuster_id"]
    )
    op.create_index("ix_claims_policy_number", "claims", ["policy_number"])
    op.create_index("ix_claims_status", "claims", ["status"])
    op.create_index("ix_claims_claimant_id", "claims", ["claimant_id"])
    op.create_table(
        "idempotency_records",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "actor_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("operation", sa.String(80), nullable=False),
        sa.Column("scope_id", sa.String(36), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("response_body", sa.JSON()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "actor_id",
            "operation",
            "scope_id",
            "idempotency_key",
            name="uq_idempotency_actor_operation_scope_key",
        ),
    )
    op.create_index(
        "ix_idempotency_records_actor_id", "idempotency_records", ["actor_id"]
    )
    op.create_table(
        "claim_revisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "claim_id",
            sa.String(36),
            sa.ForeignKey("claims.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column(
            "actor_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("claim_id", "revision", name="uq_claim_revision_number"),
    )
    op.create_index("ix_claim_revisions_claim_id", "claim_revisions", ["claim_id"])
    op.create_table(
        "evidence",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "claim_id",
            sa.String(36),
            sa.ForeignKey("claims.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "uploaded_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("object_key", sa.String(80), nullable=False, unique=True),
        sa.Column("original_name", sa.String(255), nullable=False),
        sa.Column("category", sa.String(32), server_default="other", nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        "ck_evidence_size", "evidence", "size_bytes BETWEEN 1 AND 12582912"
    )
    op.create_index("ix_evidence_claim_id", "evidence", ["claim_id"])
    op.create_table(
        "evidence_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "claim_id",
            sa.String(36),
            sa.ForeignKey("claims.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "requested_by",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("checklist", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("response_text", sa.Text()),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("responded_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_evidence_requests_claim_id", "evidence_requests", ["claim_id"])
    op.create_table(
        "audit_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "actor_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "claim_id", sa.String(36), sa.ForeignKey("claims.id", ondelete="SET NULL")
        ),
        sa.Column("operation", sa.String(80), nullable=False),
        sa.Column("reason", sa.String(1000)),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_audit_events_actor_id", "audit_events", ["actor_id"])
    op.create_index("ix_audit_events_claim_id", "audit_events", ["claim_id"])


def downgrade() -> None:
    op.drop_table("audit_events")
    op.drop_index("ix_evidence_requests_claim_id", table_name="evidence_requests")
    op.drop_table("evidence_requests")
    op.drop_index("ix_evidence_claim_id", table_name="evidence")
    op.drop_table("evidence")
    op.drop_index("ix_claim_revisions_claim_id", table_name="claim_revisions")
    op.drop_table("claim_revisions")
    op.drop_index("ix_idempotency_records_actor_id", table_name="idempotency_records")
    op.drop_table("idempotency_records")
    for index_name in (
        "ix_claims_policy_id",
        "ix_claims_assigned_adjuster_id",
        "ix_claims_policy_number",
        "ix_claims_status",
        "ix_claims_claimant_id",
    ):
        op.drop_index(index_name, table_name="claims")
    op.drop_table("claims")
    for index_name in (
        "ix_sessions_expires_at",
        "ix_sessions_token_hash",
        "ix_sessions_user_id",
    ):
        op.drop_index(index_name, table_name="sessions")
    op.drop_table("sessions")
    for index_name in (
        "ix_policies_insurer_id",
        "ix_policies_vehicle_registration",
        "ix_policies_policy_number",
    ):
        op.drop_index(index_name, table_name="policies")
    op.drop_table("policies")
    op.drop_table("login_throttles")
    for index_name in ("ix_users_email", "ix_users_insurer_id", "ix_users_role"):
        op.drop_index(index_name, table_name="users")
    op.drop_table("users")
