# Buyer search evaluation

Hybrid had the highest overall NDCG@5 at **0.895** across the 25 queries with a relevant pooled result. BM25 scored **0.876**. MiniLM alone performed best on paraphrases. BM25, MiniLM, and Hybrid all returned irrelevant products for each of the five no-match queries.

## Results

| Method | Mean NDCG@5 | No-match queries with results | Warm p50 (ms) | Warm p95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| Rule baseline | 0.561 | 0/5 | 3.03 | 5.92 |
| BM25 | 0.876 | 5/5 | 1.00 | 4.26 |
| MiniLM cosine | 0.829 | 5/5 | 7.86 | 9.57 |
| Hybrid RRF | 0.895 | 5/5 | 9.64 | 12.85 |

| Query group | Queries | Rules | BM25 | MiniLM | Hybrid |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exact titles | 5 | 0.797 | 0.915 | 0.934 | 0.927 |
| Brands | 5 | 1.000 | 1.000 | 0.618 | 0.993 |
| Paraphrases | 5 | 0.000 | 0.631 | 0.781 | 0.644 |
| Partial titles | 5 | 0.660 | 0.895 | 0.902 | 0.926 |
| Filters | 5 | 0.349 | 0.938 | 0.910 | 0.983 |

Warm timings measure a single local retrieval pass per query after model warmup. They exclude database reads, HTTP, response hydration, and request-time fallback. MiniLM timing includes query encoding and cosine ranking. Hybrid timing adds the measured BM25 and MiniLM times to fusion time.

## Relevance findings

- **“little computer for a desk with no fan”**. MiniLM put the fanless MINISFORUM PC first. Hybrid put cooling fans and other irrelevant results in all five positions, giving the query an NDCG@5 of 0.000.
- **“winter gloves that leave fingertips free for texting”**. Hybrid ranked two full-finger touchscreen gloves above a fingerless glove. The full-finger gloves were judged useful substitutes.
- **“Mitsubishi Pencil”**. BM25 put three exact brand matches first. MiniLM mixed in other brands’ pencils and refills and scored 0.671 on this query.
- **“replacement brake pads for a 2014 Honda Civic”**. BM25 matched shared terms such as “replacement” and “pads,” while MiniLM and Hybrid also surfaced unrelated items such as ear cushions. This query and the other four out-of-catalog intents had no relevant judged results.

## Method

The 30 English queries and their buyer intents were fixed before generating any rankings. They cover exact titles, brands, paraphrases, partial titles, filters, and no-match requests, with five cases in each group. All four methods used the same live catalog eligibility filters over the seeded 3,000 products and the pinned MiniLM model used by the search service. Ranking and model settings stayed fixed during evaluation.

The rule baseline ranks an exact normalized title first, followed by a normalized phrase match in the title, category, or brand, then a description-only match. Equal-priority results use product ID order because the seed has no product-popularity scores.

The top 10 results from each method were combined and deduplicated per query. Two AI reviewers graded separate sets of these shuffled pools without seeing the retrieval method or rank. The fixture records 514 query-product judgments. A grade of **3** fulfills the buyer’s intent, **2** is a strong substitute, **1** is a partial or loosely related match, and **0** is irrelevant. Each pair received one grade.

NDCG@5 uses gain `2^grade − 1` and logarithmic rank discount, with the ideal ranking drawn from the judged pool. The five all-zero pools are reported in the no-match column and excluded from the NDCG average. These results describe this small, curated catalog and query set. [Frozen queries and grades](../../tests/fixtures/search_relevance.json)

## Reproduce

With `DATABASE_URL` set to an indexed demo database, run:

```powershell
uv run --locked python -m scripts.evaluate_search
```

The script refuses to score a stale projection, an incomplete vector set, or candidates without matching judgments. [Evaluation script](../../scripts/evaluate_search.py)

## Acceptance checks

- 48 backend tests passed with the seeded PostgreSQL test database and a dedicated RabbitMQ virtual host. One committed fixture edit became searchable in about 0.12 seconds on the local setup.
- A standalone headless Chromium run used the production frontend build and the live catalog and search APIs. It passed preview length and debounce checks, stale-response suppression, product and category navigation, explicit submissions, refresh, paging, and filtering. The test intercepted submission POSTs so the browser checks could verify when the UI sends them without writing telemetry into the demo database. The backend tests covered durable submission writes and RabbitMQ processing.
- The browser check reproduced a category-selection bug. The selected category now survives asynchronous loading of the filter options and stays in the URL when another filter is applied.
- Both OpenAPI exports matched their FastAPI apps with database, broker, and search service addresses set to unreachable endpoints.
