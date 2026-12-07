from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import RequestResponseEndpoint

from backend.commerce.catalog.routes import router as catalog_router
from backend.discovery.search.routes import router as search_router

from .database import DatabaseUnavailable

app = FastAPI(title="E-Market API")
app.include_router(catalog_router)
app.include_router(search_router)

SEARCH_READ_PATHS = {"/api/v1/search", "/api/v1/search/previews"}
SEARCH_PATHS = SEARCH_READ_PATHS | {"/api/v1/search-submissions"}


@app.middleware("http")
async def disable_search_caching(request: Request, call_next: RequestResponseEndpoint) -> Response:
    response = await call_next(request)
    if request.url.path.rstrip("/") in SEARCH_READ_PATHS:
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(DatabaseUnavailable)
async def database_unavailable(request: Request, _error: DatabaseUnavailable) -> JSONResponse:
    area = "Search" if request.url.path.rstrip("/") in SEARCH_PATHS else "Catalog"
    return JSONResponse(status_code=503, content={"detail": f"{area} temporarily unavailable"})


@app.get("/api/v1/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
