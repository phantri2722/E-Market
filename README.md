# E-Market
A multi-shop marketplace built with React, FastAPI, PostgreSQL, and RabbitMQ.

Buyers browse, search, chat with a shopping assistant, check out across shops, and review delivered
items. Sellers manage listings and fulfill orders in the seller center. Admins manage categories,
staff, shops, and moderation in the admin console.

## Run E-Market locally

Run the commands below in PowerShell from the repository root. Start Docker Desktop first. You need Python 3.12 or newer, `uv`, and Node.js 22.12 or newer.

### 1. Start PostgreSQL and RabbitMQ

```powershell
docker compose up -d --wait postgres rabbitmq qdrant
```

For a first run, complete the setup in step 2. If you already have a populated database, skip to step 3 after applying any [missing migrations](#upgrade-an-existing-database).

### 2. Set up a fresh checkout once

```powershell
uv sync --locked
npm.cmd --prefix frontend ci
if (-not (Test-Path -LiteralPath .env)) { Copy-Item -LiteralPath .env.example -Destination .env }
uv run --locked python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Paste the generated value into `EMARKET_JWT_SIGNING_KEY` in the root `.env` and keep that value across restarts. Set `GROQ_API_KEY` in the same file to enable the shopping assistant. Save `.env` as **UTF-8 without BOM** so `uv --env-file .env` can read it. The template already points to the local Compose database and broker.

On a fresh Compose volume, PostgreSQL applies the schema automatically. Load the demo catalog, create the demo accounts, and prepare hybrid search:

```powershell
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /seeds/demo_product_catalog.sql
uv run --locked --env-file .env python -m scripts.seed_demo_accounts
uv run --locked --env-file .env python -m scripts.rebuild_search_index --embeddings
```

The first index build downloads MiniLM and generates product and category vectors. The demo account script sets the passwords of the demo accounts, so run it when you want to create or refresh those logins.

### 3. Start the application

Run each row in a **separate PowerShell terminal**, from the repository root. Leave the terminals open while you use the app.

| Terminal | Service | Command |
| --- | --- | --- |
| 1 | Public API | `uv run --locked --env-file .env uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --forwarded-allow-ips 127.0.0.1 --no-access-log` |
| 2 | Internal search API | `uv run --locked --env-file .env uvicorn backend.discovery.search.main:app --host 127.0.0.1 --port 8001 --no-access-log` |
| 3 | Storefront | `npm.cmd --prefix frontend run dev` |
| 4 | Outbox relay | `uv run --locked --env-file .env python -m backend.messaging.relay` |
| 5 | Search worker | `uv run --locked --env-file .env python -m backend.discovery.search.worker` |
| 6 | Homepage worker | `uv run --locked --env-file .env python -m backend.discovery.homepage.worker` |

The first three processes serve the Assistant. Run all six to process catalog and activity events for the full local app. For VNPay sandbox stock reservations, also run the [payment expiry worker](#local-catalog-database).

### 4. Open the storefront and try the assistant

Open the [storefront](http://127.0.0.1:5173) or go directly to the [shopping assistant](http://127.0.0.1:5173/assistant). Sign in with your buyer account or use the seeded demo login `buyer@example.com` / `emarket-demo-2026`. If you set `EMARKET_DEMO_PASSWORD` before seeding, use that password. Start a new chat and ask **?Find me a shirt under VND 200,000.?**

| Local page | Address |
| --- | --- |
| Public API docs | [127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) |
| Public API health | [127.0.0.1:8000/api/v1/health](http://127.0.0.1:8000/api/v1/health) |
| Internal search health | [127.0.0.1:8001/internal/v1/health](http://127.0.0.1:8001/internal/v1/health) |
| RabbitMQ management | [127.0.0.1:15672](http://127.0.0.1:15672) |

The seeded admin account is `admin@example.com`. Seeded seller accounts follow `demo.catalog.<shop-slug>@example.invalid`, such as `demo.catalog.dien-tu@example.invalid`. They use the same local demo password.

### Stop or restart

Press `Ctrl+C` in each application terminal. Stop the containers from the repository root:

```powershell
docker compose stop postgres rabbitmq
```

This keeps the database volume, including accounts, catalog data, orders, and assistant chats. On your next run, start the containers and application terminals again. Repeat dependency installation after relevant lockfiles change, and apply any new migrations before starting the APIs.

### If startup or assistant search fails

- If `uv` reports an environment-file error at position 0, reopen `.env` in your editor and save it as UTF-8 without BOM. Restart the public API after changing the Groq key or signing key.
- If Docker starts successfully but a catalog query reports a missing table or column, check [the migration steps for existing databases](#upgrade-an-existing-database).
- If the search health endpoint returns 200 but ranking returns 503, check the internal search logs. If the search index is missing, run `uv run --locked --env-file .env python -m scripts.rebuild_search_index --embeddings` and restart the internal search API.
- If sign-in fails on cross-origin checks, use `http://127.0.0.1:5173` exactly. For custom ports, align `EMARKET_APP_ORIGIN` with the storefront URL, `EMARKET_API_PROXY_TARGET` with the public API, and `SEARCH_SERVICE_URL` with internal search.
- If Groq reports a quota limit, retry the saved message after the limit clears.

## Documentation

| Document | Purpose |
| --- | --- |
| [API quickstart and integration guide](docs/course/04-API-Guide.md) | Authentication, conventions, examples, and integration workflow |
| [OpenAPI 1.4.0](docs/e-market/openapi.yaml) | API contract |
| [Postman collection](docs/postman/E-Market.postman_collection.json) | End-to-end flow and security checks with Newman |
| [Course deliverables](docs/course/README.md) | Brief, architecture, patterns, tests, performance, security, lifecycle, and final report |
| [Changelog](CHANGELOG.md) | Release history and deprecations |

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
**Cart**. Enter a delivery name, phone number, and address. COD is selected by
default. Review each shop's item subtotal, shipping fee, and amount due.
Select **Cash on delivery (COD)** to create one `placed` order with a
`pending_collection` amount per shop, or **VNPay sandbox** to pay in the test gateway.
New checkout requests require `payment_method` (`cod` or `vnpay`), `delivery`, and
`shipping_fees`. If a price or shipping fee changes, review
the updated amount before confirming again. If a response is lost, return to
checkout in the same tab and select **Retry confirmation**. Delivery details
remain on the receipt even if the buyer changes their account name later.

Use the seeded test database and isolated RabbitMQ virtual host described below.

```powershell
uv run --locked python -m pytest tests/test_buyer_checkout.py
uv run --locked python -m pytest tests/test_cod_checkout.py
uv run --locked python -m scripts.export_openapi --check
```

## Buyer orders

After checkout, choose a shop order from the receipt or open **My orders**.
The detail shows the recorded status, purchased items and VNPay allocation or COD
amount due. A buyer may cancel a `placed` or `confirmed` COD order, or a `paid`
VNPay order, before dispatch. Cancellation restores stock and voids the COD
amount or queues a VNPay refund. All other shop orders from the same checkout retain their states. Select **Refresh
order** to check the outcome if the connection drops during cancellation. For a
shipped COD order, the detail shows the delivery address and dispatch time.
**Confirm receipt** stays disabled until the seller records COD collection for that shop order.
The page checks for payment updates every five seconds while visible. The buyer can
still report a missing delivery. An open delivery issue requires admin review.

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
**Orders** lists shop orders by status. For COD, open a `placed` order to view the
delivery address. Select **Confirm COD order**, then **Mark as dispatched**.
This records the dispatch time and notifies the buyer once, even on retry.
After the buyer pays, select **Record COD collected**. The system creates a reference
from the shop order ID.
The order remains in `shipping` until the buyer selects **Confirm receipt** in **My orders**
or an admin resolves a delivery dispute.
For a VNPay order, wait for `paid`, then select **Mark as dispatched**.
The buyer confirms receipt to move the order from `shipping` to `delivered`.
The buyer can report a missing delivery or request a return within seven days
of confirming receipt. Once an approved return reaches the shop, the system
queues a VNPay sandbox refund for admin review.
**Listings** creates, edits, and withdraws
products. Edits send the listing's `ETag` in `If-Match`; if someone else changed it meanwhile the page
reloads the latest version instead of overwriting it. A listing withdrawn by an admin stays locked until
an admin lifts the moderation hold. Listing changes reach search and discovery through the outbox.

```powershell
uv run --locked python -m pytest tests/test_seller_center.py
uv run --locked python -m pytest tests/test_cod_seller_fulfillment.py
uv run --locked python -m pytest tests/test_cod_receipt_collection.py
```

## Reviews and moderation

When a prepaid order reaches `completed`, the buyer opens the order and rates each item
(1–5 stars, optional text), and can edit or remove the review later. For COD, reviews become available
after the buyer confirms receipt. Product pages show the average, the star distribution,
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

Sign in as a buyer and open `/assistant`. Start a chat and ask for one type of product, such as
`Find me a shirt under VND 200,000`, or describe a need such as `a gift for my mom who likes cooking`.
The assistant replies in English, also to Vietnamese messages. It shows up to five active, in-stock
listings within the per-item budget, using the same hybrid ranking as the search page, with a short note
on why each one fits. Follow up naturally: refine (`something lighter?`), change the budget
(`under 500k`), or ask about the listings shown (`compare the first two`, `which is best for flat feet?`).
When needed, it asks a clarifying question.

Each message uses two LLM calls. A planner turns the chat into a structured intent (search, outfit,
swap, question about shown listings, or small talk). After E-Market looks up the catalog, a writer
composes the reply from the real listing text: name, brand, price, stock and description. The writer
may drop listings that are clearly off-topic, and outfit pieces that clash with the occasion, which
are then reported as missing. It never adds products, so prices, stock and links always come from the
catalog. If the writer is unavailable, search and outfit replies fall back to fixed wording.

For the outfit demo, try `Plan a casual beach outfit for walking and dinner in hot weather under VND 1,000,000. I already own a straw hat.`
The assistant uses the occasion, preferences, and pieces you already own to prioritize purchases. It shows up to two outfits with up to three purchased pieces each and an item subtotal within the shared budget. Ask to swap a piece, such as `Replace the sandals in outfit A with a cheaper pair`, or review an outfit to refresh price and stock. The outfit subtotal excludes shipping. Add the pieces you want to the cart and use the normal checkout.

Conversations and the suggestions shown are saved to the buyer's account. Reopen a chat to continue it
or refine a budget. Open old suggestions in the storefront to see current availability and prices.
Relevant chat text is sent to Groq for interpretation.

Create an API key on the [Groq free plan](https://console.groq.com/docs/rate-limits), set `GROQ_API_KEY`
in the ignored root `.env`, and run the public API with `uv run --locked --env-file .env` as shown
under [Run E-Market locally](#run-e-market-locally). The default model is `openai/gpt-oss-120b`.
`EMARKET_ASSISTANT_MODEL` can select another model that supports strict structured output. On the free
plan both gpt-oss models share an 8,000 tokens-per-minute limit. A message uses about 3,000 to 5,000
tokens, so expect about one or two messages per minute per key.
Keep the key on the backend. The buyer can retry a saved message if Groq reaches its quota or Groq
or search becomes temporarily unavailable.

To enable **Preview on mannequin**, set `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` in the same backend `.env`. Use a token with access to Workers AI for that account. The backend uses FLUX.2 [klein] 4B on demand with the mannequin and catalog photos for a complete outfit. The preview is saved with that outfit, and you can keep using the chat and cart if it is unavailable. Use the original listing photos to inspect the products. [Cloudflare model documentation](https://developers.cloudflare.com/workers-ai/models/flux-2-klein-4b/)

The [API guide](docs/course/04-API-Guide.md#trợ-lý-mua-sắm) shows how to create a session,
send a message, and reopen a chat through the authenticated API.

```powershell
uv run --locked python -m pytest tests/test_shopping_assistant.py tests/test_assistant_outfits.py
```

## API versions

`/api/v2/products` returns a structured price, availability, rating, cursor paging (`after`), and a
`fields` mask. The v1 catalog reads still work but send `Deprecation`, `Sunset` (30 June 2027), and a
`successor-version` link. See the [lifecycle plan](docs/course/08-API-Lifecycle.md).

## Local catalog database

Local Compose uses the `emarket` database on `127.0.0.1:55432` with PostgreSQL user `emarket` and password `emarket_dev`. If you change `EMARKET_DB_PORT`, update `DATABASE_URL` to match. Compose runs the [numbered migrations](database/migrations/) when it initializes a fresh volume.

### Upgrade an existing database

Running `docker compose up` on an existing PostgreSQL volume starts the server with its current schema. Apply only the migrations that are missing, in numerical order. These checks show the markers for the current checkout and assistant migrations. A `false` value means the corresponding migration is missing.

```powershell
@'
SELECT
  to_regclass('public.cod_order_payments') IS NOT NULL AS applied_012,
  to_regclass('public.order_cases') IS NOT NULL AS applied_013,
  to_regclass('public.user_notifications') IS NOT NULL AS applied_014,
  to_regclass('public.vnpay_payment_intents') IS NOT NULL AS applied_015,
  EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = to_regclass('public.checkouts') AND conname = 'checkouts_new_payment_method'
  ) AS applied_016,
  to_regclass('public.assistant_sessions') IS NOT NULL AS applied_017,
  to_regclass('public.assistant_outfit_previews') IS NOT NULL AS applied_018;
'@ | docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f -
```

For example, if only migration 018 is missing:

```powershell
Get-Content -LiteralPath database/migrations/018_assistant_outfits.sql -Encoding UTF8 |
  docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f -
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
[`010_similar_products.sql`](database/migrations/010_similar_products.sql),
[`011_marketplace_operations.sql`](database/migrations/011_marketplace_operations.sql),
[`012_cod_order_foundation.sql`](database/migrations/012_cod_order_foundation.sql),
[`013_order_cases.sql`](database/migrations/013_order_cases.sql),
[`014_user_notifications.sql`](database/migrations/014_user_notifications.sql),
[`015_vnpay_sandbox.sql`](database/migrations/015_vnpay_sandbox.sql),
[`016_retire_simulated_checkout.sql`](database/migrations/016_retire_simulated_checkout.sql), and
[`017_seller_applications.sql`](database/migrations/017_seller_applications.sql)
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
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/012_cod_order_foundation.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/013_order_cases.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/014_user_notifications.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/015_vnpay_sandbox.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/016_retire_simulated_checkout.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket -f /docker-entrypoint-initdb.d/017_seller_applications.sql
```

### VNPay sandbox worker

Migration 017 adds seller applications and notification audiences. A signed-in buyer can
open **My account → Become a seller**, submit a shop application, and track its status.
Admin reviews it under **Admin → Seller applications**. Approval creates the shop and
membership together; the account can then sell and continue buying. See the
[seller registration plan and runbook](docs/course/14-Seller-self-registration-plan.md).

Migration 015 adds VNPay sandbox payment intents and refund records. Run the expiry worker
alongside the API for 30-minute stock reservations:

```powershell
uv run --locked --env-file .env python -m scripts.expire_vnpay_intents
```

See the [VNPay sandbox setup and test guide](docs/course/13-VNPAY-sandbox.md) for
merchant registration, callback URLs, and required `.env` values.

The [demo catalog seed](database/seeds/demo_product_catalog.sql) contains 20,000 Amazon Reviews 2023 products:
12,000 fashion products (`meta_Clothing_Shoes_and_Jewelry`) under Amazon's leaf categories and 8,000 products from
five other metadata files. Prices are USD converted to VND at 25,000. Regenerate it with
`uv run --locked python -m scripts.build_demo_catalog` (it reads random slices over HTTP, not whole files).
The seed is idempotent. `python -m scripts.reset_demo --yes` rebuilds the whole database from it. Tests and CI use
the fixed 3,000-product [test seed](database/seeds/test_product_catalog.sql) instead.

Start Qdrant (`docker compose up -d qdrant`; `QDRANT_URL` in `.env` defaults to `http://127.0.0.1:56333`). Then build the search
projection, precompute product and category-name vectors, and load the Qdrant `products` collection from the database in
the root `.env`:

```powershell
uv run --locked --env-file .env python -m scripts.rebuild_search_index --embeddings
```

The first run with `--embeddings` downloads the pinned MiniLM files into
`.cache/minilm`. Vectors are generated on the local CPU and stored in PostgreSQL.
Set `EMARKET_MODEL_CACHE` to use a different cache and share the same path with
the search process and worker. Later runs reuse vectors whose English text is unchanged.

PostgreSQL stays the source of truth. The search worker mirrors active products into one Qdrant collection
(a MiniLM dense vector plus a BM25 sparse vector per product), and the search service sends each query to
Qdrant, which filters and retrieves the BM25 and dense branches in one batched request and fuses them with
reciprocal rank fusion. A cross-encoder (`cross-encoder/ms-marco-MiniLM-L6-v2`, pinned, ONNX on the CPU) then
rereads the query with the title and category of the top 50 results and reorders them, so a laptop ranks above
laptop stands and a men's shirt above a women's shirt dress. The rebuild with `--embeddings` downloads it into the
same cache. If it is unavailable or takes longer than one second, search keeps the fused order.
`EMARKET_RERANK=0` turns reranking off and `EMARKET_RERANK_MODEL` (`ms-marco`, `mxbai`, `jina`) selects another
evaluated model. Search previews are not reranked.
The public API still rechecks catalog eligibility in PostgreSQL before it returns products.
The search service embeds each query locally. If the model is unavailable, busy, or times out, search still
returns filtered BM25 results. Run the rebuild without `--embeddings` for a keyword-only refresh.
The worker reconciles catalog events, fills missing or changed vectors from the local MiniLM cache, and
syncs changed products to Qdrant within a couple of seconds. For manual database edits, run the rebuild to refresh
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
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/012_cod_order_foundation.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/013_order_cases.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/014_user_notifications.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/015_vnpay_sandbox.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /docker-entrypoint-initdb.d/016_retire_simulated_checkout.sql
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U emarket -d emarket_catalog_test -f /seeds/test_product_catalog.sql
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

Use the 3,000-product test database (`test_product_catalog.sql`) after rebuilding its keyword index and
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
