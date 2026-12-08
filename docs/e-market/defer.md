# Deferred decisions and work

## Personalized search hint wording

Refine the personalized placeholder wording and expand its candidates beyond English category names with more specific catalog-backed phrases.

Related [empty search bar design](features.md#empty-search-bar) and [search implementation plan](../../plan/feature-search-1.md).

## Buyer activity simulation for the first-release demo

Create a repeatable simulation that shows how buyer activity changes the order of products on Recommended.

1. Start with the seeded catalog and a fresh signed-in demo buyer. Open Recommended and record the initial product order under **Browse products**.
2. Run a scripted sequence around one shopping need. Use normal storefront or API actions to submit a search, view two distinct products with usable embeddings, and add a matching product to the cart. Let the existing event pipeline process the activity and refresh the buyer's interest vector.
3. Reopen Recommended as the same buyer and compare the first page with the baseline. Verify that products related to the simulated shopping need move higher. Use a fresh demo buyer for each run so previous activity does not affect the comparison.

Related [Recommended implementation plan](../../plan/feature-recommended-1.md).

## Resolved in API 1.3.0

- **Minimum-rating filter:** unrated products are excluded when a minimum rating is selected (REQ-20).
- **Seller and admin workflows:** seller center (shop-scoped orders and listings), admin console (categories, staff, shops, moderation). The first admin is created with `scripts.create_staff_account`.
- **Shopping assistant:** `POST /api/v1/assistant/replies` and the `/assistant` page. Rule interpreter by default; the Claude interpreter is optional (`EMARKET_ASSISTANT_PROVIDER=anthropic`). Ranking uses the hybrid search engine rather than the Recommended engine, so guests can use it too.

## Still open

- Persist assistant click-throughs to measure suggestion quality.
- Shared (cross-process) rate-limit counters before running several API processes.
