# API examples

All paths use the `/api/v1` prefix. Authenticate with `POST /sessions`; send the
returned session cookie and `X-CSRF-Token` for writes. Mutations that create
claims, evidence, requests, jobs or review decisions also require a unique
`Idempotency-Key`. Error responses use the same envelope.

## Claimant-to-supervisor flow

1. `POST /claims` with the claim fields shown by the OpenAPI `ClaimCreate` schema.
2. `POST /claims/{claim_id}/evidence` with a multipart `upload` and `category`.
3. `POST /claims/{claim_id}/submit` with `{"expected_revision": 2}`.
4. `POST /claims/{claim_id}/assign` as a supervisor, with adjuster ID, revision,
   and reason.
5. `POST /claims/{claim_id}/assessment-jobs` as the assigned adjuster, then poll
   `GET /claims/jobs/{job_id}`. The assessment version is listed at
   `GET /claims/{claim_id}/assessments`.
6. `POST /claims/{claim_id}/review-decisions` as a supervisor, tied to the
   current assessment and claim revision.
   Adjusters and supervisors can inspect the scoped decision history at
   `GET /claims/{claim_id}/review-decisions`; claimant-safe outcomes remain
   visible through the claim status and timeline projection.

Claimant-facing supporting resources are available at
`GET /claims/{claim_id}/timeline`, `GET /claims/{claim_id}/evidence`, and
`GET /claims/{claim_id}/evidence-requests`. The evidence download endpoint
checks claim scope on every request. Reference administration is under
`/admin/policies` and `/admin/rate-cards` and requires the reference-admin role.
Chat is queued at `POST /claims/{claim_id}/chat`; poll its job resource for the
proposal and citations.

## Governed memory

```http
POST /api/v1/memory/claims/claim-123
X-CSRF-Token: <session token>
Content-Type: application/json
```

```json
{
  "key": "vehicle_registration",
  "value": {"registration": "SYN1234"},
  "source_type": "claimant_confirmed",
  "consent_granted": true,
  "expires_at": "2027-01-01T00:00:00Z"
}
```

`GET /memory/users/me` and `GET /memory/claims/{claim_id}` inspect active
records. The service records the authenticated claimant or claim as provenance.
`PATCH /memory/{memory_id}` corrects an owner record with fresh provenance and
expiry; `DELETE /memory/{memory_id}` withdraws consent and
deletes it. Only claimant-confirmed preferences, the claim's verified vehicle
registration, and uploaded evidence references are accepted. Unverified model
facts, secrets, and arbitrary keys are rejected.

## Safe error example

```json
{
  "error": {
    "code": "conflict",
    "message": "Claim revision is stale",
    "field_errors": {},
    "request_id": "c098fbd7-c414-4c25-8bb7-0fa6ea61dff4"
  }
}
```

The API distinguishes 401 authentication failures, 403 role/CSRF failures, 404
absent or inaccessible resources, 409 stale revisions/idempotency conflicts,
422 invalid input, 429 throttling/budget exhaustion and safe 5xx dependency
failures. Full field definitions and response models are published in OpenAPI.
