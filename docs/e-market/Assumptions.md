# Marketplace requirements

## Assumptions (ASM)

An assumption is a condition the marketplace relies on about its users, business practices, or operating environment. The following assumptions are proposed for validation with the project team. The IDs in the last column refer to [Marketplace use cases](Use_Cases.md). V1 assumptions continue to apply in V2 unless the team revises them.

### V1 — Marketplace and recommendations

| ID | Assumption | Related use cases |
| --- | --- | --- |
| ASM-01 | A buyer signing in through Google controls the Google account they select. This sign-in path depends on Google's identity service being reachable. | B01 |
| ASM-02 | The marketplace operator can identify which people may administer the marketplace and which shop a seller is authorized to manage. This information is available before those users manage listings, orders, or categories. | S01, S02, S03, A01 |
| ASM-03 | Sellers know the products they offer and can supply representative photos, accurate descriptions, prices, and shop locations. Brand-based discovery depends on sellers supplying brand information where applicable. | B02, B03, B14, S01, S02 |
| ASM-04 | A listing represents an offer from one shop, even when another shop sells the same product. That shop is responsible for the units ordered from its listing. | B05, B06, B07, S01, S03 |
| ASM-05 | Sellers can determine how many units are available to marketplace buyers and report changes caused outside the platform, such as damaged stock or an in-store sale. Physical availability depends on the accuracy and timeliness of those reports. | B02, B03, B05, B06, S01, S02 |
| ASM-06 | For V1, sellers quote prices and buyers express budgets in one marketplace currency. A buyer's stated recommendation budget is the maximum price for one item. | B03, B05, B06 |
| ASM-07 | A signed-in account represents one shopper for personalization purposes. Its activity history follows the account across devices. People sharing an account are assumed to share that history. | B01, B03 |
| ASM-08 | V1 purchases use simulated money. Buyers and sellers can complete the purchase workflow without a bank transfer, card charge, or payout to the shop. | B06, B07, S03 |
| ASM-09 | Sellers can record dispatch at handoff so the marketplace can enforce the cancellation cutoff. Restored stock can be offered for resale after an eligible cancellation. | B07, S03 |
| ASM-10 | Sellers handle physical dispatch and can report fulfillment milestones accurately. Buyer-visible tracking therefore depends on the seller knowing and reporting the current status. | B07, S03 |
| ASM-11 | A marketplace administrator can define a category hierarchy and decide where a new category belongs. Sellers can identify an appropriate category for the products they list. | A01, S01, B02 |
| ASM-16 | The team can collect representative shopper queries and independently judge how relevant candidate listings are to each query. These judgments are available for evaluating search before sufficient shopper activity exists. | B02 |
| ASM-17 | The marketplace can collect enough eligible product activity to estimate recent popularity. Some products may have little or no activity, especially newly listed products. | B11, B03 |
| ASM-18 | Shoppers may generate enough views, cart additions, or purchases to infer interests. Those actions can indicate interest with different strengths, and some shoppers may have too little history for useful personalization. | B03, B12, B13 |
| ASM-19 | The marketplace can obtain a useful starting set of search phrases from its catalog. Over time, submitted searches can provide enough evidence to estimate which phrases shoppers commonly use. | B12, B13 |
| ASM-20 | Shoppers can tolerate a short delay before an interaction or catalog edit affects discovery rankings. They expect current prices and availability to apply when results are shown. | B02, B03, B11, B12, B13, B14 |
| ASM-21 | For the rebuild, personalization is always permitted. The marketplace can use signed-in shoppers' activity to personalize discovery, and shoppers do not need to manage a personalization setting. | B03, B04, B12, B13 |
| ASM-22 | Every published product listing has a primary product image that the marketplace can use for visual similarity. | B14, S01 |
| ASM-23 | V1 uses PostgreSQL for durable discovery data, including daily counts, order contributions, shopper profiles, product embeddings, and processed-event records. Any separate search index can be rebuilt from durable data. | B02, B03, B11–B14 |
| ASM-24 | Shoppers use the marketplace interface and enter product search queries in English. Category names, demo shop names, product titles, and descriptions are displayed in English. Use official brand spellings and preserve product model identifiers. Display prices using English number formatting and the VND currency code. The text embedding model receives English queries and catalog text. | B02, B03, B05, B06, B12–B14 |

### V2 — Shopping assistant, reviews, and moderation

| ID | Assumption | Related use cases |
| --- | --- | --- |
| ASM-12 | A shopper may describe a need in everyday language and clarify it when asked. Whether a recommendation can be explained depends on the relevant facts being present in the seller's catalog data. | B08 |
| ASM-13 | The seller has enough information to distinguish dispatch from confirmed delivery and record each milestone. Review eligibility relies on the seller's delivery record. | S03, B10 |
| ASM-14 | Buyers contribute ratings voluntarily. Some products may have no published ratings, so the team must account for unrated products when defining rating-based discovery. | B09, B10 |
| ASM-15 | Administrators have agreed moderation criteria and a source of reports or flags that identifies the review or listing in question. The use cases leave the reporting channel open. | A02, A03 |
