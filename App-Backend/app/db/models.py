from datetime import date, datetime, time
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    LargeBinary,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
    Index,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from pgvector.sqlalchemy import Vector

from app.db.base import Base


def new_id() -> str:
    return str(uuid4())


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('claimant', 'adjuster', 'supervisor', 'reference_admin')",
            name="ck_user_role",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(512))
    role: Mapped[str] = mapped_column(String(30), index=True)
    insurer_id: Mapped[str | None] = mapped_column(String(80), index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ServerSession(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary(32), unique=True, index=True)
    csrf_hash: Mapped[bytes] = mapped_column(LargeBinary(32))
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class LoginThrottle(Base):
    __tablename__ = "login_throttles"

    principal_hash: Mapped[bytes] = mapped_column(LargeBinary(32), primary_key=True)
    failures: Mapped[int] = mapped_column(Integer, default=0)
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    blocked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Policy(Base):
    __tablename__ = "policies"
    __table_args__ = (
        UniqueConstraint("policy_number", "version", name="uq_policy_number_version"),
        Index(
            "uq_active_policy_per_insurer",
            "insurer_id",
            "policy_number",
            unique=True,
            postgresql_where=text("active"),
        ),
        CheckConstraint("effective_from <= effective_to", name="ck_policy_period"),
        CheckConstraint(
            "voluntary_excess_paise >= 0", name="ck_policy_excess_nonnegative"
        ),
        CheckConstraint("period_limit_paise >= 0", name="ck_policy_limit_nonnegative"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    insurer_id: Mapped[str] = mapped_column(String(80), index=True)
    policy_number: Mapped[str] = mapped_column(String(40), index=True)
    vehicle_registration: Mapped[str] = mapped_column(String(20), index=True)
    named_insured: Mapped[str] = mapped_column(String(120))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date] = mapped_column(Date)
    version: Mapped[str] = mapped_column(String(40), default="1.0")
    voluntary_excess_paise: Mapped[int] = mapped_column(Integer, default=0)
    young_driver_excess: Mapped[bool] = mapped_column(Boolean, default=False)
    use_type: Mapped[str] = mapped_column(String(30), default="private")
    period_limit_paise: Mapped[int] = mapped_column(Integer, default=30_000_000)
    active: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class PolicySource(Base):
    __tablename__ = "policy_sources"
    __table_args__ = (
        UniqueConstraint("policy_id", "version", "sha256", name="uq_policy_source_hash"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    policy_id: Mapped[str] = mapped_column(ForeignKey("policies.id", ondelete="RESTRICT"), index=True)
    version: Mapped[str] = mapped_column(String(40))
    source_name: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    source_text: Mapped[str] = mapped_column(Text)
    pdf_bytes: Mapped[bytes | None] = mapped_column(LargeBinary)
    rendered_sha256: Mapped[str | None] = mapped_column(String(64))
    section_pages: Mapped[dict[str, int] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PolicyChunk(Base):
    __tablename__ = "policy_chunks"
    __table_args__ = (
        UniqueConstraint("source_id", "chunk_id", name="uq_policy_chunk_source_id"),
        CheckConstraint("page_number >= 1", name="ck_policy_chunk_page_positive"),
        CheckConstraint(
            "effective_from <= effective_to", name="ck_policy_chunk_period"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source_id: Mapped[str] = mapped_column(ForeignKey("policy_sources.id", ondelete="CASCADE"), index=True)
    policy_id: Mapped[str] = mapped_column(ForeignKey("policies.id", ondelete="RESTRICT"), index=True)
    chunk_id: Mapped[str] = mapped_column(String(64))
    version: Mapped[str] = mapped_column(String(40))
    section: Mapped[str] = mapped_column(String(255))
    page_number: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    embedding_model: Mapped[str | None] = mapped_column(String(120))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(384))
    effective_from: Mapped[date] = mapped_column(Date)
    effective_to: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClaimAssessment(Base):
    __tablename__ = "claim_assessments"
    __table_args__ = (
        UniqueConstraint("claim_id", "version", name="uq_claim_assessment_version"),
        CheckConstraint("version >= 1", name="ck_claim_assessment_version_positive"),
        CheckConstraint("claim_revision >= 1", name="ck_claim_assessment_revision_positive"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id", ondelete="RESTRICT"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    claim_revision: Mapped[int] = mapped_column(Integer)
    policy_id: Mapped[str | None] = mapped_column(ForeignKey("policies.id", ondelete="RESTRICT"))
    evidence_ids: Mapped[list[str]] = mapped_column(JSON)
    result: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RateCardVersion(Base):
    __tablename__ = "rate_card_versions"
    __table_args__ = (
        UniqueConstraint("name", "source_sha256", name="uq_rate_card_source"),
        Index(
            "uq_single_active_rate_card",
            text("(active)"),
            unique=True,
            postgresql_where=text("active"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(80))
    source_name: Mapped[str] = mapped_column(String(255))
    source_sha256: Mapped[str] = mapped_column(String(64))
    active: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    imported_by: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RateCardItem(Base):
    __tablename__ = "rate_card_items"
    __table_args__ = (
        UniqueConstraint("version_id", "item_code", name="uq_rate_card_item_code"),
        CheckConstraint("parts_inr >= 0", name="ck_rate_card_parts_nonnegative"),
        CheckConstraint("labour_hours >= 0", name="ck_rate_card_hours_nonnegative"),
        CheckConstraint("labour_rate_inr_per_hour >= 0", name="ck_rate_card_labour_nonnegative"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    version_id: Mapped[str] = mapped_column(ForeignKey("rate_card_versions.id", ondelete="CASCADE"), index=True)
    item_code: Mapped[str] = mapped_column(String(40))
    component: Mapped[str] = mapped_column(String(120))
    repair_action: Mapped[str] = mapped_column(String(40))
    parts_inr: Mapped[Any] = mapped_column(Numeric(12, 2))
    labour_hours: Mapped[Any] = mapped_column(Numeric(8, 2))
    labour_rate_inr_per_hour: Mapped[Any] = mapped_column(Numeric(12, 2))


class ReferenceImportJob(Base):
    __tablename__ = "reference_import_jobs"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed')", name="ck_reference_job_status"),
        CheckConstraint("attempts >= 0", name="ck_reference_job_attempts"),
        CheckConstraint("claim_revision IS NULL OR claim_revision >= 1", name="ck_reference_job_revision"),
        UniqueConstraint("actor_id", "kind", "idempotency_key", name="uq_reference_job_idempotency"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    claim_id: Mapped[str | None] = mapped_column(ForeignKey("claims.id", ondelete="CASCADE"), index=True)
    claim_revision: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(40))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    input_data: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20), default="queued", server_default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


AIJob = ReferenceImportJob


class GovernedMemory(Base):
    __tablename__ = "governed_memories"
    __table_args__ = (
        CheckConstraint("scope_type IN ('user', 'claim')", name="ck_memory_scope_type"),
        CheckConstraint(
            "(scope_type = 'claim' AND claim_id = scope_id) OR "
            "(scope_type = 'user' AND claim_id IS NULL AND scope_id = owner_id)",
            name="ck_memory_scope_owner",
        ),
        CheckConstraint("confidence BETWEEN 0 AND 1", name="ck_memory_confidence"),
        CheckConstraint("consent_granted", name="ck_memory_consent"),
        Index("ix_memory_scope_active", "scope_type", "scope_id", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    scope_type: Mapped[str] = mapped_column(String(10))
    scope_id: Mapped[str] = mapped_column(String(36), index=True)
    claim_id: Mapped[str | None] = mapped_column(ForeignKey("claims.id", ondelete="CASCADE"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(64))
    value: Mapped[dict[str, Any]] = mapped_column(JSON)
    source_type: Mapped[str] = mapped_column(String(32))
    source_id: Mapped[str] = mapped_column(String(36))
    confidence: Mapped[float] = mapped_column(default=1.0)
    consent_granted: Mapped[bool] = mapped_column(Boolean)
    sensitivity: Mapped[str] = mapped_column(String(20), default="standard")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class ChatTurn(Base):
    __tablename__ = "chat_turns"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant')", name="ck_chat_turn_role"),
        UniqueConstraint("job_id", "role", name="uq_chat_turn_job_role"),
        Index("ix_chat_turn_context", "claim_id", "actor_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("reference_import_jobs.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(10))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class ReviewDecision(Base):
    __tablename__ = "review_decisions"
    __table_args__ = (
        UniqueConstraint("claim_id", "expected_revision", name="uq_review_decision_revision"),
        CheckConstraint("decision IN ('approve_for_progression', 'return_for_information', 'escalate', 'close')", name="ck_review_decision_value"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id", ondelete="RESTRICT"), index=True)
    assessment_id: Mapped[str] = mapped_column(ForeignKey("claim_assessments.id", ondelete="RESTRICT"))
    expected_revision: Mapped[int] = mapped_column(Integer)
    decision: Mapped[str] = mapped_column(String(40))
    rationale: Mapped[str] = mapped_column(String(2000))
    override_details: Mapped[str | None] = mapped_column(String(2000))
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClaimNote(Base):
    __tablename__ = "claim_notes"
    __table_args__ = (CheckConstraint("audience IN ('internal', 'claimant')", name="ck_claim_note_audience"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    claim_id: Mapped[str] = mapped_column(ForeignKey("claims.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    audience: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(String(4000))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Claim(Base):
    __tablename__ = "claims"
    __table_args__ = (
        CheckConstraint("revision >= 1", name="ck_claim_revision_positive"),
        CheckConstraint(
            """status IN ('draft', 'submitted', 'validating', 'pending_information', 'under_assessment', 'pending_review', 'approved_for_progression', 'returned_for_information', 'escalated', 'closed')""",
            name="ck_claim_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    claimant_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    policy_id: Mapped[str | None] = mapped_column(
        ForeignKey("policies.id", ondelete="RESTRICT"), index=True
    )
    policy_number: Mapped[str] = mapped_column(String(40), index=True)
    vehicle_registration: Mapped[str] = mapped_column(String(20))
    incident_date: Mapped[date] = mapped_column(Date)
    incident_type: Mapped[str] = mapped_column(
        String(20), default="collision", server_default="collision"
    )
    incident_time: Mapped[time] = mapped_column(Time)
    incident_description: Mapped[str] = mapped_column(Text)
    incident_location: Mapped[str] = mapped_column(String(300))
    driver_name: Mapped[str] = mapped_column(String(120))
    driver_license_number: Mapped[str | None] = mapped_column(String(80))
    third_party_involved: Mapped[bool] = mapped_column(Boolean, default=False)
    police_report_required: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    third_party_contact: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(40), default="draft", index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    review_flags: Mapped[list[str]] = mapped_column(JSON, default=list)
    assigned_adjuster_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), index=True
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    evidence: Mapped[list["Evidence"]] = relationship(
        back_populates="claim", cascade="all, delete-orphan"
    )


class ClaimRevision(Base):
    __tablename__ = "claim_revisions"
    __table_args__ = (
        UniqueConstraint("claim_id", "revision", name="uq_claim_revision_number"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    claim_id: Mapped[str] = mapped_column(
        ForeignKey("claims.id", ondelete="CASCADE"), index=True
    )
    revision: Mapped[int] = mapped_column(Integer)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Evidence(Base):
    __tablename__ = "evidence"
    __table_args__ = (
        CheckConstraint("size_bytes BETWEEN 1 AND 12582912", name="ck_evidence_size"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    claim_id: Mapped[str] = mapped_column(
        ForeignKey("claims.id", ondelete="CASCADE"), index=True
    )
    uploaded_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    object_key: Mapped[str] = mapped_column(String(80), unique=True)
    original_name: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(
        String(32), default="other", server_default="other"
    )
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    claim: Mapped[Claim] = relationship(back_populates="evidence")


class EvidenceRequest(Base):
    __tablename__ = "evidence_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    claim_id: Mapped[str] = mapped_column(
        ForeignKey("claims.id", ondelete="CASCADE"), index=True
    )
    requested_by: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    checklist: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(String(1000))
    response_text: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open")
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    actor_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    claim_id: Mapped[str | None] = mapped_column(
        ForeignKey("claims.id", ondelete="SET NULL"), index=True
    )
    operation: Mapped[str] = mapped_column(String(80))
    reason: Mapped[str | None] = mapped_column(String(1000))
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = (
        UniqueConstraint(
            "actor_id",
            "operation",
            "scope_id",
            "idempotency_key",
            name="uq_idempotency_actor_operation_scope_key",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    actor_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    operation: Mapped[str] = mapped_column(String(80))
    scope_id: Mapped[str] = mapped_column(String(36))
    idempotency_key: Mapped[str] = mapped_column(String(128))
    payload_hash: Mapped[str] = mapped_column(String(64))
    response_body: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
