# Changelog

API versions follow the URI major (`/api/v1`, `/api/v2`); the OpenAPI document version follows SemVer.
See the [lifecycle plan](docs/course/08-API-Lifecycle.md) for the compatibility rules.

## Unreleased

### Changed
- **Search** now runs on Qdrant (BM25 sparse + MiniLM dense, fused with reciprocal rank fusion), and a
  cross-encoder (`cross-encoder/ms-marco-MiniLM-L6-v2`) reranks the top 50 results; it falls back to the hybrid
  order after 1 s or when unavailable (`EMARKET_RERANK=0` disables it). On the 36-query demo-catalog fixture
  NDCG@10 rose from 0.802 to 0.852 and precision@5 from 0.617 to 0.706
  (see `docs/e-market/search-evaluation.md`). The search service metrics add `reranked` and `rerank_fallbacks`.
- **Shopping assistant** plans with `openai/gpt-oss-120b`, then composes grounded replies from catalog data;
  new `chat` and `answer` actions, per-piece `note` on outfit pieces.
- **Checkout** supports COD and VNPay sandbox receipts, order cases, notifications and seller onboarding.

## 1.4.0 – 2026-12-10

### Added
- **Circuit breaker** around the search service: after 5 consecutive failures, search calls fail fast with
  `503` and `Retry-After` for 30 s, then one trial call decides whether to close it.
- **HTTP caching** for public reads: weak `ETag` and `304 Not Modified` on products (v1, v2), product
  reviews, and categories; `Cache-Control: public, no-cache` (products, reviews) and `public, max-age=60`
  (categories) replace `no-store` there. Private and personalized responses stay `no-store`.
- Rate limits with `429` and `Retry-After` on `GET /api/v1/search` (120/min), `GET /api/v1/search/previews`
  (300/min), and `POST /api/v1/checkouts` (30/min), configurable by environment variable.
- Admin system status: `dependencies` (search service, RabbitMQ), `queues` (work and dead-letter depths),
  `circuits`, and computed `alerts`; shown in the admin console.
- `GET /api/v1/metrics` in Prometheus format, off unless `EMARKET_METRICS_TOKEN` is set.
- JSON logs (`EMARKET_LOG_FORMAT=json`); SIGTERM stops the relay and workers cleanly.
- `scripts.replay_dead_letters`, `scripts/backup_database.sh`, `scripts/restore_database.sh`.
- Dockerfiles for the backend and the storefront, and a Compose `app` profile that runs the whole stack.

### Fixed
- The API's access log (with `request_id`) was never printed under uvicorn because no log handler was set up.

## 1.3.0 – 2026-12-08

### Added
- **Seller center** (`/api/v1/users/me/shops`, `/api/v1/shops/{shop_id}/…`): shop orders with status filter
  and cursor paging, `dispatch` and `deliver` custom methods, listing create/read/update/withdraw with
  `ETag`/`If-Match` (412 on a stale version) and JSON Merge Patch.
- **Reviews and reports**: verified reviews after delivery, edit/remove, public reviews with rating summary,
  review and listing reports.
- **Admin console** (`/api/v1/admin/…`): categories (create, rename, move with cycle check), staff accounts,
  shops and memberships, review/listing moderation, lift moderation, system status with outbox backlog and
  per-route metrics.
- **Shopping assistant** `POST /api/v1/assistant/replies` (rule interpreter; optional Claude interpreter).
- **Catalog v2** `GET /api/v2/products`, `GET /api/v2/products/{id}`: `price {amount, currency}`,
  `availability`, `rating`, opaque cursor, `fields` mask.
- `rating_average`/`rating_count` on `GET /api/v1/products/{id}`; `min_rating` search filter.
- `GET /api/v1/health/ready` (database check), `X-Request-ID`, security headers, rate limits on reports and the
  assistant, `code` in business error responses, audit log.
- Seller and admin roles can sign in, refresh, and change passwords; `role` in the user profile.
- Search service: query-vector cache and `GET /internal/v1/metrics`.
- Migration `011_marketplace_operations.sql`; scripts `reset_demo`, `seed_demo_accounts`, `create_staff_account`.
- Postman collection, Locust load test, GitHub Actions CI.

### Deprecated
- `GET /api/v1/products` and `GET /api/v1/products/{product_id}` – deprecated 2026-12-15, sunset
  2027-06-30. Use `/api/v2/products`. Responses carry `Deprecation`, `Sunset`, and `Link` headers.

### Changed
- OpenAPI security scheme names are `AccessToken` and `RefreshCookie` (previously buyer-specific).

## Before 1.3.0

Buyer accounts, catalog, hybrid search, cart, idempotent checkout, orders and cancellation, Popular,
Recommended, personalized search hint, and similar products (pull requests #1–#18). The OpenAPI document
was not versioned separately.
