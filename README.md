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
Both FastAPI apps, the relay, and the workers load the same root `.env`.

For a fresh checkout, copy the template and generate a local signing key:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
uv run --locked python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Set `EMARKET_JWT_SIGNING_KEY` in `.env` to the generated value and keep it
across restarts. Keep real settings in the ignored `.env` and placeholders
in `.env.example`.

**Terminal 1 — public API**

```powershell
uv run --locked --env-file .env uvicorn backend.app.main:app --port 8000 --forwarded-allow-ips 127.0.0.1 --no-access-log
```

**Terminal 2 — internal search**

```powershell
uv run --locked --env-file .env uvicorn backend.discovery.search.main:app --host 127.0.0.1 --port 8001 --no-access-log
```

**Terminal 3 — frontend**

```powershell
npm.cmd --prefix frontend run dev
```

Open http://127.0.0.1:5173. Vite forwards `/api/v1` requests to the public API
on port 8000. Set `EMARKET_API_PROXY_TARGET` before starting Vite when using
another public API port. The public API exposes `/api/v1/health` and calls
the ranking endpoints under `/internal/v1` on port 8001. The search service
exposes `/internal/v1/health`. Both health endpoints check process availability.
Set `SEARCH_SERVICE_URL` in `.env` to override the internal service address.
Disable Uvicorn access logging as shown so search queries stay out of request logs.

**Terminal 4 — outbox relay**

```powershell
uv run --locked --env-file .env python -m backend.messaging.relay
```

**Terminal 5 — search worker**

```powershell
uv run --locked --env-file .env python -m backend.discovery.search.worker
```

**Terminal 6 — homepage worker**

```powershell
uv run --locked --env-file .env python -m backend.discovery.homepage.worker
```

The relay and workers use `amqp://emarket:emarket_dev@127.0.0.1:5672/%2F` by
default. Set `AMQP_URL` in `.env` if you change the broker address,
credentials, or virtual host. The local RabbitMQ management page is at
`http://127.0.0.1:15672` and uses the Compose development credentials.

If a search returns 503 while the search health endpoint returns 200, check
the internal search terminal's startup logs for database or index setup errors.

## Buyer accounts

