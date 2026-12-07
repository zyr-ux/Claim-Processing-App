# Clearpath Claims API Architecture

The Clearpath Claims API (`Motor Claim Processing Assistant`) is a Python 3.12 backend built with FastAPI, SQLAlchemy 2.x (`pg8000`), Alembic, and PostgreSQL 16 with `pgvector`.

**Core Design Principle:** Deterministic insurance logic (submission validation, coverage rules, deductibles, and repair estimates) is strictly separated from untrusted AI proposals (photo observations, policy explanations, and chat). All state-changing operations enforce role-based and insurer-scoped access, optimistic concurrency via claim revisions, request idempotency, and append-only auditability.

```mermaid
flowchart LR
    Client["Frontend / API Client"] --> API["FastAPI Routes (app/api)"]
    API --> Auth["Auth & CSRF (app/api/dependencies.py)"]
    API --> Services["Domain & Workflow Services (app/services)"]
    Services --> Rules["Deterministic Rules & Estimates"]
    Services --> Jobs["Durable Job Queue (Reference & AI Jobs)"]
    Jobs --> Agents["LangChain & Gemini Agents (app/agents)"]
    Agents --> Retrieval["Grounded Policy RAG (app/retrieval)"]
    Agents --> Tools["Read-Only Agent Tools (app/tools)"]
    Services --> Repos["Scoped Repositories (app/repositories)"]
    Repos --> DB[("PostgreSQL 16 + pgvector")]
    Agents --> Gemini["Google Gemini API (llm_gateway.py)"]
```

---

## 1. Core App (`app/`)

### App Overview (`app/main.py`)

[`app/main.py`](app/main.py) is the application entrypoint and composition root (`create_app()`). It wires together four main responsibilities:

- **Lifespan background worker**: Runs an `asyncio` loop every 15 seconds to recover stalled or queued reference/AI jobs and purge expired governed memory and chat turns.
- **Security & tracing middleware**: Applies `TrustedHostMiddleware`, credentialed `CORSMiddleware`, and a request-ID middleware that attaches `X-Request-ID` to every response.
- **Normalized error handling**: Converts HTTP, validation, and unexpected errors into a uniform JSON error envelope so clients never see raw stack traces.
- **API routing**: Mounts all nine domain routers under `/api/v1` and publishes OpenAPI (`/api/v1/openapi.json`) and Swagger UI (`/api/v1/docs`).

---

### `app/core/` — Configuration, Email & Cryptography

Shared cross-cutting utilities for environment validation, email normalization, and HMAC-based security primitives.

| File | Responsibility |
| --- | --- |
| [`config.py`](app/core/config.py) | Loads and validates environment settings fail-closed (session secret strength, `pg8000` DB URL, host/origin allowlists, production cookie/CORS rules, and AI/upload limits). |
| [`email.py`](app/core/email.py) | Normalizes and validates email syntax without DNS deliverability checks so synthetic `.test` and demo accounts work reliably. |
| [`security.py`](app/core/security.py) | Provides HMAC-SHA256 helpers keyed by `SESSION_SECRET` to hash session tokens at rest and derive per-session CSRF tokens. |

---

### `app/db/` — Database Engine, Session & ORM Models

Manages SQLAlchemy connectivity, request-scoped session lifetimes, and the relational + vector database schema.

| File | Responsibility |
| --- | --- |
| [`base.py`](app/db/base.py) | Defines the shared SQLAlchemy `DeclarativeBase` inherited by all ORM models. |
| [`session.py`](app/db/session.py) | Creates the connection-pooled engine (`pool_pre_ping=True`) and yields clean request-scoped DB sessions via `get_db()`. |
| [`models.py`](app/db/models.py) | Defines all ORM tables and constraints: users/sessions/throttling, versioned policies and `Vector(384)` chunks, rate cards, claims/revisions/evidence/requests, audit logs, idempotency records, durable jobs, append-only assessments/reviews, governed memory, and chat turns. |

