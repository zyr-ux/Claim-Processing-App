from functools import lru_cache


EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
EMBEDDING_IDENTITY = f"{EMBEDDING_MODEL}@{EMBEDDING_REVISION}"
RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L6-v2"
RERANKER_REVISION = "233902d25c440f23af6f7d6e94d2946bac0bee0a"


@lru_cache(maxsize=1)
def _embedding_model():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(EMBEDDING_MODEL, revision=EMBEDDING_REVISION, device="cpu")


@lru_cache(maxsize=1)
def _cross_encoder():
    from sentence_transformers import CrossEncoder

    return CrossEncoder(RERANKER_MODEL, revision=RERANKER_REVISION, device="cpu")


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    vectors = _embedding_model().encode(
        texts,
        normalize_embeddings=True,
        show_progress_bar=False,
        convert_to_numpy=True,
    )
    if vectors.ndim != 2 or vectors.shape[1] != 384:
        raise ValueError("Embedding model returned an unexpected vector dimension")
    return vectors.tolist()


def split_for_embedding(text: str, max_tokens: int = 240) -> list[str]:
    model = _embedding_model()
    token_limit = min(max_tokens, model.max_seq_length)
    encoded = model.tokenizer(
        text,
        add_special_tokens=True,
        truncation=False,
        return_offsets_mapping=True,
    )
    offsets = [
        (start, end)
        for start, end in encoded["offset_mapping"]
        if end > start
    ]
    if len(encoded["input_ids"]) <= token_limit:
        return [text]
    special_tokens = model.tokenizer.num_special_tokens_to_add(pair=False)
    content_limit = token_limit - special_tokens
    if content_limit < 1:
        raise ValueError("Embedding token limit is too small")
    chunks = []
    for index in range(0, len(offsets), content_limit):
        start = offsets[index][0]
        end = offsets[min(index + content_limit, len(offsets)) - 1][1]
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
    return chunks


def rerank_scores(query: str, texts: list[str]) -> list[float]:
    if not texts:
        return []
    scores = _cross_encoder().predict([[query, text] for text in texts], show_progress_bar=False)
    return [float(score) for score in scores]
