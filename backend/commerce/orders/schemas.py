from typing import Annotated, Literal, Self

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, UUID4, model_validator

from backend.commerce.cart.schemas import CartOut, CartProductId, CartQuantity, CartShop
from backend.commerce.catalog.schemas import CatalogError, PositiveDecimal

CheckoutCode = Literal[
    "cart_changed", "items_unavailable", "price_changed", "confirmation_key_conflict",
    "total_out_of_range", "payment_declined",
]
MAX_AMOUNT = 9_223_372_036_854_775_807


def validate_bigint(value: str) -> str:
    if int(value) > MAX_AMOUNT:
        raise ValueError("Value exceeds the PostgreSQL bigint range")
    return value


class ReviewedItem(CartQuantity):
    product_id: CartProductId
    unit_price_vnd: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]


class CheckoutConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_key: UUID4
    items: Annotated[list[ReviewedItem], Field(min_length=1)]

    @model_validator(mode="after")
    def unique_products(self) -> Self:
        if len({item.product_id for item in self.items}) != len(self.items):
            raise ValueError("Each product can appear only once")
        return self


class ReceiptItem(BaseModel):
    product_id: PositiveDecimal
    purchased_name: str
    unit_price_vnd: PositiveDecimal
    quantity: int
    line_total_vnd: PositiveDecimal


class ReceiptOrder(BaseModel):
    shop_order_id: PositiveDecimal
    shop_id: PositiveDecimal
    allocation_vnd: PositiveDecimal
    items: list[ReceiptItem]


class ReceiptPayment(BaseModel):
    amount_vnd: PositiveDecimal
    paid_at: AwareDatetime


class CheckoutReceipt(BaseModel):
    checkout_id: PositiveDecimal
    confirmed_at: AwareDatetime
    payment: ReceiptPayment
    orders: list[ReceiptOrder]


class CheckoutConflictOut(CatalogError):
    code: CheckoutCode
    cart: CartOut | None = None


OrderStatus = Literal["paid", "shipping", "completed", "cancelled"]
OrderConflictCode = Literal["order_not_cancellable", "inventory_capacity_exceeded"]


class BuyerOrderAllocation(BaseModel):
    amount_vnd: PositiveDecimal
    reversed_at: AwareDatetime | None


class BuyerOrderSummary(BaseModel):
    order_id: PositiveDecimal
    checkout_id: PositiveDecimal
    shop: CartShop
    status: OrderStatus
    placed_at: AwareDatetime
    allocation: BuyerOrderAllocation


class BuyerOrderDetail(BuyerOrderSummary):
    dispatched_at: AwareDatetime | None
    delivered_at: AwareDatetime | None
    cancelled_at: AwareDatetime | None
    items: list[ReceiptItem]


class BuyerOrderPage(BaseModel):
    items: list[BuyerOrderSummary]
    next_before_order_id: PositiveDecimal | None


class OrderConflictOut(CatalogError):
    code: OrderConflictCode
