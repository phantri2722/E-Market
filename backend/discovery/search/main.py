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
from backend.commerce.catalog.schemas import CatalogError

from .index import SearchIndex
from .schemas import RankedProducts, RankRequest

index = SearchIndex()
logger = logging.getLogger(__name__)


def warm_index() -> bool:
    with contextmanager(get_session)() as session:
        return index.get(session) is not None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        if not await run_in_threadpool(warm_index):
            logger.warning("Keyword index has not been built. Run: uv run --locked python -m scripts.rebuild_search_index")
    except DatabaseUnavailable:
        if os.environ.get("DATABASE_URL"):
            logger.warning("Search could not connect to PostgreSQL. Check DATABASE_URL and database availability.")
        else:
            logger.warning("Set DATABASE_URL in the terminal that starts the search service.")
    except ProgrammingError as exc:
        if getattr(exc.orig, "sqlstate", None) != "42P01":
            raise
        logger.warning("Search tables are missing. Apply database/migrations/002_search_documents.sql.")
    yield


app = FastAPI(title="E-Market Search", lifespan=lifespan)


@app.exception_handler(DatabaseUnavailable)
async def database_unavailable(_request: Request, _error: DatabaseUnavailable) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "Search temporarily unavailable"})


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post(
    "/internal/search",
    operation_id="rankProducts",
    responses={503: {"model": CatalogError, "description": "Search index unavailable"}},
)
def rank_products(
    request: RankRequest, session: Annotated[Session, Depends(get_session)]
) -> RankedProducts:
    try:
        snapshot = index.get(session)
    except ProgrammingError as exc:
        if getattr(exc.orig, "sqlstate", None) != "42P01":
            raise
        snapshot = None
    if snapshot is None:
        raise HTTPException(503, "Search index unavailable")
    return RankedProducts(product_ids=snapshot.rank(request.q, set(request.eligible_ids)))
