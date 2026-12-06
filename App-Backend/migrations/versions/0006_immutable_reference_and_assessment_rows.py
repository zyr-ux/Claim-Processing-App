"""Enforce append-only reference and assessment records."""

from alembic import op

revision = "0006_immutable_reference_and_assessment_rows"
down_revision = "0005_evidence_request_due_date"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE varchar(128)")
    op.execute(
        """
        CREATE FUNCTION reject_immutable_row_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
        END;
        $$
        """
    )
    for table in (
        "policy_sources",
        "policy_chunks",
        "rate_card_items",
        "claim_assessments",
        "review_decisions",
    ):
        op.execute(
            f"CREATE TRIGGER {table}_append_only "
            f"BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION reject_immutable_row_mutation()"
        )
    op.execute(
        """
        CREATE FUNCTION protect_rate_card_version_identity() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' OR
               (NEW.name, NEW.source_name, NEW.source_sha256, NEW.imported_by, NEW.created_at)
               IS DISTINCT FROM
               (OLD.name, OLD.source_name, OLD.source_sha256, OLD.imported_by, OLD.created_at)
            THEN
                RAISE EXCEPTION 'rate_card_versions identity is immutable';
            END IF;
            RETURN NEW;
        END;
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER rate_card_versions_identity_immutable
        BEFORE UPDATE OR DELETE ON rate_card_versions
        FOR EACH ROW EXECUTE FUNCTION protect_rate_card_version_identity()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER rate_card_versions_identity_immutable ON rate_card_versions")
    op.execute("DROP FUNCTION protect_rate_card_version_identity()")
    for table in (
        "policy_sources",
        "policy_chunks",
        "rate_card_items",
        "claim_assessments",
        "review_decisions",
    ):
        op.execute(f"DROP TRIGGER {table}_append_only ON {table}")
    op.execute("DROP FUNCTION reject_immutable_row_mutation()")
