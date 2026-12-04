# E-commerce Database Backend

Team members: Jingyi Xiang, Philia Juang, and Xuefei Guo.

## Part 1. Database Design

### 1.1 Database Choice per Feature

A stock keeping unit (SKU) is a specific sellable product variant, such as a blue dress in size M.

| Feature | Database type | Product | Reason |
|---|---|---|---|
| Users and persistent carts | Relational | MySQL | Carts need persistent storage and valid links to users and SKUs. MySQL provides relational tables and foreign keys. |
| SKU prices and inventory | Relational | MySQL | Each SKU needs valid prices and stock quantities. MySQL provides constraints and transactions to keep inventory updates consistent. |
| Orders and payments | Relational | MySQL | Orders, payment records, and inventory must stay consistent. MySQL supports transactions across these related records. |
| Shipping choices, fees, and estimates | Relational | MySQL | Shipping options, fees, tax, and delivery estimates are structured and linked to orders, making relational tables suitable. |
| Returns, refunds, and exchanges | Relational | MySQL | Returns must link to purchased items and track refund or exchange outcomes. MySQL supports these relationships with foreign keys and transactions. |

TODO (Jingyi Xiang): Add MongoDB rows to this table for category-specific product attributes, variant specifications, and behavior events, with reasons.

TODO (Philia Juang): Add Redis rows to this table for device sessions and the recent-view cache, and a Neo4j row for co-purchase relationships, with reasons.

### 1.2 Relational Schema and ERD

```mermaid
%%{init: {"themeVariables": {"fontSize": "26px"}, "er": {"fontSize": 26, "entityPadding": 8, "nodeSpacing": 20, "rankSpacing": 30, "useMaxWidth": true}, "themeCSS": "text, .nodeLabel, .edgeLabel .label { font-size: 26px !important; } rect.er.attributeBoxOdd, rect.er.attributeBoxEven { stroke: none !important; } .node .divider { display: none !important; }"}}%%
erDiagram
    direction LR
    USERS {
        BIGINT user_id PK
        VARCHAR(100) name
        VARCHAR(254) email UK
        DATETIME(6) created_at
    }
    CATEGORIES {
        BIGINT category_id PK
        VARCHAR(64) name UK
    }
    PRODUCTS {
        BIGINT product_id PK
        BIGINT category_id FK
        VARCHAR(160) name
        SMALLINT return_window_days
        BIGINT restocking_fee_cents
    }
    PRODUCT_VARIANTS {
        BIGINT variant_id PK
        BIGINT product_id FK
        VARCHAR(64) sku UK
        BIGINT unit_price_cents
        INT stock_qty
    }
    CARTS {
        BIGINT cart_id PK
        BIGINT user_id FK
        ENUM status
        DATETIME(6) created_at
        DATETIME(6) updated_at
        ENUM last_device
        BIGINT item_count
        BIGINT version
        BIGINT active_user_id UK
    }
    CART_ITEMS {
        BIGINT cart_id PK, FK
        BIGINT variant_id PK, FK
        INT quantity
    }
    SHIPPING_OPTIONS {
        BIGINT shipping_option_id PK
        VARCHAR(64) name
        BIGINT fee_cents
        SMALLINT dispatch_days
        SMALLINT transit_days
        BOOLEAN is_enabled
    }
    ORDERS {
        BIGINT order_id PK
        BIGINT cart_id FK, UK
        BIGINT shipping_option_id FK
        VARCHAR(64) shipping_name_snapshot
        ENUM status
        DATETIME(6) placed_at
        BIGINT subtotal_cents
        BIGINT tax_cents
        BIGINT shipping_fee_cents
        BIGINT total_cents
        DATETIME(6) estimated_ship_at
        DATETIME(6) estimated_delivery_at
        DATETIME(6) shipped_at
        DATETIME(6) delivered_at
    }
    %% ORDER_ITEMS has a composite unique key on (order_id, variant_id).
    ORDER_ITEMS {
        BIGINT order_item_id PK
        BIGINT order_id FK
        BIGINT variant_id FK
        INT quantity
        VARCHAR(160) product_name_snapshot
        BIGINT unit_price_cents
        SMALLINT return_window_days
        BIGINT restocking_fee_cents
    }
    PAYMENTS {
        BIGINT payment_id PK
        BIGINT order_id FK, UK
        ENUM method
        VARCHAR(160) provider_token
        BIGINT amount_cents
        DATETIME(6) approved_at
    }
    RETURNS {
        BIGINT return_id PK
        BIGINT order_item_id FK, UK
        INT quantity
        ENUM resolution
        ENUM status
        VARCHAR(255) reason
        DATETIME(6) requested_at
        DATETIME(6) updated_at
        VARCHAR(24) return_shipping_method
        VARCHAR(160) return_label_ref
        VARCHAR(64) return_tracking_code
        DATETIME(6) estimated_resolution_at
    }
    RETURN_REFUNDS {
        BIGINT return_id PK, FK
        BIGINT refund_amount_cents
        BIGINT restocking_fee_cents
    }
    RETURN_EXCHANGES {
        BIGINT return_id PK, FK
        BIGINT exchange_variant_id FK
        DATETIME(6) shipped_at
    }
    USERS ||..o{ CARTS : owns
    CATEGORIES ||..o{ PRODUCTS : classifies
    PRODUCTS ||..|{ PRODUCT_VARIANTS : has
    CARTS ||--o{ CART_ITEMS : holds
    PRODUCT_VARIANTS ||--o{ CART_ITEMS : selected
    CARTS ||..o| ORDERS : converts
    SHIPPING_OPTIONS ||..o{ ORDERS : selected
    ORDERS ||..|{ ORDER_ITEMS : contains
    PRODUCT_VARIANTS ||..o{ ORDER_ITEMS : purchased
    ORDERS ||..o| PAYMENTS : paid
    ORDER_ITEMS ||..o| RETURNS : returned
    RETURNS ||--o| RETURN_REFUNDS : refunded
    RETURNS ||--o| RETURN_EXCHANGES : exchanged
    PRODUCT_VARIANTS ||..o{ RETURN_EXCHANGES : replacement
```

