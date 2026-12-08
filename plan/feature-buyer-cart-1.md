---
goal: 'Implement the signed-in buyer cart'
version: '1.0'
date_created: '2026-12-08'
last_updated: '2026-12-08'
owner: 'E-Market'
status: 'Completed'
tags: ['feature', 'cart', 'buyer', 'commerce']
---

# Introduction

![Status: Completed](https://img.shields.io/badge/status-Completed-green)

This plan covers the buyer cart portion of **Phase 3, TASK-006** in the [system roadmap](feature-system-1.md). A signed-in buyer can add products from different shops, change quantities, remove lines, and review current prices and availability. Checkout follows in its own plan. [Buyer cart specification](../docs/e-market/Specifications.md)

## 1. Requirements & Constraints

- **REQ-001**: Store one cart line per buyer and product. Add increases the existing quantity, update sets an absolute positive quantity, and remove deletes the line.
- **REQ-002**: Group lines by shop. Read current product names, primary images, prices, and stock. Keep unavailable lines visible with a reason and calculate shop and cart subtotals from lines that can fulfill their full requested quantity.
- **REQ-003**: Reject adds and quantity changes for inactive products or insufficient stock. Keep inventory levels unchanged while buyers edit their carts. Checkout rechecks all quantities and prices and deducts stock.
- **REQ-004**: Record `cart.item_added` through the existing PostgreSQL outbox in the same transaction as each successful Add operation, including an Add that increments an existing line. Quantity edits and removals record only the cart change.
- **SEC-001**: Derive the buyer from the existing JWT-backed `get_current_buyer` dependency. Scope every lookup and write to that buyer. Require the configured storefront origin for writes and return `Cache-Control: no-store` on cart responses.
- **CON-001**: Use the approved `cart_items` schema from the e-commerce ERD and SQLAlchemy ORM expressions. Keep IDs and VND amounts as decimal strings in public JSON. Use whole integers for quantities and exact integer arithmetic for prices.
- **CON-002**: Use the public FastAPI app and `/api/v1` prefix. Regenerate `docs/e-market/openapi.yaml` with the cart API and check it with `uv run --locked python -m scripts.export_openapi --check`.

### Legacy reuse

| Legacy code | Fit in E-Market |
| --- | --- |
| `routes.py` | Preserve the four paths, additive POST, absolute PATCH, idempotent DELETE, and cart response after each successful write. Adapt authentication, errors, and the transaction boundary to the current FastAPI app. |
| `repository.py` | Port the buyer row lock, ordered product and inventory locks, conditional increment, line lock, scoped delete, and one-query cart read. Use the current catalog mappings, image at position zero, and `shops.province_code`. |
| `service.py` | Port `get_cart`, `add_item`, and `set_quantity`. Keep live pricing, unavailable lines, and purchasable-only subtotals. Add outbox recording to the successful Add flow. |
| `model.py` and `schema.py` | Preserve the one-line-per-product rule, strict positive quantities, and shop grouping. Use bigint foreign keys and the three approved cart columns. Checkout owns comparison of the reviewed price with the current price. |

### Public API contract

Product IDs are positive decimal strings from `1` to `9223372036854775807`. Quantities must be JSON integers from `1` to `2147483647`. Reject booleans, strings, fractional values, and unknown fields. Every successful operation returns 200 with `CartOut`.

| Method and path | Behavior |
| --- | --- |
| `GET /api/v1/cart` | Read the buyer's cart. An empty cart returns `{"groups":[],"subtotal_vnd":"0"}`. |
| `POST /api/v1/cart/items` | Accept `{product_id, quantity}`. Insert a line or add to its quantity. Return 404 for an unknown product and 409 for an inactive product or an addition that would exceed current stock. |
| `PATCH /api/v1/cart/items/{product_id}` | Accept `{quantity}`. Set the buyer's existing line to that quantity. Return 404 for a missing line and 409 for an inactive product or insufficient stock. |
| `DELETE /api/v1/cart/items/{product_id}` | Delete the buyer's line by product ID. A missing line still returns the current cart with 200. |

| Shape | Fields |
| --- | --- |
| `CartOut` | `groups` and `subtotal_vnd` |
| `CartGroup` | `shop` with `id`, `name`, and `province_code`, plus `items` and `subtotal_vnd` |
| `CartLine` | `product_id`, `name`, `primary_image_url` as a string or null, `quantity`, `available_quantity`, `availability` as `available`, `insufficient_stock`, or `unavailable`, `unit_price_vnd`, and `line_total_vnd` |

Treat missing inventory as zero. For an inactive product, set `availability` to `unavailable` and report zero available quantity. An active product is `available` when stock covers the requested quantity and `insufficient_stock` otherwise. Calculate each line's total from its requested quantity and current unit price. Subtotals include only `available` lines. Sort groups by shop name and ID, then sort lines by product ID. Return 401 for an invalid buyer session, 403 for role or origin rejection, 422 for validation errors, and 503 for a temporarily unavailable database. Use a `detail` string and stable conflict codes `product_unavailable` and `insufficient_stock` so React can explain the failure and reload the cart.

### Persistence, locking, and events

Use `database/migrations/006_cart_items.sql` to add `buyer_id bigint` referencing `users.id`, `product_id bigint` referencing `products.id`, and `quantity integer NOT NULL CHECK (quantity > 0)`. Use the composite primary key `(buyer_id, product_id)` and an index on `product_id`. Map it in `backend/commerce/cart/models.py` using the shared `Base`.

For writes, lock the buyer row first and recheck the session using the same SQLAlchemy session. For Add and Update, lock the product and then its inventory row before changing the cart line. Use the legacy conditional upsert so an increment only succeeds when `existing_quantity <= stock - added_quantity`. For Update, lock the buyer's line before assigning the checked quantity. Delete only matches the buyer and product. Read the resulting cart inside the transaction and return it after commit. The future checkout implementation should acquire the same buyer lock before operating on cart lines.

Append the schema-version-1 `cart.item_added` event with integer `shopper_id` and `product_id` fields, matching the internal catalog events' ID representation. The existing relay uses the `homepage.events` binding when that queue is enabled. Until then, confirmed mandatory publishing leaves unroutable additions in the PostgreSQL outbox for retry. Test routing with `homepage.events` declared in an isolated RabbitMQ test host. Cart writes depend on PostgreSQL and can commit while the broker is unavailable.

Each successful POST represents one explicit Add. If its response is lost, reload the cart, show the saved quantity, and direct the buyer to review the cart before another Add. Cart reads take a shared buyer-row lock so they can see the outcome of a write already holding the buyer lock. PATCH sets an absolute value, and DELETE remains repeatable.

## 2. Implementation Steps

### Implementation Phase 1

- **GOAL-001**: An authenticated buyer can read and edit an isolated cart through all four API operations. PostgreSQL, concurrency, and contract tests pass.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-001 | Add `006_cart_items.sql`, mount it in `compose.yaml`, and document applying it to existing databases in `README.md`. Add `CartItem` in `backend/commerce/cart/models.py` and use the existing catalog models. | ✅ | 2026-12-08 |
| TASK-002 | After TASK-001, port `lock_buyer_cart`, `cart_rows`, `lock_product_stock`, `increment_item`, `lock_item`, and `remove_item` to `backend/commerce/cart/queries.py`. Map the legacy stock and grouping behavior in `service.py` and append the Add event using `backend/messaging/outbox.py`. | ✅ | 2026-12-08 |
| TASK-003 | After TASK-002, define the request and response types in `backend/commerce/cart/schemas.py`. Implement the four routes in `routes.py`, register them in `backend/app/main.py`, and document bearer auth and no-store responses in the OpenAPI export. Run TEST-001 through TEST-005. | ✅ | 2026-12-08 |

### Implementation Phase 2

- **GOAL-002**: A buyer can add two products from different shops, update and remove lines, and review the resulting cart in React. The browser checks and frontend build pass.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-004 | After TASK-003, add the typed client in `frontend/src/api/cart.ts`. Expose the existing buyer-session request helper from `frontend/src/api/accounts.ts` so cart calls use the current bearer JWT and can refresh before a request. Keep writes bound to the expected buyer when a session refresh changes accounts. | ✅ | 2026-12-08 |
| TASK-005 | After TASK-004, add `frontend/src/buyer/BuyerCart.tsx`, mount `/cart` in `frontend/src/main.tsx`, and add a Cart link to the storefront header. Add an Add to cart action in `frontend/src/buyer/ProductDetail.tsx`. Use cart responses to update the view. Show empty, loading, unavailable, insufficient-stock, sign-in, and retry states. If an Add response is ambiguous, reload before another attempt. | ✅ | 2026-12-08 |
| TASK-006 | After TASK-005, run TEST-006 and TEST-007. Update the local verification instructions in `README.md` and record the test outcomes in this plan. | ✅ | 2026-12-08 |

## 3. Alternatives

- **ALT-001**: The legacy cart stored a price at add time to highlight price changes. E-Market uses current prices in the cart and preserves the buyer's reviewed price for checkout confirmation. This follows the current ERD and checkout specification.
- **ALT-002**: A separate cart header would make sense for features such as saved carts or cart names. A single active cart follows directly from the buyer's `cart_items` rows.

## 4. Dependencies

- **DEP-001**: The buyer-account JWT dependency, catalog ORM, PostgreSQL migrations 001–005, and seeded products and stock from the current repository.
- **DEP-002**: The existing search outbox and RabbitMQ relay supply event persistence and delivery. The homepage worker's activation stays in its own roadmap phase.
- **DEP-003**: The existing React storefront, same-origin Vite proxy, and buyer session refresh flow support cart navigation and account isolation.

## 5. Files

- **FILE-001**: `database/migrations/006_cart_items.sql`, `compose.yaml`, and `backend/commerce/cart/{__init__,models,queries,service,schemas,routes}.py` hold cart persistence and behavior.
- **FILE-002**: `backend/app/main.py`, `docs/e-market/openapi.yaml`, and `tests/test_buyer_cart.py` cover public wiring, API documentation, and backend tests.
- **FILE-003**: `frontend/src/api/{accounts,cart}.ts`, `frontend/src/buyer/{BuyerCart,ProductDetail}.tsx`, `frontend/src/main.tsx`, `frontend/src/storefront.css`, and `README.md` cover the user flow and local setup.

## 6. Testing

- **TEST-001**: Apply migration 006 to a database containing migrations 001–005. Test an empty cart, adding the same product twice, adding products from two shops, setting quantities, deleting a missing line, and deterministic shop and item order.
- **TEST-002**: Reprice a product after it is added, reduce stock below the requested quantity, and withdraw another product. Assert that the next GET shows current prices and keeps both affected lines visible and removable. Verify the eligible subtotals exactly.
- **TEST-003**: Exercise two buyers, a non-buyer identity, expired sessions, and cross-origin writes. Include invalid product IDs and quantities, unknown fields, unknown products, and missing lines. Verify ownership and no-store behavior on success and errors.
- **TEST-004**: Race adds against the same buyer and product using committed PostgreSQL transactions. When the stock covers only one of the requested increments, verify one success, one 409, one committed event, and unchanged inventory. Independently verify two buyers may add the same remaining unit to separate carts.
- **TEST-005**: Force a transaction rollback after appending an event and verify neither the cart mutation nor the event persists. With the homepage route absent, verify the relay keeps committed events pending. Declare the homepage queue in a test broker and verify the relay routes the event after retry.
- **TEST-006**: In an isolated headless browser, add products from two shops, reopen the cart, change one quantity, remove a line, and verify current subtotals and availability. Verify guest prompting, refresh behavior, and a failed stock check without a duplicate add.
- **TEST-007**: Run the backend regression suite against the isolated test database and broker, then build React. Run the OpenAPI export check with infrastructure unavailable and confirm the four cart operations and their documented response schemas.

### Verification on 2026-12-08

- Applied migration 006 to the existing local development and test databases. The isolated schema and browser databases also applied migrations 001 through 006 from scratch.
- Passed all 64 backend tests with PostgreSQL and RabbitMQ, including per-buyer isolation, concurrent stock checks, event rollback and delivery, and a cart read waiting for a pending Add to commit.
- Passed the production frontend build and an isolated headless browser test that covered guest prompts, two shops, quantity edits, removal, page reload, stock rejection, and recovery from a lost Add response at a narrow viewport.
- Verified both OpenAPI documents with the configured database and broker endpoints unreachable, and validated the Compose configuration.

## 7. Risks & Assumptions

- **RISK-001**: Prices and stock can change after a cart read. Display current values on subsequent reads and revalidate with the buyer at checkout.
- **RISK-002**: Cart events can accumulate in the outbox before the homepage queue is active. The existing confirmed relay retries them and its backlog metrics show the pending records.
- **ASSUMPTION-001**: Store one active cart per signed-in buyer, represented entirely by its lines. Treat each E-Market product ID as one shop's offer.
- **ASSUMPTION-002**: Keep legacy additive POST semantics and availability-aware subtotals. Legitimate cart updates across the same buyer serialize on the buyer row.

## 8. Related Specifications / Further Reading

- [System roadmap](feature-system-1.md)
- [Buyer cart and authorization requirements](../docs/e-market/Requirements.md)
- [Cart, checkout, and event specifications](../docs/e-market/Specifications.md)
- [E-commerce ERD](../docs/e-market/E-Commerce.dbml)
- [RabbitMQ event contract](../docs/e-market/Rabbit.md)
- [Buyer account implementation](feature-buyer-account-1.md)
