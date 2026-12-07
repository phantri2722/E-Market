# Deferred decisions and work

## Minimum-rating filter and unrated products

Decide whether search results should exclude products with no published ratings or keep them visible as “Unrated” when a buyer selects a minimum rating.

Related [requirement REQ-20](Requirements.md) and [specification SPEC-20](Specifications.md).

## Interest vector updates from submitted searches

Update a shopper’s interest vector when they explicitly submit a search.

## Shopping assistant

Schedule this work after the recommendation engine is available.

- [ ] Add a chat interface and use a language-model API to extract shopping needs and the buyer’s budget. Ask a clarifying question when ambiguity affects the results.
- [ ] Pass the clarified constraints to the recommendation engine. Check current price, stock, and availability before returning product links.
- [ ] Explain each suggestion using catalog facts and report when the catalog has no confirmed match.
- [ ] Verify ambiguous budgets, unavailable products, and requests for features the catalog cannot confirm.

Related [requirement REQ-18](Requirements.md) and [specification SPEC-18](Specifications.md).
