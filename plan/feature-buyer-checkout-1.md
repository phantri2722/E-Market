---
goal: 'Implement buyer checkout and simulated payment'
version: '1.0'
date_created: '2026-12-08'
last_updated: '2026-12-08'
owner: 'E-Market'
status: 'Completed'
tags: ['feature', 'checkout', 'buyer', 'commerce']
---

# Introduction

![Status: Completed](https://img.shields.io/badge/status-Completed-green)

Buyer checkout continues **Phase 3, TASK-006** after the buyer cart. The buyer reviews the entire cart, confirms once, and receives a receipt with one simulated payment and one paid order per shop. Buyer order history and cancellation follow under TASK-006. Seller fulfillment follows discovery in Phase 5. [System roadmap](feature-system-1.md) · [Buyer use case B06](../docs/e-market/Use_Cases.md)

## 1. Requirements & Constraints

- **REQ-001**: Compare the reviewed product IDs and quantities with the buyer's entire cart. Confirm only when every product is active, every requested quantity is available, and every reviewed unit price equals the current unit price. If the price changes, show the new amounts and require another explicit confirmation.
- **REQ-002**: Commit one checkout, one paid shop order per shop, its order items, one simulated payment, its per-shop allocations, stock deductions, purchased cart-line removal, and one `order.paid` outbox row per shop order in one PostgreSQL transaction. Each order item saves the purchased name, unit price, and quantity. Any failure rolls back the purchase and retains the cart.
- **REQ-003**: Identical retries return the original purchase receipt even if the cart, catalog, or order status has since changed. A successful key is unique per buyer and remains recoverable as long as its checkout exists. Conflicting reuse of a successful key fails.
- **SEC-001**: Use the existing current-buyer JWT dependency. Recheck the session under the buyer lock for confirmation, scope both replay and receipt lookup to the buyer, require the configured storefront origin for writes, and return `Cache-Control: no-store` on all checkout responses.
- **CON-001**: Use FastAPI `/api/v1`, Python SQLAlchemy ORM, PostgreSQL, React, and the existing RabbitMQ outbox and relay. Simulated payment runs locally inside the transaction. The transaction can commit while RabbitMQ is unreachable.
- **CON-002**: Use decimal strings for public IDs and VND amounts, strict positive JSON integers up to `2147483647` for quantities, and Python integer arithmetic. Reject totals above PostgreSQL's signed bigint limit before any write. Generate and check the public `openapi.yaml` when the endpoints are implemented.

### API contract

| Operation | Contract |
| --- | --- |
| Existing `GET /api/v1/cart` | Load review groups with product IDs, quantities, stock, and current prices. Render every group and line. Enable confirmation only for a nonempty cart with every line available. |
| `POST /api/v1/checkouts` | Accept `{confirmation_key, items}`. `confirmation_key` is a UUID v4. Each item is `{product_id, quantity, unit_price_vnd}`. Reject extra fields, duplicates, empty items, and product IDs or unit prices outside `1` through `9223372036854775807`. Return `201` with `CheckoutReceipt` and `Location: /api/v1/checkouts/{checkout_id}` for the first success. An identical replay returns `200` with the same body and location. |
| `GET /api/v1/checkouts/{checkout_id}` | Return `200` with `CheckoutReceipt` reconstructed from committed purchase records. Use the same positive decimal ID validation as the catalog. Return `404` for a missing checkout or one belonging to another buyer. |

| Response type | Fields |
| --- | --- |
| `CheckoutReceipt` | `checkout_id`, `confirmed_at`, `payment` as `{amount_vnd, paid_at}`, and `orders`. Dates are UTC timestamps. |
| `ReceiptOrder` | `shop_order_id`, `shop_id`, `allocation_vnd`, and `items`. Sort by numeric shop ID. |
| `ReceiptItem` | `product_id`, `purchased_name`, `unit_price_vnd`, `quantity`, and `line_total_vnd`. Sort by numeric product ID. |

The receipt uses the original payment, allocations, and purchased item snapshots. Order status and reversals belong to order history. Use string `detail` and stable `code` in checkout business errors. A conflict that returns `cart` includes the existing `CartOut` shape for the buyer to review.

| Status and code | Meaning and client action |
| --- | --- |
| `409 cart_changed` | Product IDs or quantities differ from the submitted review. Return the current `cart`, show it, and require a new confirmation. |
| `409 items_unavailable` | At least one item is withdrawn, lacks inventory, or has insufficient stock. Return `cart` with the affected lines and send the buyer back to the cart to edit them. |
| `409 price_changed` | Prices changed and all reviewed quantities can be fulfilled. Return `cart` with updated shop and grand totals. Require an explicit confirmation with a new key. |
| `409 confirmation_key_conflict` | This buyer already completed a purchase with that key and different reviewed contents. Return no receipt. Surface the conflict and avoid automatically starting a new purchase. |
| `409 total_out_of_range` | The purchase total exceeds `9223372036854775807` VND. Ask the buyer to reduce their cart. |
| `409 payment_declined` | The simulated payment declined and the transaction rolled back. Keep the cart available for review and allow a new explicit confirmation. |
| `401`, `403`, `404`, `422`, `500`, `503` | Authentication, authorization or origin, receipt lookup, body or path validation, unexpected failure, and database unavailability use the existing API conventions. After an ambiguous transport or server failure, retry only the original key and body. |

### Persistence and transaction order

Use migration `007_checkout.sql` and the five checkout tables from the e-commerce ERD. Keep the unique `(buyer_id, confirmation_key)` on `checkouts` and the unique `(checkout_id, shop_id)` on `shop_orders`. Bind each allocation to its payment and to its order through `(shop_order_id, checkout_id)`. Preserve the ERD's order state and timestamp checks, positive amount and quantity checks, and indexes. Payments and allocations store their original VND amounts. No receipt table is needed.

1. Validate the request body. Canonicalize reviewed items as compact JSON arrays `[product_id, quantity, unit_price_vnd]` sorted by numeric product ID. Store the SHA-256 hex digest of the UTF-8 JSON as `confirmation_fingerprint`. Purchased order items retain the reviewed contents after success. Ignore JSON object field order and input line order when comparing confirmations.
2. Acquire the existing buyer cart write lock and recheck the buyer's session. Expose the existing shared cart authorization/lock operation for checkout to reuse. Query `checkouts` by buyer and confirmation key before reading the cart. Return the saved receipt on a matching fingerprint or `confirmation_key_conflict` on a mismatch. A rolled-back attempt leaves no checkout row or claim on its key.
3. Compare the reviewed product IDs and quantities with the locked buyer's cart and return `cart_changed` for a mismatch. Acquire product share locks and inventory write locks in ascending numeric product ID order, with product locks acquired before inventory locks. Read current status, prices, shop IDs, names, and stock from those rows. Return `items_unavailable` before `price_changed` when both apply. Missing inventory counts as zero. Each conflict returns an updated cart after reacquiring current figures through the existing cart projection where applicable.
4. Compute exact line, shop, and payment amounts from the locked rows and check the grand total against bigint range. Use guarded inventory updates that deduct only when the product is active and enough stock remains. A failing update aborts the whole transaction. Create paid orders by shop and write item snapshots using the prices and names validated here.
5. Authorize the total through `simulate_payment`. The normal demo simulator approves valid payments. An injectable deterministic decline lets tests verify a failure after stock deductions and order writes. Write the payment and allocations and append schema-version-1 `order.paid` events with `{"shop_order_id": <integer>}` to the existing outbox. Remove purchased lines using the buyer scope. Build the receipt, commit once, then send the successful response. Use the existing homepage queue binding when the homepage worker is enabled.

### Storefront behavior

Link **Checkout** from `/cart` when every line can be fulfilled. `/checkout` fetches the current cart, shows the payment as simulated, and asks the buyer to confirm the displayed shop totals and grand total. On a repricing conflict, show old and current prices for changed items and require the buyer to press **Confirm and pay** again. On a changed cart, display the latest cart for review. Keep unavailable lines visible with a path back to `/cart`.

When the buyer confirms, generate a UUID with `crypto.randomUUID()`. Save the buyer-scoped key and exact body in `sessionStorage` before sending. Disable repeated clicks while a request is in progress. If the network fails, a server error leaves the outcome uncertain, or the expected session ends, keep the pending confirmation across reloads in that tab. When the same buyer returns, expose **Resume checkout** from the cart even if it is empty, and offer **Retry confirmation** using exactly the saved key and body before enabling a new purchase. Store the pending state per buyer and keep requests bound to that buyer through session refresh. Clear it on confirmed success or a definitive business rejection, with a separate blocked state for `confirmation_key_conflict`. If pending state cannot be saved, show a recoverable error before sending the POST.

After success, navigate to `/checkout/{checkout_id}` and fetch the buyer-scoped receipt. Show the grand total, each shop order's allocation, and purchased items. Use the saved IDs to identify the shop orders. This receipt can be refreshed directly.

## 2. Implementation Steps

### Implementation Phase 1

- **GOAL-001**: PostgreSQL accepts valid checkout records and rejects broken order or allocation links. A buyer can submit and recover a checkout through the versioned API.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-001 | Add `database/migrations/007_checkout.sql`, mount it in `compose.yaml`, and document fresh and existing database setup in `README.md`. Add `Checkout`, `ShopOrder`, `OrderItem`, `Payment`, and `PaymentAllocation` in `backend/commerce/orders/models.py` using the shared `Base`. Run TEST-001. | ✅ | 2026-12-08 |
| TASK-002 | After TASK-001, add `backend/commerce/orders/queries.py` with `find_confirmation`, `lock_checkout_products`, `deduct_stock`, and `load_receipt`. Expose the cart transaction lock from `backend/commerce/cart/service.py` for reuse. Add `confirm_checkout`, `get_checkout_receipt`, and `simulate_payment` in `backend/commerce/orders/service.py`. Use the persistence sequence and existing `append_event`. | ✅ | 2026-12-08 |
| TASK-003 | After TASK-002, define request, receipt, and conflict schemas in `backend/commerce/orders/schemas.py`. Implement both operations in `backend/commerce/orders/routes.py`, register the router and checkout error handling in `backend/app/main.py`, then export `docs/e-market/openapi.yaml`. Run TEST-002 through TEST-006 in `tests/test_buyer_checkout.py`. | ✅ | 2026-12-08 |

### Implementation Phase 2

- **GOAL-002**: A signed-in buyer can complete a two-shop checkout, reconfirm a changed price, and recover an interrupted confirmation in React.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-004 | After TASK-003, add `confirmCheckout` and `fetchCheckoutReceipt` in `frontend/src/api/checkout.ts` using `requestForBuyer`. Extend its error parsing as needed to preserve checkout codes and the revised cart while retaining the current account and cart API behavior. | ✅ | 2026-12-08 |
| TASK-005 | After TASK-004, link checkout from `frontend/src/buyer/BuyerCart.tsx`. Add `BuyerCheckout` and `CheckoutReceipt` in `frontend/src/buyer/BuyerCheckout.tsx`, mount checkout and receipt routes in `frontend/src/main.tsx`, and style them in `frontend/src/storefront.css`. Implement the review and retry behavior described above. | ✅ | 2026-12-08 |
| TASK-006 | After TASK-005, run TEST-007 and TEST-008. Document the local checkout walkthrough in `README.md` and record the verification outcomes in this plan. | ✅ | 2026-12-08 |

## 3. Alternatives

- **ALT-001**: A server-issued quote would provide a persisted review before confirmation. Reuse the cart response and send the reviewed IDs, quantities, and prices so abandoned reviews need no database rows.
- **ALT-002**: A separate payment service would introduce a second transaction and recovery workflow. Keep simulated payment with orders and stock in one database transaction, as required by the current specifications.

## 4. Dependencies

- **DEP-001**: Buyer JWT sessions, `cart_items`, current catalog prices, and `inventories` are available from migrations 001 through 006.
- **DEP-002**: The transactional outbox and existing `homepage.events` binding support `order.paid` delivery. The homepage worker will read the committed order and its items in the discovery phase.
- **DEP-003**: React uses the same-origin API proxy, buyer-session request helper, and existing VND formatter. Receipt viewing uses the checkout API after commit.

## 5. Files

- **FILE-001**: `database/migrations/007_checkout.sql`, `compose.yaml`, and `backend/commerce/orders/models.py` define and provision persistence.
- **FILE-002**: `backend/commerce/orders/{queries,service,schemas,routes}.py`, `backend/commerce/cart/{queries,service}.py`, `backend/commerce/accounts/queries.py`, and `backend/app/main.py` implement the API and transaction. `docs/e-market/openapi.yaml` records the public contract.
- **FILE-003**: `frontend/src/api/{accounts,checkout}.ts`, `frontend/src/buyer/{BuyerCart,BuyerCheckout}.tsx`, `frontend/src/main.tsx`, and `frontend/src/storefront.css` implement the buyer flow.
- **FILE-004**: `tests/test_buyer_checkout.py` and `README.md` cover acceptance tests and local usage.

## 6. Testing

- **TEST-001**: Apply migration 007 to an existing seeded 001–006 database and to a fresh database. Verify duplicate buyer keys, duplicate shop orders per checkout, invalid state timestamps, and cross-checkout allocations fail at the database boundary.
- **TEST-002**: Confirm a cart split across two shops with totals of 60 and 40 VND. Verify `201`, receipt lookup, payment of 100 VND, original allocations, exact stock deductions, paid orders, cleared cart lines, and one outbox event per order. Rename, reprice, and withdraw a purchased product and verify the receipt still shows its saved name and price.
- **TEST-003**: Change price, cart quantity, or availability before confirmation. Check each conflict returns the applicable current cart and changes no purchase records or stock. Confirm the revised price with a fresh key, then verify the price is rechecked if it changes a second time. Include an amount that would overflow bigint and verify the purchase is rejected without writes.
- **TEST-004**: Race identical confirmations on separate PostgreSQL connections, replay after a committed response is lost, and change the cart before replay. Verify one payment and one set of orders, deductions, and outbox events, with an identical receipt each time. Reorder the same input lines to verify canonicalization. Verify changed contents under the same key conflict, and a different buyer can use that UUID independently. Race two buyers for the last unit and verify one purchase and stock of zero.
- **TEST-005**: Force a decline after stock and order writes. Separately force a failure after the first outbox insert. Verify both roll back all records and restore original stock and cart contents. Complete a purchase with the broker unreachable, then route its retained events to an isolated homepage queue and verify one event per shop order.
- **TEST-006**: Check unsigned, expired, and non-buyer sessions, wrong origin, cross-buyer receipt access, unknown IDs, malformed UUIDs, duplicates, noninteger quantities, and invalid prices. Verify buyer JWT, cache headers, and both initial and replay success responses in OpenAPI.
- **TEST-007**: In an isolated headless browser, navigate from cart through a two-shop confirmation, trigger a price change and confirm the revised figures, then reopen the receipt. Drop the first successful POST response, reload the page, and retry the saved confirmation. Verify one purchase and identical receipt, and that another buyer in the same tab never sends the previous buyer's saved confirmation.
- **TEST-008**: Run `uv run --locked python -m pytest` with seeded PostgreSQL and isolated RabbitMQ, `npm.cmd --prefix frontend run build`, `docker compose config --quiet`, and `uv run --locked python -m scripts.export_openapi --check`. Verify the OpenAPI check also passes with database and broker endpoints unreachable.

### Verification on 2026-12-08

- Applied migration 007 to the existing local development and seeded test databases. The isolated PostgreSQL schemas and browser database also applied migrations 001 through 007 from scratch.
- Passed all 73 backend tests with PostgreSQL and RabbitMQ, including session expiry while waiting for a lock, checkout races, replay, rollback, and paid-event delivery.
- Passed the frontend production build and isolated headless checkout for two shops, updated price confirmation, a lost response, recovery in the same tab, account isolation, and a reopened receipt.
- Verified both OpenAPI exports with the configured database and broker endpoints unreachable. Validated the Docker Compose configuration.

## 7. Risks & Assumptions

- **RISK-001**: Catalog changes and simultaneous checkouts can invalidate a review. Lock and recheck on every confirmation, keep lock order consistent, and use conditional stock deductions.
- **RISK-002**: The browser can lose a successful response. A saved confirmation body in the current tab and a durable buyer-scoped key in PostgreSQL allow an identical retry. A successful receipt remains available by its ID.
- **ASSUMPTION-001**: Checkout includes every current cart line and calculates the simulated payment from item prices in VND. Shipping addresses, shipping fees, discounts, and tax calculations are outside this checkout scope.
- **ASSUMPTION-002**: Order history and cancellation use their own buyer plan. Seller fulfillment can use the order states and timestamp constraints created here when seller authorization is available.

## 8. Related Specifications / Further Reading

- [System implementation roadmap](feature-system-1.md)
- [Buyer cart implementation plan](feature-buyer-cart-1.md)
- [Marketplace use cases](../docs/e-market/Use_Cases.md)
- [Marketplace requirements](../docs/e-market/Requirements.md)
- [Checkout and fulfillment specifications](../docs/e-market/Specifications.md)
- [E-commerce ERD](../docs/e-market/E-Commerce.dbml)
- [RabbitMQ event contract](../docs/e-market/Rabbit.md)