### 1.3 Varying Product Attributes and Variants

Category-specific attributes are stored in MongoDB, while each SKU's price and stock are stored in MySQL.

A product can have several sellable variants, or SKUs. For example, blue/M and blue/L are different variants of the same dress. Each variant has its own row and `stock_qty` in `product_variants`. Shared `product_id` and `variant_id` values link MongoDB specifications, such as color and size, to that exact SKU.

TODO (Jingyi Xiang): Compare at least two attribute-modeling approaches and justify the choice of MongoDB.

### 1.4 Session Management

Device sessions are stored in Redis, while persistent carts are stored in MySQL and linked to the user by `user_id`.

MySQL stores cart ownership in `carts.user_id` and selected SKUs and quantities in `cart_items`. A unique constraint permits at most one active cart per user. The user's device sessions identify the same `user_id`, so different devices access the same cart. `last_device` and `updated_at` record the most recent cart access.

Redis session expiry does not delete the cart. After logging in again, the user retrieves the active cart through the same `user_id`. If no active cart exists, a new one is created.

TODO (Philia Juang): Add the Redis session structure, expiry policy, and cross-device session flow.

### 1.5 Denormalization

We denormalize the cart item count by storing `SUM(cart_items.quantity)` in `carts.item_count`, so it can be read directly.

- Read: The count can be read without summing item quantities each time. The subtotal still requires prices and quantities.
- Write: Changes to cart items also require recalculating and saving the count, adding work to writes.
- Consistency: Missed updates can leave the stored count incorrect. Lock the cart and update its items and count in one transaction. If they disagree, recalculate the count from the items; empty carts use zero.
- Storage: Each cart stores one extra `BIGINT`, duplicating a value that can be calculated from its items.

### 1.6 Data Flow

MySQL stores users, SKU prices and stock, carts, orders, payments, and returns. Its changes become available to new transactions after commit. The Python application exchanges data between stores and uses shared IDs to match records.

```mermaid
flowchart LR
    SQL[("MySQL<br/>Business data")]
    APP["Python application"]
    MONGO[("MongoDB<br/>Product attributes and events")]
    REDIS[("Redis<br/>Sessions and cache")]
    NEO[("Neo4j<br/>Purchase relationships")]

    SQL <-->|"Read and write"| APP
    APP <-->|"Product details and events"| MONGO
    APP <-->|"Sessions and recent views"| REDIS
    APP -->|"Refresh from MySQL"| NEO
    NEO -->|"Related products"| APP
```