---

### `app/api/` — Dependencies & HTTP Routers

The HTTP boundary: authenticates callers, enforces CSRF and role checks, validates payloads, and delegates to services.

| File | Responsibility |
| --- | --- |
| [`dependencies.py`](app/api/dependencies.py) | Resolves the `claim_session` cookie to an active user (`Actor`), verifies `X-CSRF-Token` in constant time for writes, and provides role-gating dependencies. |

#### `app/api/routes/`

| File | Responsibility |
| --- | --- |
| [`health.py`](app/api/routes/health.py) | Container liveness (`/health`) and deep readiness (`/ready` checking DB, Alembic head, `pgvector` 0.8.x, and vector column schema). |
| [`auth.py`](app/api/routes/auth.py) | Cookie-based sign-in (Argon2 + dummy-hash timing protection + login throttling), current-session inspection, and session revocation on sign-out. |
| [`claims.py`](app/api/routes/claims.py) | Primary claim workflow: draft CRUD, validation/submission, adjuster assignment, info requests/responses, policy search, assessments, photo observation jobs, and filtered audit timelines. |
| [`evidence.py`](app/api/routes/evidence.py) | Private evidence uploads, metadata listing, assessment-safe deletion, and scoped file downloads with orphan cleanup on transaction failure. |
| [`review.py`](app/api/routes/review.py) | Supervisor-only review decision submission and handler-scoped decision history, separated from model assessments. |
| [`chat.py`](app/api/routes/chat.py) | Queues claim-scoped AI chat jobs and exposes polling for job status and cited assistant responses. |
| [`memory.py`](app/api/routes/memory.py) | Claimant-controlled endpoints to inspect, create, correct, and delete consented user- and claim-scoped governed memory. |
| [`tools.py`](app/api/routes/tools.py) | Two-step human-in-the-loop tool API: issues payload-bound confirmation tokens and executes registered tools via `channel="human"`. |
| [`admin.py`](app/api/routes/admin.py) | `reference_admin`-only endpoints to queue, inspect, and retry policy/rate-card import jobs and activate reference versions. |

---

### `app/schemas/` — Pydantic Request, Response & AI Output Contracts

Defines strict input/output boundaries for both HTTP clients and structured LLM responses.

| File | Responsibility |
| --- | --- |
| [`common.py`](app/schemas/common.py) | Standardized `ErrorEnvelope` and `ErrorDetail` shapes used by all API error handlers. |
| [`claim.py`](app/schemas/claim.py) | Claim lifecycle contracts: status enums, evidence categories, text normalization, partial-update rules, pagination, requests, and timelines. |
| [`assessment.py`](app/schemas/assessment.py) | Assessment input/output contracts, restricting verified facts to a controlled vocabulary and pairing prior-payment amounts with evidence. |
| [`review.py`](app/schemas/review.py) | Supervisor review decision inputs and read models, including rationale, override flags, and checklists. |
| [`policy.py`](app/schemas/policy.py) | Policy search bounds (`result_limit <= candidate_limit`) and structured citation/rerank result models. |
| [`ai_jobs.py`](app/schemas/ai_jobs.py) | Request and status-polling schemas for async chat and image observation jobs. |
| [`ai_outputs.py`](app/schemas/ai_outputs.py) | Guardrailed LLM output schemas—rejecting hidden/structural/mechanical damage claims in photo observations and constraining narratives to verified citation IDs. |
| [`memory.py`](app/schemas/memory.py) | Governed memory write, correction, and read schemas enforcing `claimant_confirmed` provenance and bounded payloads. |
| [`tools.py`](app/schemas/tools.py) | Strongly typed argument schemas for every read and write tool in the tool registry. |

---

### `app/repositories/` — Scoped Data Access

Centralizes multi-tenant query scoping so no route or service can accidentally leak cross-claimant or cross-insurer records.

