import json
import os
from pathlib import Path

import httpx
import pytest

from scripts.discovery_simulation.client import Buyer, DiscoveryClient, SimulationError
from scripts.discovery_simulation.measurement import poll, validate_environment
from scripts.discovery_simulation.reports import Report, compare_pages, write_preview
from scripts.simulate_discovery import execute, parser, validate_config


DB = "postgresql+psycopg://user:secret@127.0.0.1:55439/emarket_simulation_test"
AMQP = "amqp://user:secret@127.0.0.1:5679/discovery-simulation"


def test_local_isolation_guards():
    validate_environment("http://127.0.0.1:58000", "http://localhost:5173", DB, AMQP)
    for db, amqp in [(DB.replace("emarket_simulation_test", "emarket"), AMQP),
                     (DB.replace("127.0.0.1", "example.com"), AMQP),
                     (DB, AMQP.replace("discovery-simulation", "%2F")),
                     (DB + "?host=example.com", AMQP)]:
        with pytest.raises(SimulationError):
            validate_environment("http://127.0.0.1:58000", "http://localhost:5173", db, amqp)
    with pytest.raises(SimulationError):
        validate_environment("https://example.com", "http://localhost:5173", DB, AMQP)


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def wait(self, seconds):
        self.now += seconds


def test_poll_deadline_retains_timeout_sample():
    clock = Clock()
    seen = poll(lambda: {"settled": False}, lambda s: s["settled"],
                timeout=5, interval=2, clock=clock, wait=clock.wait)
    assert seen.timed_out and seen.elapsed == 5 and seen.value == {"settled": False}


def test_poll_observes_success_and_does_not_swallow_dependency_failure():
    clock = Clock()
    values = iter([False, False, True])
    seen = poll(lambda: next(values), bool, timeout=5, interval=2, clock=clock, wait=clock.wait)
    assert not seen.timed_out and seen.elapsed == 4
    def unavailable():
        raise SimulationError("worker unavailable")
    with pytest.raises(SimulationError):
        poll(unavailable, bool, timeout=5, interval=1, clock=clock, wait=clock.wait)


def test_slow_read_cannot_pass_after_deadline_and_stages_share_start():
    clock = Clock()
    def slow_read():
        clock.wait(6)
        return True
    seen = poll(slow_read, bool, timeout=5, interval=1, clock=clock, wait=clock.wait)
    assert seen.timed_out and seen.elapsed == 6
    clock.wait(2)
    seen = poll(lambda: True, bool, timeout=5, interval=1, clock=clock, wait=clock.wait, started_at=100)
    assert seen.timed_out and seen.elapsed == 8


def test_rank_metrics_do_not_invent_global_rank_for_absent_items():
    page = lambda ids: {"items": [{"id": str(id)} for id in ids]}
    result = compare_pages(page([1, 2, 3]), page([3, 4, 1]), [3, 4])
    assert result["top_k_overlap"] == 2
    assert (result["before_relevant"], result["after_relevant"]) == (1, 2)
    assert result["ranks"][2]["rank_gain"] == 2
    assert result["ranks"][3]["before_rank"] is None
    assert result["ranks"][3]["rank_gain"] is None


def test_artifacts_exclude_credentials_and_raw_vectors(tmp_path):
    report = Report(tmp_path / "run")
    report.json("snapshot.json", {"access_token": "secret-a", "password": "secret-b",
                                 "profile": {"interest_embedding": [0.1234567], "norm": 1},
                                 "user": {"email": "person@example.com", "id": "9"}})
    report.action({"Authorization": "Bearer secret-c", "label": "view", "request_ms": 3})
    report.timings.append({"metric": "latency", "elapsed_ms": 5, "timed_out": True})
    report.finish()
    output = "".join(p.read_text(encoding="utf-8-sig") for p in report.path.iterdir())
    assert not any(s in output for s in ["secret-a", "secret-b", "secret-c", "0.1234567", "person@example.com"])
    assert '"norm": 1' in output and "True" in output


def test_html_preview_escapes_catalog_text_and_rejects_script_image_url(tmp_path):
    report = Report(tmp_path / "preview")
    snapshot = {"api": {"mode": "catalog", "items": [{"id": "1", "name": '<script>alert("x")</script>',
        "unit_price_vnd": "100000", "primary_image_url": "javascript:alert(1)"}]}}
    report.json("before.json", {"recommended": snapshot})
    report.json("after.json", {"recommended": snapshot})
    write_preview(report.path)
    html = (report.path / "report.html").read_text(encoding="utf-8")
    assert "<script>" not in html and "javascript:" not in html
    assert "&lt;script&gt;" in html and "100.000" in html


