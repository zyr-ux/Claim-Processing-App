from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import Actor, get_actor, require_csrf, require_roles
from app.db.models import AuditEvent, Claim, ClaimAssessment, EvidenceRequest, Policy, ReviewDecision, User
from app.db.session import get_db
from app.schemas.claim import (
    AssignmentInput,
    ClaimDeleteInput,
    ClaimCreate,
    ClaimPage,
    ClaimPolicyOption,
    ClaimRead,
    ClaimResponseInput,
    ClaimUpdate,
    EvidenceRequestInput,
    EvidenceRequestRead,
    SubmitClaim,
    TimelineEvent,
)
from app.schemas.policy import PolicySearchInput, PolicySearchResult
from app.schemas.assessment import AssessmentInput, AssessmentRead
from app.schemas.ai_jobs import AIJobRead, ChatJobInput, ImageObservationJobInput
from app.schemas.review import ReviewDecisionInput, ReviewDecisionRead
from app.repositories.claims import get_scoped_claim, scoped_claims
from app.services.claim_validation import validate_submission
from app.services.idempotency import reserve_idempotency
from app.services.revisions import record_claim_revision
from app.retrieval.retriever import retrieve_policy_context
from app.services.assessments import create_assessment
from app.services.reviews import decide_review
from app.db.models import Evidence
from app.services.ai_jobs import enqueue_ai_job, get_ai_job
from app.services.file_storage import delete_upload

router = APIRouter(prefix="/claims", tags=["claims"])


@router.get("/policies/mine", response_model=list[ClaimPolicyOption])
def list_claimant_policies(
    actor: Actor = Depends(require_roles("claimant")),
    db: Session = Depends(get_db),
):
    claimant = db.get(User, actor.id)
    if claimant is None or claimant.insurer_id is None:
        return []
    return list(
        db.scalars(
            select(Policy)
            .where(
                Policy.insurer_id == claimant.insurer_id,
                Policy.active.is_(True),
                func.lower(func.trim(Policy.named_insured))
                == claimant.full_name.strip().lower(),
            )
            .order_by(Policy.vehicle_registration, Policy.effective_from.desc())
        )
    )


@router.get("/adjusters")
def list_adjusters(
    actor: Actor = Depends(require_roles("supervisor")),
    db: Session = Depends(get_db),
):
    if actor.insurer_id is None:
        raise HTTPException(status_code=403, detail="Insurer scope is required")
    rows = db.execute(
        select(User.id, User.full_name, User.email)
        .where(
            User.role == "adjuster",
            User.insurer_id == actor.insurer_id,
            User.active.is_(True),
        )
        .order_by(User.full_name, User.id)
    ).all()
    return [dict(row._mapping) for row in rows]


@router.post("/{claim_id}/chat", response_model=AIJobRead, status_code=202)
def enqueue_claim_chat(
    claim_id: str,
    payload: ChatJobInput,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
):
    job = enqueue_ai_job(db, actor, claim_id, "chat", idempotency_key,
                         {"question": payload.question})
    return job


@router.post("/{claim_id}/assessment-jobs", response_model=AIJobRead, status_code=202)
def enqueue_assessment_job(
    claim_id: str,
    payload: AssessmentInput,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
):
    job = enqueue_ai_job(db, actor, claim_id, "assessment", idempotency_key,
                         payload.model_dump(mode="json"))
    return job


@router.post("/{claim_id}/evidence/{evidence_id}/observations", response_model=AIJobRead, status_code=202)
def enqueue_image_observation(
    claim_id: str,
    evidence_id: str,
    payload: ImageObservationJobInput,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
):
    if evidence_id != payload.evidence_id:
        raise HTTPException(status_code=422, detail="Evidence identifier does not match route")
    claim = get_scoped_claim(db, actor, claim_id)
    evidence = db.scalar(select(Evidence).where(Evidence.id == evidence_id, Evidence.claim_id == claim.id))
    if evidence is None or evidence.content_type not in {"image/jpeg", "image/png"}:
        raise HTTPException(status_code=404, detail="Image evidence not found")
    job = enqueue_ai_job(db, actor, claim_id, "image_observation", idempotency_key,
                         {"evidence_id": evidence_id})
    return job


