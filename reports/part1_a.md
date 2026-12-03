# Part 1 Database Design — A's Contribution

## A's contribution

A implemented the MySQL schema, shared read-only interfaces, SQL queries, and transaction interfaces for carts, checkout, and returns. A also developed the shared data generator with automatic validation and the unified loading entry point, and supplied the complete dataset used by all databases.

**Part 1 — Database design**

- **Question 1, database selection:** contributed the MySQL choices and reasons for storing relational business data.
- **Question 2, ERD:** designed 13 relational tables and the complete crow's foot ERD, including data types, keys, and relationship cardinalities.
- **Question 3, product attributes and variants — MySQL contribution, shared with B:** defined the product/SKU model and per-variant prices and stock, linked to MongoDB through shared IDs.
- **Question 4, session management — MySQL contribution, shared with C:** designed persistent cart storage and device tracking, and implemented cart opening, lookup, and quantity updates through the shared `user_id`.
- **Question 5, denormalization:** designed `carts.item_count` and explained its read, write, consistency, and storage trade-offs.
- **Question 7, challenges:** addressed relational data integrity, cross-database consistency, and payment-token storage.

**Part 2 — Queries**

A wrote the SQL and Python query scripts for:

- **Q3:** product variants with fewer than five units in stock.
- **Q7:** active carts, their last-used devices, unit counts, and subtotals.
- **Q8:** Sarah's orders, item details, payment methods, shipping choices, and order statuses.
- **Q9:** Sarah's returned items, refund or exchange statuses, refund amounts, and restocking fees.
- **Q10:** the average number of days between Sarah's purchases.
- **Q11:** the percentage of carts created in the past 30 days that did not convert to orders.
- **Q13:** each user's order count and number of days since their last purchase.

A also provides the MySQL variant and stock interface used by B's Q4; B is responsible for the combined query.

## Question 1. Choosing a database for each feature

The following features use MySQL with the InnoDB storage engine.

| Feature | Database type | Product | Reason |
|---|---|---|---|
| Users and persistent carts | Relational | MySQL | Foreign keys identify the cart owner. A unique constraint permits one active cart per user. |
| SKU prices and inventory | Relational | MySQL | Structured rows track each SKU separately. Constraints reject negative prices and stock. |
| Orders and payments | Relational | MySQL | Foreign keys link order items and payments to orders, supporting joined queries and valid references. |
| Shipping choices, fees, and estimates | Relational | MySQL | Structured rows store delivery choices and durations. Each order saves the chosen shipping details. |
| Returns, refunds, and exchanges | Relational | MySQL | Returns refer to purchased items through foreign keys. Separate detail tables represent refund and exchange outcomes. |

TODO (B): Add MongoDB choices for category-specific product attributes and behavior events, with reasons.

TODO (C): Add Redis choices for device sessions and the recent-view cache, and the Neo4j choice for purchase relationships, with reasons.

## Question 2. Relational schema and ERD