- Product sync: Copy product IDs, names, and categories from MySQL to MongoDB when synchronization runs. Detailed attributes stay in MongoDB.
- Events: Save user actions in MongoDB. Record cart actions after the MySQL cart update commits.
- Sessions: Read the user ID from Redis, then use it to find the user's cart in MySQL.
- Recent views: Read Redis first. On a cache miss, read MongoDB and cache the result for five minutes. A new view clears that user's cache. If clearing fails, the cache still expires after its TTL.
- Purchase graph: When synchronization runs, copy products and paid, non-cancelled orders from one consistent MySQL snapshot to Neo4j. Later changes appear after the next successful sync. Rerun synchronization if it fails.

Freshness: MySQL changes are visible to new transactions after commit. Cached views may be up to five minutes old. Catalog copies and Neo4j may lag until the next successful sync.

Latency: Cache hits avoid an extra MongoDB read and should be faster than cache misses. Read queries target under two seconds.

### 1.7 Challenges and Payment Data Security

- Concurrent purchases and partial writes: Two checkouts may compete for the same stock, and a failure could leave an incomplete order. Checkout locks the cart and product records, deducts stock only when enough remains, and commits stock, order items, payment, and cart status together. Any failure rolls back the operation.
- Cross-database consistency: Copies of related data in different stores can become outdated or disagree. Use shared IDs to match records and define one source of truth for each data type: MySQL for stock, orders, and payment records, and MongoDB for descriptive product attributes. Refresh the Redis cache and Neo4j graph from their source data.
- Payment security: Storing full card details would expose sensitive payment information. Store provider tokens, payment methods, amounts, approval times, and order references instead of full card numbers or CVV values. This project uses simulated provider tokens.

TODO (Jingyi Xiang): Add challenges specific to the MongoDB design and their mitigations.

TODO (Philia Juang): Add challenges specific to the Redis and Neo4j designs and their mitigations.

### 1.8 In-memory Storage

TODO (Philia Juang): Explain why device sessions and recent-view results are suitable for Redis. Include the 30-minute inactivity TTL for sessions, the five-minute cache TTL, cache hits and misses, invalidation after new views, and cache clearing during reloads.

TODO (Philia Juang): Explain how Redis uses persistent source data and how expiry or invalidation failure affects consistency.

### 1.9 Behavior Tracking

TODO (Jingyi Xiang): Explain when views, clicks, searches, and cart actions are captured. Show the event structure, shared IDs, UTC timestamps, duplicate-event handling, and how view duration is recorded.

TODO (Jingyi Xiang): Explain why the storage and indexing design suits high-volume events. Connect the explanation to the implemented MongoDB collections, batch loading, and query indexes.

### 1.10 Graph Model

TODO (Philia Juang): Insert the implemented graph model with node labels, relationship types, properties, and uniqueness constraints.

TODO (Philia Juang): Explain how purchase data is synchronized from MySQL. Use the co-purchase query to explain when graph traversal is useful compared with relational joins, and include evidence from the implemented Neo4j model.

## Part 2. Fetching Data

Sarah is identified by name, and time windows use the current UTC time. No manual parameters are required. Time-dependent results reflect the query's execution time.

The full dataset contains 10,000 users, 5,000 products, 100,000 orders, and 500,000 behavior events.

Each query is timed three times, including execution, result fetching, and Python processing. The reported runtime is the median.

### Q1. Fashion Products and Attributes

Database(s): MongoDB.

TODO (Jingyi Xiang): Insert the native query, and briefly explain its filters, grouping, and output.

TODO (Jingyi Xiang): Insert actual results and explain the result or statistical interpretation.

TODO (Jingyi Xiang): Record all three runtimes, their median, and the available execution plan(s).

### Q2. Sarah's Five Most Recently Viewed Products in the Past Six Months

Database(s): MySQL, Redis, and MongoDB.

TODO (Philia Juang leads; Jingyi Xiang supplies the MongoDB query and plan): Insert the native query and cross-store result-combining code, and briefly explain its filters, grouping, and output.

TODO (Philia Juang): Insert actual results and explain the result or statistical interpretation.

TODO (Philia Juang leads; Jingyi Xiang supplies the MongoDB query and plan): Record all three runtimes, their median, and the available execution plan(s).

### Q3. Product Variants with Fewer than Five Units in Stock

Database: MySQL. Code: `queries/q03.py`.

Return every product variant with fewer than five units in stock. Sort by stock quantity from lowest to highest, then by variant ID.

