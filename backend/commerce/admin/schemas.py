from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr, StringConstraints, model_validator

from backend.commerce.accounts.schemas import Email, FullName
from backend.commerce.catalog.schemas import PositiveDecimal
from backend.commerce.reviews.schemas import DecimalId, ReviewStatus

Slug = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Province = Annotated[str, Field(min_length=1, max_length=16, pattern=r"^[A-Z0-9-]+$")]
StaffRole = Literal["seller", "admin"]


class AdminCategory(BaseModel):
    id: PositiveDecimal
    slug: str
    name: str
    parent_id: PositiveDecimal | None
    version: int
    product_count: int = Field(description="Listings directly assigned to the category, any status.")


class AdminCategoryCollection(BaseModel):
    items: list[AdminCategory]


class CategoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [
        {"name": "Running Shoes", "slug": "running-shoes", "parent_id": "2"},
    ]})

    name: Name
    slug: Slug
    parent_id: DecimalId | None = None


class CategoryPatch(BaseModel):
    """Rename and/or move. ``parent_id: null`` moves the category to the top level."""

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    parent_id: DecimalId | None = None

    @model_validator(mode="after")
    def has_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Send a name or parent_id to change")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name cannot be null")
        return self


class AdminUser(BaseModel):
    id: PositiveDecimal
    email: str
    full_name: str
    role: Literal["buyer", "seller", "admin"]


class AdminUserPage(BaseModel):
    items: list[AdminUser]
    next_before_user_id: PositiveDecimal | None


class StaffCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    full_name: FullName
    role: StaffRole
    password: Annotated[SecretStr, Field(min_length=12, max_length=128)]


class AdminShop(BaseModel):
    id: PositiveDecimal
    slug: str
    name: str
    province_code: str
    member_count: int
    product_count: int


class AdminShopCollection(BaseModel):
    items: list[AdminShop]


class ShopCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    name: Name
    province_code: Province


class ShopMembership(BaseModel):
    shop_id: PositiveDecimal
    user_id: PositiveDecimal
    email: str
    full_name: str


class ShopMembershipCollection(BaseModel):
    items: list[ShopMembership]


class ReportedReview(BaseModel):
    id: PositiveDecimal
    rating: int
    body: str
    status: ReviewStatus
    product_id: PositiveDecimal
    product_name: str


class ReviewReportOut(BaseModel):
    id: PositiveDecimal
    status: Literal["open", "retained", "removed"]
    reason: str
    details: str
    created_at: AwareDatetime
    resolved_at: AwareDatetime | None
    review: ReportedReview


class ReviewReportPage(BaseModel):
    items: list[ReviewReportOut]
    next_before_report_id: PositiveDecimal | None


class ReportedProduct(BaseModel):
    id: PositiveDecimal
    name: str
    status: Literal["draft", "active", "withdrawn"]
    shop_name: str
    unit_price_vnd: PositiveDecimal


class ProductReportOut(BaseModel):
    id: PositiveDecimal
    status: Literal["open", "retained", "withdrawn"]
    reason: str
    details: str
    created_at: AwareDatetime
    resolved_at: AwareDatetime | None
    product: ReportedProduct


class ProductReportPage(BaseModel):
    items: list[ProductReportOut]
    next_before_report_id: PositiveDecimal | None


class ReviewDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["retain", "remove"]


class ProductDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["retain", "withdraw"]


class OutboxStatus(BaseModel):
    pending: int
    oldest_pending_age_seconds: float | None
    retried_pending: int = Field(description="Pending events that already failed at least one publish attempt.")


class RouteMetrics(BaseModel):
    route: str
    requests: int
    server_errors: int
    client_errors: int
    mean_ms: float | None
    p95_upper_bound_ms: int | None


class DependencyStatus(BaseModel):
    name: str
    status: Literal["ok", "degraded", "down"]
    detail: str


class QueueStatus(BaseModel):
    name: str
    messages: int
    dead_letter: bool = Field(description="True for queues holding events that failed every retry.")


class CircuitStatus(BaseModel):
    name: str
    state: Literal["closed", "open", "half_open"]
    consecutive_failures: int
    opened_count: int = Field(description="Times the circuit opened since the process started.")
    rejected_calls: int = Field(description="Calls answered 503 immediately while the circuit was open.")
    retry_after_seconds: int | None


class Alert(BaseModel):
    severity: Literal["warning", "critical"]
    code: str
    message: str


class SystemStatus(BaseModel):
    database: Literal["ok"]
    outbox: OutboxStatus
    open_review_reports: int
    open_product_reports: int
    routes: list[RouteMetrics] = Field(description="RED metrics for this API process since it started.")
    dependencies: list[DependencyStatus] = Field(default_factory=list)
    queues: list[QueueStatus] = Field(default_factory=list)
    circuits: list[CircuitStatus] = Field(default_factory=list)
    alerts: list[Alert] = Field(default_factory=list, description="Conditions an operator should act on now.")