| File | Responsibility |
| --- | --- |
| [`claims.py`](app/repositories/claims.py) | Enforces role- and insurer-scoped queries for claims, policies, and assessments, provides `FOR UPDATE` row locking, and runs `pgvector` cosine searches scoped to active policy versions and incident dates. |

---

### `app/services/` — Domain Logic, Workflows & Infrastructure Services

Houses the core business rules, workflow orchestration, background job runners, and external boundaries.

#### Deterministic Rules, Validation & Workflows

| File | Responsibility |
| --- | --- |
| [`claim_validation.py`](app/services/claim_validation.py) | Validates submission completeness—matching active policy schedules, raising review flags (late notice, out-of-period, third party), and checking mandatory documents and distinct collision photos. |
| [`coverage_rules.py`](app/services/coverage_rules.py) | Pure deterministic rules engine evaluating coverage period, vehicle/insured match, covered events, reporting window, permitted use, and 10 exclusions (returning `unclear` when facts are missing), plus deductibles and remaining limits. |
| [`estimate.py`](app/services/estimate.py) | Computes indicative repair estimates from verified visible damage and active rate cards (parts + labour + 18% tax, single excess, limit cap), preserving unknown items and marking estimates as non-settlement-offers. |
| [`assessments.py`](app/services/assessments.py) | Orchestrates the assessment transaction—verifying state, revision, and evidence ownership, reconciling fact conflicts, running rules/estimates, and persisting an immutable `ClaimAssessment` snapshot. |
| [`reviews.py`](app/services/reviews.py) | Processes supervisor review decisions—checking state, revision freshness, assessment currency, override rationales, and opening follow-up evidence requests on return. |
| [`revisions.py`](app/services/revisions.py) | Appends point-in-time JSON snapshots of claim state to `claim_revisions` on every claim or evidence mutation. |

#### Infrastructure, Jobs, Storage & Gateways

| File | Responsibility |
| --- | --- |
| [`idempotency.py`](app/services/idempotency.py) | Atomically reserves `Idempotency-Key` records (`ON CONFLICT DO NOTHING`), replaying prior responses and rejecting mismatched payload retries (`409`). |
| [`file_storage.py`](app/services/file_storage.py) | Manages private local evidence storage—enforcing size limits, magic-byte/MIME checks, Pillow/PDF readability validation, sanitized filenames, and restricted file permissions. |
| [`ingestion.py`](app/services/ingestion.py) | Extracts canonical policy text, renders deterministic Type1 PDFs with verified page text, splits pages into token-bounded chunks, validates page citations, and persists embeddings. |
| [`rate_cards.py`](app/services/rate_cards.py) | Parses and validates UTF-8 CSV repair rate cards and atomically activates a single active rate-card version. |
| [`reference_jobs.py`](app/services/reference_jobs.py) | Runs and recovers background policy/rate-card import and activation jobs using PostgreSQL advisory locks, a 15-second heartbeat thread, and bounded retries. |
| [`ai_jobs.py`](app/services/ai_jobs.py) | Enqueues, recovers, and executes durable AI jobs (`chat`, `assessment`, `image_observation`) with daily budgets, advisory locks, safe error codes, and atomic snapshot publication. |
| [`llm_gateway.py`](app/services/llm_gateway.py) | Sole outbound boundary to Google Gemini—redacts direct PII from prompts, adapts JSON schemas, disables auto function calling, enforces `temperature=0`, and maps transient errors. |
| [`tool_executor.py`](app/services/tool_executor.py) | Governs all tool calls—enforcing role and `agent` vs `human` channel rules, validating schemas, issuing/verifying bound HMAC confirmation tokens for writes, and dispatching to tool handlers. |

---

### `app/agents/` — LangChain Chains & Gemini Adapters

Implements AI orchestration on top of `llm_gateway.py`, `retrieval/`, and `tools/`, keeping all model outputs bounded and verifiable.

