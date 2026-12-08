import os

import httpx
from pydantic import ValidationError
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.discovery.search.embeddings import MODEL_VERSION
from backend.discovery.search.models import SearchPhraseEmbedding
from backend.discovery.search.schemas import QueryEmbeddingResponse

from .profiles import unit_vector


def fetch_query_embedding(client: httpx.Client, phrase: str) -> list[float] | None:
    url = os.environ.get("SEARCH_SERVICE_URL", "http://127.0.0.1:8001").rstrip("/")
    try:
        response = client.post(f"{url}/internal/v1/embeddings/query", json={"text": phrase[:200].strip()})
        response.raise_for_status()
        result = QueryEmbeddingResponse.model_validate_json(response.content)
    except (httpx.HTTPError, ValidationError):
        return None
    if result.model_version != MODEL_VERSION:
        return None
    vector = unit_vector(result.embedding)
    return vector.tolist() if vector is not None else None


def cache_query_embeddings(session: Session, vectors: dict[int, list[float]]) -> None:
    if vectors:
        session.execute(insert(SearchPhraseEmbedding).values([
            {"phrase_id": phrase, "model_version": MODEL_VERSION, "embedding": vector}
            for phrase, vector in sorted(vectors.items())
        ]).on_conflict_do_nothing())
