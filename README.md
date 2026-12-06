# Clearpath Motor Claims

Clearpath is a local motor insurance claim demo. A claimant submits evidence, an assigned handler prepares a cited assessment, and a supervisor records a human review decision. Claimants can sign back in to track progress and see the assessment. Estimates are indicative, not settlement offers.

| Project | Responsibility |
| --- | --- |
| [Backend](App-Backend/README.md) | FastAPI, PostgreSQL/pgvector, private evidence, assessments, and audit history |
| [Frontend](App-Frontend-Web/README.md) | React and TypeScript workspaces for claimants, handlers, and supervisors |

## Run the demo

1. Follow the [backend setup](App-Backend/README.md#run-with-docker-compose), including the demo seed command.
2. Start the separate [frontend Compose stack](App-Frontend-Web/README.md#run-with-docker-compose) and open http://127.0.0.1:8080.
3. Sign in below. Use the seeded vehicle **DEMO1234** to start a claim. Sign out before switching roles.

## Demo sign-ins

**Password for all three accounts: `password`.**

| Role | Email |
| --- | --- |
| Claimant | `claim.user@example.com` |
| Handler (adjuster) | `handler@example.com` |
| Supervisor | `supervisor@example.com` |

These are public credentials for local development only. Use synthetic claims and evidence. There is no public signup.

See the [walkthrough](App-Frontend-Web/README.md#walk-through-a-claim), [API examples](App-Backend/docs/api-examples.md), and [project plan](PLAN.md).
