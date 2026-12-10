"""HTTP caching for public catalog reads: ``Cache-Control`` policies, ETags, and ``304 Not Modified``.

Product data carries live price and stock, so it uses ``no-cache``: browsers and proxies may keep a copy
but must revalidate it on every use. An unchanged response then costs a ``304`` without a body. The
category tree changes rarely and may be reused for a minute without asking.

Everything else keeps the policy its route sets (private areas and search stay ``no-store``).
"""

import re
from hashlib import sha256

from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import Response

ID = r"[1-9][0-9]{0,18}"
REVALIDATE = "public, no-cache"
POLICIES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^/api/v1/categories/?$"), "public, max-age=60"),
    (re.compile(r"^/api/v[12]/products/?$"), REVALIDATE),
    (re.compile(rf"^/api/v[12]/products/{ID}/?$"), REVALIDATE),
    (re.compile(rf"^/api/v1/products/{ID}/reviews/?$"), REVALIDATE),
)
# Headers a 304 must repeat so caches update their stored copy (RFC 9110 §15.4.5).
NOT_MODIFIED_HEADERS = ("cache-control", "etag", "vary", "deprecation", "sunset", "link", "x-request-id")


def policy_for(path: str) -> str | None:
    return next((policy for pattern, policy in POLICIES if pattern.match(path)), None)


def entity_tag(body: bytes) -> str:
    # Weak: the same JSON representation, regardless of transfer encoding.
    return f'W/"{sha256(body).hexdigest()[:32]}"'


def matches(if_none_match: str | None, tag: str) -> bool:
    """Weak comparison of an If-None-Match list against the current tag."""
    if not if_none_match:
        return False
    if if_none_match.strip() == "*":
        return True
    opaque = tag.removeprefix("W/")
    return any(candidate.strip().removeprefix("W/") == opaque for candidate in if_none_match.split(","))


async def apply(request: Request, response: Response) -> Response:
    """Add the caching policy and an ETag to a successful public read; answer 304 when unchanged."""
    if request.method != "GET" or response.status_code != 200:
        return response
    policy = policy_for(request.url.path)
    if policy is None:
        return response
    body = b"".join([chunk async for chunk in response.body_iterator])  # type: ignore[attr-defined]
    tag = entity_tag(body)
    headers = MutableHeaders(raw=list(response.raw_headers))
    headers["Cache-Control"] = policy
    headers["ETag"] = tag
    if matches(request.headers.get("if-none-match"), tag):
        kept = {name: value for name, value in headers.items() if name in NOT_MODIFIED_HEADERS}
        return Response(status_code=304, headers=kept)
    return Response(content=body, status_code=200, headers=dict(headers.items()), media_type=response.media_type)