def test_api_contract_and_explicit_view():
    requests = []
    def handle(request):
        requests.append(request)
        if request.url.path.endswith("/users"):
            return httpx.Response(201, json={"user": {"id": "42"}, "access_token": "only-in-memory"})
        if request.url.path.endswith("/recommended"):
            return httpx.Response(200, json={"items": [], "mode": "catalog"})
        return httpx.Response(204)
    client = DiscoveryClient("http://127.0.0.1:58000", "http://127.0.0.1:5173",
                             transport=httpx.MockTransport(handle))
    try:
        buyer = client.register()
        client.view(buyer, "100")
        client.recommended(buyer, budget=500000)
        assert requests[1].url.path == "/api/v1/products/100/views"
        assert requests[1].method == "POST"
        assert requests[1].headers["origin"] == "http://127.0.0.1:5173"
        assert requests[1].headers["authorization"] == "Bearer only-in-memory"
        assert requests[2].url.params["max_price_vnd"] == "500000"
        assert "only-in-memory" not in repr(buyer)
        assert buyer.email.startswith("discovery-sim-") and buyer.email not in repr(buyer)
    finally:
        client.close()


def test_failed_write_is_not_retried_or_leaked():
    requests = []
    def handle(request):
        requests.append(request)
        return httpx.Response(429, text="secret server response")
    client = DiscoveryClient("http://127.0.0.1:58000", "http://127.0.0.1:5173",
                             transport=httpx.MockTransport(handle))
    try:
        with pytest.raises(SimulationError, match="HTTP 429") as error:
            client.view(Buyer("1", "secret token"), "2")
        assert len(requests) == 1
        assert "secret" not in str(error.value)
    finally:
        client.close()


def test_dry_run_never_creates_account_or_activity(monkeypatch, tmp_path):
    from scripts import simulate_discovery as cli
    calls = []
    class ReadClient:
        def __init__(self, *args): pass
        def request(self, method, path):
            calls.append((method, path))
            return {"name": "Product", "in_stock": True}
        def close(self): pass
    class ReadObserver:
        def __init__(self, *args): pass
        def preflight(self, config): return {"products": {"p": {"id": "2", "name": "Product"}}}
        def close(self): pass
    monkeypatch.setattr(cli, "DiscoveryClient", ReadClient)
    monkeypatch.setattr(cli, "Observer", ReadObserver)
    monkeypatch.setattr(cli, "broker_status", lambda _: {})
    monkeypatch.setenv("DATABASE_URL", DB)
    monkeypatch.setenv("AMQP_URL", AMQP)
    args = parser().parse_args(["--dry-run", "--output-dir", str(tmp_path / "not-created")])
    assert execute(args) == 0
    assert all(method == "GET" for method, _ in calls)
    assert not args.output_dir.exists()


def test_scenario_and_cli_reject_invalid_inputs():
    config = json.loads((Path(__file__).parent / "fixtures/discovery_scenarios.json").read_text(encoding="utf-8"))
    validate_config(config)
    config["view_products"] = ["laptop_a", "laptop_a"]
    with pytest.raises(SimulationError):
        validate_config(config)
    for value in ("nan", "inf", "0", "-1"):
        with pytest.raises(SystemExit):
            parser().parse_args(["--profile-timeout", value])


def test_unprocessed_event_is_reported_as_timeout_not_catalog_success(monkeypatch, tmp_path):
    from scripts.discovery_simulation import scenarios
    from scripts.discovery_simulation.measurement import Observation
    report = Report(tmp_path / "timeout")
    class Db:
        def state(self, buyer):
            return {"events": [{"event_id": "event-1", "processed_at": None}], "settled": False}
    clock_result = Observation(Db().state(None), 105, 5, True)
    monkeypatch.setattr(scenarios, "poll", lambda *a, **k: clock_result)
    runner = scenarios.Scenarios(None, Db(), report, {}, {}, parser().parse_args([]))
    with pytest.raises(SimulationError, match="homepage event"):
        runner.settle("one_view", Buyer("1", "secret"), 100, "event-1", "catalog")
    report.finish()
    assert report.timings[0]["timed_out"]
    assert report.timings[0]["elapsed_ms"] == 5000
    assert not report.checks  # No successful catalog assertion before processing the event.
    assert (report.path / "one_view-timeout.json").exists()


def test_postgresql_enforces_observer_read_only():
    from sqlalchemy.exc import DBAPIError
    from scripts.discovery_simulation.measurement import Observer
    database = os.environ.get("TEST_DATABASE_URL")
    if not database or not database.split("?")[0].endswith("_simulation_test"):
        pytest.skip("Set a local TEST_DATABASE_URL ending in _simulation_test")
    validate_environment("http://127.0.0.1:58000", "http://localhost:5173", database, AMQP)
    observer = Observer(database)
    try:
        assert observer.rows("SELECT current_setting('transaction_read_only') AS mode")[0]["mode"] == "on"
        # No rows can be changed; even this empty update must be rejected by PostgreSQL.
        with pytest.raises(DBAPIError) as error:
            observer.rows("UPDATE users SET full_name=full_name WHERE false")
        assert error.value.orig.sqlstate == "25006"
    finally:
        observer.close()
