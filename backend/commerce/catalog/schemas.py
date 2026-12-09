from typing import Annotated, Literal

from pydantic import BaseModel, Field

PositiveDecimal = Annotated[str, Field(pattern=r"^[1-9][0-9]*$")]
CatalogSort = Literal["featured", "popular", "rating", "price-low"]


def validate_product_id(value: str) -> str:
    if int(value) > 9_223_372_036_854_775_807:
        raise ValueError("Product ID exceeds the PostgreSQL bigint range")
    return value


class CategorySummary(BaseModel):
    slug: str
    name: str
    parent_slug: str | None


class CategoryCollection(BaseModel):
    items: list[CategorySummary]


class ShopSummary(BaseModel):
    name: str
    province_code: str


class ProductSummary(BaseModel):
    id: PositiveDecimal
    name: str
    brand: str | None
    category_slug: str
    shop: ShopSummary
    unit_price_vnd: PositiveDecimal
    in_stock: bool
    primary_image_url: str | None


class CatalogProductSummary(ProductSummary):
    rating_average: str | None
    rating_count: int = Field(ge=0)


class CatalogProductCollection(BaseModel):
    items: list[CatalogProductSummary]
    next_offset: int | None
    total_count: int = Field(ge=0)


class ProductDetail(ProductSummary):
    description: str
    category_name: str
    image_urls: list[str]
    rating_average: str | None = Field(default=None, description="Mean of published ratings, two decimals; "
                                       "null when the product has no published rating.", examples=["4.50"])
    rating_count: int = 0


class CatalogError(BaseModel):
    detail: str
