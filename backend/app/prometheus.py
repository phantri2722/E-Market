"""Prometheus text exposition of the in-process RED metrics and circuit breakers.

``GET /api/v1/metrics`` is off unless ``EMARKET_METRICS_TOKEN`` is set; the scraper then sends it as a
bearer token (Prometheus ``authorization: credentials``). Each API process reports its own counters;
Prometheus adds them up across instances, which the in-memory admin view cannot do.
"""

import os
from hmac import compare_digest

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse

from . import circuit_breaker, observability

router = APIRouter()
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
STATE_VALUE = {"closed": 0, "half_open": 1, "open": 2}


def _label(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def render() -> str:
    lines = [
        "# HELP emarket_http_requests_total Requests handled by this API process.",
        "# TYPE emarket_http_requests_total counter",
    ]
    stats = observability.route_stats()
    for route, item in stats:
        lines.append(f'emarket_http_requests_total{{route="{_label(route)}"}} {item.requests}')
    lines += ["# HELP emarket_http_errors_total Error responses by class.", "# TYPE emarket_http_errors_total counter"]
    for route, item in stats:
        lines.append(f'emarket_http_errors_total{{route="{_label(route)}",class="4xx"}} {item.client_errors}')
        lines.append(f'emarket_http_errors_total{{route="{_label(route)}",class="5xx"}} {item.errors}')
    lines += ["# HELP emarket_http_request_duration_seconds Request duration.",
              "# TYPE emarket_http_request_duration_seconds histogram"]
    for route, item in stats:
        label = _label(route)
        cumulative = 0
        for bound, count in zip(observability.LATENCY_BUCKETS_MS, item.buckets, strict=False):
            cumulative += count
            lines.append(f'emarket_http_request_duration_seconds_bucket{{route="{label}",le="{bound / 1000:g}"}} '
                         f"{cumulative}")
        lines.append(f'emarket_http_request_duration_seconds_bucket{{route="{label}",le="+Inf"}} {item.requests}')
        lines.append(f'emarket_http_request_duration_seconds_sum{{route="{label}"}} {item.total_ms / 1000:.6f}')
        lines.append(f'emarket_http_request_duration_seconds_count{{route="{label}"}} {item.requests}')
    lines += ["# HELP emarket_circuit_state Circuit breaker state: 0 closed, 1 half-open, 2 open.",
              "# TYPE emarket_circuit_state gauge"]
    breakers = [breaker.snapshot() for breaker in circuit_breaker.REGISTRY.values()]
    for snap in breakers:
        lines.append(f'emarket_circuit_state{{name="{_label(snap.name)}"}} {STATE_VALUE[snap.state]}')
    lines += ["# HELP emarket_circuit_rejected_calls_total Calls failed fast while a circuit was open.",
              "# TYPE emarket_circuit_rejected_calls_total counter"]
    for snap in breakers:
        lines.append(f'emarket_circuit_rejected_calls_total{{name="{_label(snap.name)}"}} {snap.rejected_calls}')
    return "\n".join(lines) + "\n"


@router.get("/api/v1/metrics", include_in_schema=False)
def metrics(request: Request) -> PlainTextResponse:
    token = os.environ.get("EMARKET_METRICS_TOKEN", "")
    if not token:
        raise HTTPException(404, "Not Found")
    supplied = request.headers.get("authorization", "")
    if not compare_digest(supplied.encode(), f"Bearer {token}".encode()):
        raise HTTPException(401, "Metrics token required", headers={"WWW-Authenticate": "Bearer"})
    return PlainTextResponse(render(), media_type=CONTENT_TYPE, headers={"Cache-Control": "no-store"})
