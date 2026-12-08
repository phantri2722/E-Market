# Marketplace use cases

**Proposed release scope.** V1 lets a buyer complete a multi-shop purchase, a seller fulfill it, and an admin maintain the catalog. It includes six discovery use cases across the homepage, search, and product page. V2 adds conversational shopping, reviews, and the features that depend on reviews. Release labels describe planned capabilities.

Release commitments are recorded in the [functional requirements](Requirements.md). Each use case names an actor's goal. Its workflow describes how the actor reaches that goal. All signed-in roles can log out to end their session. Seller actions are limited to the seller's shop, buyer order actions to the buyer's own purchases, and admin actions require admin permission.

## Buyer

### V1 — First release

| ID | Use case | Main flow and outcome |
| --- | --- | --- |
| B01 | Access my account | Register with email and password, then sign in. A returning buyer can also sign in with Google and open their account. |
| B04 | Understand how activity is used | Read the tracking notice to understand how shopping activity is used to personalize discovery. |
| B05 | Prepare a multi-shop cart | While signed in, add products from different shops, change quantities, or remove items. Review the current prices and items grouped by shop. |
| B06 | Place and pay for a purchase | Confirm the cart once. The system rechecks prices and stock, creates one order per shop, and shows one simulated payment with an amount allocated to each order. A price change requires confirmation. Insufficient stock rolls back the whole checkout, and retrying the same confirmation cannot duplicate the purchase or payment. |
| B07 | Track or cancel a shop order | Open purchase history to see each shop's order and status. Cancel an eligible order to restore its stock once and adjust its simulated payment allocation. Other shops' orders continue independently. |

#### Product discovery

| ID | Use case | Main flow and outcome |
| --- | --- | --- |
| B11 | Browse popular products | Open Popular as a guest or signed-in shopper. Browse the eligible catalog with recently popular products ranked first and the remaining products in default catalog order. A fresh page load shows the latest published ranking. |
| B03 | Browse personalized products | Sign in and open Recommended. With enough usable activity, browse the eligible catalog with products similar to your interests ranked first and set a maximum price per item. With too little activity, browse eligible products in default catalog order and see how to get personalized results. Guests can browse Popular. |
| B02 | Submit a product search | Enter a product name or description and press Enter or click Search. Browse full results ranked by keyword relevance and similarity in meaning across the marketplace or within a category. Apply price, brand, or seller province filters, then open a listing to see its photos, price, seller, and availability. The buyer can also browse the category tree. |
| B12 | Discover what to search for before typing | See a faint hint based on shopper interests in the empty search bar, or a generic hint when no suitable personalized phrase is available. The hint is display-only and disappears when the shopper types. Browse popular products in the separate Trending section below the search bar. |
| B13 | Preview products and categories while typing | Type part of a product or category name and pause. See a dropdown with product previews and matching categories. Select a product to open its listing or a category to browse its filtered catalog. |
| B14 | See similar products while viewing a product | Open a product page and see a list of eligible alternatives ranked by similarities in their listing details and primary images. If image similarity is unavailable, the list can still use text similarity. Select an alternative to open its listing. |

Homepage recommendations and similar alternatives are on sale, in stock, and within any supplied per-item budget. When few products qualify, the buyer sees fewer results.

### V2 — Deferred

| ID | Use case | Main flow and outcome |
| --- | --- | --- |
| B08 | Ask the shopping assistant for advice | Describe a need and budget in chat, answer a clarifying question if needed, and open a suggested product. The assistant uses the V1 recommendation engine and explains matches using catalog details. |
| B09 | Choose products using customer reviews | Read published reviews and the aggregate rating on a product page, or filter search results by rating. This ships alongside review submission so the filter has real data. |
| B10 | Review a completed purchase | Select an item from a completed order, submit a rating and review, and edit or remove it later. Only the purchaser can submit a review for that order item, once. |

## Seller

### V1 — First release

| ID | Use case | Main flow and outcome |
| --- | --- | --- |
| S01 | Publish a listing | Sign in as a seller, enter the product's details, category, photos, price, and stock, then publish it. Buyers can find the listing and purchase available units. |
| S02 | Maintain a listing | Open a product in the shop, update its details, price, or stock, or stop selling it. New purchases use the updated listing. Existing orders retain the purchased name and price. |
| S03 | Fulfill a shop order | Open a paid shop order, review its items, and prepare the package. Record dispatch when handing it off and record completion after delivery. The buyer sees each updated status for that shop's order. |

### V2 — Deferred

The three identified seller workflows are all in V1. The current requirements specify no additional seller-facing goal for V2.

## Admin

### V1 — First release

| ID | Use case | Main flow and outcome |
| --- | --- | --- |
| A01 | Manage product categories | Create or rename a category, assign its parent where appropriate, and save the tree. Sellers can classify products and buyers can browse the updated categories. |

### V2 — Deferred

| ID | Use case | Main flow and outcome |
| --- | --- | --- |
| A02 | Moderate customer reviews | Inspect a reported review and its product context. Keep it or remove it, then verify that the storefront's reviews and aggregate rating reflect the decision. Release this with B09 and B10. |
| A03 | Moderate a product listing | Inspect a flagged listing and decide whether it may remain on sale. If withdrawn, it becomes unavailable for new purchases while past orders retain their item details. This is a proposed extension from the workflow discussion. |
