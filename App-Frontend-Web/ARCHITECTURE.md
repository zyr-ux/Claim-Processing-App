# Clearpath Web Architecture

Clearpath Web is a React 19 and TypeScript single-page application bundled with Vite 8. It provides role-scoped workspaces for **claimants**, **adjusters (handlers)**, and **supervisors**, communicating with the FastAPI backend over `/api/v1` using HttpOnly session cookies, CSRF tokens, and idempotency keys.

```mermaid
flowchart LR
    Browser["Browser (React 19 SPA)"] -->|"Vite Dev Proxy / Nginx /api/v1"| API["App-Backend (FastAPI :8000 / :8123)"]
    Browser -->|"Static Assets"| Nginx["Nginx 1.28 (Docker :8124) / Vite (:5173)"]
```

---

## 1. Source Application (`src/`)

### App Overview

The frontend is intentionally lightweight with zero external routing or state-management libraries. [`src/main.tsx`](src/main.tsx) mounts [`src/App.tsx`](src/App.tsx) in React `StrictMode`, which restores any active backend session on load (`/sessions/current`), stores the returned CSRF token in memory via [`src/api.ts`](src/api.ts), and renders the workspace matching the authenticated user's role.

### File Structure

| File | Responsibility |
| --- | --- |
| [`src/main.tsx`](src/main.tsx) | Application bootstrap; imports global styles and mounts `App` into `#root`. |
| [`src/api.ts`](src/api.ts) | Typed API client (`Session`, `Claim`, `Evidence`, `ClaimPolicyOption`, `EvidenceRequest`, `Assessment`), credentialed `fetch` wrapper, in-memory `X-CSRF-Token` injection on mutations, normalized error extraction, and `crypto.randomUUID()` idempotency key helper. |
| [`src/App.tsx`](src/App.tsx) | Complete UI state and component tree covering authentication, role-specific claim queues, evidence uploads/previews, async AI job polling, assessment inspection, and supervisor review decisions. |
| [`src/index.css`](src/index.css) | Global base styles, CSS custom properties (`--ink`, `--muted`, `--line`, `--green`, `--pale`), and Google Fonts (`DM Sans`, `Manrope`). |
| [`src/App.css`](src/App.css) | Responsive layout, component styling, status badges, journey stepper, and mobile breakpoints (`760px`, `420px`). |
| `src/assets/` | Bundled static media (`hero.png`, `react.svg`, `vite.svg`). |

### Component Architecture (`src/App.tsx`)

```mermaid
flowchart TD
    App["App (Session & Shell)"] --> SignIn["SignIn (Unauthenticated)"]
    App --> ClaimantHome["ClaimantHome (Claimant Queue & New Claim)"]
    App --> StaffHome["StaffHome (Adjuster / Supervisor Queue)"]
    App --> ClaimDetail["ClaimDetail (Overview · Evidence · Assessment)"]
    ClaimDetail --> StatusJourney["StatusJourney (Stage Stepper)"]
    ClaimDetail --> InformationChecklist["InformationChecklist (Missing Items & Photo Views)"]
    ClaimDetail --> AssessmentPanel["AssessmentPanel (Repair Items · Jobs · Findings · Review)"]
```

| Component | Role & Responsibility |
| --- | --- |
| `App` | Manages session initialization, sign-in/sign-out, claim list refreshing, global toast notices/errors, and top-level navigation between queues and `ClaimDetail`. |
| `SignIn` | Split-screen login form posting credentials to `/sessions` and surfacing auth/throttle errors. |
| `ClaimantHome` | Loads the claimant's active policy schedules (`/claims/policies/mine`), renders claim summary stats, and provides the new-claim creation form (`collision` or `theft`). |
| `StaffHome` | Renders insurer-scoped or adjuster-assigned claim queues with pending-review counts and manual refresh. |
| `ClaimRow` | Reusable list row displaying vehicle registration, incident type/date, policy number, and status badge. |
| `ClaimDetail` | Tabbed detail workspace (`Overview`, `Evidence`, `Assessment`) handling evidence uploads/deletions, draft deletion, supervisor adjuster assignment, claimant resubmission, photo analysis triggers, and assessment/decision actions. |
| `StatusJourney` | Visualizes progression through `submitted` → `under_assessment` → `pending_review` → `approved_for_progression`, plus exception banners (`pending_information`, `returned_for_information`, `escalated`, `closed`). |
| `InformationChecklist` | Deduplicates open `EvidenceRequest` checklist items, counts distinct exterior photo views by `sha256`, and warns claimants when duplicate photos are uploaded across categories. |
| `AssessmentPanel` | Allows adjusters to link repair items to claim photos and run cited assessments; displays live job status, visible damage observations, indicative net/gross estimates, coverage rule findings, policy citations, and the supervisor review form. |

