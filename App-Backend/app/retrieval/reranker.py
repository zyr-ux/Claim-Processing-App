from app.retrieval.embeddings import rerank_scores


def rerank(query: str, candidates: list[dict], top_n: int = 5) -> list[dict]:
    if top_n < 1:
        raise ValueError("top_n must be positive")
    scores = rerank_scores(query, [candidate["content"] for candidate in candidates])
    ranked = []
    for original_rank, (candidate, score) in enumerate(
        zip(candidates, scores, strict=True), start=1
    ):
        ranked.append({**candidate, "original_rank": original_rank, "rerank_score": score})
    return sorted(ranked, key=lambda item: item["rerank_score"], reverse=True)[:top_n]
