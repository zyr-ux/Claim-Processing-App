# Clearpath Claims API

The backend uses Python 3.12, FastAPI, SQLAlchemy, Alembic, and PostgreSQL 16 with `pgvector`. Dependencies are locked with `uv`. For module-by-module design, database schema, workflows, and security invariants, see [ARCHITECTURE.md](ARCHITECTURE.md).

## Run with Docker Compose

From this directory in WSL or another Docker-capable shell, copy [`.env.example`](.env.example) to `.env` if it does not already exist. Set a random `SESSION_SECRET` of at least 32 characters, keep `APP_ENV=development`, and configure `GOOGLE_API_KEY` for live photo analysis and cited assessments. Compose overrides `DATABASE_URL` and `UPLOAD_DIR` for the container.

```sh
docker compose up -d --build --wait
curl --fail http://127.0.0.1:8123/api/v1/ready
```

Compose runs migrations after PostgreSQL is healthy and starts the API only after migrations complete. The backend owns the shared `clearpath-web` network; start the backend before the separate frontend stack and stop the frontend first. Use `docker compose down` to stop the stack without removing the database, evidence, or model-cache volumes.

### Seed the demo accounts

1. Stop the backend stack with `docker compose down` (do not add `-v`).
2. Ensure `APP_ENV=development` in `.env` (or `CLAIMS_ENV_FILE`). Keep `COOKIE_SECURE=true` if accessing over HTTPS.
3. Rebuild, start, and run the seed script inside the running API container:

   ```sh
   docker compose up -d --build --wait
   docker compose exec -T api python -m app.scripts.seed_demo --local-demo
   ```

4. Sign in with a [demo account](../README.md#demo-sign-ins). If switching back to production mode, restore `APP_ENV=production` and run `docker compose up -d --wait`.

For custom fictional users and policies, populate `SEED_USERS_JSON` (`.test` emails, passwords ≥ 12 chars) and `SEED_POLICIES_JSON` (`SYN-` prefix) in `.env` and run `docker compose exec -T api python -m app.scripts.seed_demo` without `--local-demo`.

## Run the tests

- **Unit tests** (no database or provider required):

  ```sh
  uv run python -m pytest tests/unit
  ```

- **Backend acceptance / integration checks** (run serially against an isolated Compose stack):

  Set `COMPOSE_PROJECT_NAME=claims-acceptance`, `CLAIMS_API_PORT=18000`, and `CLAIMS_DB_PORT=15432`, then start and migrate the stack before running:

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

  Use a fresh `CLAIMS_TEST_EMPTY_DB` name on subsequent runs.

## Local setup

1. Copy [`.env.example`](.env.example) to `.env` and set `SESSION_SECRET` to a unique random secret of at least 32 characters.
2. Start PostgreSQL and `pgvector` with `docker compose up -d db`.
3. Install the locked dependencies with `uv sync --frozen`.
4. Apply schema migrations with `uv run python -m alembic upgrade head` (current head: `0008`).
5. Set fictional accounts and schedules in `SEED_USERS_JSON` and `SEED_POLICIES_JSON`, then run `uv run --env-file .env python -m app.scripts.seed_demo`.
6. Start the API with `uv run uvicorn app.main:app --reload --port 8123`.

## API & Documentation

- OpenAPI schema: `/api/v1/openapi.json` (interactive Swagger UI at `/api/v1/docs`)
- Probes: `/api/v1/health` (liveness) and `/api/v1/ready` (readiness)
- See [ARCHITECTURE.md](ARCHITECTURE.md), [API examples](docs/api-examples.md), [frontend setup](../App-Frontend-Web/README.md), and [project overview](../README.md).
