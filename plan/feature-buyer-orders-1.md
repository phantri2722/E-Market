---
goal: 'Implement buyer order history, tracking, and cancellation'
version: '1.0'
date_created: '2026-12-08'
last_updated: '2026-12-08'
owner: 'E-Market'
status: 'Completed'
tags: ['feature', 'orders', 'buyer', 'commerce']
---

# Introduction

![Status: Completed](https://img.shields.io/badge/status-Completed-green)

Buyer orders completes the remaining buyer work in **Phase 3, TASK-006** on `feat/orders`. Buyers can open past purchases as individual shop orders, see their recorded status, and cancel an eligible paid order. Seller dispatch and delivery controls follow discovery in Phase 5. During this work, test fixtures record dispatch and delivery to verify how buyer tracking and cancellation respond. [System roadmap](feature-system-1.md) · [Buyer use case B07](../docs/e-market/Use_Cases.md)

## 1. Requirements & Constraints

- **REQ-001**: List a buyer's shop orders and show each order's status, purchased items, original simulated allocation, and recorded reversal. Display the purchased name, unit price, and quantity saved at checkout even after a product changes or is withdrawn.
- **REQ-002**: Allow cancellation from `paid` before recorded dispatch. Cancel one shop order, restore the purchased quantities, reverse its original allocation, and record one discovery event in a single PostgreSQL transaction. Keep sibling orders, their inventory deductions, and their allocations intact.
- **REQ-003**: Return the existing cancellation outcome on repeat or concurrent requests. Reject a `shipping` or `completed` order without changing commerce records. A failed transaction has no durable cancellation effects.
- **SEC-001**: Use the existing current-buyer JWT dependency. Scope list, detail, cancellation, and replay through `checkouts.buyer_id`. Return `404` for a missing or foreign order. Enforce the configured storefront origin on cancellation, set `Cache-Control: no-store` on every order response, and recheck the buyer session under lock for writes.
- **CON-001**: Extend `backend/commerce/orders` using FastAPI, SQLAlchemy ORM, and the PostgreSQL tables from migration 007. Use the existing outbox and RabbitMQ relay. The cancellation transaction commits independently of RabbitMQ.
- **CON-002**: Keep public IDs and exact VND amounts as decimal strings and timestamps in UTC. Publish the versioned contracts in `docs/e-market/openapi.yaml` alongside implementation.

### API contract

`order_id` identifies one `shop_orders.id`. Validate it as a positive decimal string through `9223372036854775807`. Each path requires a signed-in buyer.

| Operation | Success behavior |
| --- | --- |
| `GET /api/v1/orders` | Return `200` with `{items, next_before_order_id}`. Sort by numeric shop order ID descending. Accept `limit` from `1` to `50`, default `20`. If `before_order_id` is supplied, return only orders whose IDs are strictly smaller. Fetch `limit + 1` buyer-owned rows and return the last included ID as the next boundary when another row exists. Return `null` when there is no next page. New orders appear on a fresh first-page read. |
| `GET /api/v1/orders/{order_id}` | Return `200` with `BuyerOrderDetail`. Read fresh status and timestamps. |
| `POST /api/v1/orders/{order_id}/cancel` | Accept an empty request body. Return `200` with `BuyerOrderDetail` after committing the cancellation. A repeat returns `200` with the original `cancelled_at`, `reversed_at`, and allocation amount. The persisted state of the shop order makes the operation safe to retry. |

| Response type | Fields |
| --- | --- |
| `BuyerOrderSummary` | `order_id`, `checkout_id`, `shop` as `{id, name, province_code}`, `status` as `paid`, `shipping`, `completed`, or `cancelled`, `placed_at` from checkout confirmation, and `allocation` as `{amount_vnd, reversed_at}`. The reversal timestamp is nullable. |
| `BuyerOrderDetail` | All summary fields plus nullable `dispatched_at`, `delivered_at`, and `cancelled_at`, and `items` ordered by numeric product ID. Each item reuses the checkout receipt item fields `product_id`, `purchased_name`, `unit_price_vnd`, `quantity`, and `line_total_vnd`. The displayed shop identity comes from the existing shop row. |

Use `401` for a missing or expired buyer session, `403` for a role or origin rejection, `404` for a missing or foreign order, and `422` for invalid path or pagination inputs. Use `409` with `{detail, code}` and `order_not_cancellable` for an order that has been dispatched. If restocking would exceed the integer stock column's maximum, return `409` with `inventory_capacity_exceeded` and roll back the entire cancellation. Follow the public API's `500` and `503` conventions for unexpected failures and database unavailability. Keep the checkout receipt API and its original payment figures intact.

### Persistence and transaction order

Use `checkouts`, `shop_orders`, `order_items`, `payment_allocations`, `inventories`, and the existing outbox. Migration 007 already provides the status, timestamp, ownership, snapshot, and allocation fields. History uses the checkout buyer index prefix and checkout-to-shop-order index. Use a single summary query per history page and a buyer-scoped detail query with purchased items. Keep reads bounded without per-order queries.

1. Obtain the existing buyer write lock and recheck the current session. Select the requested order by ID and checkout owner with a lock on the `shop_orders` row only. Return `404` if the scoped row is absent. Use this order row as the serialization point that the future seller dispatch operation must also acquire before checking `paid`.
2. If the order is already `cancelled`, return the saved result without further writes. Otherwise proceed only when status is `paid` and `dispatched_at` is null. Lock and validate its allocation by both shop order and checkout ID and load its saved order items. Missing purchase records, saved item totals that differ from the allocation, or an already reversed allocation on a paid order abort the transaction.
3. Lock affected `products` in ascending numeric ID order using `FOR NO KEY UPDATE` before modifying inventory. This serializes changes to an existing inventory row and creation of a missing row, and follows checkout's product-before-inventory order. Restore quantities by product ID in ascending order with a PostgreSQL upsert expressed through SQLAlchemy. Insert the purchased quantity when an inventory row is missing. On conflict increment only when `current_quantity <= 2147483647 - purchased_quantity`. Restore stock for withdrawn products as well. Their catalog status continues to control purchase eligibility.
4. Set the order to `cancelled` and use one PostgreSQL wall-clock timestamp for both `cancelled_at` and `payment_allocations.reversed_at`. Keep `payments.amount`, `payment_allocations.amount`, and all purchased snapshots as originally recorded. Append one schema-version-1 `order.cancelled` event with `{"shop_order_id": <integer>}` to the existing outbox. Build the updated detail, commit once, then return it. Any exception before commit rolls back stock, status, payment reversal, and the event together.

### Storefront behavior

Add a **My orders** link for signed-in buyers and link each order on the checkout receipt to `/orders/{order_id}`. Use `/orders` for history and `/orders/{order_id}` for detail. Show empty, loading, signed-out, and retryable error states. Use the continuation boundary in page links so browser Back restores the previous list page.

Show the recorded status and available lifecycle timestamps on the detail page. Show the original shop amount and identify a reversed simulated allocation with its timestamp. The **Cancel order** action appears for a paid order with no dispatch timestamp. Ask for confirmation identifying the shop, submit after explicit confirmation, and disable the button while the request is in flight. Replace the detail with the successful response. On a dispatch conflict, refresh the detail to show the new status. If the response outcome is uncertain, let the buyer refresh or retry the same order. Bind each request to the expected buyer with the existing session helper.

## 2. Implementation Steps

### Implementation Phase 1

- **GOAL-001**: Authenticated buyers can page through and open their own shop orders and safely cancel eligible orders through the versioned API.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-001 | In `backend/commerce/orders/schemas.py` add `BuyerOrderSummary`, `BuyerOrderDetail`, `BuyerOrderPage`, and the cancellation conflict schema. In `queries.py` add `list_buyer_orders`, `load_buyer_order`, and `lock_buyer_order`. Reuse checkout snapshot fields and the positive bigint validator. Keep checkout lookups unchanged. | ✅ | 2026-12-08 |
| TASK-002 | After TASK-001, add `restore_order_stock` to `backend/commerce/orders/queries.py` and `list_buyer_orders`, `get_buyer_order`, and `cancel_buyer_order` to `service.py`. Reuse the buyer write lock, the existing order and allocation models, and `append_event`. Implement the transaction order and replay contract above. | ✅ | 2026-12-08 |
| TASK-003 | After TASK-002, add a buyer orders router in `backend/commerce/orders/routes.py` and register it in `backend/app/main.py`. Extend private origin and caching handling for the new paths. Export `docs/e-market/openapi.yaml` and implement TEST-001 through TEST-006 in `tests/test_buyer_orders.py`. | ✅ | 2026-12-08 |

### Implementation Phase 2

- **GOAL-002**: Buyers can find an order, view recorded fulfillment, and cancel a single shop order in React. The feature passes browser and regression verification.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-004 | After TASK-003, add `fetchBuyerOrders`, `fetchBuyerOrder`, and `cancelBuyerOrder` with typed responses in `frontend/src/api/orders.ts`. Use `requestForBuyer`, relative versioned paths, and the current error envelope. | ✅ | 2026-12-08 |
| TASK-005 | After TASK-004, add history and detail views to `frontend/src/buyer/BuyerOrders.tsx`. Register both paths and the buyer navigation link in `frontend/src/main.tsx`. Link shop orders from `frontend/src/buyer/BuyerCheckout.tsx` and use existing storefront styles and VND formatting. Implement the review prompt and stale-status recovery above. | ✅ | 2026-12-08 |
| TASK-006 | After TASK-005, run TEST-007 and TEST-008, add the local buyer order walkthrough to `README.md`, and record outcomes in this plan. Mark system TASK-006 and Phase 3 complete only after verifying their exit criteria. | ✅ | 2026-12-08 |

## 3. Alternatives

- **ALT-001**: Grouping history by checkout would mirror the original receipt. Use shop orders as the history entries because fulfillment and cancellation happen per shop. Include the checkout ID to link back to the receipt.
- **ALT-002**: A separate cancellation request table could support asynchronous approval. Use the existing shop order's terminal cancellation state for synchronous replay and the existing allocation reversal timestamp for its payment effect.

## 4. Dependencies

- **DEP-001**: Buyer sessions, cart and checkout code, and migrations 001 through 007 are available. Cancellation requires the stored order items and original allocation created at checkout.
- **DEP-002**: `backend/messaging/rabbitmq.py` already binds `order.cancelled` to `homepage.events`. Phase 4 consumes that event to remove the purchase contribution, including when paid and cancelled events arrive out of order.
- **DEP-003**: Tracking reads fulfillment state from stored rows. Phase 5 seller fulfillment will write dispatch and delivery and use the same order locking protocol.

## 5. Files

- **FILE-001**: `backend/commerce/orders/{queries,routes,schemas,service}.py`, `backend/app/main.py`, and `docs/e-market/openapi.yaml` contain the orders API and its contract.
- **FILE-002**: `frontend/src/api/orders.ts`, `frontend/src/buyer/{BuyerOrders,BuyerCheckout}.tsx`, `frontend/src/main.tsx`, and `frontend/src/storefront.css` connect the buyer views.
- **FILE-003**: `tests/test_buyer_orders.py`, `README.md`, and `plan/feature-system-1.md` contain verification, the local walkthrough, and the roadmap checkpoint.

## 6. Testing

- **TEST-001**: Create a two-shop checkout and confirm that both orders appear with the original allocations and correct receipt links. Verify empty history, pagination boundaries and limits, stable descending order across pages, and purchased item names and prices after repricing, renaming, and withdrawal.
- **TEST-002**: Verify anonymous, expired, and non-buyer sessions, wrong origin, and no-store headers. List with two buyers and verify direct details, cancellation, and repeat cancellation for a foreign order return `404` with the same response as an unknown ID. Verify malformed IDs return `422` and check the public OpenAPI contract.
- **TEST-003**: Cancel one order in a two-shop purchase. Check the status and timestamps, restored stock, unchanged original payment, unchanged sibling records, one reversed allocation, and one `order.cancelled` event. Repeat the request and race two concurrent cancel requests. Confirm one restoration, reversal, and event, with both requests returning the same cancellation result.
- **TEST-004**: Verify a withdrawn product's stock can be restored and a missing inventory row is recreated. Force stock overflow and force an exception after the outbox write in separate transactions. Verify stock, order, allocation, and outbox roll back together.
- **TEST-005**: Set orders to `shipping` and `completed` with valid timestamps and verify current status in history and detail and `409` on cancellation. Race a test-only dispatch transaction against cancellation by locking the same order row and permitting dispatch only from `paid`. Verify both possible winners and their stock, payment, and event effects. Race checkout and cancellation on overlapping products to check stock consistency and lock order.
- **TEST-006**: Cancel with the broker unreachable and inspect the committed pending event. Enable the homepage binding in the isolated RabbitMQ test host and verify routing with the shop order ID. Verify rejection and rollback generate no cancellation event.
- **TEST-007**: In an isolated headless browser, open **My orders** and follow a receipt's order link. Cancel one shop order, verify its sibling remains paid, reload the detail, and verify cancellation controls are absent for a dispatched order. Drop a committed cancellation response and verify refresh or retry displays the saved result without another reversal.
- **TEST-008**: Run the backend regression suite with isolated PostgreSQL and RabbitMQ, `npm.cmd --prefix frontend run build`, and `uv run --locked python -m scripts.export_openapi --check`. Verify API exports with database and broker endpoints unreachable.

### Verification on 2026-12-08

- Passed all 82 backend tests against PostgreSQL and RabbitMQ, including nine buyer order tests. They cover buyer isolation, order snapshots and pagination, repeat cancellation, dispatch and checkout races, stock overflow, transaction rollback, and outbox delivery.
- Passed the production frontend build and an isolated headless browser test covering two shop orders, receipt links, a lost cancellation response and identical replay, and a dispatch conflict followed by a failed refresh and recovery.
- Verified both OpenAPI exports with database and broker endpoints unreachable. Validated Docker Compose configuration.

## 7. Risks & Assumptions

- **RISK-001**: Dispatch and cancellation can overlap. The order row lock and a status check inside the transaction ensure only one transition wins. Require the same protocol when implementing seller dispatch.
- **RISK-002**: A buyer can lose a cancellation response after commit. Repeat calls return the stored cancellation and reversal timestamps, and only the winning transaction restocks and emits an event.
- **ASSUMPTION-001**: History presents recorded platform statuses. Carrier tracking and seller fulfillment controls belong to separate work.
- **ASSUMPTION-002**: Reversing an allocation adjusts simulated money for one order. The original checkout payment and receipt remain available as purchase records.

## 8. Related Specifications / Further Reading

- [System roadmap](feature-system-1.md)
- [Buyer checkout implementation plan](feature-buyer-checkout-1.md)
- [Buyer use cases](../docs/e-market/Use_Cases.md)
- [Orders and fulfillment requirements](../docs/e-market/Requirements.md)
- [Order snapshots, tracking, and cancellation specifications](../docs/e-market/Specifications.md)
- [E-commerce ERD](../docs/e-market/E-Commerce.dbml)
- [RabbitMQ event contract](../docs/e-market/Rabbit.md)
