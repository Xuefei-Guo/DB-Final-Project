# E-commerce Database Backend

Team members: Jingyi Xiang, Philia Juang, and Xuefei Guo.

## Part 1. Database Design

### 1.1 Database Choice per Feature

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

Sarah is identified by name, and time windows use the current UTC time. No manual parameters are required.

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

Database(s): MySQL.

TODO (Xuefei Guo): Insert the native query, and briefly explain its filters, grouping, and output.

TODO (Xuefei Guo): Insert actual results and explain the result or statistical interpretation.

TODO (Xuefei Guo): Record all three runtimes, their median, and the available execution plan(s).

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

Database(s): MySQL.

TODO (Xuefei Guo): Insert the native query, and briefly explain its filters, grouping, and output.

TODO (Xuefei Guo): Insert actual results and explain the result or statistical interpretation.

TODO (Xuefei Guo): Record all three runtimes, their median, and the available execution plan(s).

### Q8. Sarah's Orders, Payments, Shipping Options, and Statuses

Database(s): MySQL.

TODO (Xuefei Guo): Insert the native query, and briefly explain its filters, grouping, and output.

TODO (Xuefei Guo): Insert actual results and explain the result or statistical interpretation.

TODO (Xuefei Guo): Record all three runtimes, their median, and the available execution plan(s).

### Q9. Sarah's Returns, Refunds, Exchanges, and Restocking Fees

Database(s): MySQL.

TODO (Xuefei Guo): Insert the native query, and briefly explain its filters, grouping, and output.

TODO (Xuefei Guo): Insert actual results and explain the result or statistical interpretation.

TODO (Xuefei Guo): Record all three runtimes, their median, and the available execution plan(s).

### Q10. Average Time Between Sarah's Purchases

Database(s): MySQL.

TODO (Xuefei Guo): Insert the native query, and briefly explain its filters, grouping, and output.

TODO (Xuefei Guo): Insert actual results and explain the result or statistical interpretation.

TODO (Xuefei Guo): Record all three runtimes, their median, and the available execution plan(s).

### Q11. Cart Non-conversion Rate in the Past 30 Days

Database(s): MySQL.

TODO (Xuefei Guo): Insert the native query, and briefly explain its filters, grouping, and output.

TODO (Xuefei Guo): Insert actual results and explain the result or statistical interpretation.

TODO (Xuefei Guo): Record all three runtimes, their median, and the available execution plan(s).

### Q12. Top Three Products Co-purchased with Headphones

Database(s): Neo4j.

TODO (Philia Juang): Insert the native query, and briefly explain its filters, grouping, and output.

TODO (Philia Juang): Insert actual results and explain the result or statistical interpretation.

TODO (Philia Juang): Record all three runtimes, their median, and the available execution plan(s).

### Q13. Order Count and Days Since Last Purchase for Every User

Database(s): MySQL.

TODO (Xuefei Guo): Insert the native query, and briefly explain its filters, grouping, and output.

TODO (Xuefei Guo): Insert actual results and explain the result or statistical interpretation.

TODO (Xuefei Guo): Record all three runtimes, their median, and the available execution plan(s).

## Individual Contributions

### Jingyi Xiang

Implemented the MongoDB schemas, validators, indexes, and product/event writers; wrote Q1 and Q4-Q6 and the recent-view helper for Q2. Contributed to data-generation. Also responsible for MongoDB documentation and query verification, and consolidation of the final report and revision log. Part 1 responsibilities: Questions 1, 3, and 9.

### Philia Juang

Implemented Redis sessions, caching and session loading; the Neo4j model and synchronization; Q2 and Q12; and the unified query runner. Added cache invalidation and Redis error handling. Documented Redis keys and wrote manual Redis/Q2 tests; responsible for integration checks and Q2/Q12 performance evaluation. Part 1 responsibilities: Questions 1, 4, 6, 8, and 10.

### Xuefei Guo

Implemented the MySQL schema, interfaces, transactions and loader, and Q3, Q7-Q11, and Q13. Added the final data generator, validation and unified loading entry point; refined shared queries and performance collection; and the MySQL design report. Part 1 responsibilities: Questions 1, 2, 3, 4, 5, and 7.

## Sources and AI Use

TODO (Jingyi Xiang compiles; Jingyi Xiang, Philia Juang, and Xuefei Guo each supply their own sources and reflections): Cite the external resources actually used. For each source, summarize what was learned and explain whether it was accepted, questioned, or adapted. Add citations near the relevant discussion.

TODO (Jingyi Xiang compiles; Jingyi Xiang, Philia Juang, and Xuefei Guo each supply their own sources and reflections): Identify AI tools and their uses. Cite design-related interactions explicitly and explain which suggestions were accepted, modified, or rejected.
