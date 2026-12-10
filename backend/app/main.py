import logging
import os

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.middleware.base import RequestResponseEndpoint

from backend.commerce.accounts.authentication import secure_cookies, valid_storefront_origin
from backend.commerce.accounts.routes import router as account_router
from backend.commerce.admin.routes import router as admin_router
from backend.commerce.cart.routes import router as cart_router
from backend.commerce.cart.service import CartConflict
from backend.commerce.catalog.routes import router as catalog_router
from backend.commerce.catalog.v2 import router as catalog_v2_router
from backend.commerce.orders.routes import orders_router, router as checkout_router
from backend.commerce.orders.service import CheckoutConflict, OrderConflict
from backend.commerce.reviews.routes import router as reviews_router
from backend.commerce.sellers.routes import router as seller_router
from backend.discovery.assistant.routes import router as assistant_router
from backend.discovery.homepage.routes import router as popular_router
from backend.discovery.search.routes import router as search_router
from backend.discovery.similar_products.routes import router as similar_products_router

from . import http_cache, observability
from .prometheus import router as metrics_router
from .database import DatabaseUnavailable, get_session
from .errors import ApiError
from .logging_setup import configure_logging
from .openapi_docs import add_examples

API_VERSION = "1.4.0"
DESCRIPTION = """
Public API of **E-Market**, a multi-shop marketplace with product discovery.

* **Consumers:** the React storefront, seller center, and admin console, plus integrators using the same contract.
* **Authentication:** `POST /api/v1/auth/sessions` returns a 15-minute access JWT (send it as
  `Authorization: Bearer <token>`) and sets an HttpOnly refresh cookie. Roles: buyer, seller, admin.
* **CSRF guard:** state-changing requests to private areas must send the storefront `Origin` header.
* **Errors:** every error is JSON with `detail`; business conflicts add a stable `code`.
* **Versioning:** URI versioning. `/api/v2/products` supersedes the deprecated v1 catalog reads
  (`Deprecation`/`Sunset` headers, sunset 2027-06-30). Quickstart: `docs/course/04-API-Guide.md`;
  migration guide: `docs/course/08-API-Lifecycle.md`.
"""
TAGS = [
    {"name": "Catalog", "description": "Category tree and published listings (v1, deprecated reads)."},
    {"name": "Catalog v2", "description": (
        "Cursor-paged catalog with structured price, rating, and field masks. Migrating from v1: "
        "`unit_price_vnd` → `price.amount` (integer) + `price.currency`; `in_stock` → `availability`; "
        "`offset`/`next_offset` → `after`/`page.next_cursor`; list items are under `data`. "
        "v1 `/products` reads are deprecated since 2026-12-15 and sunset on 2027-06-30.")},
    {"name": "Search", "description": "Hybrid BM25 + semantic search, previews, and personalized hint."},
    {"name": "Accounts", "description": "Registration, sessions, refresh, password, and Google linking."},
    {"name": "Buyer cart"}, {"name": "Buyer checkout"}, {"name": "Buyer orders"},
    {"name": "Reviews and reports", "description": "Verified reviews after delivery, ratings, and abuse reports."},
    {"name": "Seller center", "description": "Shop-scoped fulfillment and listing management."},
    {"name": "Admin console", "description": "Categories, staff accounts, shop memberships, moderation, operations."},
    {"name": "Shopping assistant", "description": "Chat-based discovery grounded in catalog facts."},
]

app = FastAPI(
    title="E-Market API", version=API_VERSION, description=DESCRIPTION, openapi_tags=TAGS,
    contact={"name": "E-Market team (INT3505E 2, Group 9)"}, license_info={"name": "Coursework use"},
)
app.include_router(catalog_router)
app.include_router(catalog_v2_router)
app.include_router(search_router)
app.include_router(account_router)
app.include_router(cart_router)
app.include_router(checkout_router)
app.include_router(orders_router)
app.include_router(popular_router)
app.include_router(similar_products_router)
app.include_router(reviews_router)
app.include_router(seller_router)
app.include_router(admin_router)
app.include_router(assistant_router)
app.include_router(metrics_router)

SEARCH_READ_PATHS = {"/api/v1/search", "/api/v1/search/previews", "/api/v1/search/hint"}
SEARCH_PATHS = SEARCH_READ_PATHS | {"/api/v1/search-submissions"}
ACCOUNT_FIELDS = {"email", "full_name", "password", "current_password", "new_password", "purpose", "credential"}
logger = logging.getLogger(__name__)
configure_logging()


def is_account_path(path: str) -> bool:
    path = path.rstrip("/")
    return path == "/api/v1/users" or path.startswith(("/api/v1/users/", "/api/v1/auth/"))


