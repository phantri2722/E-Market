from fastapi import APIRouter, Depends, Response

from backend.app.rate_limit import rate_limit
from backend.commerce.catalog.routes import CatalogSession
from backend.commerce.catalog.schemas import CatalogError

from . import service
from .schemas import AssistantReply, AssistantRequest

router = APIRouter(prefix="/api/v1/assistant", tags=["Shopping assistant"])


@router.post(
    "/replies", operation_id="replyShoppingAssistant",
    dependencies=[Depends(rate_limit("assistant", 30))],
    description="Interpret the shopper's need and budget, ask a clarifying question when the budget or product "
                "is ambiguous, and otherwise return up to five eligible listings with catalog-based reasons. "
                "Every suggestion is active, in stock, and at or below the per-item cap.",
    responses={
        200: {"headers": {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}},
        429: {"model": CatalogError, "description": "Too many assistant requests"},
        503: {"model": CatalogError, "description": "Assistant temporarily unavailable"},
    },
)
def reply(body: AssistantRequest, session: CatalogSession, response: Response) -> AssistantReply:
    # Public and cookie-free, so no storefront Origin check; replies are personal and never cached.
    response.headers["Cache-Control"] = "no-store"
    return service.reply(session, body)
