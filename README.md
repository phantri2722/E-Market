# E-Market
A multi-shop marketplace built with React, FastAPI, PostgreSQL, and RabbitMQ.

## Local development

Install [uv](https://docs.astral.sh/uv/), Python 3.12 or newer, and Node.js
22.12 or newer.

From the repository root, install the dependencies:

```sh
uv sync --locked
npm --prefix frontend ci
```

Start each process in its own terminal:

```sh
uv run --locked uvicorn backend.app.main:app --port 8000
uv run --locked uvicorn backend.discovery.search.main:app --port 8001
npm --prefix frontend run dev
```

Open http://127.0.0.1:5173. Vite forwards `/api` requests to the public API
on port 8000. The internal search process exposes `/health` on port 8001.
Both health endpoints check process availability. The catalog, search
queries, database migrations, and RabbitMQ workers are pending.

## Repository layout

- `frontend/src/` contains buyer, seller, and admin screens and the public API client.
- `backend/app/` exposes the public FastAPI interface.
- `backend/commerce/` owns accounts, catalog, orders, and reviews.
- `backend/discovery/` contains the search, homepage, similar-product, and shopping assistant modules.
- `backend/messaging/` is where event definitions and the outbox relay belong.
- `database/migrations/` and `database/seeds/` are reserved for the new schema and seed import.
- `tests/` is for repository tests, and `docs/` holds system requirements and database designs.

The [3,000-product snapshot](008_amazon_demo_product_catalog.sql) is the
source for the new seed import. Its SQL targets an earlier schema.