| File | Responsibility |
| --- | --- |
| [`state.py`](app/agents/state.py) | Implements a manual per-run state container (`ClaimAssistantState`) that carries the question, context, rewritten query, retrieved chunks, citations, tool observations, and prompt across LangChain runnable stages. |
| [`chat_model.py`](app/agents/chat_model.py) | Adapts `google.genai` to LangChain's `BaseChatModel` (`GeminiGatewayChatModel`) for tool binding and multi-turn tool loops with prompt redaction and `temperature=0`. |
| [`claim_assessment.py`](app/agents/claim_assessment.py) | Runs structured photo observation (visible damage only) and assessment narrative generation (retrieving policy excerpts and verifying returned citation IDs). |
| [`claim_assistant.py`](app/agents/claim_assistant.py) | Builds the LangChain `RunnableLambda` chat pipeline: query rewrite → grounded retrieval → bounded read-only tool loop → prompt formatting → structured narrative with exact citation verification. |

---

### `app/prompts/` — Versioned Prompt Templates

| File | Responsibility |
| --- | --- |
| [`claim_prompts.py`](app/prompts/claim_prompts.py) | Centralizes versioned system prompts (`m4-v1`) and the chat template, explicitly instructing models to treat retrieved text, history, user input, and image text as untrusted data. |

---

### `app/tools/` — Tool Registry & Claim Tool Implementations

Provides a unified, role-gated tool catalog shared between human operators and AI agents.

| File | Responsibility |
| --- | --- |
| [`registry.py`](app/tools/registry.py) | Authoritative catalog (`TOOL_REGISTRY`) of 12 tools (7 read-only, 5 write) defining allowed roles, confirmation requirements, and `model_callable` gating. |
| [`claim_tools.py`](app/tools/claim_tools.py) | Implements the scoped handlers behind each tool (reading claim/evidence/assessment data, checking completeness, searching clauses, requesting evidence, assigning adjusters, recording reviews, and adding notes). |
| [`langchain_tools.py`](app/tools/langchain_tools.py) | Exposes only read-only, `model_callable`, role-permitted tools as LangChain `StructuredTool`s routed through `tool_executor` on the `agent` channel. |

---

### `app/memory/` — Governed Long-Term Memory & Short-Term Chat Context

Separates short-lived conversational continuity from explicit, consented, provenance-backed long-term memory.

| File | Responsibility |
| --- | --- |
| [`short_term.py`](app/memory/short_term.py) | Bounds claim-scoped chat history to 8 turns / 8,000 characters, converts turns to LangChain messages, and batch-purges expired turns. |
| [`long_term.py`](app/memory/long_term.py) | Enforces governed memory lifecycle (only claimant-confirmed preferences, verified vehicle registration, and evidence refs; ≤ 365-day expiry; audit logging and expiration purging). |
| [`memory_policy.py`](app/memory/memory_policy.py) | Declares allowed and forbidden memory categories (prohibiting inferred fraud labels, unverified fault, guessed policy facts, or payment credentials). |
| [`knowledge_graph.py`](app/memory/knowledge_graph.py) | Documents optional typed DB relationship edges (`HAS_POLICY`, `HAS_EVIDENCE`, `HAS_ASSESSMENT`, `REVIEWED_BY`) as navigation context only. |

---

### `app/retrieval/` — Embeddings, Vector Search & Reranking

Implements local CPU embeddings and page-verified policy retrieval so every AI citation resolves to an exact rendered PDF page.