```mermaid
erDiagram
    USERS {
        BIGINT user_id PK "AUTO_INCREMENT, NOT NULL"
        VARCHAR(100) name "NOT NULL"
        VARCHAR(254) email UK "NOT NULL"
        DATETIME(6) created_at "UTC, NOT NULL"
    }
    CATEGORIES {
        BIGINT category_id PK "AUTO_INCREMENT, NOT NULL"
        VARCHAR(64) name UK "NOT NULL"
    }
    PRODUCTS {
        BIGINT product_id PK "AUTO_INCREMENT, NOT NULL"
        BIGINT category_id FK "NOT NULL"
        VARCHAR(160) name "NOT NULL"
        SMALLINT return_window_days "Nonnegative, NOT NULL"
        BIGINT restocking_fee_cents "Nonnegative cents, NOT NULL"
    }
    PRODUCT_VARIANTS {
        BIGINT variant_id PK "AUTO_INCREMENT, NOT NULL"
        BIGINT product_id FK "NOT NULL"
        VARCHAR(64) sku UK "NOT NULL"
        BIGINT unit_price_cents "Nonnegative cents, NOT NULL"
        INT stock_qty "Nonnegative, NOT NULL"
    }
    CARTS {
        BIGINT cart_id PK "AUTO_INCREMENT, NOT NULL"
        BIGINT user_id FK "NOT NULL"
        ENUM status "ACTIVE, CONVERTED, ABANDONED; NOT NULL"
        DATETIME(6) created_at "UTC, NOT NULL"
        DATETIME(6) updated_at "UTC, NOT NULL"
        ENUM last_device "tablet, laptop, phone, desktop; nullable"
        BIGINT item_count "Nonnegative quantity sum, default 0, NOT NULL"
        BIGINT version "Positive, default 1, NOT NULL"
        BIGINT active_user_id UK "Generated: user_id when ACTIVE, otherwise NULL"
    }
    CART_ITEMS {
        BIGINT cart_id PK, FK "NOT NULL"
        BIGINT variant_id PK, FK "NOT NULL"
        INT quantity "Positive, NOT NULL"
    }
    SHIPPING_OPTIONS {
        BIGINT shipping_option_id PK "AUTO_INCREMENT, NOT NULL"
        VARCHAR(64) name "NOT NULL"
        BIGINT fee_cents "Nonnegative cents, NOT NULL"
        SMALLINT dispatch_days "Nonnegative days from order placement, NOT NULL"
        SMALLINT transit_days "Nonnegative days from shipment, NOT NULL"
        BOOLEAN is_enabled "0 or 1, NOT NULL"
    }
    ORDERS {
        BIGINT order_id PK "AUTO_INCREMENT, NOT NULL"
        BIGINT cart_id FK, UK "NOT NULL"
        BIGINT shipping_option_id FK "NOT NULL"
        VARCHAR(64) shipping_name_snapshot "Checkout delivery name, NOT NULL"
        ENUM status "CONFIRMED, SHIPPED, DELIVERED, CANCELLED; NOT NULL"
        DATETIME(6) placed_at "UTC, NOT NULL"
        BIGINT subtotal_cents "Nonnegative cents, NOT NULL"
        BIGINT tax_cents "Nonnegative cents, NOT NULL"
        BIGINT shipping_fee_cents "Nonnegative cents, NOT NULL"
        BIGINT total_cents "Subtotal plus tax and shipping, NOT NULL"
        DATETIME(6) estimated_ship_at "UTC, NOT NULL"
        DATETIME(6) estimated_delivery_at "UTC, not before estimated shipment, NOT NULL"
        DATETIME(6) shipped_at "UTC, nullable"
        DATETIME(6) delivered_at "UTC, nullable"
    }
    ORDER_ITEMS {
        BIGINT order_item_id PK "AUTO_INCREMENT, NOT NULL"
        BIGINT order_id FK, UK "Composite UK(order_id, variant_id), NOT NULL"
        BIGINT variant_id FK, UK "Composite UK(order_id, variant_id), NOT NULL"
        INT quantity "Positive, NOT NULL"
        VARCHAR(160) product_name_snapshot "Checkout product name, NOT NULL"
        BIGINT unit_price_cents "Nonnegative checkout unit price in cents, NOT NULL"
        SMALLINT return_window_days "Nonnegative checkout policy days, NOT NULL"
        BIGINT restocking_fee_cents "Nonnegative checkout policy fee in cents, NOT NULL"
    }
    PAYMENTS {
        BIGINT payment_id PK "AUTO_INCREMENT, NOT NULL"
        BIGINT order_id FK, UK "NOT NULL"
        ENUM method "CARD, BANK_ACCOUNT; NOT NULL"
        VARCHAR(160) provider_token "Payment-provider token, NOT NULL"
        BIGINT amount_cents "Nonnegative cents, must match order total, NOT NULL"
        DATETIME(6) approved_at "UTC, NOT NULL"
    }
    RETURNS {
        BIGINT return_id PK "AUTO_INCREMENT, NOT NULL"
        BIGINT order_item_id FK, UK "NOT NULL"
        INT quantity "Positive, NOT NULL"
        ENUM resolution "REFUND, EXCHANGE; NOT NULL"
        ENUM status "REQUESTED, IN_TRANSIT, RECEIVED, COMPLETED, REJECTED; NOT NULL"
        VARCHAR(255) reason "NOT NULL"
        DATETIME(6) requested_at "UTC, NOT NULL"
        DATETIME(6) updated_at "UTC, NOT NULL"
        VARCHAR(24) return_shipping_method "Nullable"
        VARCHAR(160) return_label_ref "Printable label reference, nullable"
        VARCHAR(64) return_tracking_code "Nullable"
        DATETIME(6) estimated_resolution_at "UTC, nullable"
    }
    RETURN_REFUNDS {
        BIGINT return_id PK, FK "REFUND request, NOT NULL"
        BIGINT refund_amount_cents "Nonnegative net cents, NULL until completion"
        BIGINT restocking_fee_cents "Nonnegative actual fee in cents, default 0, NOT NULL"
    }
    RETURN_EXCHANGES {
        BIGINT return_id PK, FK "EXCHANGE request, NOT NULL"
        BIGINT exchange_variant_id FK "Replacement variant, NOT NULL"
        DATETIME(6) shipped_at "UTC replacement shipment time, nullable"
    }
    USERS ||--o{ CARTS : owns
    CATEGORIES ||--o{ PRODUCTS : classifies
    PRODUCTS ||--|{ PRODUCT_VARIANTS : has
    CARTS ||--o{ CART_ITEMS : holds
    PRODUCT_VARIANTS ||--o{ CART_ITEMS : selected
    CARTS ||--o| ORDERS : converts
    SHIPPING_OPTIONS ||--o{ ORDERS : selected
    ORDERS ||--|{ ORDER_ITEMS : contains
    PRODUCT_VARIANTS ||--o{ ORDER_ITEMS : purchased
    ORDERS ||--o| PAYMENTS : paid
    ORDER_ITEMS ||--o| RETURNS : returned
    RETURNS ||--o| RETURN_REFUNDS : refunded
    RETURNS ||--o| RETURN_EXCHANGES : exchanged
    PRODUCT_VARIANTS ||--o{ RETURN_EXCHANGES : replacement
```

