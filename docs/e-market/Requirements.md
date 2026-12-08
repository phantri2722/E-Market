# Marketplace requirements

Each requirement describes an observable outcome. Use-case IDs refer to [Use Cases](Use_Cases.md) and assumption IDs refer to [Assumptions](Assumptions.md). V2 adds to the V1 requirements.

## V1 — First release

### Accounts and catalog

| ID | Requirement | Use cases | Assumptions |
| --- | --- | --- | --- |
| REQ-01 | Buyers shall be able to register and sign in with email and password. Returning buyers shall also be able to access their account using Google sign-in. | B01 | ASM-01 |
| REQ-02 | All signed-in users shall be able to log out. After logout, the ended session shall no longer grant access to account actions. | B01, S01, A01 | — |
| REQ-03 | Buyers shall have access only to their own carts and orders. Sellers shall manage listings and fulfill orders only for their authorized shops. Only authorized admins shall perform administrative actions. | B05–B07, S01–S03, A01 | ASM-02, ASM-04 |
| REQ-04 | Admins shall be able to create and rename categories and assign parent categories. The resulting hierarchy shall be available for seller classification and buyer browsing. | A01, S01, B02 | ASM-11 |
| REQ-05 | Sellers shall be able to publish listings with a name, description, category, photos, price, and stock quantity, and later update those details or stop selling the listing. | S01, S02 | ASM-03–05, ASM-11 |
| REQ-06 | Buyers shall be able to browse the category tree and submit a product name or description across the marketplace or within a selected category by pressing Enter or clicking Search. Full search results shall account for keyword relevance and similarity in meaning. Buyers shall be able to filter by price, brand, and seller province. If semantic search is unavailable, keyword search shall remain available with the selected category and filters applied. | B02 | ASM-03, ASM-11, ASM-16 |
| REQ-07 | Buyers shall be able to open a published listing and view its photos, current price, seller, and availability. A withdrawn listing shall be unavailable for new purchases. | B02, S01, S02 | ASM-03–05 |

### Product discovery and personalization

| ID | Requirement | Use cases | Assumptions |
| --- | --- | --- | --- |
| REQ-08 | The Recommended page shall require sign-in. Qualified shoppers shall be able to browse all eligible products across pages. Show products with usable text embeddings by similarity to the shopper's interests, then show products without usable embeddings in default catalog order. A shopper qualifies when their last 60 UTC dates include two distinct product views, a cart addition, or a valid paid shop order involving products with usable text embeddings. Explicitly submitted searches influence qualified shoppers' interests. Cancellation shall remove the affected order's purchase signal. Signed-in shoppers with insufficient activity shall see the eligible catalog in default order and an explanation of how browsing enables personalization. If personalized ranking fails or times out, the page shall display “Recommendations are temporarily unavailable” and a link to Popular. | B03 | ASM-07, ASM-18, ASM-20, ASM-21 |
| REQ-09 | Buyers shall be able to supply a maximum price per item on Recommended. Product recommendations and popularity lists shall show listings that are currently on sale and in stock. Where a per-item maximum applies, the current unit price shall be at or below it. If few or no items qualify, the marketplace shall return a short or empty list. | B03, B11, B12, B14 | ASM-05, ASM-06, ASM-20 |
| REQ-10 | Buyers shall be able to read a tracking notice explaining how shopping activity is used to personalize discovery. The marketplace shall use eligible activity associated with a signed-in account for personalization across devices without requiring the shopper to enable a setting. | B03, B04, B12 | ASM-07, ASM-21 |
| REQ-23 | The Popular page shall make all eligible products available across pages to guests and signed-in shoppers. Use the latest scheduled ranking to show products with positive recent popularity scores first, in descending score order with numeric product ID ascending for ties. Follow them with the remaining eligible products in default catalog order. If no eligible product has a positive score, use the default catalog order for the entire page. | B11 | ASM-05, ASM-17, ASM-20 |
| REQ-24 | The empty search field shall display a personalized hint when a suitable phrase is available and a generic hint otherwise. The hint shall disappear when the shopper types and shall never be submitted as a query. The separate Trending section shall show products ranked by marketplace-wide popularity. | B12 | ASM-17–21 |
| REQ-25 | After a shopper pauses typing, the dropdown shall show product previews and matching categories for the current input. Category matching shall ignore case and accents and rank exact name matches before prefix matches. Selecting a product shall open its listing. Selecting a category shall open the catalog filtered to it. | B13 | ASM-03, ASM-11, ASM-20 |
| REQ-26 | A product page shall show eligible alternatives ranked using similarities in listing text and primary images. The viewed listing shall be excluded. Text similarity shall remain usable when image similarity is unavailable. | B14 | ASM-03, ASM-05, ASM-20, ASM-22 |

**Search evaluation (REQ-06).** Establish a rule-based baseline and compare the ranking methods on the same held-out queries and candidates.

### RabbitMQ and asynchronous discovery updates