| File | Responsibility |
| --- | --- |
| [`embeddings.py`](app/retrieval/embeddings.py) | Loads pinned CPU `SentenceTransformer` (`all-MiniLM-L6-v2`, 384-dim) and `CrossEncoder` (`ms-marco-MiniLM-L6-v2`) models for local embedding, token-aware splitting, and reranking. |
| [`vector_store.py`](app/retrieval/vector_store.py) | Defines a minimal `VectorStore` `Protocol` abstracting upsert, search, and source deletion. |
| [`pgvector_store.py`](app/retrieval/pgvector_store.py) | Session-factory-backed adapter over the `pgvector` policy chunk repository search. |
| [`query_rewriter.py`](app/retrieval/query_rewriter.py) | Normalizes query length bounds and rewrites informal claimant phrasing into policy-aligned terms. |
| [`reranker.py`](app/retrieval/reranker.py) | Applies cross-encoder scoring to vector candidates and returns the top `N` results with original rank metadata. |
| [`retriever.py`](app/retrieval/retriever.py) | End-to-end grounded retriever (and LangChain `BaseRetriever` wrapper) that verifies each chunk's `PolicySource` PDF hash and exact text presence on the cited page before reranking. |

---

### `app/scripts/` — Seeding & CLI Utilities

| File | Responsibility |
| --- | --- |
| [`seed_demo.py`](app/scripts/seed_demo.py) | Idempotent CLI (`python -m app.scripts.seed_demo [--local-demo]`) to seed demo accounts/policies/PDF/rate-card in development, or custom `.test` accounts and `SYN-` policies via `SEED_*` env vars. |

---

## 2. Data Directory (`data/`)

Bundled synthetic reference fixtures used by `seed_demo.py` and the acceptance test suite:

- [`data/policy_pack/SYNTHETIC_MOTOR_POLICY.md`](data/policy_pack/SYNTHETIC_MOTOR_POLICY.md): Synthetic motor policy (`SYN-MOTOR-M1-2026-01`, v1.0) defining cover periods, reporting windows, covered events, exclusions, INR 5,000 standard / INR 2,000 young-driver excess, INR 300,000 period limit, estimate rules, evidence checklists, mandatory review triggers, and the state machine.
- [`data/repair_data/SYNTHETIC_REPAIR_RATE_CARD.csv`](data/repair_data/SYNTHETIC_REPAIR_RATE_CARD.csv): Synthetic 8-item repair rate card (`BUMP-F`, `BUMP-R`, `LAMP-F`, `LAMP-R`, `FENDER`, `DOOR`, `WINDSCREEN`, `MIRROR`) with parts cost, labour hours, and hourly labour rates in INR.

---

## 3. Database Migrations (`migrations/`)

Managed by Alembic ([`alembic.ini`](alembic.ini), [`migrations/env.py`](migrations/env.py), [`migrations/script.py.mako`](migrations/script.py.mako)). Current schema head is **`0008`**.

| Revision | Purpose |
| --- | --- |
| [`0001_m0_m1_initial.py`](migrations/versions/0001_m0_m1_initial.py) | Enables `pgvector` and creates core auth, policy, claim, revision, evidence, audit, and idempotency tables. |
| [`0002_m2_m3_reference_assessments.py`](migrations/versions/0002_m2_m3_reference_assessments.py) | Adds versioned policy sources, 384-dim vector `policy_chunks`, and `claim_assessments`. |
| [`0003_m2_m3_workflows.py`](migrations/versions/0003_m2_m3_workflows.py) | Adds active policy uniqueness, rate-card tables, `reference_import_jobs`, `review_decisions`, and `claim_notes`. |
| [`0004_policy_source_pdf.py`](migrations/versions/0004_policy_source_pdf.py) | Stores rendered PDF bytes, SHA-256 checksums, and section-to-page maps on `policy_sources`. |
| [`0005_evidence_request_due_date.py`](migrations/versions/0005_evidence_request_due_date.py) | Adds optional `due_at` deadlines to `evidence_requests`. |
| [`0006_immutable_reference_and_assessment_rows.py`](migrations/versions/0006_immutable_reference_and_assessment_rows.py) | Installs PostgreSQL triggers enforcing append-only immutability on `policy_sources`, `policy_chunks`, `rate_card_items`, `claim_assessments`, `review_decisions`, and `rate_card_versions` identity. |
| [`0007_m4_ai_jobs.py`](migrations/versions/0007_m4_ai_jobs.py) | Extends `reference_import_jobs` with `claim_id` and `claim_revision` for durable AI jobs. |
| [`0008_m5_governed_memory.py`](migrations/versions/0008_m5_governed_memory.py) | Adds `governed_memories` (with scope, owner, consent, and confidence constraints) and `chat_turns`. |