def is_cart_path(path: str) -> bool:
    return path == "/api/v1/cart" or path.startswith("/api/v1/cart/")


def private_area(path: str) -> str | None:
    if is_account_path(path):
        return "Account"
    if is_cart_path(path):
        return "Cart"
    if path == "/api/v1/checkouts" or path.startswith("/api/v1/checkouts/"):
        return "Checkout"
    if path == "/api/v1/orders" or path.startswith("/api/v1/orders/"):
        return "Orders"
    path = path.rstrip("/")
    if path == "/api/v1/popular" or (path.startswith("/api/v1/products/") and path.endswith("/views")):
        return "Popularity"
    if path == "/api/v1/recommended":
        return "Recommendations"
    if path.startswith("/api/v1/products/") and path.endswith("/similar"):
        return "Similar products"
    if path == "/api/v1/reviews" or path.startswith("/api/v1/reviews/") or (
        path.startswith("/api/v1/products/") and path.endswith(("/reviews", "/reports"))
    ):
        return "Reviews"
    if path.startswith("/api/v1/shops/"):
        return "Seller center"
    if path == "/api/v1/admin" or path.startswith("/api/v1/admin/"):
        return "Admin"
    return None


@app.middleware("http")
async def disable_private_response_caching(request: Request, call_next: RequestResponseEndpoint) -> Response:
    area = private_area(request.url.path)
    if area and request.method in {"POST", "PUT", "DELETE", "PATCH"} and not valid_storefront_origin(request):
        response = JSONResponse(status_code=403, content={"detail": "Request origin is not allowed"})
    else:
        try:
            response = await call_next(request)
        except Exception as exc:
            if not area:
                raise
            logger.error("%s request failed error=%s", area, type(exc).__name__)
            if area in {"Recommendations", "Similar products"}:
                response = JSONResponse(status_code=503, content={"detail": f"{area} temporarily unavailable"})
            else:
                response = JSONResponse(status_code=500, content={"detail": f"{area} request failed"})
    if request.url.path.rstrip("/") in SEARCH_READ_PATHS or area:
        response.headers["Cache-Control"] = "no-store"
    return await http_cache.apply(request, response)


@app.middleware("http")
async def observe(request: Request, call_next: RequestResponseEndpoint) -> Response:
    return await observability.observe_request(request, call_next, hsts=secure_cookies())


@app.exception_handler(ApiError)
async def api_error(_request: Request, error: ApiError) -> JSONResponse:
    return JSONResponse(status_code=error.status_code, content={"detail": error.detail, "code": error.code},
                        headers=error.headers)


@app.exception_handler(CartConflict)
async def cart_conflict(_request: Request, error: CartConflict) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": error.detail, "code": error.code})


@app.exception_handler(CheckoutConflict)
async def checkout_conflict(_request: Request, error: CheckoutConflict) -> JSONResponse:
    omitted = {"cart"} if error.body.cart is None else None
    return JSONResponse(status_code=409, content=error.body.model_dump(mode="json", exclude=omitted))


@app.exception_handler(OrderConflict)
async def order_conflict(_request: Request, error: OrderConflict) -> JSONResponse:
    return JSONResponse(status_code=409, content=error.body.model_dump(mode="json"))


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError) -> Response:
    if request.url.path.rstrip("/") == "/api/v1/search-submissions":
        return JSONResponse(status_code=422, content={"detail": [
            {field: issue[field] for field in ("loc", "msg", "type")} for issue in error.errors()
        ]})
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
    area = private_area(request.url.path) or ("Search" if request.url.path.rstrip("/") in SEARCH_PATHS else "Catalog")
    return JSONResponse(status_code=503, content={"detail": f"{area} temporarily unavailable"})


@app.get("/api/v1/health", tags=["Operations"], operation_id="getHealth",
         description="Liveness: the API process is serving requests.")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/health/ready", tags=["Operations"], operation_id="getReadiness",
         description="Readiness: the API can reach PostgreSQL. Returns 503 when the database is unavailable.",
         responses={503: {"description": "Database unavailable"}})
def ready(session: Session = Depends(get_session)) -> dict[str, str]:
    session.execute(text("SELECT 1"))
    return {"status": "ready", "version": API_VERSION, "environment": os.environ.get("EMARKET_ENV", "local")}


_generated_openapi = app.openapi


def openapi_with_examples() -> dict:
    """FastAPI's generated schema plus descriptions and captured examples (backend/app/openapi_docs.py)."""
    if app.openapi_schema is None:
        app.openapi_schema = add_examples(_generated_openapi(), private_area, SEARCH_PATHS)
    return app.openapi_schema


app.openapi = openapi_with_examples