```sql
SELECT product_id, variant_id, sku, stock_qty
FROM product_variants
WHERE stock_qty < 5
ORDER BY stock_qty, variant_id;
```

Results: 3,209 variants have fewer than five units in stock. Only five sample rows are shown below.

| Product ID | Variant ID | SKU | Stock |
|---|---|---|---|
| 1 | 1 | SKU-1-1 | 0 |
| 6 | 22 | SKU-6-3 | 1 |
| 4 | 12 | SKU-4-1 | 2 |
| 13 | 41 | SKU-13-2 | 3 |
| 1 | 2 | SKU-1-2 | 4 |

Runtime (seconds), runs 1-3: 0.011723, 0.010861, 0.010356; median: 0.010861.

Execution plan (condensed):

```text
Index range scan on product_variants
Index: idx_product_variants_stock_qty
Condition: stock_qty < 5
Estimated rows: 3,209
```

MySQL uses the stock index to find variants with fewer than five units in stock. The estimated row count is the optimizer's prediction; the actual result also contains 3,209 rows.

### Q4. Fashion Products Available in Blue or Large

Database(s): MongoDB and MySQL.

TODO (Jingyi Xiang): Insert the native query and cross-store result-combining code, and briefly explain its filters, grouping, and output.

TODO (Jingyi Xiang): Insert actual results and explain the result or statistical interpretation.

TODO (Jingyi Xiang): Record all three runtimes, their median, and the available execution plan(s).

### Q5. Product Page View Counts

Database(s): MongoDB.

TODO (Jingyi Xiang): Insert the native query, and briefly explain its filters, grouping, and output.

TODO (Jingyi Xiang): Insert actual results and explain the result or statistical interpretation.

TODO (Jingyi Xiang): Record all three runtimes, their median, and the available execution plan(s).

### Q6. Sarah's Search Terms in the Past 30 Days by Frequency and Time of Day

Database(s): MySQL and MongoDB.

TODO (Jingyi Xiang): Use the four UTC periods: night 00:00-05:59, morning 06:00-11:59, afternoon 12:00-17:59, and evening 18:00-23:59.

TODO (Jingyi Xiang): Insert the native query and cross-store result-combining code, and briefly explain its filters, grouping, and output.

TODO (Jingyi Xiang): Insert actual results and explain the result or statistical interpretation.

TODO (Jingyi Xiang): Record all three runtimes, their median, and the available execution plan(s).

### Q7. Active Carts, Last-used Devices, Item Counts, and Totals

Database: MySQL. Code: `queries/q07.py`.

For each cart with status `ACTIVE`, show its last-used device, item count, and subtotal. Item count is the sum of item quantities. Subtotal is the sum of each item's quantity multiplied by its current unit price, excluding tax and shipping. Empty carts are included with an item count and subtotal of zero.

```sql
SELECT c.cart_id, c.last_device, c.item_count,
       COALESCE(SUM(ci.quantity *
                    CAST(pv.unit_price_cents AS DECIMAL(65, 0))), 0)
           AS subtotal_cents
FROM carts AS c
LEFT JOIN cart_items AS ci ON ci.cart_id = c.cart_id
LEFT JOIN product_variants AS pv ON pv.variant_id = ci.variant_id
WHERE c.status = 'ACTIVE'
GROUP BY c.cart_id, c.last_device, c.item_count
ORDER BY c.cart_id;
```

Results: 5,930 active carts, including 1,156 empty carts. Only four sample rows are shown below: three non-empty carts and one empty cart.

| Cart ID | Last device | Units | Subtotal (cents) |
|---|---|---|---|
| 100001 | laptop | 5 | 110,700 |
| 100003 | tablet | 1 | 8,300 |
| 100006 | phone | 6 | 25,500 |
| 100020 | NULL | 0 | 0 |

Runtime (seconds), runs 1-3: 0.065888, 0.045134, 0.037693; median: 0.045134.

Execution plan (condensed):

```text
Sort
Temporary-table aggregation
c:  idx_carts_status_cart (status = 'ACTIVE')
ci: PRIMARY (cart_id = c.cart_id)
pv: PRIMARY (variant_id = ci.variant_id)
```

An index finds active carts; primary-key lookups retrieve items and prices. The plan uses a temporary table to group each cart before sorting.

### Q8. Sarah's Orders, Payments, Shipping Options, and Statuses

Database: MySQL. Code: `queries/q08.py`.

