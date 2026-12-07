---
goal: 'E-Market system implementation roadmap'
version: '1.0'
date_created: '2026-12-07'
last_updated: '2026-12-07'
owner: 'E-Market'
status: 'Planned'
tags: ['feature', 'architecture', 'release']
---

# Introduction

![Status: Planned](https://img.shields.io/badge/status-Planned-blue)

E-Market starts from the existing React and FastAPI scaffold. The first deliverable is a buyer opening a real product from the 3,000-product catalog. The endpoint is one integrated release covering the buyer, seller, and admin workflows, plus discovery. Each phase below is an implementation checkpoint within that release.

## 1. Requirements & Constraints

- **REQ-001**: Use React, FastAPI, PostgreSQL, and RabbitMQ. Run the custom search service internally and use pretrained models for text and image embeddings.
- **REQ-002**: Design the database from scratch and use the supplied 3,000-product snapshot as catalog content.
- **REQ-003**: Cover browsing, search, accounts, multi-shop purchasing, fulfillment, discovery, verified reviews, and moderation.
- **CON-001**: Use simulated payments. Checkout commits commerce records even when the discovery pipeline is unavailable.
- **CON-002**: Keep the minimum-rating behavior for unrated products in [defer.md](../docs/e-market/defer.md). The decision affects that filter's acceptance check.
- **CON-003**: Shopping assistant work is deferred in [defer.md](../docs/e-market/defer.md).
- **CON-004**: Update the OpenAPI specification when an HTTP endpoint is added or its contract changes. Export the public FastAPI contract to `docs/e-market/openapi.yaml` and verify it in the same change as the endpoint.
- **CON-005**: Use SQLAlchemy ORM for PostgreSQL access in the application. Apply the versioned schema migration and demo seed through their existing database setup workflow.

## 2. Implementation Steps

### Implementation Phase 1

- **GOAL-001**: A buyer can browse the seeded catalog.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-001 | Set up PostgreSQL, create the initial catalog schema, and adapt the supplied snapshot to import products, shops, categories, prices, images, and stock. | | |
| TASK-002 | Connect React to the public catalog endpoints for category browsing and product detail. Complete the phase when a fresh database can load the catalog and the buyer can open a product with its current price, availability, and shop. | | |

### Implementation Phase 2

- **GOAL-002**: A buyer can find products through full search and typeahead.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-003 | Build BM25 search from the English catalog and connect filtered results to React. Add precomputed MiniLM product embeddings and hybrid ranking with a filtered BM25 fallback. | | |
| TASK-004 | Add typeahead and submission tracking, then connect the PostgreSQL outbox, RabbitMQ relay, and search worker. Complete the phase when search passes the relevance and recovery checks in the [search implementation plan](feature-search-1.md). | | |

### Implementation Phase 3

- **GOAL-003**: A buyer can complete and track a multi-shop purchase.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-005 | Implement accounts and permissions, seller catalog management, and admin category management. | | |
| TASK-006 | Connect the cart, checkout, simulated payment, buyer history, and seller fulfillment. Complete the phase when one purchase creates one order per shop, an eligible order can be cancelled independently, and stock or retry races cannot duplicate the purchase. | | |

### Implementation Phase 4

- **GOAL-004**: Shoppers can discover products beyond submitted search.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-007 | Connect the homepage and product-page workers to product and activity events. Build Popular, Trending, Recommended, the personalized search hint, and similar products. | | |
| TASK-008 | Verify that a product qualifies using current price and stock, paid orders contribute once, and cancellation removes its purchase signal even when events arrive out of order. | | |

### Implementation Phase 5

- **GOAL-005**: Verified reviews and moderation work with the marketplace.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-009 | Add reviews after recorded delivery, published ratings, and admin moderation of reviews and products. Connect rating updates to discovery. Implement the deferred unrated-product rule when it is decided. | | |
| TASK-010 | Complete the phase when product pages and search reflect changes to published ratings, and products withdrawn through moderation are unavailable for new purchases. | | |

### Implementation Phase 6

- **GOAL-006**: The full marketplace is ready for release.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-011 | Run the buyer, seller, and admin journeys on a fresh environment and verify search relevance, checkout concurrency, worker retries, and recovery after an outage. | | |
| TASK-012 | Document startup, import and rebuild, monitoring, and recovery. Complete the roadmap when the release checks pass and any remaining release decisions have been recorded. | | |

## 3. Alternatives

- **ALT-001**: Build and verify one buyer workflow across database, API, and React at a time. This gives an observable result as soon as the catalog is usable.

## 4. Dependencies

- **DEP-001**: The catalog and its data come first. Search requires catalog data and indexing. Seller and admin writes require accounts and permissions.
- **DEP-002**: Purchase signals require checkout events. Verified reviews require recorded delivery.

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
