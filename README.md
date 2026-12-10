# E-Market
A multi-shop marketplace built with React, FastAPI, PostgreSQL, and RabbitMQ.

Buyers browse, search, chat with a shopping assistant, check out across shops, and review delivered
items. Sellers manage listings and fulfill orders in the seller center. Admins manage categories,
staff, shops, and moderation in the admin console.

| Document | Purpose |
| --- | --- |
| [API quickstart and integration guide](docs/course/04-API-Guide.md) | Authentication, conventions, examples, integration workflow |
| [OpenAPI 1.4.0](docs/e-market/openapi.yaml) | Contract; Swagger UI at `http://127.0.0.1:8000/docs` |
| [Postman collection](docs/postman/E-Market.postman_collection.json) | End-to-end flow and security checks (newman) |
| [Course deliverables](docs/course/README.md) | Brief, architecture, patterns, tests, performance, security, lifecycle, final report |
| [CHANGELOG](CHANGELOG.md) | Release history and deprecations |

## Quick demo

With Docker running and dependencies installed (next section), this restores a known demo state:
schema, 3,000 products, and demo accounts for every role.

```sh
docker compose up -d --wait postgres rabbitmq
cp .env.example .env    # then set EMARKET_JWT_SIGNING_KEY (see below)
uv run --locked --env-file .env python -m scripts.reset_demo --yes
uv run --locked --env-file .env python -m scripts.rebuild_search_index --embeddings
```

`reset_demo` refuses databases other than `emarket`, `*_demo`, and `*_test`. Demo accounts use the
password in `EMARKET_DEMO_PASSWORD` (default `emarket-demo-2026`, local use only):

| Role | Email | Opens |
| --- | --- | --- |
| Admin | `admin@example.com` | `/admin` |
| Buyer | `buyer@example.com`, `buyer2@example.com` | storefront |
| Seller | `demo.catalog.<shop-slug>@example.invalid`, e.g. `demo.catalog.dien-tu@example.invalid` | `/seller` |

To refresh only the accounts on an existing database, run `python -m scripts.seed_demo_accounts`.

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

## Seller center

Sign in as a seller to open `/seller`. Pick a shop (sellers see only the shops an admin added them to).
**Orders** lists shop orders by status; open a paid order and select **Mark as dispatched**, then
**Mark as delivered**. Repeating a step is harmless. **Listings** creates, edits, and withdraws
products. Edits send the listing's `ETag` in `If-Match`; if someone else changed it meanwhile the page
reloads the latest version instead of overwriting it. A listing withdrawn by an admin stays locked until
an admin lifts the moderation hold. Listing changes reach search and discovery through the outbox.

```powershell
uv run --locked python -m pytest tests/test_seller_center.py
```

## Reviews and moderation

After the seller records delivery, the buyer opens the order and rates each item (1–5 stars, optional
text), and can edit or remove the review later. Product pages show the average, the star distribution,
and published reviews with the author shortened to first name and last initial. Signed-in buyers can
report a review or a listing. Search accepts a minimum rating; unrated products are excluded when a
minimum is set.

## Admin console

Create the first admin from a terminal; the password is read from `EMARKET_STAFF_PASSWORD` or prompted
without echo:

```powershell
uv run --locked --env-file .env python -m scripts.create_staff_account --role admin --email admin@example.com --name "Marketplace Admin"
uv run --locked --env-file .env python -m scripts.create_staff_account --role seller --email seller@example.com --name "Shop Owner" --shop demo-dien-tu
```

Admins open `/admin` for system status (outbox backlog, open reports, per-route request counts, error
counts, and latency), `/admin/categories` to create, rename, or move categories (cycles are rejected),
`/admin/users` to create seller and admin accounts, `/admin/shops` to create shops and manage members,
and `/admin/reports` to retain or remove reported reviews and retain or withdraw reported listings.
Admin and seller changes are written to the `audit_events` table.

```powershell
uv run --locked python -m pytest tests/test_admin_console.py tests/test_reviews_and_moderation.py
```

## Shopping assistant

Open `/assistant` and describe a need and budget in Vietnamese or English, such as
`Tôi cần tai nghe bluetooth dưới 500k`. The assistant asks a clarifying question when a budget could be
per item or a total, searches with the same hybrid ranking as the search page, keeps only active,
in-stock listings within the per-item budget, and explains each suggestion with listing facts. It says
so when no listing confirms a requested feature. Conversations are not stored on the server.

The built-in rule interpreter needs no external service. To use Claude for interpreting messages instead,
install the `anthropic` package in the environment and set `EMARKET_ASSISTANT_PROVIDER=anthropic` and
`ANTHROPIC_API_KEY` (optionally `EMARKET_ASSISTANT_MODEL`); any failure falls back to the rules.

```powershell
uv run --locked python -m pytest tests/test_shopping_assistant.py
```

## API versions