@router.get("/jobs/{job_id}", response_model=AIJobRead)
def read_ai_job(job_id: str, actor: Actor = Depends(get_actor), db: Session = Depends(get_db)):
    return get_ai_job(db, actor, job_id)


@router.post("/{claim_id}/policy/search", response_model=list[PolicySearchResult])
def search_policy(
    claim_id: str,
    payload: PolicySearchInput,
    actor: Actor = Depends(get_actor),
    db: Session = Depends(get_db),
):
    return retrieve_policy_context(
        db,
        actor,
        claim_id=claim_id,
        question=payload.question,
        top_k=payload.candidate_limit,
        top_n=payload.result_limit,
    )


@router.post("/{claim_id}/assessments", status_code=201)
def create_claim_assessment(
    claim_id: str,
    payload: AssessmentInput,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
):
    return create_assessment(db, actor, claim_id, payload, idempotency_key)


@router.get("/{claim_id}/assessments", response_model=list[AssessmentRead])
def list_claim_assessments(
    claim_id: str,
    actor: Actor = Depends(get_actor),
    db: Session = Depends(get_db),
):
    get_scoped_claim(db, actor, claim_id)
    return list(
        db.scalars(
            select(ClaimAssessment)
            .where(ClaimAssessment.claim_id == claim_id)
            .order_by(ClaimAssessment.version.desc())
        )
    )


@router.post(
    "/{claim_id}/review-decisions",
    response_model=ReviewDecisionRead,
    status_code=201,
)
def create_claim_review_decision(
    claim_id: str,
    payload: ReviewDecisionInput,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
):
    if actor.role != "supervisor":
        raise HTTPException(status_code=403, detail="Only supervisors can decide reviews")
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    return decide_review(db, actor, claim, payload, idempotency_key)


@router.get("/{claim_id}/review-decisions", response_model=list[ReviewDecisionRead])
def list_claim_review_decisions(
    claim_id: str,
    actor: Actor = Depends(require_roles("adjuster", "supervisor")),
    db: Session = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=100),
):
    get_scoped_claim(db, actor, claim_id)
    return list(db.scalars(
        select(ReviewDecision)
        .where(ReviewDecision.claim_id == claim_id)
        .order_by(ReviewDecision.created_at.desc(), ReviewDecision.id.desc())
        .limit(limit)
    ))


def add_audit(
    db: Session, actor: Actor, operation: str, claim_id: str, reason: str | None = None
) -> None:
    db.add(
        AuditEvent(
            actor_id=actor.id, operation=operation, claim_id=claim_id, reason=reason
        )
    )


@router.post("", response_model=ClaimRead, status_code=201)
def create_claim(
    payload: ClaimCreate,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(
        min_length=8, max_length=128, alias="Idempotency-Key"
    ),
):
    if actor.role != "claimant":
        raise HTTPException(status_code=403, detail="Only claimants can create claims")
    replay = reserve_idempotency(
        db,
        actor,
        "claim.create",
        actor.id,
        idempotency_key,
        payload.model_dump(mode="json"),
    )
    if replay.response_body is not None:
        return replay.response_body
    claim = Claim(claimant_id=actor.id, **payload.model_dump())
    db.add(claim)
    db.flush()
    record_claim_revision(db, claim, actor)
    add_audit(db, actor, "claim.created", claim.id)
    db.flush()
    result = ClaimRead.model_validate(claim)
    replay.response_body = result.model_dump(mode="json")
    db.commit()
    return result