List all of Sarah's orders, including cancelled orders, with one row for each order item. Show the item details, payment method, shipping option, and order status. Product names, unit prices, and shipping option names are the values saved when the order was placed. Orders without a payment record show `NULL` as the payment method. List the newest orders first.

```sql
SELECT o.order_id, oi.order_item_id, oi.product_name_snapshot,
       pv.sku, oi.quantity, oi.unit_price_cents,
       p.method AS payment_method, o.shipping_name_snapshot,
       o.status AS order_status
FROM orders AS o
JOIN carts AS c ON c.cart_id = o.cart_id
JOIN users AS u ON u.user_id = c.user_id
JOIN order_items AS oi ON oi.order_id = o.order_id
JOIN product_variants AS pv ON pv.variant_id = oi.variant_id
LEFT JOIN payments AS p ON p.order_id = o.order_id
WHERE u.name = 'Sarah'
ORDER BY o.placed_at DESC, o.order_id DESC, oi.order_item_id;
```

Results: 8 orders containing 29 order-item rows. The first table summarizes all 8 orders. The second table shows only four sample order-item rows.

| Order ID | Item rows | Payment method | Shipping | Status |
|---|---|---|---|---|
| 8 | 1 | CARD | Express | SHIPPED |
| 7 | 4 | NULL | Overnight | CANCELLED |
| 6 | 5 | BANK_ACCOUNT | Express | DELIVERED |
| 5 | 4 | BANK_ACCOUNT | Express | DELIVERED |
| 4 | 1 | CARD | Overnight | DELIVERED |
| 3 | 5 | CARD | Overnight | DELIVERED |
| 2 | 5 | BANK_ACCOUNT | Express | DELIVERED |
| 1 | 4 | CARD | Overnight | DELIVERED |

Order-item sample:

| Order ID | Product | SKU | Quantity | Unit price (cents) |
|---|---|---|---|---|
| 8 | Wireless Headphones 14 | SKU-14-2 | 1 | 9,600 |
| 7 | Wireless Headphones 1042 | SKU-1042-2 | 1 | 11,200 |
| 3 | Wireless Headphones 34 | SKU-34-1 | 3 | 16,200 |
| 1 | Summer Dress 1 | SKU-1-1 | 1 | 9,800 |

Order 7 is cancelled and has no payment record, so its payment method is NULL.

Runtime (seconds), runs 1-3: 0.001668, 0.001486, 0.001517; median: 0.001517.

Execution plan (condensed):

```text
u:  table scan, filter name = 'Sarah'
c:  idx_carts_user_status (user_id)
o:  uq_orders_cart (cart_id)
p:  uq_payments_order (order_id)
oi: uq_order_items_order_variant (order_id)
pv: PRIMARY (variant_id)
Sort: placed_at DESC, order_id DESC, order_item_id
```

MySQL scans the users table to find Sarah, uses indexes to retrieve her orders, items, and payments, then sorts the orders from newest to oldest.

### Q9. Sarah's Returns, Refunds, Exchanges, and Restocking Fees

Database: MySQL. Code: `queries/q09.py`.

List Sarah's return requests, showing the item and quantity, whether a refund or exchange was requested, and its current status. Show the refund amount after deducting the restocking fee, and show the fee separately; both amounts are in cents. A `NULL` refund means that the request is for an exchange or the refund has not been completed.

```sql
SELECT r.return_id, oi.order_item_id, oi.product_name_snapshot,
       pv.sku, r.quantity, r.resolution, r.status,
       rf.refund_amount_cents,
       COALESCE(rf.restocking_fee_cents, 0) AS restocking_fee_cents
FROM returns AS r
JOIN order_items AS oi ON oi.order_item_id = r.order_item_id
JOIN orders AS o ON o.order_id = oi.order_id
JOIN carts AS c ON c.cart_id = o.cart_id
JOIN users AS u ON u.user_id = c.user_id
JOIN product_variants AS pv ON pv.variant_id = oi.variant_id
LEFT JOIN return_refunds AS rf ON rf.return_id = r.return_id
WHERE u.name = 'Sarah'
ORDER BY r.requested_at DESC, r.return_id DESC;
```

Results: all 3 return records are shown.

