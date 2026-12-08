from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, Response

from pydantic import AfterValidator

from backend.app.errors import ApiErrorOut
from backend.commerce.accounts.authentication import ADMIN, SESSION
from backend.commerce.catalog.schemas import CatalogError
from backend.commerce.orders.schemas import validate_bigint

from . import service
from .schemas import (
    AdminCategory, AdminCategoryCollection, AdminShop, AdminShopCollection, AdminUser, AdminUserPage,
    CategoryCreate, CategoryPatch, ProductDecision, ProductReportOut, ProductReportPage, ReviewDecision,
    ReviewReportOut, ReviewReportPage, ShopCreate, ShopMembership, ShopMembershipCollection, StaffCreate,
    SystemStatus,
)

Identifier = Annotated[str, Path(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]
CursorId = Annotated[str, Query(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]
PageSize = Annotated[int, Query(ge=1, le=100)]
NO_STORE = {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}
CREATED = {201: {"headers": NO_STORE | {"Location": {"schema": {"type": "string"}}}}}
CONFLICT = {409: {"model": ApiErrorOut, "description": "Business rule conflict"}}
UNPROCESSABLE = {422: {"model": ApiErrorOut, "description": "Invalid input or unknown reference"}}

router = APIRouter(prefix="/api/v1/admin", tags=["Admin console"], responses={
    200: {"headers": NO_STORE},
    401: {"model": CatalogError, "description": "Session required"},
    403: {"model": CatalogError, "description": "Admin role required"},
    404: {"model": CatalogError, "description": "Resource not found"},
    500: {"model": CatalogError, "description": "Unexpected admin error"},
    503: {"model": CatalogError, "description": "Admin console temporarily unavailable"},
})


@router.get("/categories", operation_id="adminListCategories")
def list_categories(admin: ADMIN, session: SESSION) -> AdminCategoryCollection:
    return service.list_categories(session)


@router.post("/categories", status_code=201, operation_id="adminCreateCategory",
             responses=CREATED | CONFLICT | UNPROCESSABLE)
def create_category(body: CategoryCreate, admin: ADMIN, session: SESSION, response: Response) -> AdminCategory:
    category = service.create_category(session, admin, body)
    response.headers["Location"] = f"/api/v1/admin/categories/{category.id}"
    return category


@router.patch("/categories/{category_id}", operation_id="adminUpdateCategory",
              responses=CONFLICT | UNPROCESSABLE,
              description="Rename or move a category. Moving under a descendant returns 409 category_cycle.")
def update_category(category_id: Identifier, body: CategoryPatch, admin: ADMIN, session: SESSION) -> AdminCategory:
    return service.update_category(session, admin, int(category_id), body)


@router.get("/users", operation_id="adminListUsers")
def list_users(admin: ADMIN, session: SESSION, role: Literal["buyer", "seller", "admin"] | None = None,
               limit: PageSize = 50, before_user_id: CursorId | None = None) -> AdminUserPage:
    return service.list_users(session, role, limit, int(before_user_id) if before_user_id else None)


@router.post("/users", status_code=201, operation_id="adminCreateStaffUser",
             responses=CREATED | {409: {"model": CatalogError, "description": "Email already registered"}},
             description="Create a seller or admin account with an initial password.")
def create_staff(body: StaffCreate, admin: ADMIN, session: SESSION, response: Response) -> AdminUser:
    user = service.create_staff(session, admin, body)
    response.headers["Location"] = f"/api/v1/admin/users/{user.id}"
    return user


@router.get("/shops", operation_id="adminListShops")
def list_shops(admin: ADMIN, session: SESSION) -> AdminShopCollection:
    return service.list_shops(session)


@router.post("/shops", status_code=201, operation_id="adminCreateShop", responses=CREATED | CONFLICT)
def create_shop(body: ShopCreate, admin: ADMIN, session: SESSION, response: Response) -> AdminShop:
    shop = service.create_shop(session, admin, body)
    response.headers["Location"] = f"/api/v1/admin/shops/{shop.id}"
    return shop


@router.get("/shops/{shop_id}/members", operation_id="adminListShopMembers")
def list_members(shop_id: Identifier, admin: ADMIN, session: SESSION) -> ShopMembershipCollection:
    return service.list_members(session, int(shop_id))


@router.put("/shops/{shop_id}/members/{user_id}", operation_id="adminAddShopMember",
            responses={201: {"model": ShopMembership, "description": "Membership created"}} | UNPROCESSABLE,
            description="Association resource: grant a seller access to a shop. Idempotent; "
                        "returns 201 when created and 200 when it already existed.")
def add_member(shop_id: Identifier, user_id: Identifier, admin: ADMIN, session: SESSION,
               response: Response) -> ShopMembership:
    membership, created = service.add_member(session, admin, int(shop_id), int(user_id))
    response.status_code = 201 if created else 200
    return membership


@router.delete("/shops/{shop_id}/members/{user_id}", status_code=204, response_class=Response,
               operation_id="adminRemoveShopMember")
def remove_member(shop_id: Identifier, user_id: Identifier, admin: ADMIN, session: SESSION) -> Response:
    service.remove_member(session, admin, int(shop_id), int(user_id))
    return Response(status_code=204)


@router.get("/review-reports", operation_id="adminListReviewReports")
def list_review_reports(admin: ADMIN, session: SESSION,
                        status: Literal["open", "retained", "removed"] | None = "open",
                        limit: PageSize = 20, before_report_id: CursorId | None = None) -> ReviewReportPage:
    return service.list_review_reports(session, status, limit, int(before_report_id) if before_report_id else None)


@router.post("/review-reports/{report_id}/resolve", operation_id="adminResolveReviewReport", responses=CONFLICT,
             description="Custom method: retain the review or remove it from public reviews and the rating.")
def resolve_review_report(report_id: Identifier, body: ReviewDecision, admin: ADMIN,
                          session: SESSION) -> ReviewReportOut:
    return service.resolve_review_report(session, admin, int(report_id), body)


@router.get("/product-reports", operation_id="adminListProductReports")
def list_product_reports(admin: ADMIN, session: SESSION,
                         status: Literal["open", "retained", "withdrawn"] | None = "open",
                         limit: PageSize = 20, before_report_id: CursorId | None = None) -> ProductReportPage:
    return service.list_product_reports(session, status, limit, int(before_report_id) if before_report_id else None)


@router.post("/product-reports/{report_id}/resolve", operation_id="adminResolveProductReport", responses=CONFLICT,
             description="Custom method: retain the listing or withdraw it with a moderation hold.")
def resolve_product_report(report_id: Identifier, body: ProductDecision, admin: ADMIN,
                           session: SESSION) -> ProductReportOut:
    return service.resolve_product_report(session, admin, int(report_id), body)


@router.post("/products/{product_id}/lift-moderation", status_code=204, response_class=Response,
             operation_id="adminLiftProductModeration",
             description="Allow the seller to republish a listing withdrawn through moderation.")
def lift_moderation(product_id: Identifier, admin: ADMIN, session: SESSION) -> Response:
    service.restore_product(session, admin, int(product_id))
    return Response(status_code=204)


@router.get("/system/status", operation_id="adminSystemStatus",
            description="Operations view: discovery outbox backlog (REQ-31), open moderation work, and RED metrics.")
def system_status(admin: ADMIN, session: SESSION) -> SystemStatus:
    return service.system_status(session)
