# Clearpath Motor Claims

[![App-Backend Tests](https://img.shields.io/github/actions/workflow/status/zyr-ux/Claim-Processing-App/app-backend-ci.yml?label=App-Backend%20Tests)](https://github.com/zyr-ux/Claim-Processing-App/actions/workflows/app-backend-ci.yml)

Clearpath is a local motor insurance claim processing application. A claimant submits a claim and evidence, an assigned handler (adjuster) prepares a policy-cited assessment, and a supervisor records a human review decision. Claimants can sign back in to track timeline progress and view assessment outcomes.

## Projects

| Project | Responsibility |
| --- | --- |
| [Backend](App-Backend/) | FastAPI, PostgreSQL 16 + `pgvector`, private evidence storage, deterministic rules, AI assessment jobs, and audit history |
| [Frontend](App-Frontend-Web/) | React + TypeScript workspaces for claimants, handlers, and supervisors |

---

## Run the Demo

1. **Start and seed the backend**: Follow the [backend Docker Compose setup](App-Backend/README.md#run-with-docker-compose), including [seeding the demo accounts](App-Backend/README.md#seed-the-demo-accounts).
2. **Start the frontend**: Start the separate [frontend Compose stack](App-Frontend-Web/README.md#run-with-docker-compose) and open `http://127.0.0.1:8124`.
3. **Walk through a claim**: Sign in with a demo account below, use the seeded vehicle **`DEMO1234`** to file a claim, and sign out before switching roles.

---

## Demo sign-ins

Compose creates the database and applies migrations, but does not seed user accounts automatically. The demo seeder requires `APP_ENV=development` (see the [backend seeding walkthrough](App-Backend/README.md#seed-the-demo-accounts)).

**Password for all three accounts:** `password`

| Role | Email |
| --- | --- |
| Claimant | `claim.user@example.com` |
| Handler (adjuster) | `handler@example.com` |
| Supervisor | `supervisor@example.com` |


---

## Serve over HTTPS with Caddy

Run Caddy on the **same host** as both Compose stacks. Replace `example.com` with your own domain, keeping the `claims` and `claims-api` subdomains and default loopback ports (frontend `8124`, API `8123`).

### 1. Caddyfile

```caddyfile
claims.example.com {
    reverse_proxy 127.0.0.1:8124
}

claims-api.example.com {
    request_body {
        max_size 13MiB
    }
    reverse_proxy 127.0.0.1:8123
}
```

### 2. Environment & Deployment

1. **DNS & firewall**: Point `claims.example.com` and `claims-api.example.com` at the Caddy host with ports `80` and `443` reachable.
2. **Backend `.env`**: Use a separate production database, privately provisioned accounts (never the public demo logins), a strong `SESSION_SECRET`, and:

   ```dotenv
   APP_ENV=production
   COOKIE_SECURE=true
   ALLOWED_HOSTS=["claims.example.com","claims-api.example.com","localhost","127.0.0.1"]
   ALLOWED_ORIGINS=["https://claims.example.com"]
   ```

3. **Frontend `.env`**: Set `VITE_API_BASE_URL=https://claims-api.example.com/api/v1/` and run `docker compose up -d --build --wait` after the backend is up (Vite embeds this URL at build time).
4. **Start Caddy**: Validate with `caddy validate --config Caddyfile --adapter caddyfile` and reload Caddy. Verify readiness at `https://claims-api.example.com/api/v1/ready`.