Open [the local registration page](http://127.0.0.1:5173/register). Buyers can
register, sign in, change their password from **My account**, and sign out. The
API signs access JWTs with `EMARKET_JWT_SIGNING_KEY`. Use at least 32 bytes of
random key material and keep the same key across API processes. Set
`EMARKET_APP_ORIGIN` when the storefront origin differs from
`http://127.0.0.1:5173`. The local template disables secure cookies for loopback
HTTP. Enable secure cookies with HTTPS.
Set the trusted proxy address for Uvicorn in a deployed environment and have
that proxy replace client-supplied forwarding headers.

To enable Google linking and returning-buyer Google sign-in, authorize the
exact storefront origin in a Google Web client. In the root `.env`, set
`EMARKET_GOOGLE_CLIENT_ID` to that client ID and set
`EMARKET_GOOGLE_CHALLENGE_SECRET` to a separate random secret of at least 32
bytes. In `frontend/.env`, set `VITE_GOOGLE_CLIENT_ID` to the same public client ID.
Sign in with email first and link Google from **My account**.

Run the account tests with the seeded `TEST_DATABASE_URL` below.

```powershell
uv run --locked python -m pytest tests/test_buyer_accounts.py
uv run --locked python -m scripts.export_openapi --check
```

## Buyer cart

After signing in, open a product and select **Add to cart**. Open **Cart** to
review items by shop, update quantities, or remove items. The subtotals use
current prices and include lines with enough stock for the requested quantity.
The cart API tests use the seeded `TEST_DATABASE_URL` and `TEST_AMQP_URL`
described below.

```powershell
uv run --locked python -m pytest tests/test_buyer_cart.py
```

## Buyer checkout

Sign in, add available products from two shops, and select **Checkout** from
**Cart**. Review both shop totals and select **Confirm and pay**. The receipt
shows one simulated payment split across two shop orders. If a price changes,
review the updated amount before confirming again. If a response is lost, return
to checkout in the same tab and select **Retry confirmation**.

Use the seeded test database and isolated RabbitMQ virtual host described below.

```powershell
uv run --locked python -m pytest tests/test_buyer_checkout.py
uv run --locked python -m scripts.export_openapi --check
```

## Buyer orders

After checkout, choose a shop order from the receipt or open **My orders**.
The detail shows the order's recorded status, purchased items, and original
simulated payment allocation. For a paid order, select **Cancel order** and
confirm. The cancelled order shows the reversal, and the other shop orders
from the same checkout remain in their existing states. Select **Refresh order**
to check the outcome if the connection drops during cancellation.

Run the order tests with the seeded test database and isolated RabbitMQ virtual
host described below.

```powershell
uv run --locked python -m pytest tests/test_buyer_orders.py
```

## Popular products

Open **Popular** in the storefront as a guest or a signed-in buyer. Before
products earn a popularity score, the page uses the eligible catalog order.
Open a product to record a view, or sign in and add it to the cart. The
homepage worker processes activity from RabbitMQ and publishes the shared
ranking at startup and at each five-minute UTC interval. Reload the first
Popular page to see the newest published ranking. Product prices and stock
are checked on each read. Watch the homepage worker logs for
`popularity_published` and `homepage_queue_depth`.

The `emarket_guest` cookie is signed with the existing
`EMARKET_JWT_SIGNING_KEY` and uses the same secure-cookie setting as buyer
accounts. The configured storefront origin applies to product-view writes.

```powershell
uv run --locked python -m pytest tests/test_popularity_events.py tests/test_popular_api.py
```

## Recommended products

Sign in and open **Recommended**. Buyers with too little product activity see
the eligible catalog in its default order. View two distinct products, add a
product to the cart, or complete a purchase to qualify once the products have
usable text embeddings. Submitted searches can help shape a qualified buyer's
recommendations. The homepage worker refreshes affected profiles in the
background. Keep the internal search API running to encode new search phrases.

On startup, the homepage worker initializes profiles from recent saved buyer
activity. You can run the same initialization for an existing database:

```powershell
uv run --locked --env-file .env python -m scripts.initialize_shopper_profiles
uv run --locked python -m pytest tests/test_interest_profiles.py tests/test_recommended_api.py
```

## Similar products

Open a product page to see up to ten alternative cards below the description.
The product-page worker prepares CLIP vectors for the catalog's primary images
and updates them when image references change. The product page can use its
text ranking while image work is pending.

Apply migration 010 and run the first command once to cache the pinned CLIP
model and queue missing images. Start the second command in its own terminal.
The relay must be running for live catalog updates.

```powershell
uv run --locked --env-file .env python -m scripts.backfill_product_image_embeddings --download-model
uv run --locked --env-file .env python -m backend.discovery.similar_products.worker
```

The CLIP cache defaults to `.cache/clip`. Set `EMARKET_CLIP_CACHE` to share a
different path between the setup command and worker. For direct catalog edits
without an outbox event, rerun the backfill command. Use `--retry-failed` after
resolving a media or connectivity failure. The worker logs pending and failed
image jobs and the ready and dead-letter queue depths.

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
[`004_search_submissions.sql`](database/migrations/004_search_submissions.sql),
[`005_search_event_processing.sql`](database/migrations/005_search_event_processing.sql),
[`006_cart_items.sql`](database/migrations/006_cart_items.sql),
[`007_checkout.sql`](database/migrations/007_checkout.sql),
[`008_popularity.sql`](database/migrations/008_popularity.sql),
[`009_recommended.sql`](database/migrations/009_recommended.sql), and
[`010_similar_products.sql`](database/migrations/010_similar_products.sql)
before running the seed. On an existing Compose volume, apply only the
migrations that are missing, in the order shown below:

```sh
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/002_search_documents.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/003_product_text_embeddings.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/004_search_submissions.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/005_search_event_processing.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/006_cart_items.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/007_checkout.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/008_popularity.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/009_recommended.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/010_similar_products.sql
```

The [catalog seed](database/seeds/demo_product_catalog.sql) contains the supplied
3,000 products. You can rerun it without duplicating products or resetting
their prices, stock, or status.

Build the keyword index and precompute product and category-name vectors using the database in
the root `.env`:

```powershell
uv run --locked --env-file .env python -m scripts.rebuild_search_index --embeddings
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

Signed-in buyers with a current interest profile can see an English category
as the search placeholder. The category must have an active, in-stock product.
The rebuild and the search worker prepare the category vectors in the existing
phrase embedding cache. Until a hint is available, the placeholder says **Search products**.

The search bar shows product and category suggestions after a 250 ms pause.
Enter and the Search button save submitted queries and their pending
`search.submitted` outbox events in PostgreSQL. Preview links open the
selected product or category directly. The relay sends pending events to
RabbitMQ and the worker adds each submitted phrase to its UTC day’s count.
After five unsuccessful processing attempts, the worker sends an event to
`search.events.dead`. The relay reports its pending outbox count and oldest
pending event. The worker reports queue depth and embedding refreshes.

## Verify buyer workflows and discovery

Create and seed a separate test database once:

```sh
docker compose exec -T postgres createdb -U emarket emarket_catalog_test
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/001_catalog.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/002_search_documents.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/003_product_text_embeddings.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/004_search_submissions.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/005_search_event_processing.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/006_cart_items.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/007_checkout.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/008_popularity.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/009_recommended.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/010_similar_products.sql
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
MiniLM vectors, then run:

```powershell
uv run --locked --env-file .env python -m scripts.evaluate_search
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
