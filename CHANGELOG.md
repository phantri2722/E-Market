# Changelog

API versions follow the URI major (`/api/v1`, `/api/v2`); the OpenAPI document version follows SemVer.
See the [lifecycle plan](docs/course/08-API-Lifecycle.md) for the compatibility rules.

## Unreleased

### Changed
- Search ranking moves accessories of the searched product below the product itself (for example laptop
  stands, sleeves, and screens for `laptop`, sharpeners for `pencil`). Queries that name an accessory are
  unchanged. Configure with `EMARKET_SEARCH_ACCESSORY_PENALTY` (default 0.5, 1 disables).
- Search corrects misspelled query words that appear nowhere in the catalog to the closest word used in
  product titles (`aptop` → `laptop`, `sneekers` → `sneakers`). Typing suggestions are unchanged. Set
  `EMARKET_SEARCH_SPELLING=0` to disable.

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
