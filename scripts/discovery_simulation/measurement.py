from dataclasses import dataclass
from datetime import UTC, datetime
from math import isfinite
from time import monotonic, sleep
from urllib.parse import unquote, urlsplit

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from .client import SimulationError


def local_host(host):
    return host in {"localhost", "127.0.0.1", "::1"}


def validate_environment(api, origin, database, amqp):
    for url in (api, origin):
        parsed = urlsplit(url)
        if parsed.scheme != "http" or not local_host(parsed.hostname) or parsed.username or parsed.password:
            raise SimulationError("API and Origin must use a local HTTP address without credentials")
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            raise SimulationError("Use a local base URL without path/query/fragment")
    db = make_url(database)
    if not db.drivername.startswith("postgresql") or not local_host(db.host) or not (
        db.database and db.database.endswith("_simulation_test")
    ) or db.query:
        raise SimulationError("Use a local PostgreSQL database ending in _simulation_test (no URL options)")
    broker = urlsplit(amqp)
    if broker.scheme != "amqp" or not local_host(broker.hostname) or unquote(broker.path) != "/discovery-simulation":
        raise SimulationError("Use local AMQP vhost /discovery-simulation")


@dataclass
class Observation:
    value: object
    seen_at: float
    elapsed: float
    timed_out: bool


def poll(read, accept, *, timeout, interval, clock=monotonic, wait=sleep, started_at=None):
    if not all(isfinite(x) and x > 0 for x in (timeout, interval)):
        raise ValueError("Polling timeout and interval must be finite and positive")
    start = clock() if started_at is None else started_at
    deadline = start + timeout
    while True:
        value = read()  # Dependency errors remain errors, never a successful fallback.
        now = clock()
        accepted = accept(value)
        if accepted or now >= deadline:
            return Observation(value, now, now - start, not accepted or now > deadline)
        wait(min(interval, deadline - now))


