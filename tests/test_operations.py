"""Operational safeguards: circuit breaker, rate limits, HTTP caching, metrics, alerts, logging, shutdown."""

import json
import logging
import os
import signal
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app import dependencies_health, http_cache, observability, rate_limit
from backend.app.circuit_breaker import CircuitBreaker
from backend.app.logging_setup import JsonFormatter
from backend.app.main import app
from backend.app.shutdown import stop_on_sigterm
from backend.commerce.admin.schemas import CircuitStatus, DependencyStatus, OutboxStatus, QueueStatus, RouteMetrics
from backend.commerce.admin.service import build_alerts
from backend.commerce.catalog.models import Product
from backend.discovery.search import routes as search_routes
from backend.messaging.rabbitmq import SEARCH_DEAD_LETTER_QUEUE, SEARCH_QUEUE

from marketplace_helpers import checkout_db, login_all, market  # noqa: F401


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


# ---------------------------------------------------------------- circuit breaker

def test_breaker_opens_fails_fast_then_recovers_through_one_trial():
    clock = FakeClock()
    breaker = CircuitBreaker("unit", failure_threshold=3, reset_seconds=30, clock=clock, register=False)
    for _ in range(2):
        assert breaker.allow()
        breaker.record_failure()
    assert breaker.snapshot().state == "closed"
    assert breaker.allow()
    breaker.record_failure()
    assert breaker.snapshot().state == "open" and breaker.snapshot().opened_count == 1
    assert not breaker.allow() and breaker.retry_after() == 30

    clock.now += 30
    assert breaker.allow()  # The single half-open trial.
    assert not breaker.allow()  # Others still fail fast while it runs.
    breaker.record_failure()
    assert breaker.snapshot().state == "open" and breaker.snapshot().opened_count == 2

    clock.now += 30
    assert breaker.allow()
    breaker.record_success()
    snapshot = breaker.snapshot()
    assert snapshot.state == "closed" and snapshot.consecutive_failures == 0 and snapshot.rejected_calls == 2


def test_breaker_success_resets_the_failure_count():
    breaker = CircuitBreaker("unit", failure_threshold=2, register=False)
    breaker.record_failure()
    breaker.record_success()
    breaker.record_failure()
    assert breaker.snapshot().state == "closed"
    with pytest.raises(ValueError):
        CircuitBreaker("bad", failure_threshold=0, register=False)


def test_search_breaker_stops_calling_a_failing_service(catalog, monkeypatch):
    client, _ = catalog
    calls = []

    def fail(*_args, **_kwargs):
        calls.append(1)
        raise httpx.ConnectTimeout("search is hanging")

    monkeypatch.setattr(httpx, "post", fail)
    threshold = search_routes.SEARCH_BREAKER.failure_threshold
    for _ in range(threshold):
        response = client.get("/api/v1/search?q=phone")
        assert response.status_code == 503 and "Retry-After" not in response.headers
    fast = client.get("/api/v1/search?q=phone")
    assert fast.status_code == 503 and fast.json() == {"detail": "Search temporarily unavailable"}
    assert int(fast.headers["Retry-After"]) >= 1
    assert len(calls) == threshold  # The open circuit answered without calling the service.
    assert search_routes.SEARCH_BREAKER.snapshot().state == "open"


# ---------------------------------------------------------------- rate limits

def test_search_previews_and_checkout_are_rate_limited(catalog):
    client, _ = catalog
    # Fill each window as if the client had already used its quota this minute.
    far = 10**12
    for name in ("search", "search-previews", "checkout"):
        rate_limit._windows[(name, "testclient")] = (far, 10**6)
    for path in ("/api/v1/search?q=phone", "/api/v1/search/previews?q=ph"):
        response = client.get(path)
        assert response.status_code == 429 and int(response.headers["Retry-After"]) >= 1
        assert response.headers["Cache-Control"] == "no-store"
    checkout = client.post("/api/v1/checkouts", json={}, headers={"Origin": os.environ.get("EMARKET_APP_ORIGIN", "")})
    assert checkout.status_code == 429
    spec = app.openapi()["paths"]
    assert "429" in spec["/api/v1/search"]["get"]["responses"]
    assert "429" in spec["/api/v1/checkouts"]["post"]["responses"]


# ---------------------------------------------------------------- HTTP caching

