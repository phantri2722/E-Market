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

Set up PostgreSQL, RabbitMQ, and the initial search index using the commands below.
Run each block in its own PowerShell terminal from the repository root.
Use the same `DATABASE_URL` for both FastAPI apps, the relay, and the worker.

**Terminal 1 — public API**

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://emarket:emarket_dev@127.0.0.1:55432/emarket'
uv run --locked uvicorn backend.app.main:app --port 8000 --no-access-log
```

**Terminal 2 — internal search**

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://emarket:emarket_dev@127.0.0.1:55432/emarket'
uv run --locked uvicorn backend.discovery.search.main:app --host 127.0.0.1 --port 8001 --no-access-log
```

**Terminal 3 — frontend**

```powershell
npm.cmd --prefix frontend run dev
```

Open http://127.0.0.1:5173. Vite forwards `/api` requests to the public API
on port 8000. The internal search process exposes `/health` on port 8001.
Set `EMARKET_API_PROXY_TARGET` before starting Vite when using another public API port.
Both health endpoints check process availability. The public API serves catalog
requests under `/api/v1` and serves keyword search requests. It calls the internal ranking API at
`http://127.0.0.1:8001` by default. Use `SEARCH_SERVICE_URL` to override that
address. Disable Uvicorn access logging as shown so search queries stay out of
request logs.

**Terminal 4 — outbox relay**

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://emarket:emarket_dev@127.0.0.1:55432/emarket'
uv run --locked python -m backend.messaging.relay
```

**Terminal 5 — search worker**

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://emarket:emarket_dev@127.0.0.1:55432/emarket'
uv run --locked python -m backend.discovery.search.worker
```

The relay and worker use `amqp://emarket:emarket_dev@127.0.0.1:5672/%2F` by
default. Set `AMQP_URL` in both terminals if you change the broker address,
credentials, or virtual host. The local RabbitMQ management page is at
`http://127.0.0.1:15672` and uses the Compose development credentials.

If a search returns 503 while the search health endpoint returns 200, check
the internal search terminal's startup logs for database or index setup errors.

## Local catalog database

Start Docker Desktop, then run these commands from the repository root:

```sh
docker compose up -d --wait postgres rabbitmq
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /seeds/demo_product_catalog.sql
```

Compose initializes the `emarket` PostgreSQL database on the first start of
its data volume. It listens on `127.0.0.1:55432` with local development
credentials `emarket` / `emarket_dev`. Set `EMARKET_DB_PORT` to change the
Compose host port. For an existing empty PostgreSQL database, apply
[`001_catalog.sql`](database/migrations/001_catalog.sql),
[`002_search_documents.sql`](database/migrations/002_search_documents.sql),
[`003_product_text_embeddings.sql`](database/migrations/003_product_text_embeddings.sql),
[`004_search_submissions.sql`](database/migrations/004_search_submissions.sql), and
[`005_search_event_processing.sql`](database/migrations/005_search_event_processing.sql)
before running the seed. On an existing Compose volume, apply only the
migrations that are missing. These commands apply the search migrations in order:

```sh
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/002_search_documents.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/003_product_text_embeddings.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/004_search_submissions.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/005_search_event_processing.sql
```

The [catalog seed](database/seeds/demo_product_catalog.sql) contains the supplied
3,000 products. You can rerun it without duplicating products or resetting
their prices, stock, or status.

Set `DATABASE_URL` in the terminal where you build the keyword index and
precompute product vectors:

```powershell
$env:DATABASE_URL = 'postgresql+psycopg://emarket:emarket_dev@127.0.0.1:55432/emarket'
uv run --locked python -m scripts.rebuild_search_index --embeddings
```

The first run with `--embeddings` downloads the pinned MiniLM files into
`.cache/minilm`. Vectors are generated on the local CPU and stored in PostgreSQL.
Set `EMARKET_MODEL_CACHE` to use a different cache and share the same path with
the search process and worker. Later runs reuse vectors whose English text is unchanged.

The search service loads the prepared BM25 index and product vectors into memory.
It embeds each query locally and combines keyword and semantic results. If the
model is unavailable, busy, or times out, search still returns filtered BM25
results. Run the rebuild without `--embeddings` for a keyword-only refresh.
The worker reconciles catalog events and fills missing or changed vectors from
the local MiniLM cache. For manual database edits, run the rebuild to refresh
the projection. Catalog write operations should append their event in the same
transaction as the changed catalog row.

The search bar shows product and category suggestions after a 250 ms pause.
Enter and the Search button save submitted queries and their pending
`search.submitted` outbox events in PostgreSQL. Preview links open the
selected product or category directly. The relay sends pending events to
RabbitMQ and the worker adds each submitted phrase to its UTC day’s count.
After five unsuccessful processing attempts, the worker sends an event to
`search.events.dead`. The relay reports its pending outbox count and oldest
pending event. The worker reports queue depth and embedding refreshes.

## Verify the buyer catalog and search

Create and seed a separate test database once:

```sh
docker compose exec -T postgres createdb -U emarket emarket_catalog_test
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/001_catalog.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/002_search_documents.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/003_product_text_embeddings.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/004_search_submissions.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/005_search_event_processing.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /seeds/demo_product_catalog.sql
```

Set up the isolated RabbitMQ virtual host once for the event integration tests:

```sh
docker compose exec -T rabbitmq rabbitmqctl add_vhost emarket_test
docker compose exec -T rabbitmq rabbitmqctl set_permissions -p emarket_test emarket ".*" ".*" ".*"
```

Run the backend tests and the frontend build:

```powershell
$env:TEST_DATABASE_URL = 'postgresql+psycopg://emarket:emarket_dev@127.0.0.1:55432/emarket_catalog_test'
$env:TEST_AMQP_URL = 'amqp://emarket:emarket_dev@127.0.0.1:5672/emarket_test'
uv run --locked python -m pytest tests
npm.cmd --prefix frontend run build
```

After changing an API contract, update and verify the
[public OpenAPI specification](docs/e-market/openapi.yaml) and the
[internal search specification](docs/e-market/openapi-search.yaml):

```sh
uv run --locked python -m scripts.export_openapi
uv run --locked python -m scripts.export_openapi --check
```

## Reproduce the search evaluation

Use the 3,000-product demo database after rebuilding its keyword index and
MiniLM vectors. Set `DATABASE_URL` as above and run:

```powershell
uv run --locked python -m scripts.evaluate_search
```

Add `--details path.json` to inspect the scored top five for each query and
method. Use `--pool path.json` to export the combined top-ten candidates in
shuffled order for grading. The evaluator checks that every pooled result has
a grade before it computes scores. See the [Phase 5 relevance report](docs/e-market/search-evaluation.md).

## Repository layout

- `frontend/src/` contains buyer, seller, and admin screens and the public API client.
- `backend/app/` exposes the public FastAPI interface.
- `backend/commerce/` owns accounts, catalog, orders, and reviews.
- `backend/discovery/` contains the search, homepage, similar-product, and shopping assistant modules.
- `backend/messaging/` is where event definitions and the outbox relay belong.
- `database/migrations/` contains schema migrations, and `database/seeds/` contains the catalog SQL seed.
- `tests/` is for repository tests, and `docs/` holds system requirements and database designs.