class Observer:
    """Independent diagnostic connection; PostgreSQL enforces read-only transactions."""

    def __init__(self, database):
        self.engine = create_engine(database, hide_parameters=True, connect_args={
            "connect_timeout": 3, "options": "-c default_transaction_read_only=on -c statement_timeout=5000",
        })

    def close(self):
        self.engine.dispose()

    def rows(self, sql, **params):
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(text(sql), params).mappings()]

    def preflight(self, products):
        from backend.discovery.search.embeddings import MODEL_VERSION, embedding_text, input_hash
        counts = self.rows("""SELECT count(*) AS eligible FROM products p JOIN inventories i ON i.product_id=p.id
            WHERE p.status='active' AND i.quantity>0""")[0]
        candidates = self.rows("""SELECT p.id,p.name,p.brand,p.description,p.unit_price,c.name AS category_name,
            p.source_product_id,e.input_hash,e.embedding FROM products p
            JOIN inventories i ON i.product_id=p.id JOIN categories c ON c.id=p.category_id
            LEFT JOIN product_text_embeddings e ON e.product_id=p.id AND e.model_version=:model
            WHERE p.status='active' AND i.quantity>0 ORDER BY p.id""", model=MODEL_VERSION)
        import numpy as np
        valid = []
        for row in candidates:
            content = embedding_text(row["name"], row["category_name"], row["brand"], row["description"])
            vector = np.asarray(row.pop("embedding"), dtype=float)
            usable = (content is not None and row.pop("input_hash") == input_hash(content)
                      and vector.shape == (384,) and np.isfinite(vector).all() and np.linalg.norm(vector) > 0)
            row["usable_embedding"] = bool(usable)
            valid.append(row)
        by_source = {row["source_product_id"]: row for row in valid}
        resolved = {}
        for key, spec in products.items():
            row = by_source.get(spec["source_id"])
            if row is None or row["name"] != spec["name"]:
                raise SimulationError(f"Scenario product missing or changed: {key}")
            if not row["usable_embedding"]:
                raise SimulationError(f"Scenario product has no current usable MiniLM embedding: {key}")
            resolved[key] = {"id": str(row["id"]), "name": row["name"], "unit_price_vnd": row["unit_price"]}
        queues = self.rows("""SELECT count(*) FILTER (WHERE published_at IS NULL) AS pending_outbox
            FROM outbox_events""")[0]
        ranking = self.ranking()
        return {**counts, **queues, "usable_embeddings": sum(r["usable_embedding"] for r in valid),
                "model_version": MODEL_VERSION, "ranking": ranking, "products": resolved}

    def assert_buyer(self, buyer):
        rows = self.rows("SELECT id FROM users WHERE id=:id AND email=:email",
                         id=int(buyer.id), email=buyer.email)
        if not rows:
            raise SimulationError("API and observer database do not identify the same simulation buyer")

    def state(self, buyer):
        # Include search/order outbox events, whose payloads do not contain shopper_id.
        events = self.rows("""SELECT e.event_id,e.routing_key,e.occurred_at,e.published_at,r.processed_at
            FROM outbox_events e LEFT JOIN processed_events r ON r.event_id=e.event_id AND r.consumer='homepage.events'
            WHERE e.payload->>'shopper_id'=:buyer
               OR e.payload->>'submission_id' IN (SELECT id::text FROM search_submissions WHERE shopper_id=CAST(:buyer AS bigint))
               OR e.payload->>'shop_order_id' IN (SELECT o.id::text FROM shop_orders o
                   JOIN checkouts c ON c.id=o.checkout_id WHERE c.buyer_id=CAST(:buyer AS bigint))
            ORDER BY e.occurred_at,e.event_id""", buyer=buyer.id)
        profiles = self.rows("""SELECT text_model_version,calculated_at,valid_until,requested_revision,built_revision,
            needs_revalidation,source_embedding_generation,cardinality(interest_embedding) AS dimensions,
            (SELECT sqrt(sum(v::double precision*v::double precision)) FROM unnest(interest_embedding) v) AS norm
            FROM shopper_profiles WHERE shopper_id=:id""", id=int(buyer.id))
        profile = profiles[0] if profiles else None
        from backend.discovery.search.embeddings import MODEL_VERSION
        settled = (bool(events) and all(e["processed_at"] is not None for e in events)
                   and profile is not None and profile["built_revision"] >= profile["requested_revision"]
                   and not profile["needs_revalidation"] and profile["text_model_version"] == MODEL_VERSION)
        return {"events": events, "profile": profile, "settled": settled,
                "observed_utc": datetime.now(UTC).isoformat()}

    def counts(self, product):
        rows = self.rows("""SELECT unique_viewers,unique_cart_adders,valid_paid_orders FROM daily_product_popularity
            WHERE product_id=:id AND utc_day=(CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date""", id=int(product))
        return rows[0] if rows else dict(unique_viewers=0, unique_cart_adders=0, valid_paid_orders=0)

    def ranking(self):
        rows = self.rows("SELECT id,scheduled_for FROM product_popularity_rankings ORDER BY scheduled_for DESC LIMIT 1")
        return rows[0] if rows else None

    def published_score(self, ranking_id, product):
        rows = self.rows("SELECT score,position FROM product_popularity_ranks WHERE ranking_id=:rank AND product_id=:id",
                         rank=ranking_id, id=int(product))
        return rows[0] if rows else None

    def expected_score(self, product, slot):
        return self.rows("""SELECT round(sum((unique_viewers::bigint+3*unique_cart_adders::bigint+10*valid_paid_orders::bigint)
            * power(0.5::numeric, (:day::date-utc_day)::numeric/7)),12) AS score
            FROM daily_product_popularity WHERE product_id=:id AND utc_day BETWEEN :day::date-29 AND :day::date"""
            .replace(":day::date", "CAST(:day AS date)"), id=int(product), day=slot.date())[0]["score"]


def broker_status(amqp):
    import pika
    params = pika.URLParameters(amqp)
    params.socket_timeout = 3
    params.blocked_connection_timeout = 3
    params.connection_attempts = 1
    result = {}
    try:
        with pika.BlockingConnection(params) as conn:
            for name in ("search.events", "homepage.events"):
                channel = conn.channel()
                method = channel.queue_declare(queue=name, passive=True).method
                result[name] = {"ready": method.message_count, "consumers": method.consumer_count}
                channel.close()
    except (pika.exceptions.AMQPError, OSError):
        raise SimulationError("Broker/queues unavailable; start relay, search and homepage workers") from None
    return result