`/api/v2/products` returns a structured price, availability, rating, cursor paging (`after`), and a
`fields` mask. The v1 catalog reads still work but send `Deprecation`, `Sunset` (30 June 2027), and a
`successor-version` link. See the [lifecycle plan](docs/course/08-API-Lifecycle.md).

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
[`009_recommended.sql`](database/migrations/009_recommended.sql),
[`010_similar_products.sql`](database/migrations/010_similar_products.sql), and
[`011_marketplace_operations.sql`](database/migrations/011_marketplace_operations.sql)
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
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/011_marketplace_operations.sql
```

Compose mounts migration files when the container is created. If `011_marketplace_operations.sql` is
missing inside an older container, run `docker compose up -d --force-recreate postgres` first (the data
volume is kept).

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
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/011_marketplace_operations.sql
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

Measure coverage with the same environment:

```sh
uv run --locked --with pytest-cov python -m pytest tests --cov=backend --cov-report=term
```

GitHub Actions ([ci.yml](.github/workflows/ci.yml)) runs the same steps on every push and pull request
with PostgreSQL and RabbitMQ service containers, checks that the OpenAPI files match the code, and
builds the frontend.

## API, end-to-end, and load tests

With the stack running on a freshly reset demo database, run the Postman collection (67 requests,
131 assertions: discovery, accounts, seller listings with ETag, checkout idempotency, fulfillment,
reviews, moderation, admin, and security checks). Each run creates its own listing and category.
The listing is withdrawn at the end, but the API has no way to delete a category, so each run leaves
a top-level category named `Postman renamed <runId>` in the storefront. Run `scripts.reset_demo`
afterwards to restore a clean demo before showing the site.

```sh
npx newman run docs/postman/E-Market.postman_collection.json -e docs/postman/E-Market.local.postman_environment.json
```

The [Locust load test](perf/locustfile.py) simulates anonymous shoppers and signed-in buyers:

```sh
locust -f perf/locustfile.py --host http://127.0.0.1:8000 --headless -u 50 -r 10 -t 3m --csv load
```

Every simulated user shares one IP address, so start the API with a higher search limit for load tests
(for example `EMARKET_SEARCH_RATE_LIMIT=100000`); otherwise the run measures `429` responses.

Results and the analysis are in the [performance report](docs/course/06-Performance-Report.md). The
search service exposes query-encoder counters at `http://127.0.0.1:8001/internal/v1/metrics`
(`semantic_fallbacks` counts searches served by keyword ranking only). Repeated queries reuse a cached
vector; set `EMARKET_QUERY_CACHE_SIZE=0` to disable the cache.

After changing an API contract, update and verify the
[public OpenAPI specification](docs/e-market/openapi.yaml) and the
[internal search specification](docs/e-market/openapi-search.yaml):

```sh
uv run --locked python -m scripts.export_openapi
uv run --locked python -m scripts.export_openapi --check
```

## Run everything in Docker

The `app` Compose profile runs the API, search service, relay, three workers, and an nginx storefront
from two images (`Dockerfile`, `frontend/Dockerfile`). Plain `docker compose up` still starts only
PostgreSQL and RabbitMQ.

```sh
docker compose --profile app up -d --build --wait
docker compose --profile app exec api /opt/venv/bin/python -m scripts.reset_demo --yes   # first run only
```

Open `http://127.0.0.1:8080` (Swagger UI at `/docs`). Only nginx publishes a port; set
`EMARKET_WEB_PORT` to change it. Models are cached in the `models` volume, and containers log JSON.

## Operations

The [operations guide](docs/course/11-Operations.md) covers the circuit breaker, rate limits, HTTP
caching, alerts, metrics, dead-letter replay, graceful shutdown, and backups.

| Variable | Default | Purpose |
|---|---|---|
| `EMARKET_SEARCH_RATE_LIMIT`, `EMARKET_PREVIEW_RATE_LIMIT`, `EMARKET_CHECKOUT_RATE_LIMIT` | 120, 300, 30 | Requests per minute per client address |
| `EMARKET_SEARCH_BREAKER_FAILURES`, `EMARKET_SEARCH_BREAKER_RESET_SECONDS` | 5, 30 | Open the search circuit after this many failures, for this long |
| `EMARKET_LOG_FORMAT` | `text` | `json` writes one JSON object per log line |
| `EMARKET_METRICS_TOKEN` | unset | Enables `GET /api/v1/metrics` (Prometheus) for this bearer token |

```sh
uv run --locked --env-file .env python -m scripts.replay_dead_letters --queue search --dry-run
scripts/backup_database.sh                       # backups/emarket-<UTC time>.dump, keeps 7
scripts/restore_database.sh backups/<file>.dump  # asks for the database name first
```

The admin console's **System status** page lists dependency health, queue and dead-letter depths,
circuit state, and alerts.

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

- `frontend/src/` contains buyer (`buyer/`), seller (`seller/`), and admin (`admin/`) screens and the API clients (`api/`).
- `backend/app/` exposes the public FastAPI interface, the error contract, rate limiting, and observability middleware.
- `backend/commerce/` owns accounts, catalog (v1 and v2), cart, orders, sellers, reviews, admin, and the audit log.
- `backend/discovery/` contains the search, homepage, similar-product, and shopping assistant modules.
- `backend/messaging/` is where event definitions and the outbox relay belong.
- `database/migrations/` contains schema migrations, and `database/seeds/` contains the catalog SQL seed.
- `scripts/` holds operator commands: demo reset, demo accounts, staff accounts, index rebuilds, evaluation.
- `perf/` holds the Locust load test, and `docs/postman/` the Postman collection and environment.
- `tests/` is for repository tests, and `docs/` holds system requirements, database designs, and course deliverables.
