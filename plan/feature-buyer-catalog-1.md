---
goal: 'Implement public buyer catalog browsing and product details'
version: '1.0'
date_created: '2026-12-07'
last_updated: '2026-12-07'
owner: 'E-Market'
status: 'Completed'
tags: ['feature', 'catalog', 'buyer']
---

# Introduction

![Status: Completed](https://img.shields.io/badge/status-Completed-brightgreen)

This plan implements **Phase 1, TASK-002** of the [system roadmap](feature-system-1.md). A guest can browse the seeded catalog by category and open a product page. The catalog SQL migration, the 3,000-product SQL seed, the public FastAPI app, and the React storefront shell are already present. The first demo runs against PostgreSQL with four shops and 12 leaf categories.

## 1. Requirements & Constraints

- **REQ-001**: A guest can browse the category hierarchy and view published products across all categories or within a selected category and its descendants.
- **REQ-002**: Product pages show the name, description, brand when provided, ordered photos, shop name and province code, current VND price, and current availability.
- **REQ-003**: An active product with zero stock remains visible with an out-of-stock state. Draft, withdrawn, and nonexistent products return the same public 404 for detail and never appear in the collection.
- **REQ-004**: A shopper can open or refresh a category or product URL and use browser Back to return to the prior catalog page.
- **SEC-001**: Use SQLAlchemy bound parameters and validate all public inputs. Return public response fields only. Keep credentials and raw database errors out of responses and frontend configuration.
- **CON-001**: Reuse the catalog schema, seed, public FastAPI app, TypeScript frontend, and Vite proxy. All reads use current PostgreSQL data. This slice covers public read workflows. Search and typeahead, seller/admin writes, authentication, cart, recommendations, and RabbitMQ events follow the system roadmap.
- **CON-002**: The term product identifies one shop’s offer. Use the E-Market product ID in public URLs and omit Amazon import identifiers from responses.
- **CON-003**: Design the public contract before coding. Include the generated `docs/e-market/openapi.yaml` with the endpoint implementation, and refresh it whenever the public API contract changes.
- **CON-004**: Use SQLAlchemy ORM models and expressions for application data access. The versioned catalog migration creates the schema and the existing seed loads demo data. ORM mappings target those tables.

### Public API contract

Responses use snake_case JSON keys. Successful catalog responses include `Cache-Control: no-store`. IDs and `unit_price_vnd` are decimal strings to preserve PostgreSQL bigint values in JavaScript. `in_stock` is a boolean derived from inventory quantity greater than zero. Nullable response fields use explicit JSON `null`.

| Method and path | Request and behavior | Success shape |
| --- | --- | --- |
| `GET /api/v1/categories` | Public. Return category nodes, ordered by name then slug, for the client to assemble using `parent_slug`. A root has a null parent slug. | `{ "items": [Category] }` |
| `GET /api/v1/products` | Public. Optional exact `category` slug, including all descendants. A well-formed unknown slug returns 404. Use `limit` from 1 to 60, default 24, and `offset` from 0 to 9,007,199,254,740,991, default 0. Order by product ID ascending. A known category or valid offset with no matching products returns an empty page. | `{ "items": [ProductSummary], "next_offset": number or null }` |
| `GET /api/v1/products/{product_id}` | Public. Read one active product by its positive int64 ID. Return 404 for unknown, draft, or withdrawn products. | `ProductDetail` |

| Shape | Fields |
| --- | --- |
| `Category` | `slug`, `name`, `parent_slug` |
| `ShopSummary` | `name`, `province_code` |
| `ProductSummary` | `id`, `name`, nullable `brand`, `category_slug`, `shop`, `unit_price_vnd`, `in_stock`, nullable `primary_image_url` |
| `ProductDetail` | All summary fields, plus `description`, `category_name`, and `image_urls` ordered by position |

Category input is 1 to 100 characters using lowercase ASCII letters, digits, and single hyphens between segments. Malformed parameters return FastAPI 422. Missing resources use `{"detail":"Category not found"}` or `{"detail":"Product not found"}`. Connection failure or a bounded read timeout returns 503 with `{"detail":"Catalog temporarily unavailable"}`. Unexpected failures use the application's generic 500 response.

## 2. Implementation Steps

### Implementation Phase 1

- **GOAL-001**: The public API can read the catalog from PostgreSQL while its process health route remains usable.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-001 | Add SQLAlchemy 2.x and the Psycopg 3 driver to `pyproject.toml` and update `uv.lock`. In `backend/app/database.py`, define a declarative `Base`, a lazily initialized engine and session factory, and a `get_session` dependency that closes each request's session. Configure `DATABASE_URL` for the `postgresql+psycopg` dialect with 3-second connection, pool acquisition, and statement timeouts. Keep connection setup lazy so application import, health, and OpenAPI export work without PostgreSQL. | ✅ | 2026-12-07 |
| TASK-002 | Map `Shop`, `Category`, `Product`, `Inventory`, and `ProductImage` in `backend/commerce/catalog/models.py` using `Mapped` and `mapped_column`. Match the existing SQL table names, column types, nullability, and foreign keys. Declare the relationships used for category, shop, inventory, and ordered image reads. Keep Pydantic response models in `schemas.py`. Use synchronous routes with the ORM session dependency, declare operation IDs and applicable errors, and register the catalog router in `backend/app/main.py` alongside the current health route. | ✅ | 2026-12-07 |

### Implementation Phase 2

- **GOAL-002**: The three catalog endpoints return stable, bounded, current results.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-003 | Implement `list_categories` in `backend/commerce/catalog/queries.py` with an ORM `select` and a left join to an aliased `Category` for the parent slug. Return one item per category and expose it through `routes.py`. | ✅ | 2026-12-07 |
| TASK-004 | Implement `list_products` in `queries.py` using ORM expressions. Resolve the supplied category slug and build a recursive CTE with `UNION` on category IDs to collect distinct descendants. Select active products with shop, price, inventory, and the image at position zero. Treat missing stock as unavailable and a missing primary image as null. Fetch `limit + 1` rows ordered by ID and emit `offset + limit` only when another page exists. | ✅ | 2026-12-07 |
| TASK-005 | Implement `get_product` in `queries.py` with the same active-product predicate. Eager-load category, shop, inventory, and the ordered image collection with ORM joins in one statement. Deduplicate ORM results when the image collection produces multiple rows. Return empty `image_urls` when there are no images. Map missing resources and temporary database errors in `routes.py`, and build response models while the session is open. | ✅ | 2026-12-07 |

### Implementation Phase 3

- **GOAL-003**: A guest can browse a category, open a real product, and return to the previous catalog page.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-006 | Add `fetchCategories`, `fetchProducts`, and `fetchProduct` and their TypeScript types to `frontend/src/api/catalog.ts`. Use relative `/api/v1/…` URLs, URLSearchParams for query values, and AbortSignal for request cleanup. Route browser paths in `frontend/src/main.tsx`: `/` and `/catalog` render the catalog and `/products/{id}` renders product detail. Use links for navigation and a storefront not-found view for other paths. | ✅ | 2026-12-07 |
| TASK-007 | Replace the placeholder in `frontend/src/buyer/Storefront.tsx` with the category tree, product grid, and Previous/Next links. Use `/catalog?category=<slug>&offset=<offset>` for linkable browse state. Selecting a category starts at offset 0. Keep the chosen category when paging; show loading, empty, and retryable error states. Remove the unused `frontend/src/api/health.ts` helper after verifying it has no other consumers. | ✅ | 2026-12-07 |
| TASK-008 | Add `frontend/src/buyer/ProductDetail.tsx`. Show the ordered image gallery, shop and category, description, brand when available, and stock state. Share exact VND formatting between cards and detail using Intl.NumberFormat with whole units. Provide a visible fallback for missing or failed image URLs and keep links and gallery controls keyboard accessible. Link from detail to its category, and let browser Back restore the original browse URL. | ✅ | 2026-12-07 |

### Implementation Phase 4

- **GOAL-004**: The buyer catalog passes the roadmap checkpoint against an isolated seeded database and the local React app.

| Task | Description | Completed | Date |
| ---- | ----------- | --------- | ---- |
| TASK-009 | Add isolated PostgreSQL-backed API tests in `tests/test_catalog_api.py`, with pytest and HTTPX in the development dependencies. Use an explicit `TEST_DATABASE_URL` distinct from the development URL. Apply `001_catalog.sql` and `demo_product_catalog.sql` to the isolated database. Use ORM sessions to prepare and inspect fixtures for zero-stock, draft, withdrawn, empty-category, and missing-image cases; leave the development catalog intact. | ✅ | 2026-12-07 |
| TASK-010 | Run `uv run --locked python -m pytest tests/test_catalog_api.py` and `npm --prefix frontend run build`. Start the FastAPI app and Vite using the README workflow, then verify a parent category, leaf category, pagination, a product deep link, browser Back, narrow-screen layout, and database-unavailable UI. Document the database URL configuration and local verification commands in `README.md`. | ✅ | 2026-12-07 |
| TASK-011 | Add `scripts/export_openapi.py` and a development YAML dependency. Export `backend.app.main.app.openapi()` deterministically to `docs/e-market/openapi.yaml` without starting the app or connecting to PostgreSQL. Add a `--check` mode that fails if the file is missing or differs from the generated schema. Document both commands in `README.md` and run the check before completing the catalog implementation. | ✅ | 2026-12-07 |

## 3. Alternatives

- **ALT-001**: Use offset pagination for this bounded browse catalog. The stable product ID order and a bounded response support simple Previous and Next links. Inserts and removals between requests can shift pages. The search service can choose its own pagination contract.
- **ALT-002**: Use a flat category response with parent references. The client can build one navigation tree and link directly to categories using their existing slugs.

## 4. Dependencies

- **DEP-001**: [Catalog migration](../database/migrations/001_catalog.sql) and [catalog seed](../database/seeds/demo_product_catalog.sql). Reuse the existing Compose PostgreSQL service, which binds to local port `55432` by default.
- **DEP-002**: TASK-002 depends on TASK-001; TASK-003 through TASK-005 can proceed in parallel once the connection and response contract are in place. TASK-006 can start from the contract; TASK-007 and TASK-008 use its types and API functions. TASK-009 and TASK-010 verify the integrated behavior. TASK-011 requires the registered public routes from TASK-002 through TASK-005.

## 5. Files

- **FILE-001**: `backend/app/database.py` owns the engine and session lifecycle. `backend/commerce/catalog/{models,schemas,queries,routes}.py` and `backend/app/main.py` own the catalog mapping, API behavior, and wiring.
- **FILE-002**: `frontend/src/api/catalog.ts`, `frontend/src/main.tsx`, and `frontend/src/buyer/` own navigation and catalog UI.
- **FILE-003**: `tests/test_catalog_api.py`, `pyproject.toml`, `uv.lock`, and `README.md` support verification and local setup.
- **FILE-004**: `scripts/export_openapi.py` generates `docs/e-market/openapi.yaml` from the public FastAPI application.

## 6. Testing

- **TEST-001**: Confirm four root and 12 leaf categories on the unmodified seed. Verify parent browsing includes its descendants and excludes unrelated categories. A known empty category returns 200 with empty items; an unknown category returns 404.
- **TEST-002**: With stable data, follow pagination without overlapping IDs. Test the default and maximum size, the last and beyond-last pages, and invalid size, offset, slug, and product ID inputs.
- **TEST-003**: Check the product response against the database for price, available stock state, shop, category, and image order. Change price and stock on an isolated fixture and verify the next request reflects them. A zero-stock active product stays visible; draft and withdrawn products are omitted and return 404 on direct access.
- **TEST-004**: Verify the API returns the catalog 503 for an unavailable database while `/api/v1/health` still returns 200. Confirm response JSON contains no raw errors or internal import fields.
- **TEST-005**: Verify the React build and exercise the guest journey in a browser. Check image fallback, loading and error feedback, narrow-screen layout, direct URL refresh, and Back navigation.
- **TEST-006**: Check that the exported YAML describes all three catalog paths, validates the query and path parameter types, and includes the applicable successful and error responses. Run `uv run --locked python -m scripts.export_openapi --check` with an unreachable `DATABASE_URL`.

## 7. Risks & Assumptions

- **RISK-001**: The seed’s images are external URLs. A failed image load must leave the product title, price, and navigation usable.
- **RISK-002**: One row per photo can duplicate products if a list query joins all images before pagination. Join only the primary image for a summary and aggregate ordered photos in detail.
- **ASSUMPTION-001**: The buyer sees stock availability without the exact stock count. Province codes are included as stored; human-readable province names can follow a future province reference.
- **ASSUMPTION-002**: The local catalog has about 3,000 products. Start with the existing indexes and measure the browse queries before introducing another migration.

## 8. Related Specifications / Further Reading

- [System roadmap](feature-system-1.md)
- [Requirements REQ-04, REQ-06, and REQ-07](../docs/e-market/Requirements.md)
- [Software specifications](../docs/e-market/Specifications.md)
- [E-commerce ERD](../docs/e-market/E-Commerce.dbml)
- [FastAPI OpenAPI generation](https://fastapi.tiangolo.com/how-to/extending-openapi/)
- [SQLAlchemy ORM quick start](https://docs.sqlalchemy.org/en/20/orm/quickstart.html)
- [SQLAlchemy session basics](https://docs.sqlalchemy.org/en/20/orm/session_basics.html)