def test_public_reads_carry_etags_and_answer_304_when_unchanged(catalog):
    client, session = catalog
    categories = client.get("/api/v1/categories")
    assert categories.status_code == 200
    assert categories.headers["Cache-Control"] == "public, max-age=60"
    tag = categories.headers["ETag"]
    assert tag.startswith('W/"')
    again = client.get("/api/v1/categories", headers={"If-None-Match": tag})
    assert again.status_code == 304 and again.content == b"" and again.headers["ETag"] == tag

    product = session.scalar(select(Product).where(Product.status == "active").order_by(Product.id).limit(1))
    path = f"/api/v2/products/{product.id}"
    first = client.get(path)
    assert first.headers["Cache-Control"] == "public, no-cache"
    assert client.get(path, headers={"If-None-Match": f'"other", {first.headers["ETag"]}'}).status_code == 304

    # A price change is a new representation: the old tag no longer matches, so clients see it at once.
    product.unit_price += 1000
    session.commit()
    changed = client.get(path, headers={"If-None-Match": first.headers["ETag"]})
    assert changed.status_code == 200 and changed.headers["ETag"] != first.headers["ETag"]

    v1 = client.get(f"/api/v1/products/{product.id}")
    assert v1.headers["Cache-Control"] == "public, no-cache" and "Deprecation" in v1.headers
    not_modified = client.get(f"/api/v1/products/{product.id}", headers={"If-None-Match": v1.headers["ETag"]})
    assert not_modified.status_code == 304 and "Deprecation" in not_modified.headers  # 304 repeats metadata.

    missing = client.get("/api/v2/products/999999999")
    assert missing.status_code == 404 and "ETag" not in missing.headers
    assert client.get("/api/v1/search?q=phone").headers["Cache-Control"] == "no-store"


def test_entity_tag_matching_rules():
    tag = http_cache.entity_tag(b"{}")
    assert http_cache.matches(tag, tag) and http_cache.matches(tag.removeprefix("W/"), tag)
    assert http_cache.matches("*", tag) and not http_cache.matches(None, tag)
    assert not http_cache.matches('W/"nope"', tag)
    assert http_cache.policy_for("/api/v1/cart") is None
    assert http_cache.policy_for("/api/v1/products/12/reviews") == "public, no-cache"


# ---------------------------------------------------------------- metrics endpoint

