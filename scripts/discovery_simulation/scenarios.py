from datetime import UTC, datetime
from time import monotonic

from .client import SimulationError
from .measurement import poll
from .reports import compare_pages


class Scenarios:
    def __init__(self, client, observer, report, products, config, args):
        self.client, self.db, self.report = client, observer, report
        self.products, self.config, self.args = products, config, args
        self.before, self.after = {}, {}

    def new_buyer(self):
        buyer = self.client.register()
        self.db.assert_buyer(buyer)
        return buyer

    def recommended_page(self, buyer):
        return self.client.recommended(buyer, limit=self.args.limit, budget=self.args.budget)

    def capture(self, key, buyer, *, before=False):
        snapshot = {"api": self.recommended_page(buyer), "diagnostics": self.db.state(buyer)}
        target = self.before if before else self.after
        target[key] = snapshot
        self.report.json("before.json", self.before)
        self.report.json("after.json", self.after)
        return snapshot["api"]

    def action(self, label, buyer, operation, product=None):
        print(f"Action: {label}", flush=True)
        old = {str(e["event_id"]) for e in self.db.state(buyer)["events"]}
        send = monotonic()
        utc_send = datetime.now(UTC).isoformat()
        try:
            operation()
        except Exception:
            self.report.action({"label": label, "buyer_id": buyer.id, "product_id": product,
                                "t_send": send, "t_ack": None, "outcome": "request_failed_or_unknown_commit"})
            raise
        ack = monotonic()
        state = self.db.state(buyer)
        new = [str(e["event_id"]) for e in state["events"] if str(e["event_id"]) not in old]
        self.report.action({"label": label, "buyer_id": buyer.id, "product_id": product,
                            "t_send": send, "t_ack": ack, "utc_send": utc_send,
                            "request_ms": (ack-send)*1000, "event_ids": new, "outcome": "acknowledged"})
        if len(new) != 1:
            raise SimulationError(f"Expected exactly one committed outbox event: {label}")
        self.report.timings.append({"stage": label, "metric": "request_ack", "elapsed_ms": (ack-send)*1000,
                                    "timed_out": False})
        return ack, new[0]

    def settle(self, label, buyer, ack, event_id, expected_mode):
        event_seen = poll(lambda: self.db.state(buyer), lambda s: any(
            str(e["event_id"]) == event_id and e["processed_at"] for e in s["events"]),
            timeout=self.args.profile_timeout, interval=self.args.profile_poll, started_at=ack)
        self.report.timings.append({"stage": label, "metric": "event_processed_observed_after_ack",
                                    "elapsed_ms": (event_seen.seen_at-ack)*1000, "timed_out": event_seen.timed_out})
        if event_seen.timed_out:
            self.report.json(f"{label}-timeout.json", event_seen.value)
            raise SimulationError(f"Timed out waiting for homepage event: {label}")
        state_seen = poll(lambda: self.db.state(buyer), lambda s: s["settled"] and any(
            str(e["event_id"]) == event_id and e["processed_at"] for e in s["events"]),
            timeout=self.args.profile_timeout, interval=self.args.profile_poll, started_at=ack)
        self.report.timings.append({"stage": label, "metric": "event_and_profile_observed_after_ack",
                                    "elapsed_ms": (state_seen.seen_at-ack)*1000, "timed_out": state_seen.timed_out})
        if state_seen.timed_out:
            self.report.json(f"{label}-timeout.json", state_seen.value)
            raise SimulationError(f"Timed out waiting for event/profile: {label}")
        page_seen = poll(lambda: self.recommended_page(buyer), lambda p: p["mode"] == expected_mode,
                         timeout=self.args.profile_timeout, interval=self.args.profile_poll, started_at=ack)
        self.report.timings.append({"stage": label, "metric": "api_mode_observed_after_ack",
                                    "elapsed_ms": (page_seen.seen_at-ack)*1000, "timed_out": page_seen.timed_out})
        self.report.check(label + "_mode", not page_seen.timed_out, expected=expected_mode,
                          actual=page_seen.value["mode"])
        if page_seen.timed_out:
            raise SimulationError(f"Timed out waiting for API mode: {label}")
        return page_seen.value

    def recommended(self):
        buyer = self.new_buyer()
        first, second = (self.products[key]["id"] for key in self.config["view_products"])
        baseline = self.capture("recommended", buyer, before=True)
        ids = [int(item["id"]) for item in baseline["items"]]
        self.report.check("R0_catalog", baseline["mode"] == "catalog" and ids == sorted(ids))
        for label, operation, product in (
            ("search_only", lambda: self.client.search(buyer, self.config["query"]), None),
            ("one_view", lambda: self.client.view(buyer, first), first),
            ("repeat_view", lambda: self.client.view(buyer, first), first),
        ):
            ack, event = self.action(label, buyer, operation, product)
            self.settle(label, buyer, ack, event, "catalog")
            self.capture(label, buyer)
        before_repeat = self.db.counts(first)
        ack, event = self.action("repeat_view_dedup", buyer, lambda: self.client.view(buyer, first), first)
        self.settle("repeat_view_dedup", buyer, ack, event, "catalog")
        self.report.check("R5_view_dedup", self.db.counts(first) == before_repeat)
        ack, event = self.action("two_distinct_views", buyer, lambda: self.client.view(buyer, second), second)
        self.settle("two_distinct_views", buyer, ack, event, "personalized")
        after = self.capture("recommended", buyer)
        relevant = [self.products[key]["id"] for key in self.config["relevant_products"]]
        comparison = compare_pages(baseline, after, relevant)
        self.report.comparisons.append({"scenario": "recommended", **comparison})
        self.report.check("R2_curated_targets_improve", comparison["after_relevant"] > comparison["before_relevant"]
                          or any(row["relevant"] and row["rank_gain"] is not None and row["rank_gain"] > 0
                                 for row in comparison["ranks"]),
                          before_relevant=comparison["before_relevant"], after_relevant=comparison["after_relevant"])
        self.report.check("R2_unit_vector", abs(self.db.state(buyer)["profile"]["norm"]-1) < 1e-4)
        ack, event = self.action("matching_cart", buyer, lambda: self.client.cart_add(buyer, first), first)
        self.settle("matching_cart", buyer, ack, event, "personalized")
        cart_after = self.capture("matching_cart", buyer)
        self.report.comparisons.append({"scenario": "recommended_after_cart",
                                         **compare_pages(baseline, cart_after, relevant)})

        # Fresh user proves cart alone qualifies; no history from the two-view case.
        cart_buyer = self.new_buyer()
        cart_product = self.products[self.config["cart_product"]]["id"]
        self.capture("cart_only", cart_buyer, before=True)
        original = self.db.state(buyer)
        ack, event = self.action("cart_only", cart_buyer, lambda: self.client.cart_add(cart_buyer, cart_product), cart_product)
        self.settle("cart_only", cart_buyer, ack, event, "personalized")
        self.capture("cart_only", cart_buyer)
        unchanged = self.db.state(buyer)
        self.report.check("R4_actor_isolation", unchanged["events"] == original["events"]
                          and unchanged["profile"] == original["profile"])
        counts = self.db.counts(cart_product)
        ack, event = self.action("cart_repeat", cart_buyer, lambda: self.client.cart_add(cart_buyer, cart_product), cart_product)
        self.settle("cart_repeat", cart_buyer, ack, event, "personalized")
        self.report.check("R5_cart_dedup", self.db.counts(cart_product) == counts)
        self.capture("cart_repeat", cart_buyer)

    def popular(self):
        target = self.products[self.config["popular_product"]]["id"]
        before = self.client.popular(limit=self.args.limit)
        counts = self.db.counts(target)
        ranking = self.db.ranking()
        self.before["popular"] = {"api": before, "counts": counts, "ranking": ranking}
        self.report.json("before.json", self.before)
        buyers, acks = [], []
        for number in range(self.args.actors):
            buyer = self.new_buyer()
            buyers.append(buyer)
            ack, _ = self.action(f"popular_view_{number}", buyer, lambda: self.client.view(buyer, target), target)
            ack, _ = self.action(f"popular_cart_{number}", buyer, lambda: self.client.cart_add(buyer, target), target)
            acks.append(ack)
        # Correlate exact actor events AND aggregate counts, not a changed ranking timestamp alone.
        def read_counts():
            return {"counts": self.db.counts(target), "states": [self.db.state(b) for b in buyers]}
        def counts_applied(state):
            return (state["counts"]["unique_viewers"] == counts["unique_viewers"] + len(buyers)
                    and state["counts"]["unique_cart_adders"] == counts["unique_cart_adders"] + len(buyers)
                    and all(len(s["events"]) == 2 and all(e["processed_at"] for e in s["events"])
                            for s in state["states"]))
        observed = poll(read_counts, counts_applied, timeout=self.args.profile_timeout, interval=self.args.profile_poll)
        self.report.timings.append({"stage": "popular", "metric": "counts_observed_after_last_ack",
                                    "elapsed_ms": (observed.seen_at-acks[-1])*1000, "timed_out": observed.timed_out})
        self.report.json("popular-counts.json", observed.value)
        self.report.check("P1_counts", not observed.timed_out)
        if observed.timed_out:
            raise SimulationError("Timed out waiting for Popular counts")
        print("Popular counts applied; waiting for the normal 5-minute publication schedule", flush=True)
        def read_publish():
            current = self.db.ranking()
            score = self.db.published_score(current["id"], target) if current else None
            expected = self.db.expected_score(target, current["scheduled_for"]) if current else None
            return {"ranking": current, "score": score, "expected_score": expected,
                    "api": self.client.popular(limit=self.args.limit)}
        def published(state):
            current, score = state["ranking"], state["score"]
            return (current is not None and (ranking is None or current["id"] > ranking["id"])
                    and score is not None and score["score"] == state["expected_score"]
                    and state["api"]["ranking_at"] is not None
                    and datetime.fromisoformat(state["api"]["ranking_at"]) == current["scheduled_for"])
        visible = poll(read_publish, published, timeout=self.args.popular_timeout, interval=self.args.popular_poll)
        self.after["popular"] = visible.value
        self.report.json("after.json", self.after)
        self.report.timings.append({"stage": "popular", "metric": "published_and_api_observed_after_last_ack",
                                    "elapsed_ms": (visible.seen_at-acks[-1])*1000, "timed_out": visible.timed_out})
        self.report.check("P1_published", not visible.timed_out)
        self.report.comparisons.append({"scenario": "popular", **compare_pages(before, visible.value["api"], [target])})
        if visible.timed_out:
            raise SimulationError("Timed out waiting for Popular publication (normal schedule: 5 minutes)")