---

## 2. Entry HTML & Public Assets

| File | Responsibility |
| --- | --- |
| [`index.html`](index.html) | Vite HTML shell setting page title, theme color, viewport, favicon, and `/src/main.tsx` module entry. |
| [`public/favicon.svg`](public/favicon.svg) & [`public/icons.svg`](public/icons.svg) | Static icon assets served from `/`. |

---

## 3. Build, Tooling & Configuration

| File | Responsibility |
| --- | --- |
| [`package.json`](package.json) | Declares React 19 runtime deps and TypeScript, Vite, and Oxlint dev deps; defines `dev`, `build` (`tsc -b && vite build`), `lint` (`oxlint`), and `preview` scripts. |
| [`vite.config.ts`](vite.config.ts) | Configures `@vitejs/plugin-react` and proxies `/api/v1` requests to `http://127.0.0.1:8123` during local development. |
| [`tsconfig.json`](tsconfig.json), [`tsconfig.app.json`](tsconfig.app.json), [`tsconfig.node.json`](tsconfig.node.json) | Project-reference TypeScript configuration with strict unused-local/parameter checks and `verbatimModuleSyntax`. |
| [`.oxlintrc.json`](.oxlintrc.json) | Enables `react`, `typescript`, and `oxc` lint plugins, enforcing `react/rules-of-hooks` and `react/only-export-components`. |
| [`.env.example`](.env.example), [`.gitignore`](.gitignore), [`.dockerignore`](.dockerignore) | Environment template (`VITE_API_BASE_URL`, `CLAIMS_WEB_PORT`, `CLAIMS_WEB_NETWORK`) and build/VCS exclusions. |

---

## 4. Container & Reverse Proxy (`Dockerfile`, `compose.yaml`)

- **Multi-stage build** ([`Dockerfile`](Dockerfile)): Uses `node:24-bookworm-slim` with `pnpm@10.28.2` (`--frozen-lockfile`) to compile `dist/` (embedding `VITE_API_BASE_URL` at build time), then copies only static assets into `nginx:1.28-alpine`.
- **Nginx & Docker network** ([`compose.yaml`](compose.yaml)): Exposes `127.0.0.1:${CLAIMS_WEB_PORT:-8124}:80` and joins the external `clearpath-web` network created by `App-Backend`. Embedded Nginx config sets `client_max_body_size 13m` (matching the 12 MiB upload limit), proxies `/api/v1/` to `http://clearpath-api:8000`, and serves `/index.html` fallback for client-side routes.

---

## 5. Key Frontend Workflows & Invariants

- **Session, CSRF & Idempotency**: `api.ts` sends `credentials: 'include'` on every request so the HttpOnly `claim_session` cookie is attached. The `csrf_token` returned by `/sessions` or `/sessions/current` is kept only in memory (never `localStorage`) and sent as `X-CSRF-Token` on all non-`GET` calls. Every mutating claim, evidence, assessment, and review call generates a fresh `Idempotency-Key` via `crypto.randomUUID()`.
- **Private Evidence Previews**: Because evidence downloads are authenticated and private, `ClaimDetail` fetches image bytes via `apiFetch()` and renders temporary `URL.createObjectURL()` blob URLs, revoking them on refresh or unmount to prevent memory leaks.
- **Async AI Job Polling**: Photo observation (`/observations`) and cited assessment (`/assessment-jobs`) calls return `202` job IDs; `pollJob()` polls `/claims/jobs/{jobId}` every 1.5 seconds (up to 120 attempts) and reloads claim details once the job reaches `succeeded` or `failed`.
- **Distinct Photo & Revision Safety**: Claimants are warned client-side when uploaded photos share a `sha256` hash across categories, and claim submission automatically responds to any open `EvidenceRequest`s sequentially using the latest `revision` before calling `/validate`.
