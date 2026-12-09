from dataclasses import dataclass, field
from secrets import token_urlsafe
from uuid import uuid4

import httpx


class SimulationError(RuntimeError):
    """Safe error message: never include HTTP bodies, credentials or DB URLs."""


@dataclass
class Buyer:
    id: str
    token: str = field(repr=False)
    email: str | None = field(default=None, repr=False)


class DiscoveryClient:
    def __init__(self, base_url, origin, *, transport=None):
        self.http = httpx.Client(base_url=base_url, headers={"Origin": origin},
                                 timeout=15, follow_redirects=False, trust_env=False, transport=transport)

    def close(self):
        self.http.close()

    def request(self, method, path, buyer=None, **kwargs):
        headers = {"Authorization": f"Bearer {buyer.token}"} if buyer else {}
        try:
            response = self.http.request(method, path, headers=headers, **kwargs)
        except httpx.HTTPError:
            raise SimulationError(f"Transport failure: {method} {path}") from None
        if not response.is_success:
            # No automatic retries of writes (even a timeout can follow a commit).
            raise SimulationError(f"HTTP {response.status_code}: {method} {path}")
        return response.json() if response.content else None

    def register(self):
        email = f"discovery-sim-{uuid4().hex}@example.com"
        data = self.request("POST", "/api/v1/users", json={
            "email": email, "full_name": "Discovery Simulation", "password": token_urlsafe(24),
        })
        return Buyer(data["user"]["id"], data["access_token"], email)

    def recommended(self, buyer, *, limit=24, budget=None):
        params = {"limit": limit, "offset": 0}
        if budget is not None:
            params["max_price_vnd"] = str(budget)
        return self.request("GET", "/api/v1/recommended", buyer, params=params)

    def popular(self, *, limit=24):
        # Always start without a cursor: old cursors pin the old generation.
        return self.request("GET", "/api/v1/popular", params={"limit": limit})

    def view(self, buyer, product):
        return self.request("POST", f"/api/v1/products/{product}/views", buyer)

    def cart_add(self, buyer, product):
        return self.request("POST", "/api/v1/cart/items", buyer,
                            json={"product_id": product, "quantity": 1})

    def search(self, buyer, query):
        return self.request("POST", "/api/v1/search-submissions", buyer,
                            json={"submission_id": str(uuid4()), "query": query})
