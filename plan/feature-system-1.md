---
goal: 'E-Market system implementation roadmap'
version: '1.0'
date_created: '2026-12-07'
last_updated: '2026-12-08'
owner: 'E-Market'
status: 'In progress'
tags: ['feature', 'architecture', 'release']
---

# Introduction

![Status: In progress](https://img.shields.io/badge/status-In%20progress-yellow)

E-Market starts from the existing React and FastAPI scaffold. The first deliverable is a buyer opening a real product from the 3,000-product catalog. The endpoint is one integrated release covering the buyer, seller, and admin workflows, plus discovery. Each phase below is an implementation checkpoint within that release.

## 1. Requirements & Constraints

- **REQ-001**: Use React, FastAPI, PostgreSQL, and RabbitMQ. Run the custom search service internally and use pretrained models for text and image embeddings.
- **REQ-002**: Design the database from scratch and use the supplied 3,000-product snapshot as catalog content.
- **REQ-003**: Cover browsing, search, accounts, multi-shop purchasing, fulfillment, discovery, verified reviews, and moderation.
- **CON-001**: Use simulated payments. Checkout commits commerce records even when the discovery pipeline is unavailable.
- **CON-002**: Keep the minimum-rating behavior for unrated products in [defer.md](../docs/e-market/defer.md). The decision affects that filter's acceptance check.
- **CON-003**: Build the shopping assistant after the recommendation engine is working. Check current catalog eligibility and prices before showing suggestions. [Shopping assistant specification](../docs/e-market/Specifications.md)
- **CON-004**: Update the OpenAPI specification when an HTTP endpoint is added or its contract changes. Export the public FastAPI contract to `docs/e-market/openapi.yaml` and verify it in the same change as the endpoint.
- **CON-005**: Use SQLAlchemy ORM for PostgreSQL access in the application. Apply the versioned schema migration and demo seed through their existing database setup workflow.

## 2. Implementation Steps

### Implementation Phase 1

- [x] Phase 1 complete.

- **GOAL-001**: A buyer can browse the seeded catalog.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-001 | Set up PostgreSQL, create the initial catalog schema, and adapt the supplied snapshot to import products, shops, categories, prices, images, and stock. | ✅ | |
| TASK-002 | Connect React to the public catalog endpoints for category browsing and product detail. Complete the phase when a fresh database can load the catalog and the buyer can open a product with its current price, availability, and shop. | ✅ | |

### Implementation Phase 2

- [x] Phase 2 complete.

- **GOAL-002**: A buyer can find products through full search and typeahead.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-003 | Build BM25 search from the English catalog and connect filtered results to React. Add precomputed MiniLM product embeddings and hybrid ranking with a filtered BM25 fallback. | ✅ | |
| TASK-004 | Add typeahead and submission tracking, then connect the PostgreSQL outbox, RabbitMQ relay, and search worker. Complete the phase when search passes the relevance and recovery checks in the [search implementation plan](feature-search-1.md). | ✅ | |

### Implementation Phase 3

- [x] Phase 3 complete.

- **GOAL-003**: A buyer can complete a multi-shop purchase, view each shop order's recorded status, and cancel an eligible shop order.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-005 | Implement buyer registration, sign-in, and account management. | ✅ | 2026-12-08 |
| TASK-006 | Connect the cart, checkout, simulated payment, buyer order history, and cancellation. Complete the phase when purchase and retry checks pass, buyers can open their shop orders, and an eligible cancellation restores stock, reverses only that shop's allocation, and records `order.cancelled` once. Use test fixtures to verify rejection after dispatch. | ✅ | 2026-12-08 |

Buyer accounts, cart, checkout, order history, and cancellation passed the Phase 3 checks. [Buyer orders implementation and verification](feature-buyer-orders-1.md)

### Implementation Phase 4

- **GOAL-004**: Shoppers can discover products beyond submitted search, including through shopping advice in chat.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-007 | Connect the homepage and product-page workers to product and activity events. Build Popular, Trending, Recommended, the personalized search hint, and similar products. | ✅ | 2026-12-08 |
| TASK-008 | Verify with the seeded catalog and test fixtures that eligibility uses current prices and stock, paid orders contribute once, and cancellation removes its purchase signal even when events arrive out of order. Exercise catalog event processing before the seller catalog screens are available. | ✅ | 2026-12-08 |
| TASK-009 | After TASK-008, add the shopping assistant. Use a language-model API to interpret the buyer's needs and budget, ask for clarification when needed, and pass the constraints to the recommendation engine. Link to eligible products, explain suggestions using catalog facts, and report when there is no confirmed match. Verify ambiguous budgets, unavailable products, and unsupported product claims. | ✅ | 2026-12-08 |

Popular, Trending, Recommended, the personalized search hint, Similar Products, and the shopping assistant are implemented. The assistant uses a rule interpreter by default with an optional Claude interpreter, and ranks with the hybrid search engine so guests can use it (`tests/test_shopping_assistant.py`). [Popular implementation and verification](feature-popular-1.md) · [Recommended implementation and verification](feature-recommended-1.md) · [Search implementation and verification](feature-search-1.md#implementation-phase-7) · [Similar Products implementation and verification](feature-similar-products-1.md)

### Implementation Phase 5

- [x] Phase 5 complete. Seller center and admin console: `tests/test_seller_center.py`, `tests/test_admin_console.py`. Listing and category changes append `listing.*`/`category.*` outbox events in the same transaction.

- **GOAL-005**: Sellers can manage orders and products for their assigned shops, and admins can manage categories.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-010 | Set up shop-level seller access. Add seller dispatch and delivery controls first. Verify that the buyer sees status changes and that dispatch and cancellation cannot both succeed on the same order. | ✅ | 2026-12-08 |
| TASK-011 | Add seller catalog management. Verify that publishing, editing, and withdrawing a product from the seller workflow updates discovery through RabbitMQ. | ✅ | 2026-12-08 |
| TASK-012 | Set up admin access and category management. Verify that category changes flow into discovery. | ✅ | 2026-12-08 |

### Implementation Phase 6

- [x] Phase 6 complete. Reviews, ratings, `min_rating` (unrated excluded), and moderation: `tests/test_reviews_and_moderation.py`.

- **GOAL-006**: Verified reviews and moderation work with the marketplace.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-013 | Add reviews after recorded delivery, published ratings, and admin moderation of reviews and products. Connect rating updates to discovery. Implement the deferred unrated-product rule when it is decided. | ✅ | 2026-12-08 |
| TASK-014 | Complete the phase when product pages and search reflect changes to published ratings, and products withdrawn through moderation are unavailable for new purchases. | ✅ | 2026-12-08 |

### Implementation Phase 7

TASK-015 status: the buyer, seller, and admin journeys pass as the Postman collection against the demo database, the backend suite covers checkout concurrency and broker recovery, and the load test is recorded in `docs/course/06-Performance-Report.md`. A rehearsal on a freshly provisioned machine is still to be run before tagging the release. TASK-016 is covered by the README, `docs/course/04-API-Guide.md`, and the runbook in `docs/course/08-API-Lifecycle.md`.

- **GOAL-007**: The full marketplace is ready for release.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-015 | Run the buyer, seller, and admin journeys on a fresh environment and verify search relevance, checkout concurrency, worker retries, and recovery after an outage. | | |
| TASK-016 | Document startup, import and rebuild, monitoring, and recovery. Complete the roadmap when the release checks pass and any remaining release decisions have been recorded. | ✅ | 2026-12-08 |

## 3. Alternatives

- **ALT-001**: Build and verify one buyer workflow across database, API, and React at a time. This gives an observable result as soon as the catalog is usable.

## 4. Dependencies

- **DEP-001**: The catalog and its data come first. Search requires catalog data and indexing. Seller and admin writes require accounts and permissions.
- **DEP-002**: Discovery purchase signals require `order.paid` from checkout and `order.cancelled` from buyer cancellation. Phase 4 uses the seeded catalog and fixture changes before seller workflows are built.
- **DEP-003**: Verified reviews require delivery recorded through seller fulfillment. Moderation requires admin access.
- **DEP-004**: The shopping assistant uses the recommendation engine and current catalog data to select and explain eligible products.

## 5. Files

- **FILE-001**: `backend/`, `frontend/`, and `database/` are the implementation areas for the existing scaffold.
- **FILE-002**: `database/seeds/demo_product_catalog.sql` loads the supplied product catalog.

## 6. Testing

- **TEST-001**: Validate each phase through its visible buyer, seller, or admin workflow and run the relevant failure checks before the next dependent phase.
- **TEST-002**: At release readiness, repeat the full purchase and discovery journeys against a fresh system, including retry, cancellation, and recovery scenarios.

## 7. Risks & Assumptions

- **RISK-001**: The catalog seed depends on the catalog migration. Apply the migration before importing.
- **RISK-002**: Discovery updates may lag. Product eligibility and checkout must use current commerce data, and the pipeline must be replayable.
- **ASSUMPTION-001**: The roadmap shows build order and exit criteria. Module implementation plans will be written separately as work reaches them.

## 8. Related Specifications / Further Reading

- [Product requirements](../docs/e-market/Requirements.md)
- [Software specifications](../docs/e-market/Specifications.md)
- [Discovery features](../docs/e-market/features.md)
- [RabbitMQ events](../docs/e-market/Rabbit.md)
- [Commerce database ERD](../docs/e-market/E-Commerce.dbml)
- [Full system ERD](../docs/e-market/ERD.dbml)
- [Deferred decisions](../docs/e-market/defer.md)
