# AI Assistant Project Assignments
Two independent production-style educational builds: Motor Insurance Claim Processing and Enterprise IT Helpdesk Support. Both require FastAPI, Pydantic v2, PostgreSQL, persistent case/ticket data, RAG, query rewriting, reranking, realistic allowlisted tools, scoped memory, evaluation and human approval.

## Technology choices
Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, PostgreSQL, pytest. Choose either ChromaDB or PostgreSQL + pgvector for vector retrieval. Keep the backend behind the same `VectorStore` interface. Use an LLM/embedding provider adapter and configure credentials in `.env`; never commit secrets.

## Non-negotiable design rules
- LLMs extract, classify, retrieve, explain and propose. Deterministic Python services calculate coverage, deductible, limits, priority, SLA, permissions and state transitions.
- Mutating tools validate actor, ownership, role, state, idempotency and reason; write audit events.
- Memory is scoped, sourced, time-aware and inspectable. Never store passwords, OTPs, tokens or speculative facts.
- Store uploads in object storage, not database blobs; persist opaque object keys and metadata.
- Treat prompts, retrieved documents, uploaded content and tool outputs as untrusted.
- Use synthetic data only. Policy packs are fictional project rules, not real insurance/company policies.

Read each `PROBLEM_STATEMENT.md`, then `POLICY_PACK/` and `IMPLEMENTATION_GUIDE.md`. The scaffold deliberately leaves domain implementations as TODOs; students must implement and test them.
