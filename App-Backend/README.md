# Clearpath Claims API

The backend uses Python 3.12, FastAPI, SQLAlchemy, Alembic and PostgreSQL 16 with pgvector. It owns session authentication, role-scoped claims, private uploads, background assessment jobs and audit history. Dependencies are locked with uv.

## Run with Docker Compose

From this directory in WSL or another Docker-capable shell, copy [`.env.example`](.env.example) to `.env` if it does not
already exist. Set a random `SESSION_SECRET` of at least 32 characters, keep
`APP_ENV=development`, and configure `GOOGLE_API_KEY` for live photo analysis and cited assessments.
Compose overrides the database URL and evidence directory for the container.

```sh
docker compose up -d --build --wait
curl --fail http://127.0.0.1:8123/api/v1/ready
```

### Seed the demo accounts

From this backend directory:

1. Stop the backend stack with `docker compose down`. Do not add `-v`;
   that would remove the database and evidence volumes. If the frontend is still
   attached to `clearpath-web`, Docker may leave the shared network in place.
2. Edit the backend `.env` (or the file selected by `CLAIMS_ENV_FILE`) and set
   `APP_ENV=development`. Keep `COOKIE_SECURE=true` if you access the app over HTTPS.
3. Rebuild and start the backend, then run the seed script inside the running API container:

   ```sh
   docker compose up -d --build --wait
   docker compose exec -T api python -m app.scripts.seed_demo --local-demo
   ```

4. Sign in with a [demo account](../README.md#demo-sign-ins). If the backend
   previously ran in production mode, restore `APP_ENV=production` and run
   `docker compose up -d --wait` to apply it. This does not remove the demo accounts.

The demo seed creates the [three demo sign-ins](../README.md#demo-sign-ins),
the `DEMO1234` policy schedule and its searchable policy text. It imports the bundled
synthetic repair rate card if none is active. The first ingestion may download
the embedding model. You can rerun the command without duplicating demo records.
It resets the built-in demo accounts to their documented passwords and does not
replace another active rate card. Use these public credentials only in a private
demo environment; the accounts remain in the database after the command exits.

Compose runs migrations after PostgreSQL is healthy and starts the API only
after migrations complete. The backend owns the shared `clearpath-web` network;
only the API joins it, not PostgreSQL. Start the backend before the separate
frontend stack, and stop the frontend first. If setting `CLAIMS_WEB_NETWORK`,
use the same value in both stacks.

For custom fictional users and policies, populate the two `SEED_*` variables
in `.env` and run `docker compose exec -T api python -m app.scripts.seed_demo` without the flag.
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
5. Set fictional accounts and schedules in `SEED_USERS_JSON` and `SEED_POLICIES_JSON`, then run `uv run --env-file .env python -m app.scripts.seed_demo`. Use addresses under a `.test` domain.
6. Start the API with `uv run uvicorn app.main:app --reload --port 8123`.

The custom seed path requires synthetic `.test` accounts and passwords of at least 12 characters. The sign-in endpoint does not provide public registration.

The API contract is available at `/api/v1/openapi.json` and interactive docs at `/api/v1/docs`. Liveness is `/api/v1/health`; readiness is `/api/v1/ready` and requires the migration head and pgvector 0.8.x extension.

Authenticated writes require the `X-CSRF-Token` returned by sign-in or session inspection. Claim and evidence writes require an `Idempotency-Key`; retry with the same input and key to receive the original response. Use the latest claim revision for writes that accept `expected_revision`.

Claims default to `incident_type: collision`; use `theft` for theft claims. On collision claims, set `police_report_required` when legally required or when third-party injury or property damage is reported. In the evidence upload form, set `category` to the document or photo view described in OpenAPI. An unclassified upload is stored as `other` and does not satisfy the submission checklist. Evidence categories identify what the claimant supplied, not what an adjuster has verified.

When a claim is awaiting information, claimants can correct fields, upload evidence, and respond to open requests before submitting again.

## How assessment works

1. The claimant submits a claim and the backend checks the evidence checklist. A supervisor assigns it to an in-scope handler.
2. Photo analysis describes visible damage. The handler confirms repair items and links each to evidence.
3. The assessment retrieves policy excerpts scoped to the claim's schedule and incident date. Gemini writes a cited summary; deterministic rules and the active rate card calculate any available amounts.
4. The worker stores the assessment as an append-only snapshot. A supervisor records the human progression decision separately. Neither model output nor a progression decision authorizes payment.

See [API examples](docs/api-examples.md), [frontend setup](../App-Frontend-Web/README.md), and [project overview](../README.md).
