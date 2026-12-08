"""Catalog API v2.

Breaking changes from v1 (see docs/course/08-API-Lifecycle.md):

* ``unit_price_vnd`` (decimal string) becomes ``price: {amount, currency}`` with an integer amount.
* ``in_stock`` (boolean) becomes ``availability`` (``in_stock`` | ``out_of_stock``).
* Offset paging (``offset``/``next_offset``) becomes an opaque cursor (``after``/``page.next_cursor``),
  so pages stay stable while sellers add listings.
* The list wraps items in ``data`` and adds ``page`` metadata.

Additions: ``rating`` on every product and a ``fields`` mask for partial responses.
"""

import base64
import binascii
from datetime import UTC, datetime
from email.utils import format_datetime
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Response
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.commerce.reviews.models import Review

from .models import Category, Product
from .queries import category_scope, product_summary_query
from .routes import CatalogSession
from .schemas import CatalogError, validate_product_id

V1_SUNSET = datetime(2027, 6, 30, tzinfo=UTC)
V1_DEPRECATED_AT = datetime(2026, 12, 15, tzinfo=UTC)
FIELDS = ("id", "name", "brand", "category", "shop", "price", "availability", "primary_image_url", "rating")


def deprecate_v1(response: Response, successor: str) -> None:
    """RFC 9745 Deprecation, RFC 8594 Sunset, and a successor-version link on v1 catalog reads."""
    response.headers["Deprecation"] = f"@{int(V1_DEPRECATED_AT.timestamp())}"
    response.headers["Sunset"] = format_datetime(V1_SUNSET, usegmt=True)
    response.headers["Link"] = f'<{successor}>; rel="successor-version", </redoc#tag/Catalog-v2>; rel="deprecation"'


class Money(BaseModel):
    amount: int = Field(examples=[249000])
    currency: Literal["VND"] = "VND"


class Rating(BaseModel):
    average: float | None
    count: int


class CategoryRef(BaseModel):
    slug: str
    name: str


class ShopRef(BaseModel):
    name: str
    province_code: str


class ProductV2(BaseModel):
    id: str
    name: str | None = None
    brand: str | None = None
    category: CategoryRef | None = None
    shop: ShopRef | None = None
    price: Money | None = None
    availability: Literal["in_stock", "out_of_stock"] | None = None
    primary_image_url: str | None = None
    rating: Rating | None = None


class PageInfo(BaseModel):
    limit: int
    next_cursor: str | None


class ProductListV2(BaseModel):
    data: list[ProductV2]
    page: PageInfo


def _fields(value: str | None) -> set[str]:
    if value is None:
        return set(FIELDS)
    requested = {item.strip() for item in value.split(",") if item.strip()}
    unknown = requested - set(FIELDS)
    if unknown:
        raise HTTPException(400, f"Unknown fields: {', '.join(sorted(unknown))}. Allowed: {', '.join(FIELDS)}")
    return requested | {"id"}


def _encode(product_id: int) -> str:
    return base64.urlsafe_b64encode(f"p:{product_id}".encode()).decode().rstrip("=")


def _decode(cursor: str) -> int:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        prefix, value = raw.split(":", 1)
        if prefix != "p" or not value.isdigit() or not 0 < int(value) <= 9_223_372_036_854_775_807:
            raise ValueError
        return int(value)
    except (ValueError, UnicodeDecodeError, binascii.Error):
        raise HTTPException(400, "Invalid cursor") from None


def _ratings(session: Session, ids: list[int]) -> dict[int, tuple[int, float | None]]:
    rows = session.execute(
        select(Review.product_id, func.count(), func.avg(Review.rating))
        .where(Review.product_id.in_(ids), Review.status == "published").group_by(Review.product_id)
    ).all()
    return {product_id: (count, round(float(average), 2)) for product_id, count, average in rows}


def _view(row, category_name: str, rating: tuple[int, float | None] | None, fields: set[str]) -> ProductV2:
    product, category_slug, shop, quantity, image_url = row
    full = ProductV2(
        id=str(product.id), name=product.name, brand=product.brand,
        category=CategoryRef(slug=category_slug, name=category_name),
        shop=ShopRef(name=shop.name, province_code=shop.province_code),
        price=Money(amount=product.unit_price, currency="VND"), availability="in_stock" if (quantity or 0) > 0 else "out_of_stock",
        primary_image_url=image_url,
        rating=Rating(count=rating[0], average=rating[1]) if rating else Rating(count=0, average=None),
    )
    return ProductV2(**{name: getattr(full, name) for name in fields})


router = APIRouter(prefix="/api/v2", tags=["Catalog v2"], responses={
    200: {"headers": {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}},
    400: {"model": CatalogError, "description": "Invalid cursor or field mask"},
    503: {"model": CatalogError, "description": "Catalog temporarily unavailable"},
})
FieldMask = Annotated[str | None, Query(max_length=200, description=f"Comma-separated subset of: {', '.join(FIELDS)}",
                                        examples=["id,name,price"])]


@router.get("/products", operation_id="listProductsV2", response_model=ProductListV2,
            response_model_exclude_unset=True)
def list_products_v2(
    response: Response, session: CatalogSession,
    category: Annotated[str | None, Query(min_length=1, max_length=100, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 24,
    after: Annotated[str | None, Query(max_length=64, description="Cursor from page.next_cursor")] = None,
    fields: FieldMask = None,
):
    selected = _fields(fields)
    statement = product_summary_query()
    if category is not None:
        scope = category_scope(session, category)
        if scope is None:
            raise HTTPException(404, "Category not found")
        statement = statement.where(scope)
    if after is not None:
        statement = statement.where(Product.id > _decode(after))
    statement = statement.add_columns(Category.name).order_by(Product.id).limit(limit + 1)
    rows = session.execute(statement).all()
    page = rows[:limit]
    ratings = _ratings(session, [row[0].id for row in page]) if "rating" in selected else {}
    data = [_view(row[:5], row[5], ratings.get(row[0].id), selected) for row in page]
    response.headers["Cache-Control"] = "no-store"
    return ProductListV2(data=data, page=PageInfo(
        limit=limit, next_cursor=_encode(page[-1][0].id) if len(rows) > limit else None))


@router.get("/products/{product_id}", operation_id="getProductV2", response_model=ProductV2,
            response_model_exclude_unset=True, responses={404: {"model": CatalogError}})
def get_product_v2(
    product_id: Annotated[str, Path(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_product_id)],
    response: Response, session: CatalogSession, fields: FieldMask = None,
):
    selected = _fields(fields)
    row = session.execute(product_summary_query().add_columns(Category.name)
                          .where(Product.id == int(product_id))).one_or_none()
    if row is None:
        raise HTTPException(404, "Product not found")
    response.headers["Cache-Control"] = "no-store"
    return _view(row[:5], row[5], _ratings(session, [row[0].id]).get(row[0].id), selected)
