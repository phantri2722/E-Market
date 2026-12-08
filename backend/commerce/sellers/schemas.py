from typing import Annotated, Literal, Self

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from backend.commerce.catalog.schemas import PositiveDecimal
from backend.commerce.orders.schemas import ReceiptItem, validate_bigint

OrderStatus = Literal["paid", "shipping", "completed", "cancelled"]
ListingStatus = Literal["draft", "active", "withdrawn"]
EditableStatus = Literal["draft", "active"]
MAX_STOCK = 2_147_483_647

ProductName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Brand = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]
CategorySlug = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
PriceVnd = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$", examples=["249000"]), AfterValidator(validate_bigint)]
Stock = Annotated[int, Field(ge=0, le=MAX_STOCK)]
ImageUrl = Annotated[str, Field(max_length=2048, pattern=r"^https?://[^\s]+$")]
ImageUrls = Annotated[list[ImageUrl], Field(min_length=1, max_length=8)]


class SellerShop(BaseModel):
    id: PositiveDecimal
    slug: str
    name: str
    province_code: str


class SellerShopCollection(BaseModel):
    items: list[SellerShop]


class SellerOrderSummary(BaseModel):
    order_id: PositiveDecimal
    checkout_id: PositiveDecimal
    status: OrderStatus
    buyer_name: str
    placed_at: AwareDatetime
    total_vnd: PositiveDecimal
    item_count: int


class SellerOrderDetail(SellerOrderSummary):
    dispatched_at: AwareDatetime | None
    delivered_at: AwareDatetime | None
    cancelled_at: AwareDatetime | None
    items: list[ReceiptItem]


class SellerOrderPage(BaseModel):
    items: list[SellerOrderSummary]
    next_before_order_id: PositiveDecimal | None


class SellerProduct(BaseModel):
    id: PositiveDecimal
    shop_id: PositiveDecimal
    name: str
    brand: str | None
    description: str
    category_slug: str
    unit_price_vnd: PositiveDecimal
    stock_quantity: int
    status: ListingStatus
    moderated: bool = Field(description="True when an admin withdrew the listing; the seller cannot republish it.")
    image_urls: list[str]
    version: int = Field(description="Source version. Also returned as the ETag header for optimistic concurrency.")


class SellerProductPage(BaseModel):
    items: list[SellerProduct]
    next_before_product_id: PositiveDecimal | None


class ProductCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{
        "name": "Trail running shoes", "brand": "Acme", "description": "Lightweight shoes for rocky trails.",
        "category_slug": "thoi-trang", "unit_price_vnd": "890000", "stock_quantity": 12,
        "image_urls": ["https://example.com/shoes.jpg"], "status": "active",
    }]})

    name: ProductName
    brand: Brand | None = None
    description: Description = ""
    category_slug: CategorySlug
    unit_price_vnd: PriceVnd
    stock_quantity: Stock
    image_urls: ImageUrls
    status: EditableStatus = "active"


class ProductPatch(BaseModel):
    """JSON Merge Patch (RFC 7396): fields that are absent stay unchanged; ``brand: null`` clears it."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [
        {"unit_price_vnd": "790000", "stock_quantity": 20},
    ]})

    name: ProductName | None = None
    brand: Brand | None = None
    description: Description | None = None
    category_slug: CategorySlug | None = None
    unit_price_vnd: PriceVnd | None = None
    stock_quantity: Stock | None = None
    image_urls: ImageUrls | None = None
    status: EditableStatus | None = None

    @model_validator(mode="after")
    def only_brand_is_nullable(self) -> Self:
        cleared = [field for field in self.model_fields_set if getattr(self, field) is None and field != "brand"]
        if cleared:
            raise ValueError(f"{', '.join(sorted(cleared))} cannot be null")
        if not self.model_fields_set:
            raise ValueError("Send at least one field to change")
        return self
