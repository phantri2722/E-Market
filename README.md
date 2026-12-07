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
Both health endpoints check process availability. Catalog endpoints,
search queries, and RabbitMQ workers are pending.

## Local catalog database

Start Docker Desktop, then run these commands from the repository root:

```sh
docker compose up -d --wait postgres
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /seeds/demo_product_catalog.sql
```

Compose initializes the `emarket` PostgreSQL database on the first start of
its data volume. It listens on `127.0.0.1:55432` with local development
credentials `emarket` / `emarket_dev`. Set `EMARKET_DB_PORT` to change the
Compose host port. For an existing empty PostgreSQL database, apply
[`001_catalog.sql`](database/migrations/001_catalog.sql) before running the seed.

The [catalog seed](database/seeds/demo_product_catalog.sql) contains the supplied
3,000 products. You can rerun it without duplicating products or resetting
their prices, stock, or status.

## Repository layout

- `frontend/src/` contains buyer, seller, and admin screens and the public API client.
- `backend/app/` exposes the public FastAPI interface.
- `backend/commerce/` owns accounts, catalog, orders, and reviews.
- `backend/discovery/` contains the search, homepage, similar-product, and shopping assistant modules.
- `backend/messaging/` is where event definitions and the outbox relay belong.
- `database/migrations/` contains schema migrations, and `database/seeds/` contains the catalog SQL seed.
- `tests/` is for repository tests, and `docs/` holds system requirements and database designs.
