# E-commerce Database Backend

Team members: Jingyi Xiang, Philia Juang, and Xuefei Guo.

## Part 1. Database Design

### 1.1 Database Choice per Feature

The following features use MySQL with the InnoDB storage engine.

| Feature | Database type | Product | Reason |
|---|---|---|---|
| Users and persistent carts | Relational | MySQL | Foreign keys identify the cart owner. A unique constraint permits one active cart per user. |
| SKU prices and inventory | Relational | MySQL | Structured rows track each SKU separately. Constraints reject negative prices and stock. |
| Orders and payments | Relational | MySQL | Foreign keys link order items and payments to orders, supporting joined queries and valid references. |
| Shipping choices, fees, and estimates | Relational | MySQL | Structured rows store delivery choices and durations. Each order saves the chosen shipping details. |
| Returns, refunds, and exchanges | Relational | MySQL | Returns refer to purchased items through foreign keys. Separate detail tables represent refund and exchange outcomes. |

TODO (Jingyi Xiang): Add MongoDB choices for category-specific product attributes and behavior events, with reasons.

TODO (Philia Juang): Add Redis choices for device sessions and the recent-view cache, and the Neo4j choice for purchase relationships, with reasons.

### 1.2 Relational Schema and ERD

TODO (Xuefei Guo): Insert the final rendered crow's foot ERD. Include all tables, columns and data types, primary and foreign keys, and relationship cardinalities. Match the implemented SQL DDL.

Each return has one refund or exchange detail. Confirmed, shipped, and delivered orders require an approved payment.

### 1.3 Varying Product Attributes and Variants

Category-specific attributes are stored in MongoDB, while each SKU's price and stock are stored in MySQL.

A product can have several sellable variants, or SKUs. For example, blue/M and blue/L are different variants of the same dress. Each variant has its own row and `stock_qty` in `product_variants`. Shared `product_id` and `variant_id` values link MongoDB specifications, such as color and size, to that exact SKU.

TODO (Jingyi Xiang): Compare at least two attribute-modeling approaches and justify the choice of MongoDB.

### 1.4 Session Management

Device sessions are stored in Redis, while persistent carts are stored in MySQL and linked to the user by `user_id`.

MySQL stores cart ownership in `carts.user_id` and selected SKUs and quantities in `cart_items`. A unique constraint permits at most one active cart per user. The user's device sessions identify the same `user_id`, so different devices access the same cart. `last_device` and `updated_at` record the most recent cart access.

Redis session expiry does not delete the cart. After logging in again, the user can restore it through the same `user_id`. `open_cart` creates or restores the active cart and records the current device; `get_active_cart` reads its items and subtotal.

TODO (Philia Juang): Add the Redis session structure, expiry policy, and cross-device session flow.

### 1.5 Denormalization

We denormalize the cart item count by storing `SUM(cart_items.quantity)` in `carts.item_count`, so it can be read directly.

- Read: Q7 reads the stored count; the subtotal still requires prices and quantities.
- Write: `set_cart_item_quantity` recalculates the count when changing cart items, adding work to writes.
- Consistency: The update function locks the cart and changes its items and count in one transaction. Failure rolls back both changes. Check the count against `SUM(cart_items.quantity)` to detect differences caused by other writers; empty carts use zero.
- Storage: Each cart stores one extra `BIGINT`, duplicating a value that can be calculated from its items.

### 1.6 Data Flow

TODO (Philia Juang leads; Xuefei Guo supplies MySQL details; Jingyi Xiang supplies MongoDB details): Insert a data flow diagram covering MySQL, MongoDB, Redis, and Neo4j. Identify the source and destination of each flow, when it runs, and how shared IDs connect the stores.

TODO (Philia Juang leads; Xuefei Guo supplies MySQL details; Jingyi Xiang supplies MongoDB details): State data freshness and latency expectations. Distinguish batch loading, application writes, cache refresh, and graph synchronization. Explain what happens after a failed write or synchronization.

### 1.7 Challenges and Payment Data Security

- Concurrent purchases and partial writes: Two checkouts may compete for the same stock, and a failure could leave an incomplete order. Checkout locks the cart and product records, deducts stock only when enough remains, and commits stock, order items, payment, and cart status together. Any failure rolls back the operation.
- Cross-database consistency: Copies of related data in different stores can become outdated or disagree. Use shared IDs to match records and define one source of truth for each data type: MySQL for stock, orders, and payment records, and MongoDB for descriptive product attributes. Refresh the Redis cache and Neo4j graph from their source data.
- Payment security: Storing full card details would expose sensitive payment information. Store provider tokens, payment methods, amounts, approval times, and order references instead of full card numbers or CVV values. This project uses simulated provider tokens.

TODO (Xuefei Guo finalizes; Jingyi Xiang supplies MongoDB details; Philia Juang supplies Redis/Neo4j details): Add the chosen synchronization and failure-handling strategy.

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

The tasks use the assignment's fixed filters. Sarah is identified by name, and time windows use the current UTC time. No manual business parameters are required.

Each query is evaluated on the full dataset. Runtime is reported as the median of three runs; cross-store timings include application-code execution. Results, runtimes, and available execution plans are presented with each query below.

<!-- For each task, include the native query for every store it reads and the
Python code that combines results when applicable. Place results, three runtime
measurements, their median, and the available execution plans in that task's
section. Use a labeled result excerpt and total row count for large results.
Include a brief interpretation of the plan; Redis has no query execution plan. -->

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
