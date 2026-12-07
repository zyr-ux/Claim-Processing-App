# Clearpath Web

A React 19 and TypeScript frontend for the Clearpath motor claim workflow. For component structure, Nginx proxy details, and client-side invariants, see [ARCHITECTURE.md](ARCHITECTURE.md).

## Run with Docker Compose

Start and seed the [backend stack](../App-Backend/README.md#run-with-docker-compose) first, then start the frontend from this directory:

```sh
docker compose up -d --build --wait
```

Open `http://127.0.0.1:8124` and sign in with a [demo account](../README.md#demo-sign-ins). The container builds from `pnpm-lock.yaml` and serves the static bundle via Nginx, forwarding `/api/v1` to the backend over the shared `clearpath-web` network.

- Copy [`.env.example`](.env.example) to `.env` to override `CLAIMS_WEB_PORT`, `CLAIMS_WEB_NETWORK`, or `VITE_API_BASE_URL` (build-time setting; rebuild after changing).
- Stop the frontend with `docker compose down` before stopping the backend stack.

## Develop with Vite

Start and seed the [backend](../App-Backend/README.md#run-with-docker-compose) first. With Node.js and `pnpm` installed:

```sh
pnpm install --frozen-lockfile
pnpm dev --host 127.0.0.1
```

Open `http://127.0.0.1:5173` (Vite proxies `/api/v1` to `http://127.0.0.1:8123`). On Windows, if dependencies are already installed, you can also run `npm.cmd run dev -- --host 127.0.0.1`.


## Walk through a claim

1. **Claimant**: Select an insured vehicle, enter incident details, and upload evidence (a collision requires licence details, a **Policy schedule**, and three distinct photos under **Vehicle overview photo**, **Damage close-up photo**, and **Side / opposite view photo**). Submit the claim.
2. **Supervisor**: Open the submitted claim and assign it to the handler.
3. **Handler**: Analyze vehicle photos under **Evidence**, confirm photo-linked repair items under **Assessment**, and click **Run cited assessment**.
4. **Supervisor**: Review the saved assessment and record a reasoned decision (approval for progression does not authorize payment).
5. **Claimant**: Sign back in to view the status, indicative estimate, and policy citations, or respond to an open checklist if additional information is requested.

Photos accept JPEG or PNG; documents also accept readable PDFs (12 MiB per-file limit). Claimants can remove evidence while a claim is editable and permanently delete unsubmitted drafts.

## Build, Lint & Deployment

- `pnpm build` — Type-checks (`tsc -b`) and builds the production bundle into `dist/`.
- `pnpm lint` — Runs Oxlint.
- **Separate API origin**: Set `VITE_API_BASE_URL` before building and configure credentialed CORS on the API (see [Caddy deployment instructions](../README.md#serve-over-https-with-caddy)). When unset, requests default to same-origin `/api/v1`.

See [ARCHITECTURE.md](ARCHITECTURE.md), [backend setup](../App-Backend/README.md), and [project overview](../README.md).
