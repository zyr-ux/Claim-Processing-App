# Claim Processing API

The backend is a FastAPI service backed by PostgreSQL 16 and pgvector. Python dependencies are defined in `pyproject.toml` and locked in `uv.lock`.

## Run with Docker Compose

From this directory in WSL, copy `.env.example` to `.env` if it does not
already exist and set a random `SESSION_SECRET` of at least 32 characters.
Compose overrides the database URL and evidence directory for the container.

```sh
docker compose up -d --wait db
docker compose run --rm api alembic upgrade head
docker compose up -d --wait api
curl --fail http://localhost:8000/api/v1/ready
```

To create fictional demo accounts and policies, populate the two `SEED_*`
variables in `.env` and run `docker compose run --rm api python -m app.seed_demo`.
PostgreSQL, private uploads and model downloads persist in separate named volumes.
Use `docker compose down` to stop the stack without removing those volumes.

### Run the backend acceptance checks

Use a separate Compose project and unused host ports for this synthetic suite:
set `COMPOSE_PROJECT_NAME=claims-acceptance`, `CLAIMS_API_PORT=18000` and
`CLAIMS_DB_PORT=15432`, then start and migrate it as above. The suite seeds its
own accounts and needs the policy archive in the workspace plan. The first
retrieval run downloads the pinned CPU models.

```sh
docker compose cp ../PLAN.md api:/tmp/PLAN.md
docker compose cp tests api:/tmp/tests
docker compose exec -T db createdb -U app claims_readiness_check
docker compose exec -T \
  -e CLAIMS_TEST_API=http://127.0.0.1:8000/api/v1/ \
  -e CLAIMS_TEST_PLAN=/tmp/PLAN.md -e CLAIMS_RESTART_RECORD=/tmp/claim.json \
  -e CLAIMS_TEST_EMPTY_DB=claims_readiness_check \
  api python -m pytest -p no:cacheprovider -qs /tmp/tests
docker compose restart db api
docker compose up -d --wait api
docker compose exec -T -e CLAIMS_TEST_API=http://127.0.0.1:8000/api/v1/ \
  -e CLAIMS_VERIFY_RESTART=/tmp/claim.json \
  api python -m pytest -p no:cacheprovider -q /tmp/tests/integration/test_persistence.py::test_claim_and_evidence_survive_restart
```

Run the unit suite without a database or provider with
`uv run python -m pytest tests/unit`. The integration suite lives in
[`tests/integration`](tests/integration); run it serially against a disposable
Compose stack because rate-card activation is global. Use a fresh name for
the readiness database on subsequent runs; it must start without a schema.

## M5 memory and API handoff

The versioned OpenAPI contract is served at `/api/v1/openapi.json`; representative
workflow and error examples are in [`docs/api-examples.md`](docs/api-examples.md).
Claimant-confirmed memory is opt-in, limited to approved fields, scoped to its
owner or claim, expires within 365 days, and can be inspected, corrected or
deleted. Recent chat context is limited to eight messages and 8,000 characters
and expires after 30 days. Expired records are purged by the API worker.

Apply migrations with `uv run python -m alembic upgrade head`; the current
schema head is `0008`. Set synthetic seed accounts before running the full
Compose acceptance suite described above. Live Gemini provider validation
requires a configured `GOOGLE_API_KEY` and remains separate from deterministic
provider-fixture checks.

## Local setup

1. Copy `.env.example` to `.env` and set `SESSION_SECRET` to a unique random secret of at least 32 characters.
2. Start PostgreSQL and pgvector with `docker compose up -d db`.
3. Install the locked dependencies with `uv sync --frozen`.
4. Apply schema migrations with `uv run python -m alembic upgrade head`.
5. Set fictional accounts and schedules in `SEED_USERS_JSON` and `SEED_POLICIES_JSON`, then run `uv run --env-file .env python -m app.seed_demo`. Use addresses under a `.test` domain.
6. Start the API with `uv run uvicorn app.main:app --reload`.

The database seed command has no built-in credentials. User and policy records must be synthetic. The sign-in endpoint does not provide public registration.

The API contract is available at `/api/v1/openapi.json` and interactive docs at `/api/v1/docs`. Liveness is `/api/v1/health`; readiness is `/api/v1/ready` and requires the migration head and pgvector 0.8.x extension.

Authenticated writes require the `X-CSRF-Token` returned by sign-in or session inspection. Claim and evidence writes require an `Idempotency-Key`; retry with the same input and key to receive the original response. Use the latest claim revision for writes that accept `expected_revision`.

Claims default to `incident_type: collision`; use `theft` for theft claims. On collision claims, set `police_report_required` when legally required or when third-party injury or property damage is reported. In the evidence upload form, set `category` to the document or photo view described in OpenAPI. An unclassified upload is stored as `other` and does not satisfy the submission checklist. Evidence categories identify what the claimant supplied, not what an adjuster has verified.

When a claim is awaiting information, claimants can correct fields, upload evidence, and respond to open requests before submitting again.
