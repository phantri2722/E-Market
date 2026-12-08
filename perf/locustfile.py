"""Load test for the E-Market API (course deliverable T15).

Workload (per simulated user, weights are relative task frequencies):

* ``Shopper`` (weight 4, anonymous): browse the category tree and the v2 catalog with cursor paging,
  open a product with its reviews, run a search, ask for previews, open the popular list.
* ``Buyer`` (weight 1, signed in): the same reads plus cart, order history and recommendations.

Run against a local stack started as in README.md (API on :8000, search service on :8001, demo data):

    locust -f perf/locustfile.py --host http://127.0.0.1:8000 --headless -u 50 -r 10 -t 3m \
        --csv docs/course/evidence/load --html docs/course/evidence/load-report.html

Buyers reuse two demo accounts (EMARKET_DEMO_PASSWORD, default ``emarket-demo-2026``). They sign in once
before the test starts and share the access tokens, so the sign-in limiter (10 attempts/min per address)
is not part of the measurement. Access tokens last 15 minutes: keep runs shorter than that.
"""

import os
import random
import time

import requests
from locust import HttpUser, between, events, task

ORIGIN = os.environ.get("EMARKET_APP_ORIGIN", "http://127.0.0.1:5173")
PASSWORD = os.environ.get("EMARKET_DEMO_PASSWORD", "emarket-demo-2026")
BUYERS = ("buyer@example.com", "buyer2@example.com")
QUERIES = (
    "tai nghe bluetooth", "áo khoác", "giày chạy bộ", "sách lập trình", "nồi chiên", "bàn phím cơ",
    "headphones", "running shoes", "ốp lưng điện thoại", "đèn ngủ", "balo laptop", "bình giữ nhiệt",
)
PRODUCT_IDS: list[str] = []
TOKENS: list[str] = []


@events.test_start.add_listener
def prepare(environment, **_kwargs):
    """Sign the demo buyers in once (outside the measured requests) and load product ids."""
    host = environment.host.rstrip("/")
    page = requests.get(f"{host}/api/v2/products", params={"limit": 100, "fields": "name"}, timeout=10).json()
    PRODUCT_IDS[:] = [item["id"] for item in page["data"]]
    TOKENS.clear()
    for email in BUYERS:
        for _ in range(6):
            response = requests.post(f"{host}/api/v1/auth/sessions", json={"email": email, "password": PASSWORD},
                                     headers={"Origin": ORIGIN}, timeout=10)
            if response.status_code != 429:
                break
            time.sleep(int(response.headers.get("Retry-After", "10")))
        response.raise_for_status()
        TOKENS.append(response.json()["access_token"])


class Shopper(HttpUser):
    weight = 4
    wait_time = between(1, 3)

    def product_id(self) -> str:
        return random.choice(PRODUCT_IDS)

    @task(3)
    def browse_catalog(self):
        self.client.get("/api/v1/categories")
        page = self.client.get("/api/v2/products?limit=24", name="/api/v2/products").json()
        if page["page"]["next_cursor"]:
            self.client.get(f"/api/v2/products?limit=24&after={page['page']['next_cursor']}", name="/api/v2/products?after")

    @task(4)
    def view_product(self):
        product = self.product_id()
        self.client.get(f"/api/v1/products/{product}", name="/api/v1/products/{id}")
        self.client.get(f"/api/v1/products/{product}/reviews", name="/api/v1/products/{id}/reviews")

    @task(3)
    def search(self):
        query = random.choice(QUERIES)
        self.client.get("/api/v1/search/previews", params={"q": query[:4]}, name="/api/v1/search/previews")
        self.client.get("/api/v1/search", params={"q": query}, name="/api/v1/search")

    @task(1)
    def popular(self):
        self.client.get("/api/v1/popular", name="/api/v1/popular")


class Buyer(Shopper):
    weight = 1

    def on_start(self):
        self.headers = {"Authorization": f"Bearer {random.choice(TOKENS)}", "Origin": ORIGIN}

    @task(2)
    def cart(self):
        self.client.get("/api/v1/cart", headers=self.headers)

    @task(1)
    def orders(self):
        self.client.get("/api/v1/orders", headers=self.headers)

    @task(1)
    def recommended(self):
        self.client.get("/api/v1/recommended", headers=self.headers)