> **Note:** Each return has exactly one detail record: either a refund or an exchange. An order has zero or one payment; confirmed, shipped, and delivered orders require an approved payment.

TODO: Insert the rendered ERD in the final PDF or Word report.

## Question 3. Varying product attributes

Category-specific attributes are stored in MongoDB, while each SKU's price and stock are stored in MySQL.

A product can have several sellable variants, or SKUs. For example, blue/M and blue/L are different variants of the same dress. Each variant has its own row and `stock_qty` in `product_variants`. Shared `product_id` and `variant_id` values link MongoDB specifications, such as color and size, to that exact SKU.

TODO (B): Compare at least two attribute-modeling approaches and justify the choice of MongoDB.

## Question 4. Session management

Device sessions are stored in Redis, while persistent carts are stored in MySQL and linked to the user by `user_id`.

MySQL stores cart ownership in `carts.user_id` and selected SKUs and quantities in `cart_items`. A unique constraint permits at most one active cart per user. The user's device sessions identify the same `user_id`, so different devices access the same cart. `last_device` and `updated_at` record the most recent cart access.

Redis session expiry does not delete the cart. After logging in again, the user can restore it through the same `user_id`. `open_cart` creates or restores the active cart and records the current device; `get_active_cart` reads its items and subtotal.

TODO (C): Add the Redis session structure, expiry policy, and cross-device session flow.

## Question 5. Denormalization

We denormalize the cart item count by storing `SUM(cart_items.quantity)` in `carts.item_count`, so it can be read directly.

- Read: Q7 reads the stored count; the subtotal still requires prices and quantities.
- Write: `set_cart_item_quantity` recalculates the count when changing cart items, adding work to writes.
- Consistency: The update function locks the cart and changes its items and count in one transaction. Failure rolls back both changes. Check the count against `SUM(cart_items.quantity)` to detect differences caused by other writers; empty carts use zero.
- Storage: Each cart stores one extra `BIGINT`, duplicating a value that can be calculated from its items.

## Question 7. Challenges and payment data security

- Concurrent purchases and partial writes: Two checkouts may compete for the same stock, and a failure could leave an incomplete order. Checkout locks the cart and product records, deducts stock only when enough remains, and commits stock, order items, payment, and cart status together. Any failure rolls back the operation.
- Cross-database consistency: Copies of related data in different stores can become outdated or disagree. Use shared IDs to match records and define one source of truth for each data type: MySQL for stock, orders, and payment records, and MongoDB for descriptive product attributes. Refresh the Redis cache and Neo4j graph from their source data.
- Payment security: Storing full card details would expose sensitive payment information. Store provider tokens, payment methods, amounts, approval times, and order references instead of full card numbers or CVV values. This project uses simulated provider tokens.

TODO (B/C): Add the chosen synchronization and failure-handling strategy.

## Revision log examples

The following entries are hypothetical examples; the dates are illustrative.

### Revision 1. Preserve purchase-time information

- Date: 2026-11-22
- Component: Order history model.
- Previous design: Order details referenced the product catalog to obtain the product name, price, and return policy.
- Revised design: Store purchase-time values in `order_items`, including `product_name_snapshot`, `unit_price_cents`, `return_window_days`, and `restocking_fee_cents`.
- Rationale: Catalog prices, names, and policies can change. Reading their current values could misrepresent an earlier purchase. Snapshots preserve the original order information, at the cost of additional storage.

### Revision 2. Separate refund and exchange details

- Date: 2026-11-23
- Component: Return data model.
- Previous design: A single `returns` table contained both refund fields and replacement-SKU fields.
- Revised design: Keep common information in `returns`, refund amounts and fees in `return_refunds`, and replacement details in `return_exchanges`. The detail tables reference the common record through `return_id`.
- Rationale: The original table mixed two different outcomes and required unrelated fields to remain NULL. Separate detail tables make each outcome clearer and allow type-specific constraints, although queries require additional joins.
