import logging
import os
from contextlib import asynccontextmanager, contextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend.app.database import DatabaseUnavailable, get_session
from backend.commerce.catalog.queries import list_categories
from backend.commerce.catalog.schemas import CatalogError

from .embeddings import MODEL_VERSION, BoundedQueryEncoder
from .index import SearchIndex
from .ranking import SearchSnapshot, category_previews
from .schemas import QueryEmbeddingRequest, QueryEmbeddingResponse, RankedPreviews, RankedProducts, RankRequest

index = SearchIndex()
logger = logging.getLogger(__name__)


def query_encoder(request: Request) -> BoundedQueryEncoder | None:
    return request.app.state.query_encoder


def warm_index() -> SearchSnapshot | None:
    with contextmanager(get_session)() as session:
        return index.get(session)


@asynccontextmanager
async def lifespan(app: FastAPI):
    encoder = BoundedQueryEncoder()
    app.state.query_encoder = encoder
    try:
        try:
            snapshot = await run_in_threadpool(warm_index)
            if snapshot is None:
                logger.warning("Keyword index has not been built. Run: uv run --locked python -m scripts.rebuild_search_index")
            elif snapshot.semantic_ids:
                encoder.warm()
        except DatabaseUnavailable:
            if os.environ.get("DATABASE_URL"):
                logger.warning("Search could not connect to PostgreSQL. Check DATABASE_URL and database availability.")
            else:
                logger.warning("Set DATABASE_URL in the terminal that starts the search service.")
        except ProgrammingError as exc:
            if getattr(exc.orig, "sqlstate", None) not in {"42P01", "42703"}:
                raise
            logger.warning("Search schema is incomplete. Apply the search migrations listed in README.md.")
        yield
    finally:
        encoder.close()
        app.state.query_encoder = None


app = FastAPI(title="E-Market Search", lifespan=lifespan)
app.state.query_encoder = None


@app.exception_handler(DatabaseUnavailable)
async def database_unavailable(_request: Request, _error: DatabaseUnavailable) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "Search temporarily unavailable"})


@app.get("/internal/v1/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/internal/v1/metrics")
def metrics(encoder: Annotated[BoundedQueryEncoder | None, Depends(query_encoder)]) -> dict[str, int]:
    """Query-encoder counters since start: semantic fallbacks mean a search used keyword ranking only."""
    return encoder.stats() if encoder is not None else {}


@app.post("/internal/v1/embeddings/query", operation_id="embedSearchQuery",
          responses={503: {"model": CatalogError, "description": "MiniLM temporarily unavailable"}})
def embed_search_query(request: QueryEmbeddingRequest,
                       encoder: Annotated[BoundedQueryEncoder | None, Depends(query_encoder)]) -> QueryEmbeddingResponse:
    result = encoder.embed(request.text) if encoder is not None else None
    if result is None:
        raise HTTPException(503, "Query embedding temporarily unavailable")
    return QueryEmbeddingResponse(model_version=MODEL_VERSION, embedding=result.tolist())


def require_snapshot(session: Session) -> SearchSnapshot:
    try:
        snapshot = index.get(session)
    except ProgrammingError as exc:
        if getattr(exc.orig, "sqlstate", None) not in {"42P01", "42703"}:
            raise
        snapshot = None
    if snapshot is None:
        raise HTTPException(503, "Search index unavailable")
    return snapshot


@app.post(
    "/internal/v1/search",
    operation_id="rankProducts",
    responses={503: {"model": CatalogError, "description": "Search index unavailable"}},
)
def rank_products(
    request: RankRequest,
    session: Annotated[Session, Depends(get_session)],
    encoder: Annotated[BoundedQueryEncoder | None, Depends(query_encoder)],
) -> RankedProducts:
    snapshot = require_snapshot(session)
    session.rollback()
    return RankedProducts(product_ids=snapshot.rank(request.q, set(request.eligible_ids), encoder))


@app.post(
    "/internal/v1/search/previews",
    operation_id="rankSearchPreviews",
    responses={503: {"model": CatalogError, "description": "Search index unavailable"}},
)
def rank_search_previews(
    request: RankRequest,
    session: Annotated[Session, Depends(get_session)],
    encoder: Annotated[BoundedQueryEncoder | None, Depends(query_encoder)],
) -> RankedPreviews:
    snapshot = require_snapshot(session)
    categories = list_categories(session)
    session.rollback()
    return RankedPreviews(
        product_ids=snapshot.preview_rank(request.q, set(request.eligible_ids), encoder),
        categories=category_previews(request.q, categories),
    )