| ID | System requirement | Use cases | Assumptions |
| --- | --- | --- | --- |
| REQ-27 | Catalog and checkout actions shall be able to complete while RabbitMQ or discovery workers are unavailable. Discovery may serve results from the latest completed update, subject to current listing eligibility and prices. Checkout shall continue to enforce current prices and availability as specified in REQ-12 and REQ-13. | B02, B03, B06, B11–B14, S01, S02 | ASM-05, ASM-20 |
| REQ-28 | The marketplace shall commit each discovery event to a PostgreSQL outbox in the same transaction as the corresponding marketplace change or activity record. A rolled-back transaction shall produce no publishable event. Committed events shall remain pending until RabbitMQ confirms publication and routing succeeds. | B02, B05–B07, B11, S01, S02 | ASM-20 |
| REQ-29 | RabbitMQ shall route events to separate homepage, search, and product-page worker queues. Listing and category changes shall reach all three workers. Product views, cart additions, successful checkout, and order cancellations shall reach the homepage worker. Submitted search events shall reach the search worker for phrase counts and the homepage worker for buyer personalization. | A01, B02, B03, B05–B07, B11–B14, S01, S02 | ASM-17–20 |
| REQ-30 | Pending events shall be retried after a temporary RabbitMQ or worker failure. Workers shall acknowledge an event after its update is durable. Processing the same event again shall not repeat its effect, including counting the same purchase twice. A failure in one worker shall not prevent the other workers from processing their copies of the event. | B02, B03, B06, B11–B14 | ASM-20 |
| REQ-31 | Operators shall be able to detect a stalled discovery pipeline independently of commerce availability. Expose the outbox backlog and oldest pending event age, backlog per RabbitMQ queue, and relay and worker failures. | B02, B03, B06, B11–B14, S01, S02 | ASM-20 |

### Cart, checkout, and fulfillment

| ID | Requirement | Use cases | Assumptions |
| --- | --- | --- | --- |
| REQ-11 | A signed-in buyer shall be able to add items from multiple shops to one cart, change quantities, remove items, and see the remaining items grouped by shop with current prices. | B05 | ASM-04, ASM-06 |
| REQ-12 | Checkout shall recheck prices and availability for every item. If a price changed since the buyer reviewed it, the buyer shall see the revised price and confirm it before the purchase proceeds. | B06 | ASM-03, ASM-05, ASM-06 |
| REQ-13 | One successful checkout shall create one order per represented shop and deduct the quantities purchased. If any item is unavailable or has insufficient stock, the whole checkout shall fail with no order, payment, or stock deduction. Concurrent purchases shall never sell more units than are available. | B06 | ASM-04, ASM-05 |
| REQ-14 | A successful purchase shall show one simulated payment with an amount allocated to each shop order. The allocations shall sum to the payment total. Repeating the same checkout confirmation shall produce no additional order, payment, or stock deduction. | B06 | ASM-04, ASM-06, ASM-08 |
| REQ-15 | Each order item shall retain its purchased name and price when a seller later edits or withdraws the listing. | B07, S02 | ASM-03, ASM-04 |
| REQ-16 | Sellers shall be able to view incoming shop orders, mark a paid order as shipping on dispatch, and mark a shipping order as completed after delivery. Buyers shall be able to see each shop order and its current status in purchase history. | B07, S03 | ASM-04, ASM-10 |
| REQ-17 | Buyers shall be able to cancel an eligible shop order independently. Cancellation shall restore its stock once and adjust its simulated payment allocation once, including on retry. Other shop orders shall retain their status, stock deductions, and allocations. An ineligible cancellation shall leave the purchase unchanged. | B07 | ASM-04, ASM-08, ASM-09 |

## V2 — Delivered in API 1.3.0

The V2 rows below were implemented together with the seller center and admin console (see [CHANGELOG](../../CHANGELOG.md)).

| ID | Requirement | Use cases | Assumptions |
| --- | --- | --- | --- |
| REQ-18 | Buyers shall be able to describe a need and budget in chat and answer clarifying questions when needed. The assistant shall use the V1 recommendation engine, explain matches using catalog facts, and let the buyer open each suggested listing. REQ-09 applies to every suggestion. | B08 | ASM-03, ASM-06, ASM-12 |
| REQ-19 | Only the purchaser of an item from a completed order shall be able to submit a rating and review for that order item, once. The purchaser shall be able to edit or remove their review. | B10 | ASM-13 |
| REQ-20 | Buyers shall be able to read published reviews and the aggregate rating on the product page and filter search results by rating. The aggregate shall reflect the currently published ratings, including after edits or removals. | B09, B10, A02 | ASM-14 |
| REQ-21 | Admins shall be able to inspect a reported review alongside its product, then retain or remove the review. A removed review shall disappear from public reviews and cease contributing to the aggregate rating. | A02 | ASM-14, ASM-15 |
| REQ-22 | Admins shall be able to inspect a flagged listing and retain or withdraw it. Withdrawal shall prevent new purchases while preserving the item details in existing orders. | A03 | ASM-04, ASM-15 |

**V1 order lifecycle (REQ-13, REQ-14, REQ-16, REQ-17).** Successful simulated checkout commits each shop order as `paid`. A failed payment leaves no committed order. The seller records dispatch to move a paid order to `shipping`, then records delivery to move it to `completed`. Cancellation moves an eligible paid order to `cancelled`. The recorded dispatch ends the cancellation window.

**Business rule (decided).** When a buyer sets a minimum rating, products with no published ratings are excluded from the results; without a rating filter they appear normally and the product page shows them as unrated. For REQ-19, a completed order is one whose delivery the seller has recorded.

**Staff accounts (REQ-03, REQ-04).** The first admin is created with the terminal command `scripts.create_staff_account`; afterwards admins create seller and admin accounts and assign sellers to shops in the admin console.