@router.get("", response_model=ClaimPage)
def list_claims(
    actor: Actor = Depends(get_actor),
    db: Session = Depends(get_db),
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
):
    query = scoped_claims(actor).order_by(Claim.created_at.desc(), Claim.id.desc())
    if cursor:
        cursor_claim = get_scoped_claim(db, actor, cursor)
        query = query.where(
            (Claim.created_at < cursor_claim.created_at)
            | ((Claim.created_at == cursor_claim.created_at) & (Claim.id < cursor))
        )
    rows = list(db.scalars(query.limit(limit + 1)))
    has_more = len(rows) > limit
    rows = rows[:limit]
    return ClaimPage(items=rows, next_cursor=rows[-1].id if has_more and rows else None)


@router.delete("/{claim_id}", status_code=204)
def delete_draft_claim(
    claim_id: str,
    payload: ClaimDeleteInput,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(
        min_length=8, max_length=128, alias="Idempotency-Key"
    ),
):
    if actor.role != "claimant":
        raise HTTPException(status_code=403, detail="Only claimants can delete their drafts")
    replay = reserve_idempotency(
        db,
        actor,
        "claim.delete_draft",
        claim_id,
        idempotency_key,
        payload.model_dump(),
    )
    if replay.response_body is not None:
        return Response(status_code=204)
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    if claim.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="Claim revision is stale")
    if claim.status != "draft":
        raise HTTPException(
            status_code=409,
            detail="Only unsubmitted draft claims can be permanently deleted",
        )
    if db.scalar(select(ClaimAssessment.id).where(ClaimAssessment.claim_id == claim.id)):
        raise HTTPException(status_code=409, detail="Claims with an assessment cannot be deleted")
    if db.scalar(select(ReviewDecision.id).where(ReviewDecision.claim_id == claim.id)):
        raise HTTPException(status_code=409, detail="Claims with a review decision cannot be deleted")

    object_keys = list(
        db.scalars(select(Evidence.object_key).where(Evidence.claim_id == claim.id))
    )
    db.add(
        AuditEvent(
            actor_id=actor.id,
            claim_id=claim.id,
            operation="claim.draft_deleted",
        )
    )
    replay.response_body = {}
    db.delete(claim)
    db.commit()
    for object_key in object_keys:
        try:
            delete_upload(object_key)
        except OSError:
            pass
    return Response(status_code=204)


@router.get("/{claim_id}", response_model=ClaimRead)
def get_claim(
    claim_id: str, actor: Actor = Depends(get_actor), db: Session = Depends(get_db)
):
    return get_scoped_claim(db, actor, claim_id)


@router.patch("/{claim_id}", response_model=ClaimRead)
def update_claim(
    claim_id: str,
    payload: ClaimUpdate,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(
        min_length=8, max_length=128, alias="Idempotency-Key"
    ),
):
    if actor.role != "claimant":
        raise HTTPException(
            status_code=403, detail="Only claimants can edit their claims"
        )
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    replay = reserve_idempotency(
        db,
        actor,
        "claim.update",
        claim.id,
        idempotency_key,
        payload.model_dump(exclude_unset=True),
    )
    if replay.response_body is not None:
        return replay.response_body
    if claim.status not in {"draft", "pending_information", "returned_for_information"}:
        raise HTTPException(status_code=409, detail="Claim is not open for corrections")
    if claim.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="Claim revision is stale")
    for field, value in payload.model_dump(
        exclude={"expected_revision"}, exclude_unset=True
    ).items():
        setattr(claim, field, value)
    claim.revision += 1
    record_claim_revision(db, claim, actor)
    add_audit(db, actor, "claim.updated", claim.id)
    db.flush()
    result = ClaimRead.model_validate(claim)
    replay.response_body = result.model_dump(mode="json")
    db.commit()
    return result


