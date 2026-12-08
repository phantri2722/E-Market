# Recommendation and Personalization features


| Feature | How we implement it |
| --- | --- |
| Text search | Retrieve products with BM25 and MiniLM semantic search, then merge both lists using reciprocal rank fusion. |
| Empty search bar | Show one personalized placeholder hint and display popular products in a separate Trending section. |
| Search as you type | Show product previews and matching categories after the shopper pauses typing. |
| Popular page | Show the eligible catalog to everyone, with products that have recent activity ranked first. |
| Recommended page | Require sign-in. Show the eligible catalog in personalized order for qualified shoppers and in default catalog order for signed-in shoppers with insufficient activity. |
| Similar products on the product page | Rank eligible alternatives using weighted rank fusion with 70% product text similarity and 30% primary-image similarity. |

## Homepage decisions

### Popular ranking

Popular and Recommended are separate pages. Popular sorts eligible products by a rule-based product popularity score. Search phrase popularity is a separate score.

For each product, calculate the daily score in UTC and sum the contributions from today and the preceding 29 days. Each contribution halves every seven days.

```text
daily score = unique viewers + 3 × unique cart adders + 10 × valid paid orders
product popularity = sum of daily score × 0.5^(days ago / 7) over the 30-day window
```

Count a view once per signed-in shopper or guest session per product per day. Count a cart addition once per shopper per product per day. Count each eligible paid order once per product it contains and remove its contribution if it is canceled. For example, 20 viewers, two cart adders, and one valid paid order give 36 points today or 18 points after seven days.

Store the daily counts in PostgreSQL and publish a refreshed popularity ranking every five minutes, including during periods without new events. Popular and Trending use the latest completed ranking. A page load or refresh picks up the latest order. Check current catalog status, stock, and price when serving results.

Popular makes all eligible products available across pages. Sort products with a positive score by score descending, then numeric product ID ascending. Follow them with unscored and zero-score products in default catalog order, which is numeric product ID ascending. When no eligible product has a positive score, show the eligible catalog in its default order. Trending takes its results from that same order.

**Exposure bias is a known limitation.** Products ranked near the top can attract more interactions and retain their position. New or rarely displayed products can receive low scores because fewer shoppers see them.

### Recommended ranking and catalog fallback

The rebuild assumes personalization is always permitted. Signed-in shoppers share their activity history across devices through their account. There is no personalization off switch. See [ASM-21](../Assumptions.md).

Build one interest vector per signed-in shopper by averaging normalized embeddings in the same MiniLM text space. Within the most recent 60 UTC dates, multiply each contribution by `0.5^(days ago / 14)` before averaging. Use the event's UTC date for views, cart additions, and searches, and the UTC payment date for paid orders.

| Activity | Base weight | Counting rule |
| --- | ---: | --- |
| Product view | 1 | One product embedding per shopper, product, and UTC day. |
| Submitted search | 2 | One query embedding per shopper, normalized phrase, and UTC day. Count explicit nonempty submissions. |
| Cart addition | 3 | One product embedding per shopper, product, and UTC day. |
| Valid paid shop order | 5 total | Split equally across the order's distinct products with usable text embeddings. Cancellation removes the order's contributions. |

Refresh the affected shopper's vector after activity or cancellation. Target an update within one minute of event commit during normal operation. Recheck as evidence expires or becomes usable through the shared embedding pipeline.

For qualified shoppers, make all eligible products available across pages. Rank products with a usable text embedding by cosine similarity to the interest vector, and follow them with eligible products without usable embeddings in default catalog order. Apply any selected per-item price cap to the results, including the fallback.

Recommended requires sign-in. Guests can browse Popular. Signed-in shoppers with insufficient activity see the eligible catalog in default order under **Browse products**, with a short message explaining that recommendations appear as they browse.

If personalized ranking fails or times out for a shopper who qualifies, the Recommended page displays “Recommendations are temporarily unavailable” and a link to Popular.

A signed-in shopper qualifies within the 60-day window after viewing **two distinct products**, adding **one product** to the cart, or **successfully checking out a shop order** that has not been canceled. The purchase signal starts at successful checkout, before delivery. Only interactions with products that have a usable text embedding count toward eligibility. Submitted searches help shape the vector after the product-activity threshold is met. Three views of the same product count as one distinct product view, so those views alone leave the catalog fallback in place.

## Similar products on the product page

When a shopper opens a product page, show eligible alternatives to the listing they are viewing. Exclude the current listing. Where reliable compatibility information is available, exclude incompatible products.

- **Text ranking (70%).** The search worker uses `sentence-transformers/all-MiniLM-L6-v2` to embed the title, assigned category name, brand, and a cleaned, length-limited description. Compare the shared text vector of the current product with other products' text vectors using cosine similarity.
- **Image ranking (30%).** Use `Qdrant/clip-ViT-B-32-vision` to embed each product's primary image. Compare the current product's image vector with candidate image vectors using cosine similarity.

Combine the two rankings using weighted rank fusion. The weights apply to contributions based on each candidate's rank in the two lists. If either of the current product's embeddings is unavailable, use the available ranking. A candidate can enter through either ranking. Every published listing is assumed to have a primary image. See [ASM-22](../Assumptions.md).

## Search

### Empty search bar

Show one faint hint inside the empty search field, such as *Search for Shoes*. Start with English category names from the catalog. A category is eligible when at least one active, in-stock product is assigned to it. Precompute category-name embeddings with the same MiniLM model used for product text. Pick the highest positive cosine similarity to the buyer's current interest vector. Use exact category-phrase submission counts over the last 30 UTC dates to break ties, followed by category ID. Show *Search products* when a buyer has no usable interest vector or eligible match. More specific phrases and refined hint wording are deferred.

The hint disappears as soon as the shopper types. The field remains empty until the shopper types, and pressing Enter or clicking Search on an empty field leaves it empty. The separate **Trending** section below the search bar shows products ranked by the marketplace-wide product popularity score.

### Search as you type

After the shopper pauses typing, show product previews and category matches for the current input. Start with a **250 ms** delay and discard responses for earlier input.

| Input length | Product previews |
| --- | --- |
| One character | Wait for another character. |
| Two characters | Match the start of a word in the product title and use product popularity to break ties. |
| Three or more characters | Combine title-prefix matches with BM25 and semantic search. Keep prefix matches for unfinished words. |

Match category names using case-insensitive and accent-insensitive prefix matching. Rank an exact name first, followed by a match at the start of the category name, then a match at the start of a later word. For example, `sh` matches **Shoes** ahead of **Running Shoes**. Selecting a preview opens the product. Selecting a category opens the catalog filtered to that category.

### Submitted search

When the shopper presses Enter or clicks Search with a nonempty query, open the full results page regardless of query length. Retrieve products with BM25 and with cosine similarity between the MiniLM query vector and product text vectors. Apply the selected catalog filters to both retrieval paths and merge the two ranked lists using reciprocal rank fusion.