def test_prometheus_metrics_need_a_configured_token(catalog, monkeypatch):
    client, _ = catalog
    monkeypatch.delenv("EMARKET_METRICS_TOKEN", raising=False)
    assert client.get("/api/v1/metrics").status_code == 404
    monkeypatch.setenv("EMARKET_METRICS_TOKEN", "scrape-secret")
    assert client.get("/api/v1/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
    client.get("/api/v1/categories")
    response = client.get("/api/v1/metrics", headers={"Authorization": "Bearer scrape-secret"})
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/plain")
    body = response.text
    assert 'emarket_http_requests_total{route="GET /api/v1/categories"}' in body
    assert 'emarket_http_request_duration_seconds_bucket{route="GET /api/v1/categories",le="+Inf"}' in body
    assert 'emarket_circuit_state{name="search-service"} 0' in body
    assert "/api/v1/metrics" not in app.openapi()["paths"]


# ---------------------------------------------------------------- system status and alerts

def test_build_alerts_flags_what_an_operator_must_fix():
    alerts = build_alerts(
        OutboxStatus(pending=3, oldest_pending_age_seconds=120.0, retried_pending=1),
        [RouteMetrics(route="GET /x", requests=50, server_errors=2, client_errors=0, mean_ms=5, p95_upper_bound_ms=25),
         RouteMetrics(route="GET /y", requests=5, server_errors=5, client_errors=0, mean_ms=5, p95_upper_bound_ms=25)],
        [DependencyStatus(name="search-service", status="down", detail="unreachable"),
         DependencyStatus(name="rabbitmq", status="ok", detail="6 queues reachable")],
        [QueueStatus(name=SEARCH_DEAD_LETTER_QUEUE, messages=4, dead_letter=True),
         QueueStatus(name=SEARCH_QUEUE, messages=40, dead_letter=False)],
        [CircuitStatus(name="search-service", state="open", consecutive_failures=5, opened_count=1, rejected_calls=9,
                       retry_after_seconds=12)],
    )
    codes = [alert.code for alert in alerts]
    assert codes == ["search-service_down", "circuit_open", "outbox_backlog", "dead_letters", "server_error_rate"]
    assert all(alert.severity == "critical" for alert in alerts if alert.code != "dead_letters")
    assert "GET /y" not in alerts[-1].message  # Too few requests to judge a rate.
    assert build_alerts(OutboxStatus(pending=0, oldest_pending_age_seconds=None, retried_pending=0), [], [], [], []) == []


def test_system_status_reports_dependencies_queues_circuits_and_alerts(market, monkeypatch):
    observability.reset()  # Earlier tests provoke 500s on purpose; judge only this test's traffic.
    monkeypatch.setattr(dependencies_health, "probe_search_service",
                        lambda: dependencies_health.Probe("search-service", "ok", "health returned 200"))
    monkeypatch.setattr(dependencies_health, "probe_broker", lambda: (
        dependencies_health.Probe("rabbitmq", "ok", "6 queues reachable"),
        [dependencies_health.QueueDepth(SEARCH_DEAD_LETTER_QUEUE, 2, True)],
    ))
    with TestClient(app) as client:
        login_all(client, market)
        body = client.get("/api/v1/admin/system/status", headers=market.headers["admin"]).json()
    assert [item["status"] for item in body["dependencies"]] == ["ok", "ok"]
    assert body["queues"] == [{"name": SEARCH_DEAD_LETTER_QUEUE, "messages": 2, "dead_letter": True}]
    assert any(circuit["name"] == "search-service" and circuit["state"] == "closed" for circuit in body["circuits"])
    assert [alert["code"] for alert in body["alerts"]] == ["dead_letters"]


def test_search_probe_reports_an_unreachable_service(monkeypatch):
    monkeypatch.setenv("SEARCH_SERVICE_URL", "http://127.0.0.1:9")  # Discard port: nothing listens.
    probe = dependencies_health.probe_search_service(timeout=0.5)
    assert probe.status == "down" and probe.detail.startswith("unreachable")


# ---------------------------------------------------------------- logging and shutdown

def test_json_log_lines_keep_extra_fields():
    record = logging.LogRecord("emarket.access", logging.INFO, __file__, 1, "request_id=%s", ("abc",), None)
    record.request_id, record.status = "abc", 200
    entry = json.loads(JsonFormatter().format(record))
    assert entry["message"] == "request_id=abc" and entry["level"] == "INFO" and entry["logger"] == "emarket.access"
    assert entry["request_id"] == "abc" and entry["status"] == 200 and entry["time"].endswith("+00:00")


def test_access_log_carries_request_fields(catalog, caplog):
    client, _ = catalog
    with caplog.at_level(logging.INFO, logger="emarket.access"):
        client.get("/api/v1/categories?private=query", headers={"X-Request-ID": "trace-12345678"})
    record = next(item for item in caplog.records if item.name == "emarket.access")
    assert record.request_id == "trace-12345678" and record.route == "/api/v1/categories" and record.status == 200
    assert "private=query" not in record.getMessage()


def test_sigterm_becomes_a_clean_keyboard_interrupt():
    previous = signal.getsignal(signal.SIGTERM)
    try:
        stop_on_sigterm()
        with pytest.raises(KeyboardInterrupt):
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(2)  # The handler raises at the next bytecode boundary, well before this ends.
    finally:
        signal.signal(signal.SIGTERM, previous)


# ---------------------------------------------------------------- dead-letter replay

def settled_count(channel, queue: str, expected: int) -> int:
    """Acks and nacks are fire-and-forget on pika's thread-safe channel; give the broker a moment."""
    deadline = time.monotonic() + 3
    while True:
        count = channel.queue_declare(queue, passive=True).method.message_count
        if count == expected or time.monotonic() > deadline:
            return count
        time.sleep(0.05)


def test_replay_moves_dead_letters_back_with_a_fresh_attempt_count(broker):
    from scripts.replay_dead_letters import replay

    from backend.messaging.consumer import ATTEMPT_HEADER

    channel, publisher = broker
    for number in range(3):
        publisher.publish("", SEARCH_DEAD_LETTER_QUEUE, json.dumps({"event_id": f"e{number}"}).encode(), f"e{number}",
                          headers={ATTEMPT_HEADER: 5})
    assert replay(channel, None, SEARCH_DEAD_LETTER_QUEUE, SEARCH_QUEUE, limit=10, dry_run=True) == 3
    assert settled_count(channel, SEARCH_DEAD_LETTER_QUEUE, 3) == 3  # A dry run puts everything back.
    assert replay(channel, publisher, SEARCH_DEAD_LETTER_QUEUE, SEARCH_QUEUE, limit=2, dry_run=False) == 2
    assert settled_count(channel, SEARCH_DEAD_LETTER_QUEUE, 1) == 1
    method, properties, _body = channel.basic_get(SEARCH_QUEUE, auto_ack=True)
    assert method is not None and properties.headers[ATTEMPT_HEADER] == 1 and properties.message_id == "e0"
