import os

import httpx
from pydantic import ValidationError

from backend.discovery.search.embeddings import MODEL_VERSION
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