@router.post("/{claim_id}/submit", response_model=ClaimRead)
def submit_claim(
    claim_id: str,
    payload: SubmitClaim,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(
        min_length=8, max_length=128, alias="Idempotency-Key"
    ),
):
    if actor.role != "claimant":
        raise HTTPException(status_code=403, detail="Only claimants can submit claims")
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    replay = reserve_idempotency(
        db, actor, "claim.submit", claim_id, idempotency_key, payload.model_dump()
    )
    if replay.response_body is not None:
        return replay.response_body
    if claim.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="Claim revision is stale")
    if claim.status not in {"draft", "pending_information", "returned_for_information"}:
        raise HTTPException(
            status_code=409, detail="Claim cannot be submitted from its current state"
        )
    claimant = db.get(User, claim.claimant_id)
    if claimant is None:
        raise HTTPException(status_code=409, detail="Claimant account is unavailable")
    if db.scalar(
        select(EvidenceRequest.id).where(
            EvidenceRequest.claim_id == claim.id, EvidenceRequest.status == "open"
        )
    ):
        raise HTTPException(
            status_code=409,
            detail="Respond to open information requests before resubmitting",
        )
    now = datetime.now(UTC)
    validation = validate_submission(db, claim, claimant, claim.submitted_at or now)
    claim.policy_id = validation.policy_id
    claim.review_flags = validation.review_flags
    claim.status = "pending_information" if validation.missing else "under_assessment"
    claim.submitted_at = claim.submitted_at or now
    claim.revision += 1
    if validation.missing:
        db.add(
            EvidenceRequest(
                claim_id=claim.id,
                requested_by=actor.id,
                checklist="; ".join(validation.missing),
                reason="Deterministic submission validation requires clarification",
            )
        )
    record_claim_revision(db, claim, actor)
    add_audit(db, actor, "claim.submitted", claim.id)
    db.flush()
    result = ClaimRead.model_validate(claim)
    replay.response_body = result.model_dump(mode="json")
    db.commit()
    return result


@router.get("/{claim_id}/evidence-requests", response_model=list[EvidenceRequestRead])
def list_evidence_requests(
    claim_id: str, actor: Actor = Depends(get_actor), db: Session = Depends(get_db)
):
    get_scoped_claim(db, actor, claim_id)
    requests = db.scalars(
        select(EvidenceRequest)
        .where(EvidenceRequest.claim_id == claim_id)
        .order_by(EvidenceRequest.created_at, EvidenceRequest.id)
    )
    return [
        EvidenceRequestRead(
            id=request.id,
            claim_id=request.claim_id,
            checklist=request.checklist,
            reason=request.reason if actor.role != "claimant" else None,
            response_text=request.response_text,
            status=request.status,
            created_at=request.created_at,
            due_at=request.due_at,
        )
        for request in requests
    ]


@router.post(
    "/{claim_id}/evidence-requests", response_model=EvidenceRequestRead, status_code=201
)
def request_information(
    claim_id: str,
    payload: EvidenceRequestInput,
    actor: Actor = Depends(require_roles("adjuster")),
    csrf_actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(
        min_length=8, max_length=128, alias="Idempotency-Key"
    ),
):
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    replay = reserve_idempotency(
        db,
        actor,
        "claim.information_requested",
        claim.id,
        idempotency_key,
        payload.model_dump(),
    )
    if replay.response_body is not None:
        return replay.response_body
    if claim.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="Claim revision is stale")
    if claim.status not in {"under_assessment", "pending_information"}:
        raise HTTPException(
            status_code=409,
            detail="Information cannot be requested in the current state",
        )
    request = EvidenceRequest(
        claim_id=claim.id,
        requested_by=actor.id,
        checklist=payload.checklist,
        reason=payload.reason,
        due_at=payload.due_at,
    )
    claim.status = "pending_information"
    claim.revision += 1
    db.add(request)
    db.flush()
    record_claim_revision(db, claim, actor)
    add_audit(db, actor, "claim.information_requested", claim.id, payload.reason)
    result = EvidenceRequestRead.model_validate(request)
    replay.response_body = result.model_dump(mode="json")
    db.commit()
    return result


