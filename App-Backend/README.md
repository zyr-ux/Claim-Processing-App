# Claim Processing API

The backend is a FastAPI service backed by PostgreSQL 16 and pgvector. Python dependencies are defined in `pyproject.toml` and locked in `uv.lock`.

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