---

## 4. Tests (`tests/`)

### Unit Tests (`tests/unit/`)

Pure Python tests runnable without PostgreSQL or a Gemini API key (`uv run python -m pytest tests/unit`):

| File | What It Verifies |
| --- | --- |
| [`test_ai_output_validation.py`](tests/unit/test_ai_output_validation.py) | Visual observation schemas reject hidden-damage assertions. |
| [`test_claim_prompts.py`](tests/unit/test_claim_prompts.py) | Chat prompts mark history and retrieved text as untrusted data. |
| [`test_conversation_context.py`](tests/unit/test_conversation_context.py) | Short-term chat context truncation at 8 turns / 8,000 chars. |
| [`test_coverage_rules.py`](tests/unit/test_coverage_rules.py) | Coverage period, 30-day reporting window, and exclusion rules. |
| [`test_deductible.py`](tests/unit/test_deductible.py) | Standard, voluntary, and young-driver special excess calculation. |
| [`test_langchain_agent.py`](tests/unit/test_langchain_agent.py) | Role/read-only tool filtering, message mapping, fail-closed chat model, and tool-calling loop. |
| [`test_llm_gateway.py`](tests/unit/test_llm_gateway.py) | Fail-closed missing API key, structured schema compatibility, PII redaction, and safe job errors. |
| [`test_query_rewriter.py`](tests/unit/test_query_rewriter.py) | Query rewrite normalization and input length bounds. |
| [`test_repair_estimate.py`](tests/unit/test_repair_estimate.py) | Estimate arithmetic, excess/limit capping, and preservation of unknown items. |
| [`test_settings.py`](tests/unit/test_settings.py) & [`test_settings_validation.py`](tests/unit/test_settings_validation.py) | Optional `GOOGLE_API_KEY`, `SESSION_SECRET` strength, and `pg8000` URL validation. |

### Integration Tests (`tests/integration/`)

End-to-end acceptance suite run serially against an isolated Compose stack (`CLAIMS_TEST_API` required):

| File | What It Verifies |
| --- | --- |
| [`conftest.py`](tests/integration/conftest.py) & [`support.py`](tests/integration/support.py) | Seeds isolated per-run `.test` actors and `SYN-` policies, creates CSRF-authenticated `httpx` clients, and provides claim/evidence/rate-card fixtures. |
| [`test_ai_jobs.py`](tests/integration/test_ai_jobs.py) | AI assessment retry/atomic publication and fail-closed unconfigured chat. |
| [`test_claim_workflow.py`](tests/integration/test_claim_workflow.py) | Scoped access, idempotent create replay, optimistic concurrency (`409`), info request loops, theft checklists, and revoked sessions. |
| [`test_evidence.py`](tests/integration/test_evidence.py) | Invalid upload rejection and private scoped evidence downloads. |
| [`test_memory.py`](tests/integration/test_memory.py) | Governed memory create/list/correct/delete lifecycle and scope isolation. |
| [`test_persistence.py`](tests/integration/test_persistence.py) | Claims and uploaded evidence survive container/DB restarts. |
| [`test_policy_retrieval.py`](tests/integration/test_policy_retrieval.py) | Policy PDF ingestion, `pgvector` retrieval, reranking, and page-verified citations. |
| [`test_readiness.py`](tests/integration/test_readiness.py) | `/api/v1/ready` rejects an unmigrated database. |
| [`test_reference_imports.py`](tests/integration/test_reference_imports.py) | Rate-card import idempotency replay and interrupted job recovery. |
| [`test_review.py`](tests/integration/test_review.py) | Append-only assessment versioning and supervisor review decisions/overrides. |
| [`test_tool_confirmation.py`](tests/integration/test_tool_confirmation.py) | Bound confirmation token validation and idempotent write-tool replay. |

