"""Add consented, provenance-backed memory and expiring chat context."""

from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "governed_memories",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("scope_type", sa.String(10), nullable=False),
        sa.Column("scope_id", sa.String(36), nullable=False),
        sa.Column("claim_id", sa.String(36), sa.ForeignKey("claims.id", ondelete="CASCADE"), nullable=True),
        sa.Column("owner_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=False),
        sa.Column("source_id", sa.String(36), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="1"),
        sa.Column("consent_granted", sa.Boolean(), nullable=False),
        sa.Column("sensitivity", sa.String(20), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("scope_type IN ('user', 'claim')", name="ck_memory_scope_type"),
        sa.CheckConstraint(
            "(scope_type = 'claim' AND claim_id = scope_id) OR "
            "(scope_type = 'user' AND claim_id IS NULL AND scope_id = owner_id)",
            name="ck_memory_scope_owner",
        ),
        sa.CheckConstraint("confidence BETWEEN 0 AND 1", name="ck_memory_confidence"),
        sa.CheckConstraint("consent_granted", name="ck_memory_consent"),
    )
    op.create_index("ix_governed_memories_scope_id", "governed_memories", ["scope_id"])
    op.create_index("ix_governed_memories_owner_id", "governed_memories", ["owner_id"])
    op.create_index("ix_governed_memories_claim_id", "governed_memories", ["claim_id"])
    op.create_index("ix_governed_memories_expires_at", "governed_memories", ["expires_at"])
    op.create_index("ix_memory_scope_active", "governed_memories", ["scope_type", "scope_id", "expires_at"])
    op.create_table(
        "chat_turns",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("claim_id", sa.String(36), sa.ForeignKey("claims.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("reference_import_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(10), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="ck_chat_turn_role"),
        sa.UniqueConstraint("job_id", "role", name="uq_chat_turn_job_role"),
    )
    op.create_index("ix_chat_turns_claim_id", "chat_turns", ["claim_id"])
    op.create_index("ix_chat_turns_actor_id", "chat_turns", ["actor_id"])
    op.create_index("ix_chat_turns_expires_at", "chat_turns", ["expires_at"])
    op.create_index("ix_chat_turn_context", "chat_turns", ["claim_id", "actor_id", "created_at"])


def downgrade() -> None:
    op.drop_table("chat_turns")
    op.drop_table("governed_memories")