| Return ID | Item (SKU) | Quantity | Resolution | Status | Refund (cents) | Fee (cents) |
|---|---|---|---|---|---|---|
| 3 | Summer Dress 69 (SKU-69-2) | 1 | EXCHANGE | REQUESTED | NULL | 0 |
| 2 | Summer Dress 73 (SKU-73-5) | 1 | EXCHANGE | COMPLETED | NULL | 0 |
| 1 | Wireless Headphones 2 (SKU-2-1) | 1 | REFUND | COMPLETED | 29,700 | 500 |

One exchange is requested, one exchange is completed, and one refund is completed. The completed refund pays back 29,700 cents after a 500-cent restocking fee. Exchange requests have `NULL` refund amounts.

Runtime (seconds), runs 1-3: 0.020975, 0.015546, 0.013466; median: 0.015546.

Execution plan (condensed):

```text
r: table scan (estimated 3,614 rows), then sort by request time
rf, oi, pv, o, c, u: single-row PRIMARY lookups
Filter: u.name = 'Sarah'
```

MySQL scans the return requests, retrieves the related order and user records by primary key, and keeps Sarah's requests. Results are sorted from newest request to oldest.

### Q10. Average Time Between Sarah's Purchases

Database: MySQL. Code: `queries/q10.py`.

Calculate Sarah's average time between purchases. Use approved payments for orders that are not cancelled. Sort them by payment approval time, calculate the interval between each purchase and the previous one, and average these intervals. Express the result in days, with one day equal to 24 hours; the result can include a fraction of a day. Fewer than two purchases gives `NULL`.

```sql
WITH purchases AS (
    SELECT p.approved_at,
           LAG(p.approved_at) OVER (
               ORDER BY p.approved_at, p.order_id
           ) AS previous_purchase_at
    FROM payments AS p
    JOIN orders AS o ON o.order_id = p.order_id
    JOIN carts AS c ON c.cart_id = o.cart_id
    JOIN users AS u ON u.user_id = c.user_id
    WHERE u.name = 'Sarah' AND o.status <> 'CANCELLED'
),
purchase_intervals AS (
    SELECT TIMESTAMPDIFF(MICROSECOND,
                         previous_purchase_at, approved_at)
               / 1000000.0 AS interval_seconds
    FROM purchases
    WHERE previous_purchase_at IS NOT NULL
)
SELECT AVG(interval_seconds) / 86400.0
           AS average_days_between_purchases
FROM purchase_intervals;
```

Result: Sarah's purchases are 58.166667 days apart on average, approximately 58.17 days.

Runtime (seconds), runs 1-3: 0.001122, 0.000954, 0.000943; median: 0.000954.

Execution plan (condensed):

```text
u: table scan, filter name = 'Sarah'
c: idx_carts_user_status
o: uq_orders_cart, filter out CANCELLED
p: uq_payments_order
Sort by payment time -> LAG window -> materialize purchases -> AVG
```

MySQL uses indexes to retrieve Sarah's payments and sorts them by approval time. The `LAG` window function finds the previous purchase time for each row, and `AVG` calculates the average interval.

### Q11. Cart Non-conversion Rate in the Past 30 Days

Database: MySQL. Code: `queries/q11.py`.

Use all carts created in the 30 days before the query runs. A cart is unconverted if it has no linked order by that time. Calculate the percentage as the number of unconverted carts divided by the total number of carts created in this period, multiplied by 100. A linked order still counts as a conversion if it was later cancelled. Return `NULL` if no carts were created in this period.

```sql
WITH cart_counts AS (
    SELECT COUNT(*) AS cart_count,
           COUNT(CASE WHEN o.order_id IS NULL THEN 1 END)
               AS unconverted_cart_count
    FROM carts AS c
    LEFT JOIN orders AS o
        ON o.cart_id = c.cart_id
        AND o.placed_at <= UTC_TIMESTAMP(6)
    WHERE c.created_at BETWEEN UTC_TIMESTAMP(6) - INTERVAL 30 DAY
                           AND UTC_TIMESTAMP(6)
)
SELECT cart_count, unconverted_cart_count,
       100.0 * unconverted_cart_count / NULLIF(cart_count, 0)
           AS unconverted_pct
FROM cart_counts;
```

Results:

| Carts created in past 30 days | Unconverted carts | Unconverted (%) |
|---|---|---|
| 13,670 | 4,976 | 36.40088 |

4,976 of the 13,670 carts created in this period had no linked order: 4,976 / 13,670 × 100 ≈ 36.40%.

Runtime (seconds), runs 1-3: 0.013152, 0.011240, 0.011072; median: 0.011240.

