import logging

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.middleware.base import RequestResponseEndpoint

from backend.commerce.accounts.authentication import valid_storefront_origin
from backend.commerce.accounts.routes import router as account_router
from backend.commerce.cart.routes import router as cart_router
from backend.commerce.cart.service import CartConflict
from backend.commerce.catalog.routes import router as catalog_router
from backend.commerce.orders.routes import orders_router, router as checkout_router
from backend.commerce.orders.service import CheckoutConflict, OrderConflict
from backend.discovery.homepage.routes import router as popular_router
from backend.discovery.search.routes import router as search_router
from backend.discovery.similar_products.routes import router as similar_products_router

from .database import DatabaseUnavailable

app = FastAPI(title="E-Market API")
app.include_router(catalog_router)
app.include_router(search_router)
app.include_router(account_router)
app.include_router(cart_router)
app.include_router(checkout_router)
app.include_router(orders_router)
app.include_router(popular_router)
app.include_router(similar_products_router)

SEARCH_READ_PATHS = {"/api/v1/search", "/api/v1/search/previews", "/api/v1/search/hint"}
SEARCH_PATHS = SEARCH_READ_PATHS | {"/api/v1/search-submissions"}
ACCOUNT_FIELDS = {"email", "full_name", "password", "current_password", "new_password", "purpose", "credential"}
logger = logging.getLogger(__name__)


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
    return response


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


@app.get("/api/v1/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
