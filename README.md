# Clearpath Motor Claims

[![App-Backend Tests](https://img.shields.io/github/actions/workflow/status/zyr-ux/Claim-Processing-App/app-backend-ci.yml?label=App-Backend%20Tests)](https://github.com/zyr-ux/Claim-Processing-App/actions/workflows/app-backend-ci.yml)

Clearpath is a local motor insurance claim demo. A claimant submits evidence, an assigned handler prepares a cited assessment, and a supervisor records a human review decision. Claimants can sign back in to track progress and see the assessment. Estimates are indicative, not settlement offers.

| Project | Responsibility |
| --- | --- |
| [Backend](App-Backend/README.md) | FastAPI, PostgreSQL/pgvector, private evidence, assessments, and audit history |
| [Frontend](App-Frontend-Web/README.md) | React and TypeScript workspaces for claimants, handlers, and supervisors |

## Run the demo

1. Follow the [backend setup](App-Backend/README.md#run-with-docker-compose), including the demo seed command.
2. Start the separate [frontend Compose stack](App-Frontend-Web/README.md#run-with-docker-compose) and open http://127.0.0.1:8124.
3. Sign in below. Use the seeded vehicle **DEMO1234** to start a claim. Sign out before switching roles.

## Demo sign-ins

Compose creates the database and applies migrations, but does not create demo
accounts. The demo seeder requires `APP_ENV=development`. See the
[backend seeding walkthrough](App-Backend/README.md#seed-the-demo-accounts)
for how to switch modes, rebuild the API, and run the seed command.

**Password for all three accounts: `password`.**

| Role | Email |
| --- | --- |
| Claimant | `claim.user@example.com` |
| Handler (adjuster) | `handler@example.com` |
| Supervisor | `supervisor@example.com` |

These credentials are public. Seed them only in a private demo environment with
synthetic claims and evidence. Returning the API to production mode does not
disable accounts already seeded. There is no public signup.

See the [walkthrough](App-Frontend-Web/README.md#walk-through-a-claim), [API examples](App-Backend/docs/api-examples.md), and [project plan](PLAN.md).

## Serve over HTTPS with Caddy

Run Caddy on the **same host** as the two Compose stacks. Replace `example.com` throughout this section with your own domain, keeping the `claims` and `claims-api` subdomains. Keep the default loopback ports (frontend `8124`, API `8123`) or adjust the upstreams below.

Put these site blocks in your Caddy configuration:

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

1. Point DNS for `claims.example.com` and `claims-api.example.com` at the Caddy host and make ports 80 and 443 reachable.
2. Set these values in the backend environment alongside a unique session secret and your provider configuration:

   ```dotenv
   APP_ENV=production
   COOKIE_SECURE=true
   ALLOWED_HOSTS=["claims.example.com","claims-api.example.com","localhost","127.0.0.1"]
   ALLOWED_ORIGINS=["https://claims.example.com"]
   ```

   Use a separate production database and privately provisioned accounts, not the publicly documented local demo logins or a database already seeded with them.
3. In the frontend directory, set `VITE_API_BASE_URL=https://claims-api.example.com/api/v1/` in a local `.env` file and run `docker compose up -d --build --wait` after starting the backend stack. Vite embeds the URL at build time, so rebuild the frontend if it changes.
4. Load the Caddyfile (validate first with `caddy validate --config Caddyfile --adapter caddyfile`). Caddy will manage HTTPS when public DNS and certificate validation are available.

The production frontend calls `https://claims-api.example.com/api/v1/` directly, including evidence downloads. The API allows credentialed CORS from `https://claims.example.com` via `ALLOWED_ORIGINS`. Cookies remain scoped to the API host; they do not need a shared cookie domain. Check `https://claims-api.example.com/api/v1/ready` after deployment.
