# RabbitMQ discovery events

The relay and all three workers are implemented. Since API 1.3.0 the seller center emits the listing events and the admin console emits the category events and moderation withdrawals. This document describes the producers and consumers in the [marketplace architecture](architecture.md) and [RabbitMQ diagram](rabbitmq-architecture.md).

## 1. Producers

A producer creates an event when a marketplace change or activity is recorded. It writes the event to the PostgreSQL `outbox_events` table in the same transaction as the source record. A rollback discards both.

| Producer | What it records |
| --- | --- |
| Catalog | Listing creation, edits, and withdrawal from the seller center (`listing.*`), withdrawal by admin moderation (`listing.withdrawn`), and category creation, renames, and moves from the admin console (`category.*`). Listing edits include brand and category assignment. |
| Shopper activity | A product view by an authenticated shopper or a guest with a server-issued session ID. |
| Cart | A shopper adds a product to their cart. |
| Checkout | Successful simulated payment. Creates one event for each paid shop order in the checkout transaction. |
| Orders | Cancellation of a paid shop order. Creates the event in the same transaction as the status change, stock restoration, and allocation reversal. |
| Search | A submitted, nonempty search query. For Recommended, a submission records the buyer ID when a valid buyer session is present. Search previews and placeholder display do not produce this event. |

## 2. Publishers

The **outbox relay** publishes discovery events to the RabbitMQ topic exchange `discovery.events`. It reads committed, pending outbox rows and publishes each message using its routing key. It marks the row published after positive broker confirmation and successful routing. A failed, unroutable, or uncertain publish leaves the row pending for retry with the same event ID.

Catalog changes and checkout can commit while RabbitMQ is unavailable. A relay crash between broker confirmation and the outbox update can lead to redelivery, so consumers must handle repeat delivery safely.

Run one relay locally. It waits up to five seconds for a confirmation. An uncertain confirmation triggers a reconnect, and a rejected or unroutable event stays pending with a bounded retry delay.

## 3. Consumers

| Consumer | Queue | Work |
| --- | --- | --- |
| Homepage worker | `homepage.events` | Updates daily popularity counts and shopper interest profiles. Reads shared product text embeddings. Reconciles paid and canceled orders from their current committed status. |
| Search worker | `search.events` | Owns versioned shared product text embeddings, updates product and category search data, and counts submitted searches for phrase popularity. |
| Product-page worker | `product-page.events` | Owns primary-image embeddings and refreshes data for similar products using the shared text embeddings and image embeddings. |

Each worker acknowledges after a durable update. An incremental PostgreSQL update and its `processed_events` marker, keyed by consumer and event ID, commit in one transaction. Version-aware index writes and deletions allow safe replay. The homepage worker retries profile updates that need a temporarily unavailable text vector independently of unrelated work. See [SPEC-28–31](Specifications.md).

The search, homepage, and product-page workers retry failed processing after one, two, four, and eight seconds. Each confirms its retry or final handoff to its dead-letter queue before acknowledging the original delivery. The relay declares all three queues before publishing. The product-page worker records image preparation jobs in PostgreSQL and retries downloads and inference independently of message acknowledgments.

## 4. Events

The event envelope carries a stable `event_id`, `routing_key`, `occurred_at`, `schema_version`, and `payload`. All routing keys below are in use. Payloads identify the source record or entity so workers can read current data as needed.

| Routing key | Published when | Key payload fields | Queues |
| --- | --- | --- | --- |
| `listing.created` | A product is published. | `product_id`, `source_version` | Homepage, Search, Product page |
| `listing.updated` | A product changes, including its brand, category assignment, or primary image. | `product_id`, `source_version` | Homepage, Search, Product page |
| `listing.withdrawn` | A product is withdrawn. | `product_id`, `source_version` | Homepage, Search, Product page |
| `category.created` | An admin creates a category. Search updates category navigation and previews. | `category_id`, `source_version` | Homepage, Search, Product page |
| `category.renamed` | An admin changes a category's name. The search worker refreshes text vectors for directly assigned products. | `category_id`, `source_version` | Homepage, Search, Product page |
| `category.moved` | An admin changes a category's parent. Search updates hierarchy and scope. Text embeddings depend on the assigned name, so unchanged text can reuse its vector. | `category_id`, `source_version` | Homepage, Search, Product page |
| `product.viewed` | A product view is recorded. | Product ID and shopper ID or server-issued guest session ID | Homepage |
| `cart.item_added` | A cart addition is recorded. | Shopper ID, product ID | Homepage |
| `order.paid` | Successful checkout commits a shop order as `paid`. | Shop order ID | Homepage |
| `order.cancelled` | A paid shop order is canceled. | Shop order ID | Homepage |
| `search.submitted` | A shopper submits a nonempty query. | `submission_id` (UUID) | Search counts the phrase. Homepage schedules a profile refresh when the submission belongs to a signed-in buyer. |

Both order events cause the homepage worker to reconcile the shop order's contribution by order and product. A canceled order contributes zero to Popular and Recommended, even if its paid event arrives later. Recorded delivery completes fulfillment and establishes review eligibility.

Activity events update the daily counts as they are processed. Popular and Trending read the latest shared ranking published by the five-minute refresh. A reconciled cancellation affects that ranking when the next refresh is published.
