# Clearpath Web

A React and TypeScript frontend for the motor claim workflow. The Vite dev server proxies same-origin `/api/v1` requests to FastAPI at `127.0.0.1:8000`. Authentication uses the backend session cookie.

## Start the web app

### Run with Docker Compose

Start and seed the [backend stack](../App-Backend/README.md#run-with-docker-compose)
first. Then run this from the frontend directory:

```sh
docker compose up -d --build --wait
```

Open http://127.0.0.1:8080 and use the [demo sign-ins](../README.md#demo-sign-ins).
The image builds from the pnpm lockfile and serves the static app with Nginx.
Nginx forwards `/api/v1` to the backend over the shared Docker network, so no
local Node installation, Vite server, or browser CORS setup is needed.
Set `CLAIMS_WEB_PORT` to use a different host port.
For overrides, copy [`.env.example`](.env.example) to `.env`. The public API URL
is a build-time setting; rebuild after changing it.

Stop the frontend with `docker compose down` before taking down the backend.
Each stack has its own Compose project and can be rebuilt independently.

### Develop with Vite

Start and seed the [backend](../App-Backend/README.md#run-with-docker-compose) first. From this directory, with Node.js and pnpm installed:

```sh
pnpm install --frozen-lockfile
pnpm dev --host 127.0.0.1
```

Open http://127.0.0.1:5173 or the URL printed by Vite. On Windows, if dependencies are already installed, you can also run `npm.cmd run dev -- --host 127.0.0.1`. The [demo sign-ins](../README.md#demo-sign-ins) are in the root README.

## Walk through a claim

1. **Claimant:** Choose the insured vehicle, enter incident details and upload evidence. A collision requires licence details, a fictional policy schedule under **Policy schedule**, and three distinct photos under **Vehicle overview photo**, **Damage close-up photo**, and **Side / opposite view photo**. Repeating the same file under different categories does not count. Submit the claim.
2. **Supervisor:** Open the submitted claim and assign it to the handler.
3. **Handler:** Open the assigned claim, analyze vehicle photos under **Evidence**, confirm photo-linked repair items under **Assessment**, and select **Run cited assessment**.
4. **Supervisor:** Review the saved assessment and record a reasoned decision. Approval for progression does not authorize payment.
5. **Claimant:** Sign back in to see the current status, indicative estimate and citations. An unknown amount is not zero. If the claim needs information, use the checklist to supply what is missing and resubmit.

Vehicle photo categories accept JPEG or PNG; documents may also be readable PDFs. The per-file limit is 12 MiB. Claimants can remove eligible evidence while a claim is editable and permanently delete unsubmitted drafts.

## Development

- `pnpm build` type-checks and creates the production bundle in `dist/`.
- `pnpm lint` runs Oxlint.
- To deploy the frontend against a separate API origin, set `VITE_API_BASE_URL` before building and configure credentialed CORS on the API. See the [Caddy deployment instructions](../README.md#serve-over-https-with-caddy). When unset, the app defaults to same-origin `/api/v1`.
- If Vite reports `ECONNREFUSED`, check http://127.0.0.1:8000/api/v1/ready before retrying.
