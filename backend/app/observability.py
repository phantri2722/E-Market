"""Request IDs, structured access logs, RED metrics, and security headers.

Access log lines carry the route template, never the query string, so search phrases and
identifiers in filters stay out of logs (see README: Uvicorn access logging is disabled).
"""

import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from threading import Lock
from time import perf_counter
from uuid import uuid4

from fastapi import Request, Response
from starlette.middleware.base import RequestResponseEndpoint

REQUEST_ID_HEADER = "X-Request-ID"
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
LATENCY_BUCKETS_MS = (25, 50, 100, 250, 500, 1000, 2500)
DOC_PATHS = ("/docs", "/redoc", "/openapi.json")
logger = logging.getLogger("emarket.access")


@dataclass
class RouteStats:
    requests: int = 0
    errors: int = 0
    client_errors: int = 0
    total_ms: float = 0.0
    buckets: list[int] = field(default_factory=lambda: [0] * (len(LATENCY_BUCKETS_MS) + 1))

    def observe(self, status: int, elapsed_ms: float) -> None:
        self.requests += 1
        self.total_ms += elapsed_ms
        if status >= 500:
            self.errors += 1
        elif status >= 400:
            self.client_errors += 1
        for index, bound in enumerate(LATENCY_BUCKETS_MS):
            if elapsed_ms <= bound:
                self.buckets[index] += 1
                break
        else:
            self.buckets[-1] += 1

    def percentile(self, fraction: float) -> int | None:
        if not self.requests:
            return None
        target = fraction * self.requests
        seen = 0
        for index, count in enumerate(self.buckets):
            seen += count
            if seen >= target:
                return LATENCY_BUCKETS_MS[index] if index < len(LATENCY_BUCKETS_MS) else None
        return None


_stats: dict[str, RouteStats] = defaultdict(RouteStats)
_lock = Lock()


def snapshot() -> list[dict[str, object]]:
    """RED metrics per route: rate (count), errors, and duration (mean and bucketed p95 upper bound)."""
    with _lock:
        items = [(name, RouteStats(stats.requests, stats.errors, stats.client_errors, stats.total_ms,
                                   list(stats.buckets))) for name, stats in _stats.items()]
    return [{
        "route": name, "requests": stats.requests, "server_errors": stats.errors,
        "client_errors": stats.client_errors,
        "mean_ms": round(stats.total_ms / stats.requests, 1) if stats.requests else None,
        "p95_upper_bound_ms": stats.percentile(0.95),
    } for name, stats in sorted(items)]


def route_stats() -> list[tuple[str, RouteStats]]:
    """A consistent copy of the raw counters, for exporters."""
    with _lock:
        return sorted((name, RouteStats(stats.requests, stats.errors, stats.client_errors, stats.total_ms,
                                        list(stats.buckets))) for name, stats in _stats.items())


def reset() -> None:
    with _lock:
        _stats.clear()


def security_headers(response: Response, path: str, hsts: bool) -> None:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if not path.startswith(DOC_PATHS):
        response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    if hsts:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")


async def observe_request(request: Request, call_next: RequestResponseEndpoint, *, hsts: bool) -> Response:
    supplied = request.headers.get(REQUEST_ID_HEADER, "")
    request_id = supplied if REQUEST_ID_PATTERN.fullmatch(supplied) else uuid4().hex
    request.state.request_id = request_id
    started = perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
    finally:
        elapsed_ms = (perf_counter() - started) * 1000
        route = request.scope.get("route")
        name = f"{request.method} {getattr(route, 'path', 'unmatched')}"
        with _lock:
            _stats[name].observe(status, elapsed_ms)
        template = getattr(route, "path", "unmatched")
        logger.info("request_id=%s method=%s route=%s status=%s duration_ms=%.1f", request_id, request.method,
                    template, status, elapsed_ms, extra={
                        "request_id": request_id, "method": request.method, "route": template, "status": status,
                        "duration_ms": round(elapsed_ms, 1)})
    response.headers[REQUEST_ID_HEADER] = request_id
    security_headers(response, request.url.path, hsts)
    return response
