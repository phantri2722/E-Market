---
goal: 'Show similar products on buyer product detail pages'
version: '1.0'
date_created: '2026-12-08'
last_updated: '2026-12-08'
owner: 'E-Market'
status: 'Completed'
tags: ['feature', 'similar-products', 'discovery', 'rabbitmq']
---

# Introduction

![Status: Completed](https://img.shields.io/badge/status-Completed-green)

This plan covers Similar Products on `feat/similar-products` under system roadmap Phase 4, TASK-007 and TASK-008. Guests and signed-in buyers can open alternatives from a product detail page. Deliver the shared MiniLM text ranking first, then add CLIP image embeddings, RabbitMQ updates, and acceptance checks. [System roadmap](feature-system-1.md) · [Similar Products design](../docs/e-market/features.md#similar-products-on-the-product-page)

## 1. Requirements & Constraints

- **REQ-001**: Return up to ten active, in-stock alternatives from the viewed product's assigned category. Exclude the viewed product. Check status, stock, and price against the live catalog on every read. An active reference product can show alternatives while it is out of stock.
- **REQ-002**: Reuse the shared 384-dimensional MiniLM product text vectors. Build normalized vectors for primary images with the pinned CLIP model. Rank by cosine similarity within each embedding space and fuse the two rankings with weights of 70% text and 30% image.
- **REQ-003**: Use the available ranking when either reference vector or candidate list is unavailable. A candidate can enter through either ranking. Return an empty section when neither ranking produces eligible candidates.
- **REQ-004**: Prepare image embeddings for the existing seed and keep them current through the product-page worker. A duplicate or old event must preserve the latest active product and primary image.
- **REQ-005**: Give Similar Products its own load on the product page. Reuse product cards, VND prices, and product detail links. A failed or empty Similar Products request leaves product details and the cart action usable.
- **CON-001**: Use React, FastAPI, SQLAlchemy ORM, PostgreSQL, RabbitMQ, NumPy, and the existing ONNX Runtime. Run exact scoring over the eligible category at the current catalog size.
- **CON-002**: Keep the search worker as the owner of shared text vectors. The product-page worker owns image preparation and retry. The public API serves stored vectors and live catalog data without contacting the broker, model, or image host during a request.
- **CON-003**: Exclude explicitly incompatible alternatives when reliable structured compatibility data becomes available. The current catalog has no such field. Use assigned-category scope for this implementation and keep compatibility claims out of the UI.
- **SEC-001**: The image worker fetches only approved catalog media. Start with HTTPS on the exact host `m.media-amazon.com` using port 443, TLS verification, and no automatic redirects, credentials, or proxy environment. Reject loopback, private, link-local, and other non-public network addresses at connection time. Stream up to 8 MiB, enforce a 10-second wall-clock download limit, and decode single-frame JPEG, PNG, or WebP images up to 20 megapixels and a maximum 20:1 aspect ratio. These limits bound memory during resizing. Treat malformed or unsupported media as unusable. Omit raw image URLs and credentials from logs.

### Public API and storefront

| Method and path | Contract |
| --- | --- |
| `GET /api/v1/products/{product_id}/similar` | Public. Reuse the catalog's product ID validation. Return `200 {items: ProductSummary[]}` in ranked order, capped at ten. An active reference with no eligible matches returns `200 {"items":[]}`. Return `404` for a missing or non-active reference, `422` for invalid IDs, and `503` for a database outage. Include `Cache-Control: no-store`. |

Register the route from `backend/discovery/similar_products/routes.py` and export the public OpenAPI file with the route change. Render up to ten cards directly below the description in the same full-width, responsive grid used on the homepage. Key the request and state by product ID, abort it on navigation, and ignore stale responses. Use a scoped loading state and retry message for an API failure. Omit the section on an empty successful response. Record a normal product view when the buyer opens an alternative through the existing detail flow.

### Ranking and live eligibility

Use the same assigned category ID as the reference for both candidate sets. Include all shops and brands within that category. Validate shared text vectors against the active MiniLM version and the live text input hash, including the assigned category name. Validate image vectors against the active CLIP version and the current `product_images.position = 0` row and its input hash. Ignore invalid, zero-norm, stale, or wrong-version vectors.

Score each modality independently against the reference and take its first 50 candidates, ordered by descending cosine similarity and then ascending numeric product ID. In fusion, a candidate contributes `weight / (60 + rank)` for each list in which it appears. Ranks start at one and absence contributes zero. Sort by fused score descending and product ID ascending. When only one list is usable, preserve its order. Hydrate in ranked order through the current catalog and recheck eligibility before returning the first ten results. Preserve the existing equal-weight search and preview ranking behavior.

### Image data and event flow

Use `Qdrant/clip-ViT-B-32-vision` at revision `e0c24ed0fa57fa3e4f97f30de74c51d944036ace` with CPU ONNX Runtime. Use its pinned preprocessing configuration for RGB conversion, bicubic resize to a 224-pixel shortest edge, center crop, rescaling, and channel normalization. Normalize the expected 512-dimensional projected image output and verify its input/output names and shape with a real-model smoke test before enabling the worker. Store the model revision and preprocessing version together. Use Pillow for image decoding and keep the model in a local cache populated by an explicit setup command. [Pinned model files](https://huggingface.co/Qdrant/clip-ViT-B-32-vision/tree/e0c24ed0fa57fa3e4f97f30de74c51d944036ace) · [Pinned preprocessing configuration](https://huggingface.co/Qdrant/clip-ViT-B-32-vision/blob/e0c24ed0fa57fa3e4f97f30de74c51d944036ace/preprocessor_config.json)

| PostgreSQL data | Use |
| --- | --- |
| `product_image_embeddings` | Implement the existing ERD entity with key `(image_id, model_version)`, a foreign key to `product_images`, SHA-256 `input_hash`, and a 512-element `real[]` vector. Hash the exact stored URL and verify the image ID separately. Enforce array shape in SQL and finite, nonzero vectors in the writer. |
| `product_image_embedding_jobs` | Keep one job per `(product_id, model_version)`, pointing to the expected image ID and input hash. Store attempts, next attempt time, lease token and expiry, and a terminal failure reason. Index due jobs by next attempt time and product ID. A changed primary image or new model version creates fresh work. |
| `processed_events` | Reuse the existing consumer and event ID key. Commit the receipt and reconciliation of durable image work together before RabbitMQ acknowledgment. |

Declare `product-page.events` and `product-page.events.dead` through the shared topology before the relay publishes events for the enabled feature. Consume existing listing and category routing keys. Apply listing events by rereading the current product, status, version, and primary image. A listing withdrawal or missing primary image clears pending work. A text-only edit with the same primary image keeps its image vector. Category events record a receipt. Current category scope is read live and the search worker refreshes the affected text vectors. Use the shared consumer for bounded retries and confirmed dead-letter handoff.

Bootstrap existing active products through the same image job reconciliation after declaring the queue. Add the idempotent `python -m scripts.backfill_product_image_embeddings` command to enqueue missing or changed inputs. Support an explicit `--retry-failed` option for unchanged inputs. The worker claims one due job at a time with a two-minute lease in a short transaction. Download, decode, and encode outside the transaction. Recheck the lease and current product status, image ID, and input hash before saving the vector and completing the job together. Schedule transient failures after 30, 60, 120, and 240 seconds. A fifth transient failure or a permanent media rejection leaves a recorded failed job. A lease that expires allows another attempt. Keep broker consumption responsive while image jobs run.

## 2. Implementation Steps

### Implementation Phase 1

- **GOAL-001**: A buyer can open Similar Products from a product page using stored MiniLM text vectors.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-001 | Add the live eligibility query, text-vector validation, response schema, and public route in `backend/discovery/similar_products/`. Reuse catalog validation and product summary hydration. Register the route in `backend/app/main.py`, export `docs/e-market/openapi.yaml`, and pass TEST-001. | ✅ | 2026-12-08 |
| TASK-002 | Add `fetchSimilarProducts` in `frontend/src/api/catalog.ts` and a `SimilarProducts` section in `frontend/src/buyer/SimilarProducts.tsx`. Mount it from `ProductDetail.tsx` and reuse `ProductCard`. Verify TEST-002 after TASK-001. | ✅ | 2026-12-08 |

### Implementation Phase 2

- **GOAL-002**: The product-page module can prepare and persist a verified primary-image vector.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-003 | Add migration `010_similar_products.sql`, SQLAlchemy models, Compose migration registration, and ERD changes for the embeddings and jobs in the data table above. Add due-job claims and input-checked writes in `backend/discovery/similar_products/image_jobs.py`. | ✅ | 2026-12-08 |
| TASK-004 | Implement bounded fetching and decoding in `backend/discovery/similar_products/images.py` and pinned ONNX inference in `image_embeddings.py`. Lock Pillow in the existing dependency files. Verify TEST-003 with generated image fixtures and the real pinned model. | ✅ | 2026-12-08 |
| TASK-005 | After TASK-003 and TASK-004, add the seed backfill command and verify that a second run reuses valid vectors. Verify TEST-004 against the same database. | ✅ | 2026-12-08 |

### Implementation Phase 3

- **GOAL-003**: Similar Products uses the fused ranking and refreshes safely after catalog changes.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-006 | Add the version-checked image read and weighted rank fusion in `backend/discovery/similar_products/` after TASK-001 and TASK-003. Verify both modalities, single-modality fallback, and unchanged search ranking with TEST-005. | ✅ | 2026-12-08 |
| TASK-007 | Add `events.py` and `worker.py` in `backend/discovery/similar_products/` after TASK-005. Register the queue and dead-letter queue in `backend/messaging/rabbitmq.py`, enable the bindings from the relay, and exercise TEST-006. | ✅ | 2026-12-08 |

### Implementation Phase 4

- **GOAL-004**: Verify buyer behavior, ranking examples, and operational recovery on the seeded catalog.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-008 | After TASK-006 and TASK-007, run TEST-007 and TEST-008. Document migration, cache setup, backfill and retry, worker startup, queue depth, and failed image counts in `README.md`. Record coverage, timings, and remaining limits in this plan. | ✅ | 2026-12-08 |

### Verification results

- Migration 010 was applied to the demo and test databases. The real pinned CLIP model produced a normalized 512-element vector. The demo backfill prepared vectors for 3,000 of 3,000 active products. A second enqueue run found zero missing or changed jobs.
- All 114 backend tests passed with PostgreSQL and RabbitMQ. The production build, Compose validation, both OpenAPI checks, and standalone Chromium checks passed. Chromium verified ten cards immediately below the description, shared grid layout, product links, retry, empty results, and the independent cart control.
- The sample used the first three in-stock product IDs in numeric order from each of four categories. Clothing used 237, 248, and 290. Shoes used 212, 214, and 220. Phones & Accessories used 230, 356, and 357. Home Décor used 203, 206, and 209. The 12 warm in-process API requests took 125.2 ms at p50 and 172.5 ms at p95. A RabbitMQ fixture image replacement reached published vector state in 67 ms with simulated inference.
- In the sample, fusion put a related ballet flat first for the Aerosoles ballet flat. It also put an LG Aristo case first for an LG Viper case. The catalog still needs structured compatibility data to distinguish model fit within the phone accessories category.

## 3. Alternatives

- **ALT-001**: A persisted list of similar product IDs would make reads cheaper and require a separate invalidation policy for stock, category, and price changes. Exact ranking over the current category keeps this slice small and makes live eligibility directly observable.
- **ALT-002**: Image inference in the public product request would make response times depend on media downloads and model readiness. The worker gives image coverage an independent retry path while text results stay usable.

## 4. Dependencies

- **DEP-001**: The buyer catalog provides product details, assigned categories, inventory, `ProductCard`, and the primary image at position zero.
- **DEP-002**: The search worker provides versioned text embeddings. Use the existing shared text backfill before running full verification.
- **DEP-003**: The product-page worker needs PostgreSQL, RabbitMQ, the local pinned CLIP cache, and access to the approved media host. Seller category and product write tools follow their own roadmap work. Use committed catalog fixture edits with outbox events to verify synchronization.

## 5. Files

- **FILE-001**: `backend/discovery/similar_products/` owns routes, ranking, image fetching, image preparation, jobs, and event reconciliation. `backend/app/main.py` registers the public endpoint.
- **FILE-002**: `database/migrations/010_similar_products.sql`, `compose.yaml`, and `docs/e-market/ERD.dbml` record the durable image data and setup.
- **FILE-003**: `backend/messaging/rabbitmq.py`, `backend/messaging/relay.py`, `scripts/backfill_product_image_embeddings.py`, `pyproject.toml`, and `uv.lock` support broker and image processing.
- **FILE-004**: `frontend/src/api/catalog.ts`, `frontend/src/buyer/ProductDetail.tsx`, and `frontend/src/buyer/SimilarProducts.tsx` integrate the buyer section.
- **FILE-005**: `tests/test_similar_products_api.py`, `tests/test_product_image_embeddings.py`, `tests/test_product_page_events.py`, `docs/e-market/openapi.yaml`, `docs/e-market/Rabbit.md`, and `README.md` cover verification and operation.

## 6. Testing

- **TEST-001**: Verify the public text endpoint with an active reference, an out-of-stock active reference, and missing, draft, withdrawn, and invalid references. Verify exclusion of the viewed product, candidates from other categories, and unavailable stock. Check live price, result cap, schema, and cache headers.
- **TEST-002**: Verify product links and the loading, empty, and retry states in the product page. Delay one request while opening another product. Verify that the older response never appears on the newer page and that the existing cart action works independently.
- **TEST-003**: Exercise successful decoding and reject oversized, unsupported, redirected, or disallowed media. Check deterministic preprocessing and valid normalized vectors with generated fixtures and the pinned ONNX model.
- **TEST-004**: Rerun backfill without duplicate jobs or fresh downloads for matching vectors. Replace a primary image during a job and verify the old result cannot publish. Check expired leases, exhausted retries, and explicit retry.
- **TEST-005**: Use deterministic vectors for text-only, image-only, both, and neither. Verify the 70/30 formula, top-50 candidate boundary, equal-score ordering, candidate union, and rejection of stale or wrong-version vectors.
- **TEST-006**: Test committed image replacement and withdrawal events, unchanged images after text edits, old and duplicate events, broker recovery, and poison events reaching the dead-letter queue. Verify final catalog eligibility and stale-image protection before and after the worker runs.
- **TEST-007**: Run the full PostgreSQL and RabbitMQ suite, production frontend build, OpenAPI checks, and isolated browser acceptance. Open alternative products from several demo categories and verify the page still works with CLIP offline.
- **TEST-008**: Compare text-only, image-only, and fused top-ten results for 12 catalog references fixed before inspection. Cover clothing, shoes, electronics, and home goods. Record example mismatches, seeded image coverage, endpoint p50 and p95 over the references, and the delay from a committed image replacement to a usable new vector. Preserve the selected weights during this check.

## 7. Risks & Assumptions

- **RISK-001**: A visually similar accessory may appear among alternatives in a broad category. Inspect those cases explicitly and avoid implying compatibility in the storefront.
- **RISK-002**: The media host can throttle downloads or return unusable images. Measure backfill coverage and retry counts. Text ranking stays available while image processing catches up.
- **RISK-003**: Image bytes can change at the same URL. Treat the recorded media reference as immutable in this slice. Publish a new URL or image record when replacing the underlying asset.
- **ASSUMPTION-001**: Show up to ten cards. Use the same assigned category, 50 candidates per ranking, and rank constant 60 as initial defaults. The 70/30 weights come from the agreed specification.

## 8. Related Specifications / Further Reading

- [System roadmap](feature-system-1.md)
- [Buyer catalog implementation plan](feature-buyer-catalog-1.md)
- [Search implementation plan and shared MiniLM embeddings](feature-search-1.md)
- [Similar Products feature design](../docs/e-market/features.md#similar-products-on-the-product-page)
- [Specifications SPEC-26 through SPEC-30](../docs/e-market/Specifications.md)
- [RabbitMQ discovery events](../docs/e-market/Rabbit.md)
