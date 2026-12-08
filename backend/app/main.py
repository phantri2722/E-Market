import logging

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.base import RequestResponseEndpoint

from backend.commerce.accounts.authentication import valid_storefront_origin
from backend.commerce.accounts.routes import router as account_router
from backend.commerce.catalog.routes import router as catalog_router
from backend.discovery.search.routes import router as search_router

from .database import DatabaseUnavailable

app = FastAPI(title="E-Market API")
app.include_router(catalog_router)
app.include_router(search_router)
app.include_router(account_router)

SEARCH_READ_PATHS = {"/api/v1/search", "/api/v1/search/previews"}
SEARCH_PATHS = SEARCH_READ_PATHS | {"/api/v1/search-submissions"}
ACCOUNT_FIELDS = {"email", "full_name", "password", "current_password", "new_password", "purpose", "credential"}
logger = logging.getLogger(__name__)


def is_account_path(path: str) -> bool:
    path = path.rstrip("/")
    return path == "/api/v1/users" or path.startswith(("/api/v1/users/", "/api/v1/auth/"))


@app.middleware("http")
async def disable_private_response_caching(request: Request, call_next: RequestResponseEndpoint) -> Response:
    account_path = is_account_path(request.url.path)
    if account_path and request.method in {"POST", "PUT", "DELETE", "PATCH"} and not valid_storefront_origin(request):
        response = JSONResponse(status_code=403, content={"detail": "Request origin is not allowed"})
    else:
        try:
            response = await call_next(request)
        except Exception as exc:
            if not account_path:
                raise
            logger.error("account_request_failed error=%s", type(exc).__name__)
            response = JSONResponse(status_code=500, content={"detail": "Account request failed"})
    if request.url.path.rstrip("/") in SEARCH_READ_PATHS or account_path:
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError) -> Response:
    if not is_account_path(request.url.path):
        return await request_validation_exception_handler(request, error)
    errors = []
    for issue in error.errors():
        field = issue["loc"][-1] if issue["loc"] else "body"
        code = "required" if issue["type"] == "missing" else "invalid"
        errors.append({"field": field if field in ACCOUNT_FIELDS else "body", "code": code})
    return JSONResponse(status_code=422, content={"detail": "Check your account details", "errors": errors})


@app.exception_handler(DatabaseUnavailable)
async def database_unavailable(request: Request, _error: DatabaseUnavailable) -> JSONResponse:
    if is_account_path(request.url.path):
        area = "Account"
    else:
        area = "Search" if request.url.path.rstrip("/") in SEARCH_PATHS else "Catalog"
    return JSONResponse(status_code=503, content={"detail": f"{area} temporarily unavailable"})


@app.get("/api/v1/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
