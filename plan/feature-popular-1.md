---
goal: 'Implement the public Popular page and its ranking pipeline'
version: '1.0'
date_created: '2026-12-08'
last_updated: '2026-12-08'
owner: 'E-Market'
status: 'Completed'
tags: ['feature', 'popular', 'discovery', 'homepage']
---

# Introduction

This plan covers the Popular page on `feat/popular`, the first delivery under **Phase 4, TASK-007**. It also covers the Popular ranking checks in roadmap TASK-008. Guests and signed-in shoppers can browse all eligible products. The homepage worker records activity in PostgreSQL, and a five-minute refresh publishes the ranking that the Popular API reads. The published ranking can serve Trending when that section is implemented. Recommended, the personalized search hint, similar products, and the shopping assistant have their own work. [System roadmap](feature-system-1.md) · [Discovery decisions](../docs/e-market/features.md)

![Status: Completed](https://img.shields.io/badge/status-Completed-green)

## 1. Requirements & Constraints

- **REQ-001**: Each UTC day's score is `unique_viewers + 3 × unique_cart_adders + 10 × valid_paid_orders`. Sum today and the preceding 29 UTC dates using `0.5^(days_ago / 7)`. A signed-in buyer or guest session contributes at most one view per product per UTC day. A signed-in buyer contributes at most one add per product per UTC day. A valid paid shop order contributes once for each distinct product it contains, regardless of quantity, on its UTC payment date.
- **REQ-002**: Publish one shared ranking per five-minute UTC interval. Keep serving the last completed ranking during failed refreshes. Run refreshes during quiet periods so scores age as UTC dates advance. On an initial install without a completed refresh, serve the eligible catalog in its default order.
- **REQ-003**: Sort positive scores descending, with numeric product ID ascending for ties. Follow them with every eligible zero-score and unscored product in ascending numeric ID order. Check active status, positive stock, and the current unit price on each read. If no eligible product has a positive score, the entire eligible catalog follows its default order. Make it traversable across pages.
- **REQ-004**: Count a shop order when its current committed status is `paid`, `shipping`, or `completed` and it has a payment timestamp. Reconcile both order events against the database. Cancellation removes only that shop order's purchase contributions from daily counts and from the next published ranking. Duplicate or reordered paid and cancelled events produce the same result.
- **SEC-001**: The Popular API is public. Validate the configured storefront origin on view writes, derive shopper identity from an authenticated bearer when supplied, and use a server-issued identifier for guest views. Bound view ingestion by source address and guest session. Keep guest and buyer identifiers out of public product responses and application logs.
- **CON-001**: Use FastAPI, SQLAlchemy ORM, PostgreSQL, RabbitMQ and the existing outbox, and React. Popular serves current catalog data with its own published ranking and has no runtime dependency on the search service or embedding models. Update versioned OpenAPI contracts alongside the endpoints.

### View ingestion and activity projection

On a successful product-detail render, React sends one `POST /api/v1/products/{product_id}/views` for that page visit after account state resolves. Catalog cards, previews, and product API reads leave view counts unchanged. The API returns `204` after storing the event. It accepts no identity fields or client timestamp. Require a valid buyer JWT and active session if Authorization is present. A rejected buyer credential returns `401` or `403` and creates no guest event. The storefront suppresses view collection if account state could not be resolved.

For guests, issue a random UUID in an `HttpOnly`, `SameSite=Lax`, 30-day `emarket_guest` cookie scoped to `/api/v1/products`. Use the existing secure-cookie setting. Sign it with the existing local signing secret and a guest-view-specific salt. A missing, expired, or invalid cookie starts a new server-generated session. Before minting a cookie or inserting an outbox row, enforce an in-process guest rate limit of 60 requests per source address per minute and 30 per existing guest session per minute. Use the trusted client address from the existing proxy configuration, bound the limiter's storage, and return `429` with `Retry-After` when limited. Separate guests and buyer IDs when deduplicating activity.

Check that the viewed product exists and is active, returning `404` otherwise. An active sold-out product can accrue views and only appears in Popular once it has positive stock. Append one schema-version-1 `product.viewed` event with integer `product_id` and exactly one of integer `shopper_id` or UUID-string `guest_session_id`. Use the outbox occurrence time to find its UTC day. The React request is best effort. Failure to record a view leaves the product detail usable.

Reuse the existing `cart.item_added`, `order.paid`, and `order.cancelled` contracts. Cart events use the envelope's UTC occurrence date. Order events identify the shop order, which joins through its checkout to `payments.paid_at` and through its saved order items to product IDs. The homepage consumer inserts `processed_events(consumer='homepage.events', event_id)` and applies the event in the same transaction. Acknowledge only after commit. For distinct view or add events from the same actor on the same UTC day, use a unique database key to increment the appropriate daily count once. Keep the source activity row per accepted event so repeated delivery can be distinguished from repeated activity.

For either order event, lock the source `shop_orders` row with `FOR NO KEY UPDATE` before reading status, payment date, and saved items. Compute the desired set of `(shop_order_id, product_id, paid_utc_day)` contributions. Insert missing contributions, delete outdated ones, and apply only the corresponding increments and decrements to daily counts. Aggregate deltas by `(product_id, utc_day)` and apply them in key order. A cancelled order has an empty desired set. The lock serializes distinct events for the same order as well as cancellation and later dispatch transitions. The eligibility and price read uses the live catalog, so listing and category events on the existing homepage queue can be validated and acknowledged without changing popularity counts.

### Proposed PostgreSQL storage and scheduled publication

Add `database/migrations/008_popularity.sql` and ORM mappings under `backend/discovery/homepage/models.py`. Extend the full-system ERD with the technical uniqueness and publication tables while keeping commerce tables intact.

| Table | Key and purpose |
| --- | --- |
| `product_activity` | Store `event_id` unique, `product_id`, `action`, `occurred_at`, and exactly one actor field. A cart addition requires `shopper_id`. Reuse the full ERD's product activity model. |
| `daily_product_activity_actors` | Unique `(product_id, utc_day, action, actor_kind, actor_key)` claim for the daily count. `actor_key` is the canonical buyer ID string or server-issued guest UUID string. |
| `daily_product_popularity` | Primary key `(product_id, utc_day)`, date-first index for the refresh window, and nonnegative `unique_viewers`, `unique_cart_adders`, and `valid_paid_orders` counters. |
| `order_product_contributions` | Primary key `(shop_order_id, product_id)` and `paid_utc_day`, with foreign keys to shop orders and products. Tracks which payments have already affected the counters. |
| `product_popularity_rankings` | Bigint generation ID and unique `scheduled_for` UTC timestamp aligned to a five-minute boundary. One committed header identifies a completed refresh, including an empty one. |
| `product_popularity_ranks` | Primary key `(ranking_id, product_id)`, unique `(ranking_id, position)`, and a positive `numeric(32,12)` score. Store positive scores and their positions. Use a cascading foreign key from the ranking generation to its rows. |

Run the refresh loop in the homepage worker separately from RabbitMQ consumption. Check for the current five-minute UTC interval at startup and each boundary. Claim one generation per interval using the unique timestamp. Use the interval timestamp's UTC date to bound the 30-day window. Compute the sum from a single committed read of the daily counts with SQLAlchemy expressions, round to 12 decimal places, sort by score descending and product ID ascending, and save the positions. Commit the generation and its rows together. A failed generation rolls back and retries after a bounded delay until the next interval takes over. Keep the latest generation and retain previous generations for one hour from their scheduled time so in-progress pagination can continue. Snapshot cleanup removes only old ranking generations. Record the generation time, row count, duration, and refresh failures in logs.

Enable `homepage.events` when the homepage worker starts and add `homepage.events.dead` using the existing RabbitMQ topology helper. Keep the existing relay, which will route pending activity once the binding is available. Reuse the search worker's confirmed retry behavior with the queue and event handler passed in. Try five times with delays of one, two, four, and eight seconds, then send malformed or repeatedly failing events to the homepage dead-letter queue. An uncertain handoff leaves the original message unacknowledged. Log queue depth and failures independently from the ranking scheduler.

### Popular API and storefront

| Operation | Contract |
| --- | --- |
| `GET /api/v1/popular` | Public `200` with `{items, next_cursor, ranking_at}`. `items` reuses `ProductSummary`. `ranking_at` is the published generation's UTC timestamp, or null for the startup catalog fallback. Accept `limit` from `1` to `50`, default `24`, and an optional opaque continuation cursor. Return at most `limit` items and null as the final cursor. Invalid input returns `422`. An expired generation returns `409` with `code: ranking_expired` so the client can restart. A temporarily unavailable database returns `503`. Use `Cache-Control: no-store` for fresh catalog data. |
| `POST /api/v1/products/{product_id}/views` | `204` with an empty response. Use the catalog's positive bigint product ID validation. Document optional bearer auth, the guest cookie, and responses `401`, `403`, `404`, `422`, `429`, and `503`. |

Reuse `product_summary_query` and `product_summary` and require `Inventory.quantity > 0`. Join live catalog rows to the chosen generation's positive ranks, sort by rank position followed by numeric product ID, and put unranked rows last. Use one catalog query per page with `limit + 1`. Hold a shared row lock on the selected generation through that query so cleanup cannot remove ranks mid-read. Encode the generation ID or the startup catalog marker and the last position (null for an unranked product) and product ID in a bounded, validated base64url cursor. Continue a paginated visit under its original ranking generation even when a refresh publishes. Live eligibility still applies, so newly ineligible products disappear from further results. With no generation, a catalog cursor continues in product ID order until the shopper starts again at the first page. A malformed cursor returns `422`. Refreshing the first page without a cursor uses the latest completed generation.

Add `/popular` and a **Popular** link visible to guests and signed-in shoppers. Reuse the catalog product cards and VND formatting. Show loading and retryable error states. When the ranking has no activity, render the eligible catalog through the same response and paging path. Show an empty state only when the API has no eligible products to return on the first page. Use linkable cursor pagination, and offer **Back to newest ranking** when a cursor has expired. Page loads fetch the current results. Keep the displayed page in place while the server publishes a refresh.

## 2. Implementation Steps

### Implementation Phase 1

- **GOAL-001**: Views, adds, paid orders, and cancellations produce durable, replay-safe daily counts.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-001 | Add migration 008, register it in `compose.yaml`, map the tables in `backend/discovery/homepage/models.py`, and align `docs/e-market/ERD.dbml`. Keep the existing consumer-scoped `processed_events` table. | ✅ | 2026-12-08 |
| TASK-002 | After TASK-001, add `apply_homepage_event` and `reconcile_order_contributions` in `backend/discovery/homepage/events.py`. Wire the homepage consumer in `worker.py`, and share confirmed retry handling through `backend/messaging/consumer.py` with the existing search worker. Update `backend/messaging/rabbitmq.py` and run TEST-001 through TEST-003. | ✅ | 2026-12-08 |
| TASK-003 | After TASK-001, add `record_product_view` and guest-cookie and rate-limit helpers in `backend/discovery/homepage/activity.py`. Add the view route in `backend/discovery/homepage/routes.py`, register it in `backend/app/main.py`, and wire the visit in `frontend/src/buyer/ProductDetail.tsx` through the buyer session state and `frontend/src/api/popular.ts`. Use the buyer's existing bearer without rotating the refresh cookie for a product view. Run TEST-004. | ✅ | 2026-12-08 |

### Implementation Phase 2

- **GOAL-002**: The worker publishes complete rankings every five minutes and the public API serves paginated eligible products against them.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-004 | After TASK-001 and TASK-002, add `publish_ranking` and `maintain_rankings` in `backend/discovery/homepage/ranking.py`. Wire the independent schedule in `worker.py` and verify the clock, atomic publication, cleanup, and fallback with TEST-005. | ✅ | 2026-12-08 |
| TASK-005 | After TASK-004, add `list_popular_products` in `backend/discovery/homepage/queries.py` and the cursor and response schemas in `schemas.py`. Add the public read route, export `docs/e-market/openapi.yaml` with both contracts, and run TEST-006. | ✅ | 2026-12-08 |

### Implementation Phase 3

- **GOAL-003**: Guests and signed-in shoppers can browse Popular through the normal storefront, and the end-to-end pipeline is verified.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-006 | After TASK-003 and TASK-005, finish `fetchPopularProducts` in `frontend/src/api/popular.ts`, build `frontend/src/buyer/PopularPage.tsx`, and add routing and navigation in `frontend/src/main.tsx`. Reuse the product cards and existing layout styles. Run TEST-007. | ✅ | 2026-12-08 |
| TASK-007 | After TASK-006, document migration, guest cookie settings, homepage worker startup, refresh checks, and test commands in `README.md`. Run TEST-008 and record the outcomes in this plan. Record completion of the Popular slice without advancing the other Phase 4 features. | ✅ | 2026-12-08 |

## 3. Alternatives

- **ALT-001**: Computing scores for every request would reflect the most recent committed counters. Use the scheduled ranking so reads share a coherent order between refreshes and repeated requests reuse the aggregation.
- **ALT-002**: Updating ranks on every event would reduce the time before an interaction changes placement. Publish on the agreed five-minute schedule so ordinary browsing is less affected by individual events and scores age during quiet periods.
- **ALT-003**: A latest-only snapshot and catalog-style offset would have less continuation state. Retain a short history of generations so a new ranking cannot move products between pages during a browse session.

## 4. Dependencies

- **DEP-001**: Migrations 001 through 007 provide the seeded catalog, buyer identities, checkout records, and transactional outbox. The current catalog exposes reusable public product summaries. Checkout and buyer cancellation already emit the required order events.
- **DEP-002**: The existing RabbitMQ exchange, relay, retry publishing, and processed-event identity support `homepage.events`. The current browser code supplies buyer session state and uses the same-origin API proxy.
- **DEP-003**: Trending can use the published Popular ranking when its UI is scheduled. The Popular work uses the storefront and PostgreSQL data directly.

## 5. Files

- **FILE-001**: `database/migrations/008_popularity.sql`, `compose.yaml`, `docs/e-market/ERD.dbml`, and `backend/discovery/homepage/models.py` define durable activity, daily counts, contributions, and ranking generations.
- **FILE-002**: `backend/discovery/homepage/{activity,events,ranking,queries,routes,schemas,worker}.py`, `backend/messaging/{consumer,rabbitmq}.py`, `backend/discovery/search/worker.py`, and `backend/app/main.py` provide ingestion, event processing, publication, and serving.
- **FILE-003**: `frontend/src/api/{accounts,popular}.ts`, `frontend/src/buyer/{PopularPage,ProductDetail}.tsx`, and `frontend/src/main.tsx` connect Popular and product-view collection to the storefront.
- **FILE-004**: `tests/{test_popularity_events,test_popular_api}.py`, `docs/e-market/openapi.yaml`, and `README.md` cover test cases, the API contract, and local operation.

## 6. Testing

- **TEST-001**: Apply migration 008 to existing data and a freshly migrated, seeded database. Verify activity actor constraints and the unique per-day claim, positive rank scores, and unique ranking positions. Deliver duplicate envelopes and separate views or adds from the same actor and verify one daily increment. Exercise guest and buyer actors distinctly and count an activity again on the next UTC date.
- **TEST-002**: Process multi-product paid orders, including quantities greater than one and a second shop order. Verify payment-day attribution and shipping and completed eligibility. Deliver paid then cancelled, cancelled then paid, and duplicate events. Verify identical final counts, no contribution from the cancelled order, and intact counts for unrelated orders, views, and cart additions. Race reconciliation against cancellation and verify that the final published ranking agrees with committed order state after both events process.
- **TEST-003**: Force a crash after committing an event and before acknowledgment, then redeliver. Verify one effect. Stop the broker while commerce commits, resume processing, and verify outbox recovery. Confirm retry and dead-letter delivery on the homepage queue, with the search worker's existing event tests passing.
- **TEST-004**: Exercise the view endpoint as a guest and buyer. Verify same-cookie reuse, fresh server issuance for invalid cookies, expired or wrong-role bearer rejection, origin enforcement, both rate limits, unknown products, sold-out active products, and an unavailable database. Verify that source activity payloads contain exactly one actor and the backend occurrence time, and that a failed view write leaves catalog reads usable.
- **TEST-005**: Freeze the UTC clock and check 36 points today, 18 on day 7, inclusion of day 29, and exclusion at day 30. Verify activity committed during an interval changes placement on the next publication. Exercise an interval without new events, two schedulers for one interval, a failed refresh that preserves the last generation, and expiry of an old continuation generation.
- **TEST-006**: Read Popular with all products unscored and then with mixed scores, ties, repricing, withdrawal, and zero or missing stock. Walk all pages, publish a new generation during the walk, and check the pinned order. Verify first-page refresh, malformed or expired cursors, public access, and the same live eligibility for scored and unscored products. Measure representative reads and refresh duration against the 3,000-product seed and record the results.
- **TEST-007**: In an isolated browser, open Popular as a guest and a buyer, browse to a later page, open a product, and verify that a detail visit emits a view while preview links and catalog card display emit none until the detail opens. Verify catalog fallback, repricing or stock changes on refresh, and that a failed view write leaves product detail usable.
- **TEST-008**: Run the complete backend regression suite with isolated PostgreSQL and RabbitMQ, run `npm.cmd --prefix frontend run build` and `docker compose config --quiet`, and run `uv run --locked python -m scripts.export_openapi --check` with database and broker endpoints unreachable. Verify both new routes appear in the public specification.

### Verification on 2026-12-08

- Applied migration 008 to the existing local development and test databases. The isolated schemas and browser database also applied migrations 001 through 008 from scratch.
- Passed all 93 backend tests against PostgreSQL and RabbitMQ, including 11 Popular cases covering view identity, daily uniqueness, paid and cancelled order reconciliation, retries, dead-letter handling, rounding, publication races, and pinned pagination.
- Passed the production frontend build and the isolated browser test for guest and buyer views, catalog fallback, page navigation, published reranking, live price changes, and a failed view request.
- In the disposable 3,000-product database with 90,000 synthetic daily-count rows, generation publication took 513.4 ms and the median of 20 database page reads was 11.9 ms. Publication timing covers the generation write before commit. Page timings exclude HTTP and browser work.
- Verified both OpenAPI exports with database and broker endpoints unreachable and validated Compose configuration.

## 7. Risks & Assumptions

- **RISK-001**: A busy refresh interval can delay visible activity. Record ranking age and failures, keep the last committed generation, and evaluate product sellability and price directly from the catalog on every read.
- **RISK-002**: Guests can rotate sessions to produce extra views. Server-signed cookies, daily uniqueness, and bounded rate limits reduce the effect. Existing discovery requirements accept that exposure itself can affect popularity.
- **ASSUMPTION-001**: The local seed supplies catalog data. Popular begins learning from captured views and existing pending commerce events. Products with no captured activity remain browsable.
- **ASSUMPTION-002**: Use 24 products per page by default and retain prior ranking generations for one hour. The five-minute publishing schedule applies to Popular and its shared ranking. Personalized Recommended refresh behavior belongs to its own plan.

## 8. Related Specifications / Further Reading

- [System roadmap](feature-system-1.md)
- [Discovery decisions](../docs/e-market/features.md)
- [Marketplace requirements](../docs/e-market/Requirements.md)
- [Marketplace specifications](../docs/e-market/Specifications.md)
- [RabbitMQ event contract](../docs/e-market/Rabbit.md)
- [Full-system ERD](../docs/e-market/ERD.dbml)
