"""Persist versioned policy sources, retrieval chunks and assessments."""

from alembic import op
import pgvector.sqlalchemy
import sqlalchemy as sa

revision = "0002_m2_m3_reference_assessments"
down_revision = "0001_m0_m1_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "policy_sources",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("policy_id", sa.String(36), sa.ForeignKey("policies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("version", sa.String(40), nullable=False),
        sa.Column("source_name", sa.String(255), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("policy_id", "version", "sha256", name="uq_policy_source_hash"),
    )
    op.create_index("ix_policy_sources_policy_id", "policy_sources", ["policy_id"])
    op.create_table(
        "policy_chunks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("policy_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("policy_id", sa.String(36), sa.ForeignKey("policies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("chunk_id", sa.String(64), nullable=False),
        sa.Column("version", sa.String(40), nullable=False),
        sa.Column("section", sa.String(255), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding_model", sa.String(120)),
        sa.Column("embedding", pgvector.sqlalchemy.Vector(384)),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("source_id", "chunk_id", name="uq_policy_chunk_source_id"),
        sa.CheckConstraint("page_number >= 1", name="ck_policy_chunk_page_positive"),
        sa.CheckConstraint("effective_from <= effective_to", name="ck_policy_chunk_period"),
    )
    op.create_index("ix_policy_chunks_source_id", "policy_chunks", ["source_id"])
    op.create_index("ix_policy_chunks_policy_id", "policy_chunks", ["policy_id"])
    op.create_table(
        "claim_assessments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("claim_id", sa.String(36), sa.ForeignKey("claims.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("claim_revision", sa.Integer(), nullable=False),
        sa.Column("policy_id", sa.String(36), sa.ForeignKey("policies.id", ondelete="RESTRICT")),
        sa.Column("evidence_ids", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("claim_id", "version", name="uq_claim_assessment_version"),
        sa.CheckConstraint("version >= 1", name="ck_claim_assessment_version_positive"),
        sa.CheckConstraint("claim_revision >= 1", name="ck_claim_assessment_revision_positive"),
    )
    op.create_index("ix_claim_assessments_claim_id", "claim_assessments", ["claim_id"])


def downgrade() -> None:
    op.drop_index("ix_claim_assessments_claim_id", table_name="claim_assessments")
    op.drop_table("claim_assessments")
    op.drop_index("ix_policy_chunks_policy_id", table_name="policy_chunks")
    op.drop_index("ix_policy_chunks_source_id", table_name="policy_chunks")
    op.drop_table("policy_chunks")
    op.drop_index("ix_policy_sources_policy_id", table_name="policy_sources")
    op.drop_table("policy_sources")
