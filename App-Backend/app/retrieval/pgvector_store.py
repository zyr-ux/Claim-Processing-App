from sqlalchemy.orm import sessionmaker

from app.api.dependencies import Actor
from app.repositories.claims import search_policy_chunks


class PgVectorPolicyStore:
    def __init__(self, session_factory: sessionmaker):
        self.session_factory = session_factory

    def search(
        self,
        actor: Actor,
        *,
        claim_id: str,
        policy_id: str,
        version: str,
        embedding: list[float],
        top_k: int = 20,
    ):
        with self.session_factory() as session:
            return search_policy_chunks(
                session,
                actor,
                claim_id=claim_id,
                policy_id=policy_id,
                version=version,
                embedding=embedding,
                limit=top_k,
            )
