from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from backend.commerce.catalog.schemas import CatalogError, PositiveDecimal, ShopSummary, validate_product_id

Availability = Literal["available", "insufficient_stock", "unavailable"]
CartProductId = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_product_id)]
Amount = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]*)$")]


class CartQuantity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quantity: Annotated[int, Field(strict=True, ge=1, le=2_147_483_647)]


class AddCartItem(CartQuantity):
    product_id: CartProductId


class CartShop(ShopSummary):
    id: PositiveDecimal


class CartLine(BaseModel):
    product_id: PositiveDecimal
    name: str
    primary_image_url: str | None
    quantity: int
    available_quantity: int
    availability: Availability
    unit_price_vnd: PositiveDecimal
    line_total_vnd: PositiveDecimal


class CartGroup(BaseModel):
    shop: CartShop
    items: list[CartLine]
    subtotal_vnd: Amount


class CartOut(BaseModel):
    groups: list[CartGroup]
    subtotal_vnd: Amount


class CartConflictOut(CatalogError):
    code: Literal["product_unavailable", "insufficient_stock"]
