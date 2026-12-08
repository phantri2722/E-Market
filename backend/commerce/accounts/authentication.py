import logging
import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from hashlib import sha256
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from typing import Annotated

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request
from fastapi.security import APIKeyCookie, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.app.database import get_session

from .queries import get_active_session

REFRESH_COOKIE = "emarket_refresh"
REFRESH_PATH = "/api/v1/auth"
ACCESS_SECONDS = 900
ISSUER = "emarket"
AUDIENCE = "emarket-public-api"
JWT_TYPE = "emarket-access+jwt"
REFRESH_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_-]{64}")
ID_PATTERN = re.compile(r"[1-9][0-9]{0,18}")
SESSION = Annotated[Session, Depends(get_session)]
bearer_auth = HTTPBearer(
    auto_error=False, bearerFormat="JWT", scheme_name="AccessToken",
    description="Short-lived access JWT returned by POST /api/v1/auth/sessions. Buyer, seller, and admin "
                "accounts use the same token; each operation checks the account role and resource ownership.",
)
refresh_auth = APIKeyCookie(
    name=REFRESH_COOKIE, auto_error=False, scheme_name="RefreshCookie",
    description="HttpOnly rotating refresh token scoped to /api/v1/auth.",
)
BEARER_CREDENTIALS = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_auth)]
REFRESH_TOKEN = Annotated[str | None, Depends(refresh_auth)]
logger = logging.getLogger(__name__)

password_hasher = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)
_limits: dict[tuple[str, str], tuple[float, int]] = {}
_limit_lock = Lock()


@cache
def _dummy_password_hash() -> str:
    return password_hasher.hash(token_urlsafe(32))


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, stored_hash: str | None) -> bool:
    try:
        return password_hasher.verify(stored_hash or _dummy_password_hash(), password) and bool(stored_hash)
    except (VerificationError, InvalidHashError):
        return False


def new_refresh_token() -> tuple[str, str]:
    token = token_urlsafe(48)
    return token, hash_refresh_token(token)


def hash_refresh_token(token: str) -> str:
    return sha256(token.encode("ascii")).hexdigest()


def valid_refresh_token(token: str | None) -> bool:
    return bool(token and REFRESH_TOKEN_PATTERN.fullmatch(token))


def secure_cookies() -> bool:
    return os.environ.get("EMARKET_SECURE_COOKIES", "true").lower() != "false"


def jwt_signing_key() -> str:
    key = os.environ.get("EMARKET_JWT_SIGNING_KEY", "")
    if len(key.encode()) < 32:
        logger.warning("Buyer authentication requires EMARKET_JWT_SIGNING_KEY with at least 32 bytes")
        raise HTTPException(503, "Account temporarily unavailable")
    return key


def unauthorized(detail: str = "Sign in to continue") -> HTTPException:
    return HTTPException(401, detail, headers={"WWW-Authenticate": "Bearer"})


def issue_access_token(key: str, user_id: int, session_id: int, expires_at: datetime) -> tuple[str, int, int]:
    now = int(datetime.now(UTC).timestamp())
    refresh_seconds = int(expires_at.timestamp()) - now
    access_seconds = min(ACCESS_SECONDS, refresh_seconds)
    if access_seconds <= 0:
        raise unauthorized()
    token = jwt.encode(
        {"iss": ISSUER, "aud": AUDIENCE, "sub": str(user_id), "sid": str(session_id),
         "iat": now, "exp": now + access_seconds},
        key, algorithm="HS256", headers={"typ": JWT_TYPE},
    )
    return token, access_seconds, refresh_seconds


def verify_access_token(token: str, key: str) -> tuple[int, int]:
    if len(token) > 2048:
        raise unauthorized()
    try:
        verified = jwt.decode_complete(
            token, key, algorithms=["HS256"], issuer=ISSUER, audience=AUDIENCE,
            options={"require": ["iss", "aud", "sub", "sid", "iat", "exp"], "strict_aud": True},
        )
        claims = verified["payload"]
        if verified["header"].get("typ") != JWT_TYPE:
            raise ValueError("Unexpected token type")
        ids = (claims["sub"], claims["sid"])
        if any(not isinstance(value, str) or not ID_PATTERN.fullmatch(value)
               or int(value) > 9_223_372_036_854_775_807 for value in ids):
            raise ValueError("Invalid identifier")
        if (type(claims["iat"]) is not int or type(claims["exp"]) is not int
                or not 0 < claims["exp"] - claims["iat"] <= ACCESS_SECONDS):
            raise ValueError("Invalid access token lifetime")
        return int(ids[0]), int(ids[1])
    except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError):
        raise unauthorized() from None


@dataclass(frozen=True)
class CurrentBuyer:
    user_id: int
    session_id: int


@dataclass(frozen=True)
class CurrentUser:
    user_id: int
    session_id: int
    role: str


def get_current_user(credentials: BEARER_CREDENTIALS, session: SESSION) -> CurrentUser:
    """Authenticate any account. Logout and password changes revoke the session row, so the
    JWT alone never grants access after its session ends."""
    if credentials is None:
        raise unauthorized()
    user_id, session_id = verify_access_token(credentials.credentials, jwt_signing_key())
    user = get_active_session(session, user_id, session_id)
    if user is None:
        raise unauthorized()
    return CurrentUser(user_id, session_id, user.role)


def get_current_buyer(
    credentials: BEARER_CREDENTIALS,
    session: SESSION,
) -> CurrentBuyer:
    user = get_current_user(credentials, session)
    if user.role != "buyer":
        raise HTTPException(403, "Buyer access required")
    return CurrentBuyer(user.user_id, user.session_id)


def get_current_seller(credentials: BEARER_CREDENTIALS, session: SESSION) -> CurrentUser:
    user = get_current_user(credentials, session)
    if user.role != "seller":
        raise HTTPException(403, "Seller access required")
    return user


def get_current_admin(credentials: BEARER_CREDENTIALS, session: SESSION) -> CurrentUser:
    user = get_current_user(credentials, session)
    if user.role != "admin":
        raise HTTPException(403, "Admin access required")
    return user


BUYER = Annotated[CurrentBuyer, Depends(get_current_buyer)]
USER = Annotated[CurrentUser, Depends(get_current_user)]
SELLER = Annotated[CurrentUser, Depends(get_current_seller)]
ADMIN = Annotated[CurrentUser, Depends(get_current_admin)]


def valid_storefront_origin(request: Request) -> bool:
    allowed = os.environ.get("EMARKET_APP_ORIGIN", "http://127.0.0.1:5173")
    return request.headers.getlist("origin") == [allowed]


def limit_account_attempts(request: Request) -> None:
    address = request.client.host if request.client else ""
    key = (address, request.url.path)
    now = monotonic()
    with _limit_lock:
        expires, count = _limits.get(key, (now, 0))
        if expires <= now:
            expires, count = now + 60, 0
        if key not in _limits and len(_limits) >= 4096:
            for expired in [item for item, value in _limits.items() if value[0] <= now]:
                del _limits[expired]
        if count >= 10 or (key not in _limits and len(_limits) >= 4096):
            raise HTTPException(429, "Too many attempts. Try again shortly.",
                                headers={"Retry-After": str(max(1, int(expires - now) + 1))})
        _limits[key] = (expires, count + 1)