@router.post("/{claim_id}/assign", response_model=ClaimRead)
def assign_claim(
    claim_id: str,
    payload: AssignmentInput,
    actor: Actor = Depends(require_roles("supervisor")),
    csrf_actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(
        min_length=8, max_length=128, alias="Idempotency-Key"
    ),
):
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    replay = reserve_idempotency(
        db, actor, "claim.assign", claim.id, idempotency_key, payload.model_dump()
    )
    if replay.response_body is not None:
        return replay.response_body
    adjuster = db.get(User, payload.adjuster_id)
    if (
        not adjuster
        or adjuster.role != "adjuster"
        or adjuster.insurer_id != actor.insurer_id
    ):
        raise HTTPException(
            status_code=422, detail="Adjuster is not in the supervisor's insurer scope"
        )
    if claim.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="Claim revision is stale")
    claim.assigned_adjuster_id = adjuster.id
    claim.revision += 1
    record_claim_revision(db, claim, actor)
    add_audit(db, actor, "claim.assigned", claim.id, payload.reason)
    db.flush()
    result = ClaimRead.model_validate(claim)
    replay.response_body = result.model_dump(mode="json")
    db.commit()
    return result


@router.post("/{claim_id}/responses/{request_id}", status_code=204)
def respond_to_request(
    claim_id: str,
    request_id: str,
    payload: ClaimResponseInput,
    actor: Actor = Depends(require_csrf),
    db: Session = Depends(get_db),
    idempotency_key: str = Header(
        min_length=8, max_length=128, alias="Idempotency-Key"
    ),
):
    if actor.role != "claimant":
        raise HTTPException(status_code=403, detail="Only claimants can respond")
    claim = get_scoped_claim(db, actor, claim_id, for_update=True)
    replay = reserve_idempotency(
        db,
        actor,
        "claim.respond",
        claim_id,
        idempotency_key,
        {
            "request_id": request_id,
            **payload.model_dump(),
        },
    )
    if replay.response_body is not None:
        return Response(status_code=204)
    if claim.revision != payload.expected_revision:
        raise HTTPException(status_code=409, detail="Claim revision is stale")
    if claim.status not in {"pending_information", "returned_for_information"}:
        raise HTTPException(status_code=409, detail="Claim is not awaiting information")
    evidence_request = db.scalar(
        select(EvidenceRequest).where(
            EvidenceRequest.id == request_id,
            EvidenceRequest.claim_id == claim.id,
            EvidenceRequest.status == "open",
        )
    )
    if not evidence_request:
        raise HTTPException(
            status_code=404, detail="Open information request not found"
        )
    evidence_request.status = "responded"
    evidence_request.responded_at = datetime.now(UTC)
    evidence_request.response_text = payload.response_text
    claim.revision += 1
    record_claim_revision(db, claim, actor)
    add_audit(db, actor, "claim.information_responded", claim.id)
    replay.response_body = {}
    db.commit()
    return Response(status_code=204)


@router.get("/{claim_id}/timeline", response_model=list[TimelineEvent])
def claim_timeline(
    claim_id: str, actor: Actor = Depends(get_actor), db: Session = Depends(get_db)
):
    claim = get_scoped_claim(db, actor, claim_id)
    events = db.scalars(
        select(AuditEvent)
        .where(AuditEvent.claim_id == claim.id)
        .order_by(AuditEvent.created_at, AuditEvent.id)
    )
    public_operations = {
        "claim.created",
        "claim.updated",
        "claim.submitted",
        "claim.information_requested",
        "claim.information_responded",
        "evidence.uploaded",
        "evidence.deleted",
    }
    return [
        TimelineEvent(
            operation=e.operation,
            actor_id=e.actor_id if actor.role != "claimant" else None,
            reason=e.reason if actor.role != "claimant" else None,
            created_at=e.created_at,
        )
        for e in events
        if actor.role != "claimant" or e.operation in public_operations
    ]
