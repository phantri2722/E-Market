"""Run with: python -m scripts.simulate_discovery --help."""
import argparse
from datetime import UTC, datetime
import json
import math
import os
from pathlib import Path
import subprocess
from uuid import uuid4

from scripts.discovery_simulation.client import DiscoveryClient, SimulationError
from scripts.discovery_simulation.measurement import Observer, broker_status, validate_environment
from scripts.discovery_simulation.reports import Report
from scripts.discovery_simulation.scenarios import Scenarios


ROOT = Path(__file__).resolve().parents[1]


def positive(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError("Must be finite and positive")
    return number


def parser():
    result = argparse.ArgumentParser(description="Local API-driven Popular / Recommended simulation")
    result.add_argument("--api-url", default="http://127.0.0.1:58000")
    result.add_argument("--origin", default="http://127.0.0.1:5173")
    result.add_argument("--scenario", choices=("recommended", "popular", "all"), default="all")
    result.add_argument("--scenario-file", type=Path, default=ROOT / "tests/fixtures/discovery_scenarios.json")
    result.add_argument("--runs", type=int, choices=range(1, 11), default=1)
    result.add_argument("--actors", type=int, choices=range(1, 6), default=3)
    result.add_argument("--limit", type=int, choices=range(1, 51), default=24)
    result.add_argument("--budget", type=int)
    result.add_argument("--profile-timeout", type=positive, default=60)
    result.add_argument("--profile-poll", type=positive, default=2)
    result.add_argument("--popular-timeout", type=positive, default=360)
    result.add_argument("--popular-poll", type=positive, default=5)
    result.add_argument("--output-dir", type=Path, default=ROOT / "artifacts/discovery-simulation")
    result.add_argument("--dry-run", action="store_true", help="Read-only preflight; creates no accounts/actions")
    result.add_argument("--confirm-isolated", action="store_true", help="Confirm API uses the isolated simulation DB/broker")
    return result


def validate_config(config):
    products = config["products"]
    keys = [*config["view_products"], *config["relevant_products"], config["cart_product"], config["popular_product"]]
    if len(config["view_products"]) != 2 or len(set(config["view_products"])) != 2:
        raise SimulationError("Scenario needs two distinct view products")
    if not all(key in products and products[key].get("source_id") and products[key].get("name") for key in keys):
        raise SimulationError("Scenario has unresolved product references")
    if not isinstance(config["query"], str) or not config["query"].strip():
        raise SimulationError("Scenario needs a query")


def execute(args):
    database, amqp = os.environ.get("DATABASE_URL", ""), os.environ.get("AMQP_URL", "")
    if not database or not amqp:
        raise SimulationError("Set DATABASE_URL and AMQP_URL for the isolated simulation stack first")
    validate_environment(args.api_url, args.origin, database, amqp)
    if not args.dry_run and not args.confirm_isolated:
        raise SimulationError("Writes require --confirm-isolated after checking the API DB/broker configuration")
    if args.budget is not None and args.budget <= 0:
        raise SimulationError("Budget must be positive")
    config = json.loads(args.scenario_file.read_text(encoding="utf-8"))
    validate_config(config)
    client, observer = DiscoveryClient(args.api_url, args.origin), Observer(database)
    try:
        preflight = observer.preflight(config["products"])
        preflight["broker"] = broker_status(amqp)
        client.request("GET", "/api/v1/health/ready")
        # HTTP and DB eligibility must agree before generating any event.
        for product in preflight["products"].values():
            public = client.request("GET", f"/api/v1/products/{product['id']}")
            if public["name"] != product["name"] or not public["in_stock"]:
                raise SimulationError("API catalog and observer database do not match scenario products")
        if args.dry_run:
            print(json.dumps(preflight, ensure_ascii=True, default=str, indent=2))
            return 0
        failed = False
        for _ in range(args.runs):
            run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
            report = Report(args.output_dir / run_id)
            try:
                revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                                          text=True, check=False).stdout.strip()
                dirty = bool(subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True,
                                            text=True, check=False).stdout.strip())
                report.json("manifest.json", {"run_id": run_id, "git_revision": revision, "scenario": args.scenario,
                    "worktree_dirty": dirty,
                    "api_url": args.api_url, "origin": args.origin,
                    "config": config, "preflight": preflight, "limit": args.limit, "budget_vnd": args.budget,
                    "actors": args.actors, "profile_poll_seconds": args.profile_poll,
                    "popular_poll_seconds": args.popular_poll, "clock": "monotonic seconds, UTC diagnostics",
                    "limitations": ["Fresh buyers; Popular global baseline accumulates between runs",
                                     "Observed polling latency, not exact server processing duration",
                                     "R6/R7/F1 require independent integration fixtures/fault injection"]})
                scenarios = Scenarios(client, observer, report, preflight["products"], config, args)
                if args.scenario in {"all", "recommended"}:
                    scenarios.recommended()
                if args.scenario in {"all", "popular"}:
                    scenarios.popular()
                success = all(check["passed"] for check in report.checks)
                report.json("result.json", {"status": "passed" if success else "failed"})
                print(f"Status: {'passed' if success else 'failed'}", flush=True)
                failed |= not success
            except Exception as exc:
                failed = True
                message = str(exc) if isinstance(exc, SimulationError) else type(exc).__name__
                report.json("result.json", {"status": "failed", "reason": message})
                print(f"Failed: {message}")
            finally:
                report.finish()
                print(f"Artifacts: {report.path}")
            # Account creation is rate limited to 10/minute/IP; abort on failure, never evade it.
            if failed:
                break
            preflight = observer.preflight(config["products"])
        return int(failed)
    finally:
        client.close()
        observer.close()


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return execute(args)
    except Exception as exc:
        message = str(exc) if isinstance(exc, SimulationError) else type(exc).__name__
        print(f"Preflight failed: {message}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
