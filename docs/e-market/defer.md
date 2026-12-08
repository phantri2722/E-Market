# Deferred decisions and work

## Minimum-rating filter and unrated products

Decide whether search results should exclude products with no published ratings or keep them visible as “Unrated” when a buyer selects a minimum rating.

Related [requirement REQ-20](Requirements.md) and [specification SPEC-20](Specifications.md).

## Personalized search hint wording

Refine the personalized placeholder wording and expand its candidates beyond English category names with more specific catalog-backed phrases.

Related [empty search bar design](features.md#empty-search-bar) and [search implementation plan](../../plan/feature-search-1.md).

## Buyer activity simulation for the first-release demo

Create a repeatable simulation that shows how buyer activity changes the order of products on Recommended.

1. Start with the seeded catalog and a fresh signed-in demo buyer. Open Recommended and record the initial product order under **Browse products**.
2. Run a scripted sequence around one shopping need. Use normal storefront or API actions to submit a search, view two distinct products with usable embeddings, and add a matching product to the cart. Let the existing event pipeline process the activity and refresh the buyer's interest vector.
3. Reopen Recommended as the same buyer and compare the first page with the baseline. Verify that products related to the simulated shopping need move higher. Use a fresh demo buyer for each run so previous activity does not affect the comparison.

Related [Recommended implementation plan](../../plan/feature-recommended-1.md).

## Seller and admin workflows

Schedule seller and admin work after Phase 4 discovery. Start with shop-level seller access, dispatch, and delivery, then implement seller catalog management. Decide how the first admin is created and whether access is managed through a terminal command or an admin screen before implementing admin category management. Admin moderation follows in the reviews phase.

Related [system roadmap](../../plan/feature-system-1.md) and [authorization specification SPEC-03](Specifications.md).

## Shopping assistant

Scheduled for Phase 4, TASK-009, after the recommendation engine is available. [System roadmap](../../plan/feature-system-1.md)

- [ ] Add a chat interface and use a language-model API to extract shopping needs and the buyer’s budget. Ask a clarifying question when ambiguity affects the results.
- [ ] Pass the clarified constraints to the recommendation engine. Check current price, stock, and availability before returning product links.
- [ ] Explain each suggestion using catalog facts and report when the catalog has no confirmed match.
- [ ] Verify ambiguous budgets, unavailable products, and requests for features the catalog cannot confirm.

Related [requirement REQ-18](Requirements.md) and [specification SPEC-18](Specifications.md).