---

## 5. API Docs & Infrastructure

- **API Documentation**: [`docs/api-examples.md`](docs/api-examples.md) provides representative workflow, governed memory, and error-envelope HTTP examples alongside live OpenAPI (`/api/v1/openapi.json`) and Swagger UI (`/api/v1/docs`).
- **Docker Compose** ([`compose.yaml`](compose.yaml)): Orchestrates `db` (`pgvector/pgvector:0.8.1-pg16`), `migrate` (`alembic upgrade head`), and `api` (`127.0.0.1:${CLAIMS_API_PORT:-8123}:8000` on `clearpath-web`) with named volumes `postgres_data`, `evidence`, and `model_cache`.
- **Container & Packaging** ([`Dockerfile`](Dockerfile), [`pyproject.toml`](pyproject.toml), [`uv.lock`](uv.lock), [`.python-version`](.python-version)): `python:3.12-slim` built with `uv` frozen sync, CPU-only PyTorch, `HF_HOME=/var/lib/claims/models`, non-root `claims` user (`uid 10001`), and Ruff/Pytest settings.
- **Configuration** ([`.env.example`](.env.example), [`.gitignore`](.gitignore), [`.dockerignore`](.dockerignore)): Environment template and build/VCS exclusions.

---

## 6. Key Architectural Workflows & Invariants

### Claim State Machine

```mermaid
flowchart LR
    draft --> pending_information["pending_information (missing checklist)"]
    draft --> under_assessment["under_assessment (complete)"]
    pending_information --> under_assessment
    under_assessment --> pending_review["pending_review (assessment saved)"]
    pending_review --> approved_for_progression
    pending_review --> returned_for_information
    pending_review --> escalated
    pending_review --> closed
    returned_for_information --> under_assessment
    approved_for_progression --> closed
    escalated --> closed
```

1. **Draft & Submission**: Claimants create a `draft` (`collision` default, or `theft`), upload categorized evidence (unclassified `other` uploads do not satisfy checklist items), and submit via `POST /claims/{claim_id}/validate`.
2. **Assignment & Inspection**: A supervisor assigns the claim to an in-scope adjuster. The adjuster may run `image_observation` jobs (visible damage only) and `assessment` jobs (or synchronous `/assess`).
3. **Grounded Assessment**: Policy retrieval scopes chunks to the claim's policy version, latest `PolicySource`, and `incident_date`, verifying every citation against the rendered PDF page. Gemini produces an untrusted narrative while deterministic rules compute coverage, deductibles, limits, and indicative estimates.
4. **Append-Only Snapshot & Human Decision**: Assessments are saved as immutable `ClaimAssessment` rows. A supervisor records a separate `ReviewDecision`; neither model output nor `approved_for_progression` authorizes payment.

### Security, Concurrency & Data Governance

- **Sessions & CSRF**: Sign-in issues an HttpOnly `claim_session` cookie (`ServerSession`) and an HMAC-derived `X-CSRF-Token` required on all authenticated writes.
- **Optimistic Concurrency & Idempotency**: Mutations lock the `Claim` row (`FOR UPDATE`), verify `expected_revision`, increment `revision`, append a `ClaimRevision` snapshot, and enforce `Idempotency-Key` replay protection.
- **Governed Memory & Chat Context**: Claimant-confirmed memory is opt-in, restricted to approved keys/scopes, expires within 365 days, and supports inspection, correction, and deletion. Short-term chat context is capped at 8 turns / 8,000 characters and expires after 30 days; both are purged automatically by the background worker.
