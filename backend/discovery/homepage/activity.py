from math import ceil
from threading import Lock
from time import monotonic
from uuid import UUID, uuid4

from fastapi import HTTPException, Request, Response
from itsdangerous import BadData, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.commerce.accounts.authentication import CurrentBuyer, jwt_signing_key, secure_cookies
from backend.commerce.catalog.models import Product
from backend.messaging.outbox import append_event

GUEST_COOKIE = "emarket_guest"
GUEST_COOKIE_PATH = "/api/v1/products"
GUEST_COOKIE_AGE = 30 * 24 * 60 * 60
_LIMIT_CAPACITY = 4096
_guest_limits: dict[tuple[str, str], tuple[float, int]] = {}
_guest_limits_lock = Lock()


def _guest_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(jwt_signing_key(), salt="emarket-guest-product-views")


def _guest_from_cookie(request: Request) -> UUID | None:
    cookie = request.cookies.get(GUEST_COOKIE, "")
    if not cookie or len(cookie) > 256:
        return None
    try:
        return UUID(_guest_serializer().loads(cookie, max_age=GUEST_COOKIE_AGE))
    except (BadData, ValueError, TypeError, AttributeError):
        return None


def _limit_guest(request: Request, guest: UUID | None) -> None:
    address = request.client.host if request.client else ""
    limits = [(('address', address), 60)]
    if guest is not None:
        limits.append((('session', str(guest)), 30))
    now = monotonic()
    with _guest_limits_lock:
        if len(_guest_limits) + len(limits) > _LIMIT_CAPACITY:
            for key in [key for key, (until, _) in _guest_limits.items() if until <= now]:
                del _guest_limits[key]
        missing = sum(key not in _guest_limits for key, _ in limits)
        if len(_guest_limits) + missing > _LIMIT_CAPACITY:
            raise HTTPException(429, "Too many product views", headers={"Retry-After": "60"})

        updates = {}
        for key, maximum in limits:
            until, count = _guest_limits.get(key, (now, 0))
            if until <= now:
                until, count = now + 60, 0
            if count >= maximum:
                raise HTTPException(429, "Too many product views", headers={"Retry-After": str(ceil(until - now))})
            updates[key] = (until, count + 1)
        _guest_limits.update(updates)


def record_product_view(
    session: Session, request: Request, response: Response, product_id: int, buyer: CurrentBuyer | None,
) -> None:
    cookie = None
    payload: dict[str, object] = {"product_id": product_id}
    if buyer is None:
        guest = _guest_from_cookie(request)
        _limit_guest(request, guest)
        if guest is None:
            guest = uuid4()
            cookie = _guest_serializer().dumps(str(guest))
        payload["guest_session_id"] = str(guest)
    else:
        payload["shopper_id"] = buyer.user_id

    active = session.scalar(select(Product.id).where(Product.id == product_id, Product.status == "active"))
    if active is None:
        raise HTTPException(404, "Product not found")
    append_event(session, "product.viewed", payload)
    session.commit()
    if cookie is not None:
        response.set_cookie(GUEST_COOKIE, cookie, path=GUEST_COOKIE_PATH, max_age=GUEST_COOKIE_AGE,
                            httponly=True, samesite="lax", secure=secure_cookies())
