# Deferred decisions and work

## Minimum-rating filter and unrated products

Decide whether search results should exclude products with no published ratings or keep them visible as “Unrated” when a buyer selects a minimum rating.

Related [requirement REQ-20](Requirements.md) and [specification SPEC-20](Specifications.md).

## Interest vector updates from submitted searches

Update a shopper’s interest vector when they explicitly submit a search.

## Seller and admin workflows

Schedule seller and admin work after buyer accounts. Decide how the first admin is created, how sellers get access to specific shops, and whether the operator manages that access through a terminal command or an admin screen. Plan seller catalog management and admin category management after those access rules are in place. Seller fulfillment and admin moderation follow their respective roadmap phases.

Related [system roadmap](../../plan/feature-system-1.md) and [authorization specification SPEC-03](Specifications.md).

## Shopping assistant

Schedule this work after the recommendation engine is available.

- [ ] Add a chat interface and use a language-model API to extract shopping needs and the buyer’s budget. Ask a clarifying question when ambiguity affects the results.
- [ ] Pass the clarified constraints to the recommendation engine. Check current price, stock, and availability before returning product links.
- [ ] Explain each suggestion using catalog facts and report when the catalog has no confirmed match.
- [ ] Verify ambiguous budgets, unavailable products, and requests for features the catalog cannot confirm.

Related [requirement REQ-18](Requirements.md) and [specification SPEC-18](Specifications.md).
