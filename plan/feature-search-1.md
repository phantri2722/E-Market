---
goal: 'Implement buyer search, typeahead, and catalog indexing'
version: '1.0'
date_created: '2026-12-07'
last_updated: '2026-12-07'
owner: 'E-Market'
status: 'Planned'
tags: ['feature', 'search', 'rabbitmq']
---

# Introduction

![Status: Planned](https://img.shields.io/badge/status-Planned-blue)

This plan covers **Phase 2, TASK-003 and TASK-004** of the [system roadmap](feature-system-1.md). It starts with the public buyer catalog and the 3,000 seeded products. It ends with a shopper submitting a search or choosing a preview, and with a committed catalog change reaching the search index through the PostgreSQL outbox and RabbitMQ.

The public FastAPI app serves React. A separate, internal FastAPI search process ranks products. A relay publishes outbox records, and a search worker owns both the rebuildable catalog index and the shared, durable MiniLM embeddings.

## 1. Requirements & Constraints

- **REQ-001**: Submit any nonempty trimmed query and combine BM25 and MiniLM cosine-similarity rankings with reciprocal rank fusion. Apply identical category, price, brand, and seller-province constraints to both paths.
- **REQ-002**: Return filtered BM25 results when semantic retrieval is unavailable or exceeds its deadline. Show the current catalog price, availability, and product status even if ranking data is older.
- **REQ-003**: Show debounced product previews and category matches. Category matches ignore case and accents. Honor the one-, two-, and three-character preview rules.
- **REQ-004**: Capture explicitly submitted searches once and update normalized phrase counts through RabbitMQ. Preserve catalog and search-submission commits during broker downtime.
- **REQ-005**: Build the index from the existing seed without waiting for historical events. Apply catalog changes idempotently and support an explicit index rebuild.
- **REQ-006**: Compare the rule-based baseline, BM25, semantic-only, and hybrid search on the same held-out queries using graded relevance and NDCG@5.
- **CON-001**: Use SQLAlchemy ORM expressions and the existing session infrastructure. Keep the public buyer catalog contract and reuse its product card response shape.
- **CON-002**: Implement retrieval and fusion in our own service. Use pretrained `sentence-transformers/all-MiniLM-L6-v2` with English embedding inputs under ASM-24. Pin the model revision and input format in implementation. Exact cosine scoring is the initial approach for this catalog size.
- **CON-003**: This branch adds search reads and event infrastructure. Seller/admin write endpoints are scheduled later. Exercise the catalog-to-index flow with a test transaction that edits the product or category and writes its outbox event together. Reuse that event helper when the production write endpoints are added.
- **CON-004**: This slice uses a generic search hint. Personalized hints, Trending, popularity production, recommendations, image similarity, and ratings stay on their roadmap phases. Preview ties use existing popularity scores if available and zero until that data is produced. The shopping assistant remains deferred.
- **SEC-001**: Leave RabbitMQ, PostgreSQL, and the search service on internal or loopback interfaces. Expose the public search routes through the existing FastAPI app. Bound query length, pagination, inference concurrency, and broker timeouts. Keep raw queries and credentials out of application logs and use parameter binding for lookups.

### Public API contract

| Method and path | Input | Success |
| --- | --- | --- |
| `GET /api/search` | Required `q` after trimming. Optional `category`, `min_price_vnd`, `max_price_vnd`, `brand`, `province_code`, `limit`, and `offset`. | 200 with `{items: ProductSummary[], next_offset: number or null}` in ranked order. The response shape matches the catalog list. |
| `GET /api/search/previews` | Required `q` after trimming and optional `category` for product scope. | 200 with `{products: ProductSummary[], categories: CategorySummary[]}`, capped at six products and five categories. Category suggestions search the whole tree. |
| `POST /api/search-submissions` | JSON `{submission_id: UUID, query: string}` created by the browser at each explicit submission. | 204 after storing the submission and outbox event. An identical retry returns 204. Reusing an ID for a different trimmed query returns 409. |

- Use 1–200 Unicode code points for trimmed queries and reject control characters. The frontend sends no request for a blank input. A nonempty query containing only punctuation may return an empty result. Reuse catalog slug validation. A well-formed unknown category returns 404, and an existing category includes all descendants.
- Price bounds are nonnegative decimal strings within PostgreSQL bigint range and inclusive. A lower bound exceeding the upper returns 422. Brand matches an exact trimmed name ignoring case. A missing brand cannot match a named filter. Province codes are exact strings, preserving leading zeroes. Cap brand and province input lengths at 100 and 16 respectively.
- Default to 24 results per page and allow 1–60. Accept `offset` from 0 through 400. Start with up to 200 candidates per retrieval path. Apply offset after fusion and current eligibility checks, return the next offset only when another result is available, and return an empty page beyond the result window. Each request sees live catalog data.
- Active products with zero stock remain visible in search with `in_stock: false`, consistent with catalog browsing. Draft and withdrawn products are omitted. Apply current filters to candidate IDs before ranking and revalidate returned IDs before serializing the public response. Hydrate cards in rank order through the existing catalog code.
- Public reads include `Cache-Control: no-store`. Invalid parameters return 422. A missing usable index, unavailable search process, or unavailable PostgreSQL returns 503 with a generic detail message. A semantic-only failure stays a successful HTTP response. Submission logging is independent of result fetching.
- Add internal `POST /internal/search` and `POST /internal/search/previews` to return ranked IDs and category suggestions. Give the public-to-internal client a finite deadline and use the catalog response models at the public boundary.

### Ranking and preview rules

| Area | Initial implementation |
| --- | --- |
| BM25 | Tokenize normalized product title, assigned category name, brand, and description. Normalize case and accents and split on non-alphanumeric characters. Index the active corpus and rank only the allowed candidate IDs. Start with `k1 = 1.2` and `b = 0.75`, positive matches only, and ascending product ID for equal scores. |
| Semantic | Use the English title, assigned category’s English name, optional English brand label, and whitespace-collapsed English description in that order. Preserve product model identifiers. Limit the combined input to the model tokenizer budget so the title and structured fields take priority. Normalize vectors and use dot product for exact cosine scoring. Rank only eligible, model-matching, current-input vectors, with ascending product ID for equal scores. |
| Full fusion | Deduplicate by product ID and sum `1 / (60 + rank)` over the keyword and semantic lists using one-based ranks. An absent candidate contributes zero for that list. Use ascending product ID for equal fused scores. If semantic retrieval fails, preserve the filtered BM25 order. |
| Product previews | One trimmed character returns no products. Two characters match word starts in the title, with popularity descending and then ID ascending. From three characters, fuse title-prefix, BM25, and semantic ranks with the same rank constant, using up to 20 candidates from each path. Keep the strongest prefix match in the preview when an unfinished word would otherwise disappear from the displayed set. |
| Category previews | Normalize case and accents. Rank exact name matches first, then a prefix at the start of the name, then a prefix at the start of a later word. Break ties by normalized name, then slug. Use current categories from PostgreSQL. |

Treat the values above as initial settings. Start with a 250 ms client debounce, a 250 ms full-search semantic budget, and a 120 ms preview semantic budget. Keep one inference in flight per search process initially. If it is busy or the model is still loading, use the fallback immediately. Run inference outside the request event loop and keep the concurrency slot occupied until timed-out work has actually finished.

Read the English category name in `categories.name` for category previews and embedding input. The catalog work on `feat/catalog` supplies the English browsing labels. Continue using its existing slugs in category links. Use English text from the catalog for the product title and description. If a product lacks the English text it needs, keep it available to keyword search while its semantic vector is unavailable.

Use the brand’s official English spelling in `products.brand` for display, filtering, keyword retrieval, and embeddings. Keep the field nullable when the seed or seller supplies no brand.

Treat shopper queries as English. Send the trimmed query directly to MiniLM for semantic ranking and apply the usual lexical normalization for BM25 and typeahead. Language detection and translation are outside this slice.

For the evaluation baseline, rank exact normalized product names first, then matches in the name, category, or brand, then description-only matches. Resolve ties by available popularity and ascending product ID.

### Persistence and event flow

| Data or process | Responsibility |
| --- | --- |
| PostgreSQL migration | Add `outbox_events`, `processed_events`, `search_phrases`, `search_submissions`, `daily_search_phrase_counts`, and `product_text_embeddings`, following the system ERD. Add a rebuildable `search_documents` projection and one search generation row. Store a unique submission UUID. Use UTC dates for phrase counts. |
| Outbox producers | Add `append_event(session, ...)` under `backend/messaging/`. Flush the source record and outbox row in the same transaction. Keep the existing routing keys `listing.created`, `listing.updated`, and `listing.withdrawn` on the wire. Carry `product_id` and source version in their payloads. Category events carry category ID and version. `search.submitted` carries submission ID. |
| Relay | Publish persistent messages to `discovery.events` using mandatory routing and publisher confirms. Mark published only after confirmation and successful routing. Keep returned, uncertain, and failed entries pending, with the same event ID. Run a single relay locally. Use bounded polling and a broker timeout so a stalled publish does not tie up a database transaction indefinitely. |
| Topology and worker | Declare durable `search.events` for product/category events and submitted searches. Define homepage and product-page bindings in topology and enable their queues when their workers can consume them. In search, acknowledge after the durable update and the `(consumer, event_id)` receipt commit. Retries keep the same event ID and use bounded backoff. Start with five total processing attempts and a search dead-letter queue with confirmed routing. |
| Replay and rebuild | Read current product and category rows for each event. Recheck the product and assigned category versions before writing the projection, then use the current embedding input hash to reject stale vector writes. On withdrawal, keep a versioned inactive projection so late events cannot restore it. Bootstrap or rebuild using the same guarded writes against the current catalog. Commit lexical projection changes independently from inference, recording a durable need for a vector when it is missing. |
| Embedding maintenance | The worker retries missing or failed vectors separately. Encode outside the database transaction. Write only if the model version and input hash still match the current projection. A category rename updates browsing and previews and refreshes directly assigned product vectors. A category move changes live scope. Reuse the vector when its English input is unchanged. |
| Search process | Load one immutable snapshot of search documents, BM25 statistics, and matching vectors. Poll the durable generation once per second using a consistent PostgreSQL snapshot for rebuilds. Swap the in-process index only after a complete load. Serve the last usable snapshot if refresh fails while the catalog can still verify eligibility. |
| Observability | Report unpublished outbox count, oldest unpublished age, queue depth, and relay/worker failures in structured local output. Record index generation, model readiness, semantic fallback counts, and rebuild time. Measure the time from a committed fixture edit to visible search results. |

Normalize submitted phrases with Unicode NFKC, case folding, and collapsed whitespace. Store the trimmed query with its submission record and keep guest identity null in this slice. The worker increments the phrase’s UTC-day count once per unique event. `GET /api/search`, preview requests, a blank submit, page refreshes, pagination, and filter changes produce no submission event. A capture failure does not block results.

## 2. Implementation Steps

### Implementation Phase 1

- **GOAL-001**: A seeded database can accept a search submission and deliver its event reliably.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-001 | Create the next database migration for search and messaging and add ORM mappings in `backend/messaging/models.py` and `backend/discovery/search/models.py`. Use the next migration number after the catalog changes are available. Mount the migration in order for fresh Compose volumes and document applying it once with `psql -v ON_ERROR_STOP=1` on existing volumes. Add a Compose RabbitMQ service and record AMQP and model runtime dependencies in `pyproject.toml` and `uv.lock`. | | |
| TASK-002 | Implement `append_event`, queue bindings, and the relay under `backend/messaging/`. Implement confirm and mandatory-route handling, retry and dead-letter policy, and backlog/failure reporting. Verify PostgreSQL rollback and broker outage behavior before adding rankers. | | |
| TASK-003 | Implement `record_submission` and the phrase-count worker handler under `backend/discovery/search/`. Persist the submission and event atomically, validate UUID reuse, and verify duplicates and UTC counts. | | |

### Implementation Phase 2

- **GOAL-002**: Search can rank the seed, follow catalog changes, and rebuild its index.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-004 | Add `scripts/rebuild_search_index.py`, search projection logic, and a search worker entry point. Bootstrap from the seeded catalog after the English category and brand labels from `feat/catalog` are available. Wire product create, edit, withdrawal, category rename, and category move handlers. Keep version and input checks in PostgreSQL, and expose a durable index generation for the read process. | | |
| TASK-005 | Implement BM25, prefix ranking, category matching, exact cosine scoring, and rank fusion under `backend/discovery/search/`. Add a MiniLM adapter with bounded execution and a deterministic fake encoder for tests. Bootstrap keyword ranking before all embeddings are ready. | | |
| TASK-006 | Implement the internal routes in `backend/discovery/search/main.py` and the public routes in `backend/discovery/search/routes.py`. Register the public router in `backend/app/main.py`. Reuse an ORM catalog operation to hydrate ranked product IDs and recheck current filters. Connect the submission route to TASK-003. | | |

### Implementation Phase 3

- **GOAL-003**: Shoppers can use submitted search and typeahead through React, with current API specifications.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-007 | Add `frontend/src/api/search.ts`, `frontend/src/buyer/SearchBar.tsx`, and `frontend/src/buyer/SearchResults.tsx`. Add a shareable `/search?q=…` URL, filters and paged results. Use a placeholder for the generic hint. Send one submission POST on Enter or Search, debounce previews by 250 ms, cancel stale requests, and prevent late responses from replacing results for newer input. Open product previews at their detail URL and category previews at their browse URL. Support keyboard selection and dismissal. | | |
| TASK-008 | Generate the updated public `docs/e-market/openapi.yaml` and a separate `docs/e-market/openapi-search.yaml` for the internal service using `scripts/export_openapi.py`. Check both files against their apps without PostgreSQL or RabbitMQ connectivity. Document service startup, indexing, and rebuild commands in `README.md`. | | |

### Implementation Phase 4

- **GOAL-004**: Search passes integration, fallback, recovery, and relevance checks.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-009 | Add ranking tests, PostgreSQL/RabbitMQ integration tests, and buyer-flow verification. Test the full search path from the seed, a committed catalog change and replay, a cold or timed-out semantic backend, and a broker outage with eventual recovery. Run the frontend build and both OpenAPI checks. | | |
| TASK-010 | Create `tests/fixtures/search_relevance.json` and `scripts/evaluate_search.py`. Use 30 held-out English queries spanning exact titles, brands, paraphrases, partial product names, category/filter combinations, and no-match requests. Pool the top 10 results per method under identical filters and have relevance graded from 0 to 3 without showing the retrieval method. Report NDCG@5 per method and inspect poor cases. Report no-match behavior separately for queries with no relevant candidates. Keep evaluation queries separate from tuning. | | |

## 3. Alternatives

- **ALT-001**: Use a rebuildable PostgreSQL projection and an in-process search snapshot. The committed catalog and embeddings stay durable while the read process has the index needed to score each query.
- **ALT-002**: Use exact cosine scoring initially. At the current catalog size it gives a straightforward reference for relevance and latency measurements before deciding whether an approximate index is necessary.

## 4. Dependencies

- **DEP-001**: Reuse the completed [buyer catalog](feature-buyer-catalog-1.md), [catalog migration](../database/migrations/001_catalog.sql), [demo seed](../database/seeds/demo_product_catalog.sql), and public API startup.
- **DEP-002**: TASK-002 and TASK-003 depend on TASK-001. TASK-004 depends on the schema and event contract. Ranking work in TASK-005 can start against fixtures while TASK-004 is underway. API integration requires TASK-003 through TASK-005. The React work can start from the contract, and OpenAPI export follows route registration.
- **DEP-003**: Full verification requires an isolated PostgreSQL database and RabbitMQ. The deterministic encoder covers failure paths, and the real pretrained model is required for the final relevance report.
- **DEP-004**: Wait for the English category and brand work on `feat/catalog` before starting implementation. Use the resulting catalog and migration order for search setup and verification.

## 5. Files

- **FILE-001**: `compose.yaml`, the new search migration in `database/migrations/`, `pyproject.toml`, `uv.lock`, and `backend/messaging/` own local infrastructure, search persistence, and message delivery.
- **FILE-002**: `backend/discovery/search/`, `backend/commerce/catalog/queries.py`, and `backend/app/main.py` own the search worker, ranking, catalog hydration, and route registration.
- **FILE-003**: `frontend/src/api/search.ts`, `frontend/src/buyer/`, and `frontend/src/main.tsx` own search form, previews, results, and navigation.
- **FILE-004**: `scripts/rebuild_search_index.py`, `scripts/evaluate_search.py`, `scripts/export_openapi.py`, `tests/`, `README.md`, and both OpenAPI files support operation and verification.

## 6. Testing

- **TEST-001**: Bootstrap 3,000 seeded products. Verify title, brand, and category edits appear, category moves change descendant scope, and withdrawal stays effective when an older event is replayed. Rebuild and compare the resulting index with current catalog eligibility.
- **TEST-002**: Test one-character submitted search, all preview lengths, ranked category prefix variants, stale preview response suppression, keyboard interaction, paging, and preserved filters. Verify empty submissions, refresh, previews, and pagination create no submission events.
- **TEST-003**: Force lexical/semantic disagreement, exact ties, missing embeddings, a busy encoder, and a timeout. Assert deterministic fusion and unchanged filters on keyword fallback. Confirm current stock, price, brand, and province checks hold with stale ranking data.
- **TEST-004**: Force the broker offline, confirm the source edit and outbox commit, and verify eventual recovery. Exercise unroutable publishes, relay and worker redelivery, category and product updates out of order, and a poison event reaching dead-letter handling.
- **TEST-005**: Verify one phrase count for the same event delivered repeatedly, and zero events for a rolled-back submission. Verify repeated UUIDs with changed input return 409.
- **TEST-006**: Run the four-method NDCG@5 comparison using identical allowed candidates and judged pools. Record local latency and index freshness observations, the production build, and the public and internal OpenAPI checks.
- **TEST-007**: Using the English catalog, verify that category previews and encoder inputs use the existing English labels. Check that search cards, keyword retrieval, filters, and encoder input use the same English brand label when supplied. Confirm unnamed brands remain null, existing slugs still resolve, and a category rename changes the input hash for directly assigned products.

## 7. Risks & Assumptions

- **RISK-001**: The specified MiniLM checkpoint is labeled English. Keep its input in English and measure semantic retrieval separately from BM25. [MiniLM model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)
- **RISK-002**: RabbitMQ can confirm an unroutable message. Require successful routing as well as a publisher confirm before clearing the outbox row. [RabbitMQ publisher confirms](https://www.rabbitmq.com/docs/confirms#when-publishes-are-confirmed)
- **RISK-003**: A stale index can temporarily miss a new match. Current catalog filters and response hydration prevent an obsolete price, wrong filter match, or withdrawn product from being shown.
- **ASSUMPTION-001**: Retrieve and test with the initial tuning values above. Treat the budgets, candidate counts, retry delays, and freshness measurements as starting points. Set production thresholds after measuring real model load and queue behavior.
- **ASSUMPTION-002**: Review ratings and personalization have their own later implementations. This plan preserves the current deferred decisions in [defer.md](../docs/e-market/defer.md).

## 8. Related Specifications / Further Reading

- [System roadmap](feature-system-1.md)
- [Discovery feature decisions](../docs/e-market/features.md)
- [Assumptions, including ASM-24](../docs/e-market/Assumptions.md)
- [Software specifications](../docs/e-market/Specifications.md)
- [RabbitMQ discovery events](../docs/e-market/Rabbit.md)
- [Whole-system ERD](../docs/e-market/ERD.dbml)
- [Public buyer catalog contract](../docs/e-market/openapi.yaml)