Execution plan (condensed):

```text
operation: Rows fetched before execution
access_type: rows_fetched_before_execution
estimated_rows: 1
```

MySQL reports that the single summary row was fetched before execution. This plan does not show how the carts and orders tables were accessed, so it provides no evidence of which indexes were used.

### Q12. Top Three Products Co-purchased with Headphones

Database(s): Neo4j.

TODO (Philia Juang): Insert the native query, and briefly explain its filters, grouping, and output.

TODO (Philia Juang): Insert actual results and explain the result or statistical interpretation.

TODO (Philia Juang): Record all three runtimes, their median, and the available execution plan(s).

### Q13. Order Count and Days Since Last Purchase for Every User

Database: MySQL. Code: `queries/q13.py`.

For every user, show the total number of orders and the days since their last purchase. Count all orders, including cancelled orders. The last purchase is the latest approved payment for an order that is not cancelled. Count whole 24-hour days from that payment to the time the query runs. Users with no orders have an order count of 0; users with no qualifying payment have `NULL` for days since last purchase.

```sql
WITH user_summary AS (
    SELECT u.user_id, COUNT(o.order_id) AS order_count,
           MAX(p.approved_at) AS last_purchase_at
    FROM users AS u
    LEFT JOIN carts AS c ON c.user_id = u.user_id
    LEFT JOIN orders AS o ON o.cart_id = c.cart_id
    LEFT JOIN payments AS p
        ON p.order_id = o.order_id
        AND o.status <> 'CANCELLED'
    GROUP BY u.user_id
)
SELECT user_id, order_count,
       TIMESTAMPDIFF(DAY, last_purchase_at, UTC_TIMESTAMP(6))
           AS days_since_last_purchase
FROM user_summary
ORDER BY user_id;
```

Results: one row for each of the 10,000 users, including 101 with no orders. The order counts add up to 100,000. Only five sample rows are shown below: the first four users and one user without orders.

| User ID | Order count | Days since last purchase |
|---|---|---|
| 1 | 8 | 1 |
| 2 | 13 | 8 |
| 3 | 8 | 17 |
| 4 | 10 | 104 |
| 2837 | 0 | NULL |

Runtime (seconds), runs 1-3: 0.293996, 0.248248, 0.250558; median: 0.250558.

Execution plan (condensed):

```text
u: PRIMARY covering index scan
c: idx_carts_user_status (user_id)
o: uq_orders_cart (cart_id)
p: uq_payments_order (order_id), payments on non-cancelled orders
Group by user_id -> materialize user_summary -> sort by user_id
```

MySQL scans all users and uses indexed left joins to retrieve their orders and payments, keeping users who have no orders. It groups the records by user to calculate the order count and latest purchase time, then sorts by user ID.

## Individual Contributions

### Jingyi Xiang

Implemented the MongoDB schemas, validators, indexes, and product/event writers. Contributed to data generation; responsible for MongoDB documentation and query verification, and consolidation of the final report and revision log. Part 1 responsibilities: Questions 1, 3, and 9. Part 2 Q1, Q4-Q6, and the MongoDB recent-view helper for Q2. Responsible for the corresponding Part 1 and Part 2 report sections.

### Philia Juang

Implemented Redis sessions, caching and session loading; the Neo4j model and synchronization; and the unified query runner. Added cache invalidation and Redis error handling. Documented Redis keys and wrote manual Redis/Q2 tests; responsible for integration checks and Q2/Q12 performance evaluation. Part 1 responsibilities: Questions 1, 4, 6, 8, and 10. Part 2 Q2 and Q12. Responsible for the corresponding Part 1 and Part 2 report sections.

### Xuefei Guo

Implemented the MySQL schema, interfaces, transactions and loader. Added the final data generator, validation and unified loading entry point; refined shared queries and performance collection; and the MySQL design report. Part 1 responsibilities: Questions 1, 2, 3, 4, 5, and 7. Part 2 Q3, Q7-Q11, and Q13. Wrote the corresponding Part 1 and Part 2 report sections.

## Sources and AI Use

OpenAI GPT was used to write the data-generation script (`generator/generate.py`) for the synthetic dataset.

PCI Security Standards. [PCI DSS Tokenization Guidelines](https://www.pcisecuritystandards.org/documents/Tokenization_Guidelines_Info_Supplement.pdf).

TODO any other sources.
