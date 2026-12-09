import unicodedata
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, Field, StringConstraints, model_validator

from backend.commerce.catalog.queries import SearchFilters
from backend.commerce.catalog.schemas import CategorySummary, ProductSummary

MAX_BIGINT = 9_223_372_036_854_775_807
PRODUCT_PREVIEW_LIMIT = 6
CATEGORY_PREVIEW_LIMIT = 5


def reject_controls(value: object) -> object:
    if isinstance(value, str) and any(unicodedata.category(char) == "Cc" for char in value):
        raise ValueError("Control characters are not permitted")
    return value


def trim_text(value: object) -> object:
    value = reject_controls(value)
    return value.strip() if isinstance(value, str) else value


SearchText = Annotated[str, StringConstraints(min_length=1, max_length=200), BeforeValidator(trim_text)]
Price = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,19}$")]
CategorySlug = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]


class PreviewParameters(BaseModel):
    q: SearchText
    category: CategorySlug | None = None


class SearchParameters(PreviewParameters):
    min_price_vnd: Price | None = None
    max_price_vnd: Price | None = None
    brand: Annotated[str, StringConstraints(min_length=1, max_length=100), BeforeValidator(trim_text)] | None = None
    province_code: Annotated[str, StringConstraints(min_length=1, max_length=16), BeforeValidator(reject_controls)] | None = None
    min_rating: Annotated[int, Field(ge=1, le=5, description="Keep products whose published average rating is at "
                                     "least this value. Unrated products are excluded.")] | None = None
    limit: Annotated[int, Field(ge=1, le=60)] = 24
    offset: Annotated[int, Field(ge=0, le=400)] = 0

    @model_validator(mode="after")
    def validate_prices(self) -> Self:
        minimum = int(self.min_price_vnd) if self.min_price_vnd is not None else 0
        maximum = int(self.max_price_vnd) if self.max_price_vnd is not None else MAX_BIGINT
        if minimum > MAX_BIGINT or maximum > MAX_BIGINT:
            raise ValueError("Price exceeds the PostgreSQL bigint range")
        if minimum > maximum:
            raise ValueError("Minimum price must not exceed maximum price")
        return self

    def catalog_filters(self) -> SearchFilters:
        return SearchFilters(
            category=self.category,
            min_price=int(self.min_price_vnd) if self.min_price_vnd is not None else None,
            max_price=int(self.max_price_vnd) if self.max_price_vnd is not None else None,
            brand=self.brand,
            province_code=self.province_code,
            min_rating=self.min_rating,
        )


class RankRequest(BaseModel):
    q: SearchText
    eligible_ids: list[int]


class RankedProducts(BaseModel):
    product_ids: list[int]


class SearchProductPage(BaseModel):
    items: list[ProductSummary]
    next_offset: int | None
    total_count: int = Field(ge=0)


class RankedPreviews(RankedProducts):
    categories: list[CategorySummary]


class SearchPreviews(BaseModel):
    products: Annotated[list[ProductSummary], Field(max_length=PRODUCT_PREVIEW_LIMIT)]
    categories: Annotated[list[CategorySummary], Field(max_length=CATEGORY_PREVIEW_LIMIT)]


class SearchHint(BaseModel):
    category: str | None


class SearchSubmissionInput(BaseModel):
    submission_id: UUID
    query: SearchText


class QueryEmbeddingRequest(BaseModel):
    text: SearchText


class QueryEmbeddingResponse(BaseModel):
    model_version: str
    embedding: Annotated[list[float], Field(min_length=384, max_length=384)]
