---
goal: 'Implement buyer interest vectors and the Recommended page'
version: '1.0'
date_created: '2026-12-08'
last_updated: '2026-12-08'
owner: 'E-Market'
status: 'Completed'
tags: ['feature', 'recommended', 'personalization', 'discovery']
---

# Introduction

![Status: Completed](https://img.shields.io/badge/status-Completed-green)

This plan covers Recommended on `feat/recommended`, under **Phase 4, TASK-007 and TASK-008**. It adds shopper attribution to explicit search submissions, a replay-safe worker path that maintains one interest vector per buyer, and a signed-in Recommended page. The stored profile can serve the personalized search placeholder in its own implementation plan. [System roadmap](feature-system-1.md) · [Discovery decisions](../docs/e-market/features.md)

## 1. Requirements & Constraints

- **REQ-001**: Combine normalized product and query embeddings in the existing 384-dimensional MiniLM space. Use the latest 60 UTC dates, with `base_weight × 0.5^(days_ago / 14)` for each contribution. Normalize the final weighted average before ranking by cosine similarity.
- **REQ-002**: Qualify by at least two distinct viewed products, one cart addition, or one valid paid shop order with usable product embeddings in the 60-date window. Explicit submitted searches shape a qualified buyer's vector. Search-only activity keeps the catalog fallback. A cancelled shop order loses its purchase contribution and its eligibility effect.
- **REQ-003**: Refresh the affected buyer after new activity, cancellation, evidence expiry, or a relevant change in usable embeddings. Target one minute from committed activity to a usable profile under healthy dependencies. Replay and cancellation commute to the same final profile when evaluated against the same committed state.
- **REQ-004**: Show all eligible products across pages. Rank usable embeddings first by descending cosine similarity and ascending numeric product ID for ties. Follow them with eligible products without usable embeddings in catalog order. Recheck current product status, stock, and price, including a buyer's optional per-item cap.
- **SEC-001**: Recommended and its API require a buyer JWT. Derive identity from the authenticated session. Guest activity continues to support shared discovery and carries no buyer attribution. Keep interest vectors, raw queries, and buyer identifiers out of public responses and application logs.
- **CON-001**: Use the existing React, FastAPI, SQLAlchemy ORM, PostgreSQL, and RabbitMQ stack. Reuse the pretrained, pinned MiniLM model. The search service owns inference for queries and the search worker owns the shared product embeddings. Generate the versioned public and internal OpenAPI files with the respective routes.

### Interest-vector rules

| Signal | Weight before decay | Counting and timestamp |
| --- | ---: | --- |
| Product detail view | 1 | One per buyer, product, and UTC day. Use `product_activity.occurred_at`. |
| Submitted search | 2 | One per buyer, normalized phrase, and UTC day. Use `search_submissions.occurred_at` and embed the existing normalized phrase text. |
| Cart addition | 3 | One per buyer, product, and UTC day. Use `product_activity.occurred_at`. |
| Valid paid shop order | 5 total | Split evenly across its distinct products with usable vectors. Use `payments.paid_at` in UTC. `paid`, `shipping`, and `completed` qualify when a payment exists. |

Use the inclusive window from today's UTC date through 59 dates ago. An event dated 60 days ago has expired, and a future-dated event does not enter the window. A buyer can receive a view and a cart contribution for the same product on the same day. Viewing the same product on multiple days adds evidence but counts as only one distinct product toward qualification. Separate noncancelled shop orders contribute independently. Build the weighted sum in float64 from finite unit vectors, divide by the sum of the positive weights, and normalize to unit length. A zero-norm or invalid result produces no usable profile. Never mix versions. Use only valid source evidence when determining qualification, and validate input dimensions and finite, nonzero norms before using a vector.

### Search submission attribution and event routing

Extend `POST /api/v1/search-submissions` with optional bearer authentication. Keep `submission_id` and `query` as its request body. For a buyer bearer, check the current buyer session and the configured storefront origin, then store `search_submissions.shopper_id` from that identity. For an anonymous request, store null. Reject invalid supplied authorization with `401` or `403`. A retry succeeds only when both the trimmed query and actor match the stored submission. Return the existing `409` for a different query or actor and preserve the original row and event.

Have `SearchBar` pass the resolved buyer ID to the submission client. For a resolved buyer, reuse the held bearer through the activity request helper, with `keepalive`, before search navigation. Guest submissions use the existing anonymous path. A submission sent before identity resolves can count toward shared phrase popularity without buyer attribution. Blank input, typing, previews, clicking a suggestion, pagination, and page refreshes leave submitted-search evidence unchanged. Preserve the immediate search navigation flow when telemetry fails.

Bind `search.submitted` to `homepage.events` as well as `search.events`. The event still carries only the submission ID. The search worker continues to count phrase popularity once per event. The homepage worker loads the committed submission and schedules a profile update only when `shopper_id` is present. Existing anonymous submissions remain anonymous.

### PostgreSQL storage and worker updates

Add `database/migrations/009_recommended.sql` and corresponding models and ERD entries.

| Change | Purpose |
| --- | --- |
| `shopper_profiles` | Buyer primary key and user foreign key. Store `text_model_version`, nullable `interest_embedding`, `calculated_at`, `valid_until`, `source_embedding_generation`, `requested_revision`, `built_revision`, `next_refresh_at`, and `needs_revalidation`. Use a versioned checked 384-element array and an index for due profiles. Null vector represents a profile with no usable personalization. |
| `search_phrase_embeddings` | Primary key `(phrase_id, model_version)`, foreign key to the normalized phrase, and a checked 384-element embedding array. Reuse one query vector across buyers and future reads using that same model and phrase. |
| Search submission lookup | Add a partial index on `(shopper_id, occurred_at)` for attributed submissions. Reuse the buyer foreign key already declared in migration 004. The current anonymous rows remain valid. |

The homepage event transaction keeps its existing `processed_events` receipt. After projecting a signed-in view, cart add, or order reconciliation, schedule the affected buyer and increment `requested_revision` in that same transaction. Resolve the buyer for order events through `shop_orders.checkout_id` and `checkouts.buyer_id`. Schedule cancellations even if their paid event arrives later. Set `needs_revalidation` for cancellation so the old purchase vector cannot be served after the cancellation event is processed. Ordinary updates leave the last usable, unexpired same-model vector available until the replacement is ready.

Run a profile refresh loop independently of message consumption and the five-minute Popular ranking loop. Check for due work every five seconds and coalesce repeated events for each buyer. Claim candidates in bounded batches ordered by due time and buyer ID. Read timestamped views and adds from `product_activity`, attributed searches with their `phrase_id`, and order evidence from `order_product_contributions` joined to current orders, checkouts, and payments. Continue to require the committed order status and original UTC payment date. Use recent source activity and valid orders to seed profile rows on first startup, with an idempotent initialization command for existing environments. The builder determines the first UTC expiration of included evidence and schedules a refresh for that time, even during quiet periods.

Check `search_index_state.generation`, which changes when shared product embeddings are written or the projected catalog changes. Schedule profiles with a different recorded generation in bounded batches so new and changed product vectors are picked up. Also retry missing query vectors after a bounded delay. Publish a partial result when the remaining usable evidence independently qualifies. If evidence is below the threshold, store a null vector and keep retrying only when missing inputs or an unprocessed update can still change the outcome. Prevent a stale build from overwriting a newer activity revision or embedding generation. Read evidence in a short transaction, perform query inference outside it, and condition the final profile update on the activity revision, model version, and observed embedding generation. Clear `needs_revalidation` only when that update succeeds.

### Inference and public API contracts

| Endpoint | Contract |
| --- | --- |
| `POST /internal/v1/embeddings/query` | Internal search service only. Accept `{text}` with nonempty trimmed text up to 200 characters. Reuse `BoundedQueryEncoder`. Return `{model_version, embedding}` with 384 finite normalized values or `503` if the model is unavailable, busy, or times out. Keep this contract in `openapi-search.yaml`. |
| `POST /api/v1/search-submissions` | Preserve `204` for accepted or identical replay and `409` for conflicting reuse. Document optional buyer bearer auth and `401` or `403` for invalid authenticated requests. Update `openapi.yaml`. |
| `GET /api/v1/recommended` | Buyer-authenticated `200` with `{items, next_offset, mode}`. `items` reuses `ProductSummary` and `mode` is `personalized` or `catalog`. Accept `offset` from `0` to `2147483647`, `limit` from `1` to `50` with default `24`, and optional `max_price_vnd` as a decimal string from `0` to the signed bigint maximum. Return `401` or `403` for access rejection, `422` for invalid input, and `503` for ranking or database failure. Send `Cache-Control: no-store`. |

Resolve uncached query embeddings through `SEARCH_SERVICE_URL` using the current internal request pattern and a bounded request timeout. Use the first 200 Unicode code points of the normalized phrase for inference if normalization expands the original search beyond the input limit. Use the full phrase ID for daily deduplication and caching. Validate model version and shape before writing the cache, and keep query text out of URLs and request logs. Retry query encoding outside the RabbitMQ acknowledgment path so a busy encoder cannot block product views, orders, or Popular counts. The cache retains vectors by model version. A failed query-embedding attempt can be retried without changing the search submission, its event, or phrase counts.

The Recommended route reads the current buyer profile and the live eligible catalog. Use SQLAlchemy to obtain eligible rows and corresponding shared vectors for `MODEL_VERSION`. Score usable rows with NumPy cosine similarity and use deterministic numeric ID ties. With no usable current profile, use the same eligibility query and catalog ordering. A buyer's first page reload sees the latest profile. Pagination uses the established offset behavior and reflects changes to live eligibility or to the profile between reads. Log distinct failure reasons without account identifiers. Before optimizing or building another index, measure page latency and profile lag on the seeded catalog.

### Storefront behavior

Add `/recommended` and a **Recommended** link for signed-in buyers. Direct guest navigation prompts sign-in and links to Popular without fetching the protected endpoint. Signed-in buyers with insufficient activity can browse the eligible catalog under **Browse products** and see a short activity explanation. Qualified buyers see the ranked catalog. Reuse the existing product cards, VND formatting, and price controls. Preserve the per-item maximum in links, reset pagination when it changes, and apply it to both modes. Show loading, no eligible products, and retryable errors. For ranking failure use the existing “Recommendations are temporarily unavailable” text and a Popular link.

## 2. Implementation Steps

### Implementation Phase 1

- **GOAL-001**: Explicit searches retain valid buyer attribution where available, and homepage updates can be scheduled from every relevant event without affecting Popular or search phrase counts.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-001 | Add `database/migrations/009_recommended.sql`, corresponding ORM mappings in `backend/discovery/{homepage,search}/models.py`, the migration mount in `compose.yaml`, and storage definitions in `docs/e-market/ERD.dbml`. Verify migration and constraints with TEST-001. | ✅ | 2026-12-08 |
| TASK-002 | After TASK-001, update `record_submission` and `/search-submissions` in `backend/discovery/search/{submissions,routes}.py`. Update `postBuyerActivity`, `captureSearchSubmission`, `SearchBar`, and the app's account wiring in React. Implement optional authenticated attribution and actor-scoped replay. Run TEST-002. | ✅ | 2026-12-08 |
| TASK-003 | After TASK-001 and TASK-002, update `backend/messaging/rabbitmq.py` and `backend/discovery/homepage/events.py` to schedule buyer refreshes through `request_profile_refresh` in `profile_queries.py`. Keep scheduling and per-consumer event receipts transactional. Run TEST-003. | ✅ | 2026-12-08 |

### Implementation Phase 2

- **GOAL-002**: The homepage worker calculates correct, versioned interest vectors, refreshes affected buyers, and recovers from unavailable embeddings.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-004 | After TASK-001, define the internal embedding schema in `backend/discovery/search/schemas.py`, add the endpoint in `main.py`, and add the bounded client and phrase cache handling in `backend/discovery/homepage/query_embeddings.py`. Export `openapi-search.yaml` and run TEST-004. | ✅ | 2026-12-08 |
| TASK-005 | After TASK-003 and TASK-004, add `build_interest_vector` in `backend/discovery/homepage/profiles.py` and the evidence, scheduling, and conditional write operations in `profile_queries.py`. Add `maintain_profiles` to `profile_worker.py`, start it from `worker.py`, and add `scripts/initialize_shopper_profiles.py` for existing activity. Run TEST-005 and TEST-006. | ✅ | 2026-12-08 |

### Implementation Phase 3

- **GOAL-003**: Buyers can browse Recommended with live catalog eligibility, price filtering, the catalog fallback, and the ranking-failure state.

| Task | Description | Completed | Date |
| --- | --- | --- | --- |
| TASK-006 | After TASK-005, implement `list_recommended_products` in `backend/discovery/homepage/queries.py` and the request and response contract in `schemas.py` and `routes.py`. Apply private no-store handling in `backend/app/main.py`, export `docs/e-market/openapi.yaml`, and run TEST-007. | ✅ | 2026-12-08 |
| TASK-007 | After TASK-006, implement `frontend/src/api/recommended.ts`, `frontend/src/buyer/RecommendedPage.tsx`, and routing and navigation in `frontend/src/main.tsx`. Use the existing storefront cards and styles. Document startup, existing activity, and recovery in `README.md`. Run TEST-008 and TEST-009 and record measured results in this plan. | ✅ | 2026-12-08 |

## 3. Alternatives

- **ALT-001**: Recalculate on each Recommended page request to make changes visible as soon as possible. Use a stored buyer profile so repeated browsing reuses the computation and inference failure stays outside most reads.
- **ALT-002**: Build separate short-term and long-term vectors to capture parallel shopping interests. Start with a single vector and a bounded recency window so each contribution, expiry, and cancellation can be inspected and tested.
- **ALT-003**: Train a new query and product model on marketplace interactions. Reuse the existing MiniLM space and approved weights so Recommended works with the seeded catalog and the activity people generate during use.

## 4. Dependencies

- **DEP-001**: Popular's homepage worker stores product activity and reconciled order contributions in PostgreSQL. Checkout and orders already publish paid and cancellation events. Search already persists normalized phrases and submission timestamps.
- **DEP-002**: Shared product embeddings and catalog generation tracking come from the search worker. The internal search service exposes bounded MiniLM query inference for uncached phrases.
- **DEP-003**: The public storefront uses the existing buyer session and storefront origin validation. The personalized placeholder can reuse the stored profile during its follow-up work.

## 5. Files

- **FILE-001**: `database/migrations/009_recommended.sql`, `compose.yaml`, and `docs/e-market/ERD.dbml` provision profile and phrase embedding storage.
- **FILE-002**: `backend/discovery/homepage/{models,events,profiles,profile_queries,profile_worker,query_embeddings,queries,routes,schemas,worker}.py` implement profile construction and Recommended serving.
- **FILE-003**: `backend/discovery/search/{models,submissions,routes,main,schemas}.py`, `backend/messaging/rabbitmq.py`, and `backend/app/main.py` implement attribution, internal inference, and route behavior.
- **FILE-004**: `frontend/src/api/{accounts,search,recommended}.ts`, `frontend/src/buyer/{SearchBar,RecommendedPage}.tsx`, and `frontend/src/main.tsx` implement the storefront changes.
- **FILE-005**: `scripts/initialize_shopper_profiles.py`, `tests/{test_interest_profiles,test_recommended_api}.py`, `docs/e-market/{openapi,openapi-search}.yaml`, and `README.md` cover initialization, verification, and the API documentation.

## 6. Testing

- **TEST-001**: Apply migration 009 to a database with migration 008 and to a fresh seeded database. Verify profile ownership, one profile per buyer, model-specific phrase vector uniqueness, 384-element constraints, and that existing anonymous submissions remain readable.
- **TEST-002**: Record buyer and guest submissions using the real endpoint, repeat the same ID with the same and different actors, and check wrong origin and invalid bearer handling. Verify exactly one outbox event and that full search, previews, and existing phrase counts continue to work.
- **TEST-003**: Deliver view, cart add, search, paid, and cancelled events through RabbitMQ. Verify duplicate events do not enqueue extra work, guest activity leaves profiles untouched, phrase-count and homepage consumers receive independent copies, and paid/cancelled event ordering produces the same final profile.
- **TEST-004**: Test internal query embedding with deterministic vectors and unavailable, busy, invalid, and wrong-model replies. Verify same-phrase reuse across buyers, successful retry, and that caching never introduces a different model into the current vector.
- **TEST-005**: Use known orthogonal vectors and a fixed UTC date to verify weights 1/2/3/5, the 14-day half-life, inclusion of age 59, exclusion of age 60 and future dates, daily deduplication, normalized output, and equal splitting across the usable items of a paid shop order. Verify search-only activity and repeated views of one product leave the buyer unqualified.
- **TEST-006**: Verify rebuild on activity, cancellation, expiry, missing or rewritten embeddings, and model-version changes. Use independent database sessions to confirm a stale refresh cannot overwrite newer activity or resurrect a cancelled order. Measure refresh delay under a representative healthy test workload and verify recovery after an encoder error without delaying Popular.
- **TEST-007**: Verify buyer isolation, no-store, score and ID ordering, all eligible rows across pages, missing vectors last, inclusive price cap, live withdrawal and stock changes, catalog fallback, and `503` ranking failure. Measure representative page reads on the 3,000-product seed.
- **TEST-008**: In an isolated headless browser, verify guest sign-in flow, buyer catalog fallback, personalized ranking, price filter and pagination, submitted-search influence, and cancellation recovery. Verify the existing Trending dropdown still works.
- **TEST-009**: Run the full PostgreSQL and RabbitMQ regression suite, frontend production build, `docker compose config --quiet`, and `uv run --locked python -m scripts.export_openapi --check`. Verify public and internal exports with dependencies unreachable.

### Verification results

- The PostgreSQL and RabbitMQ regression suite passed 103 tests. The frontend production build, Compose configuration check, and both OpenAPI checks passed. The schema exports also passed with runtime dependencies unreachable.
- An isolated headless storefront on the 3,000-product seed verified guest access, buyer fallback, pagination, the price cap, search attribution and results, activity-driven ranking, cancellation, and Trending. With deterministic query embeddings, the first qualifying cart event reached a usable profile in 4.23 seconds in this run. A separate smoke test verified that the pinned MiniLM model returned two finite, normalized 384-dimensional vectors.
- On the same seed with 3,000 stored synthetic product vectors, twelve direct ranking calls for 24 products had a median of 391.9 ms. This measurement includes the database read and ranking and excludes HTTP and browser time.

## 7. Risks & Assumptions

- **RISK-001**: A new cancellation can make a stored vector stale. Block that profile after the homepage cancellation transaction commits until a matching rebuild succeeds. Keep unrelated activity and existing Popular ranking publication independent.
- **RISK-002**: Search retries or missing embeddings can skew the profile. Deduplicate by actor, normalized phrase, and UTC date. Retry unavailable inputs without adding synthetic vectors and recompute when they become available.
- **RISK-003**: One vector can blend unrelated interests. Keep the agreed formula simple and compare against the default catalog order using representative buyer journeys before changing weights or adding multiple profiles.
- **ASSUMPTION-001**: The active MiniLM model is the existing pinned search model. Search phrase and product vectors use that same version, dimension, and normalization.
- **ASSUMPTION-002**: Use a five-second polling interval and 24-item pages as initial implementation defaults. The one-minute delay is an operating target under healthy dependencies. The personalized search placeholder has a separate implementation plan.

## 8. Related Specifications / Further Reading

- [System roadmap](feature-system-1.md)
- [Popular implementation plan](feature-popular-1.md)
- [Discovery decisions](../docs/e-market/features.md)
- [Marketplace requirements](../docs/e-market/Requirements.md)
- [Marketplace specifications](../docs/e-market/Specifications.md)
- [RabbitMQ event contract](../docs/e-market/Rabbit.md)
- [Full-system ERD](../docs/e-market/ERD.dbml)
