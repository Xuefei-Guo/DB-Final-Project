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
| Category-specific product attributes | Document | MongoDB | Fashion items need a `material`, headphones need battery life, connectivity, and weight, and ceramics need a type, care instructions, and dimensions. Each catalog document carries only the fields its category uses, while a JSON Schema validator enforces the required fields. |
| Variant specifications | Document | MongoDB | A dress varies by color and size, and a vase by dimensions. Keeping variants in the product's `variants` array lets one read return the product and its specifications. Each `variant_id` maps to the MySQL row holding that SKU's price and stock. |
| User behavior events (views, clicks, searches, cart actions) | Document | MongoDB | Events have type-specific fields and are written at high volume. One `events` collection supports these event shapes, compound indexes, and batched `insert_many` loading. |
| Per-device login sessions | Key-value | Redis | The application frequently looks up and refreshes a small session record by opaque session ID. Redis provides fast key access and expires idle sessions automatically. |
| Recent-view query results | Key-value | Redis | Q2 repeatedly requests a small per-user result. Redis caches the derived list for five minutes; a miss can rebuild it from MongoDB. |
| Co-purchase relationships | Graph | Neo4j | Q12 follows product-to-order-to-product relationships. Neo4j stores these links directly, making bounded relationship traversal natural without repeatedly joining order, item, product, and category tables. |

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

Three ways to store attributes that differ by category were compared.

| Approach | How it works | Problem |
|---|---|---|
| One wide MySQL table | One column per attribute across all categories | Most columns are NULL for any product. Every new category requires `ALTER TABLE`. The database cannot easily require different fields for each category. |
| Entity-attribute-value (EAV) table in MySQL | Rows of `(product_id, attribute_name, value)` | Values lose their data types. Reading one product needs many rows, and a query such as "blue or size L" needs one self-join per condition. |
| MongoDB document per product (chosen) | `attributes` object plus a `variants` array in one document | Prices and stock are not stored here, so MySQL must be queried as well. |

We chose MongoDB because it lets each category keep exactly the fields it needs, and adding a category requires no schema migration. Flexibility does not mean looseness here: the `$jsonSchema` validator in `mongo/schema.py` still requires the right fields and types for fashion, headphones, and home decor. Reading a product with all its variants takes a single lookup, as Q1 shows. The trade-off is that price and stock remain in MySQL, so a question like Q4 has to combine both stores through the shared `product_id` and `variant_id` values.

### 1.4 Session Management

Device sessions are stored in Redis, while persistent carts are stored in MySQL and linked to the user by `user_id`.

MySQL stores cart ownership in `carts.user_id` and selected SKUs and quantities in `cart_items`. A unique constraint permits at most one active cart per user. The user's device sessions identify the same `user_id`, so different devices access the same cart. `last_device` and `updated_at` record the most recent cart access.

Redis session expiry does not delete the cart. After logging in again, the user retrieves the active cart through the same `user_id`. If no active cart exists, a new one is created.

Each device receives a separate random session ID. Redis stores it under `session:{session_id}` as JSON containing the shared `user_id`, `device`, `issued_at`, and `last_seen_at`. The key expires after 30 minutes of inactivity. `read_session` uses a Lua script to check the key, update `last_seen_at`, and refresh the TTL atomically; logout deletes only that device's key.

When a valid session opens a cart, the application uses its user ID to read or create that user's active MySQL cart and records the device in `last_device`. During the full-data integration check, Sarah's laptop and tablet sessions both resolved to cart `100001`. The session records are independent, but the persistent cart is shared through `user_id`.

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
    DATA["Shared generated data"]
    APP["Python application"]
    SQL[("MySQL<br/>users, carts, inventory, orders")]
    MONGO[("MongoDB<br/>catalog and behavior events")]
    REDIS[("Redis<br/>sessions and Q2 cache")]
    NEO[("Neo4j<br/>purchase graph")]

    DATA -->|"CSV transaction data"| SQL
    DATA -->|"JSONL catalog and events"| MONGO
    DATA -->|"session user/device pairs"| REDIS
    SQL -->|"catalog read"| APP
    APP -->|"catalog names and categories"| MONGO
    APP <-->|"cart reads and writes"| SQL
    APP -->|"views, searches, clicks, cart events"| MONGO
    APP <-->|"session lookup and refresh"| REDIS
    MONGO -->|"Q2 recent views on cache miss"| APP
    APP -->|"cache result or invalidate after VIEW"| REDIS
    SQL -->|"consistent catalog and purchase snapshot"| APP
    APP -->|"MERGE graph snapshot"| NEO
    NEO -->|"Q12 co-purchase results"| APP
```

- **Catalog and graph sync:** The application reads catalog rows from MySQL and writes names and categories to MongoDB. For Neo4j, it reads the catalog and paid, non-cancelled order products in one repeatable-read MySQL snapshot, then synchronizes the graph. These copies are refreshed after load or source changes; they may lag MySQL until the next successful sync.
- **Events and carts:** The application writes behavior events to MongoDB. Cart-action events are written after the MySQL cart update commits. A successful new VIEW invalidates that user's recent-view cache.
- **Sessions and Q2:** Sessions are read from Redis and identify the user whose persistent cart is read from MySQL. Q2 checks Redis first; on a miss, it reads MongoDB and caches the result for five minutes.
- **Freshness and recovery:** MySQL is the source of truth for carts and purchases. A recent-view cache may be stale for at most five minutes if invalidation fails. The Neo4j graph reflects its last successful full snapshot; if synchronization fails, rerun it, and the transaction prevents a partial graph refresh from being committed.
- **Observed sync:** A timed idempotent synchronization of the loaded full-data snapshot returned `last_synced_at = 2026-12-04T05:41:26.438Z` and took 15.542131 seconds, including the MySQL snapshot read, Neo4j connection/schema check, transactional graph writes, and stale-data cleanup. This timestamp is generated before the Neo4j write transaction and identifies the sync run rather than its exact commit time. The resulting graph contained 5,000 products, 94,986 eligible orders, and 293,205 purchase edges.

### 1.7 Challenges and Payment Data Security

- Concurrent purchases and partial writes: Two checkouts may compete for the same stock, and a failure could leave an incomplete order. Checkout locks the cart and product records, deducts stock only when enough remains, and commits stock, order items, payment, and cart status together. Any failure rolls back the operation.
- Cross-database consistency: Copies of related data in different stores can become outdated or disagree. Use shared IDs to match records and define one source of truth for each data type: MySQL for stock, orders, and payment records, and MongoDB for descriptive product attributes. Refresh the Redis cache and Neo4j graph from their source data.
- Payment security: Storing full card details would expose sensitive payment information. Store provider tokens, payment methods, amounts, approval times, and order references instead of full card numbers or CVV values. This project uses simulated provider tokens.

- Product copies and variant drift: MongoDB keeps its own copy of each product's ID, name, and category, and its variant IDs must agree with MySQL. `sync_products` refreshes names and categories from MySQL, but refuses a new product, or a category change, unless complete attributes and variants come with it. `write_variant_specs` goes further and compares the supplied variant IDs against the MySQL variants, rejecting any mismatch. Duplicate variant IDs, or two variants of one product with identical attributes, are rejected as well.
- Flexible schema versus data quality: Left alone, a document store will accept almost anything. To prevent that, the `$jsonSchema` validators on `catalog` and `events` require the right fields and types for every category and event type, and a malformed document is rejected at insert time.
- Duplicate events and slow scans: A retry could easily save the same event twice, and without indexes every query would read all 500,000 events. `record_event` therefore upserts with `$setOnInsert` on a client-supplied `_id`, so a replayed event adds nothing. Compound indexes on the user, product, and time filters keep the queries from scanning the whole collection.

- Redis availability and stale cache: Session reads cannot proceed while Redis is unavailable; if Redis loses session keys or a session expires, the user must sign in again. The cart remains in MySQL. Recent views are derived from MongoDB and can be rebuilt after a cache miss. If VIEW invalidation fails, the five-minute TTL bounds how long a stale result is served.
- Graph freshness and failed sync: Neo4j is a read model of MySQL purchases and can lag after a transaction. The synchronizer reads a consistent MySQL snapshot, applies MERGE operations and stale-data cleanup in one Neo4j transaction, and records the successful sync timestamp. A failed transaction can be retried from the source snapshot; it does not leave a partially committed graph.

### 1.8 In-memory Storage

Redis is suitable for both short-lived sessions and the small, frequently requested Q2 result. A session lookup is keyed by a random session ID; Redis refreshes its 30-minute inactivity TTL on each valid read. The user's durable cart is not stored in Redis, so an expired session can be replaced after login without losing the cart in MySQL.

Recent views use cache-aside behavior. Q2 returns the cached list on a hit. On a miss, it asks MongoDB for the five most recently viewed distinct products in the six-calendar-month window, stores the result for five minutes, and returns it. Empty results are cached too. A newly inserted VIEW deletes that user's cache key; loading a new data set clears recent-view keys. If invalidation fails, stale data can be served only until the five-minute key expires. Redis is not the source of truth: sessions can be recreated after login, and the Q2 list can be rebuilt from MongoDB.

### 1.9 Behavior Tracking

Every user action becomes one document in the MongoDB `events` collection. The application records a view when a product page opens and a click when the user clicks a product. A search is logged when it is submitted. Cart actions are written only after the MySQL cart update commits, so an event never describes a change that was rolled back.

| Field | Type | Used by |
|---|---|---|
| `_id` | ObjectId | All events. Retries reuse it. |
| `user_id` | Int64 | All events, matches MySQL `users.user_id` |
| `event_type` | `VIEW`, `CLICK`, `SEARCH`, `CART_ACTION` | All events |
| `occurred_at` | UTC date | All events |
| `device` | `tablet`, `laptop`, `phone`, `desktop` | All events |
| `product_id` | Int64 | `VIEW` and `CLICK` (required), `CART_ACTION` |
| `duration_ms` | Int32, at least 0 | `VIEW` |
| `search_term` | string | `SEARCH` (required) |
| `cart_id`, `variant_id`, `cart_action` | Int64, Int64, `ADD`, `SET_QUANTITY`, or `REMOVE` | `CART_ACTION` (all required) |

A sample view: `{user_id: 1, event_type: "VIEW", occurred_at: 2026-07-04T15:26:10.513Z, device: "tablet", product_id: 1, duration_ms: 66101}`.

- Shared IDs: the user, product, cart, and variant IDs are the same values used in MySQL, which is what lets an event be matched to a catalog entry, a user, or a cart.
- UTC timestamps: `record_event` refuses a timestamp that has no time zone and converts the rest to UTC. The loader treats generated data the same way, so every time window, including the four periods in Q6, is measured in UTC.
- Duplicates: each write is `update_one({_id}, {$setOnInsert: doc}, upsert=True)`. Replaying an `_id` therefore leaves a single document, and only the first insert of a `VIEW` clears that user's Redis recent-view cache. Search terms are trimmed and lowercased as they are stored.
- View duration: a `VIEW` is first saved without a duration. When the user leaves the page, `update_view_duration` fills in `duration_ms`, accepting only an integer between 0 and 2^31 - 1 and only for an existing `VIEW` event.

The dataset holds 500,000 events, made up of 300,072 views, 75,224 searches, 75,004 clicks, and 49,700 cart actions, and occupies about 66 MB of data plus 14 MB of indexes. Events are written once and never joined to one another, so a flat collection with one document per event is enough. Because the four types differ only in their optional fields, they can share a collection and a single set of indexes.

- Batch loading: `mongo/load.py` streams the JSONL file and sends every 1,000 documents to `insert_many`. The collections, validators, and indexes exist before the first batch, so each document is validated on the way in and the indexes grow as data arrives.
- `idx_events_user_type_time` covers `(user_id, event_type, occurred_at)` and serves Q2 and Q6. Both queries fix a user and an event type and then filter by time, so a single index range scan reaches exactly the events they need.
- `idx_events_type_product` covers `(event_type, product_id)` and serves Q5. Counting one product's views needs only index entries, so no event document is read.
- `idx_catalog_category_product` covers `(category_name, product_id)`. Q1 and Q4 read only fashion products, and this index returns them already in product order. A separate unique index on `product_id` guarantees one catalog document per product.

### 1.10 Graph Model

The Neo4j model stores one node per eligible order, product style, and category:

| Element | Properties and constraints |
|---|---|
| `(:Order)` | `order_id` is a unique integer. Only paid, non-cancelled orders are synchronized. |
| `(:Product)` | `product_id` is a unique integer; `name` is copied from MySQL. |
| `(:Category)` | `name` is unique and copied from MySQL. |
| `(:Order)-[:CONTAINS]->(:Product)` | `quantity` is the sum of quantities for all SKUs of that product in that order; one edge exists per order/product pair. |
| `(:Product)-[:IN_CATEGORY]->(:Category)` | One current primary-category relationship per product. |

The schema creates uniqueness constraints for `Order.order_id`, `Product.product_id`, and `Category.name`. A `SyncMetadata` node records the last successful run and snapshot counts.

`sync_purchase_graph()` reads `product_catalog` and `purchased_order_products` using the same repeatable-read MySQL snapshot. It merges nodes and relationships by their business IDs, replaces category links when needed, removes stale relationships and nodes, and commits the write and cleanup as one Neo4j transaction. Repeating the same snapshot is idempotent. At the full-data reload, the graph contained 5,000 products, 94,986 eligible orders, and 293,205 `CONTAINS` edges.

Q12 follows the relationship pattern from a `headphones` category to its products, then to orders containing those products, then to other products in those orders. This kind of bounded adjacency traversal can avoid repeatedly joining order items, variants, products, and categories when the query starts from a selective set of nodes. The benefit depends on how many starting products and orders are reached; a broad category or very high-volume order neighborhood can still produce many paths. The measured Q12 median was 0.197382 seconds on this data set. We did not benchmark an equivalent SQL query, so this result meets the two-second target but does not establish that Neo4j is faster than MySQL for this workload.

## Part 2. Fetching Data

Sarah is identified by name, and time windows use the current UTC time. No manual parameters are required. Time-dependent results reflect the query's execution time.

The full dataset contains 10,000 users, 5,000 products, 100,000 orders, and 500,000 behavior events.

Each query is timed three times, including execution, result fetching, and Python processing. The reported runtime is the median.

### Q1. Fashion Products and Attributes

Database(s): MongoDB.

Code: `queries/q01.py`.

```javascript
db.catalog.find(
  { category_name: "fashion" },
  { _id: 0, product_id: 1, name: 1, "attributes.material": 1, variants: 1 }
).sort({ product_id: 1 })
```

The filter selects fashion products, and the projection returns each one's ID, name, material, and complete `variants` array. Since stock is never consulted, out-of-stock variants are included, as the question requires. Python then trims each variant to its ID, color, and size, and the rows come back sorted by `product_id`.

Results: the query returns 1,250 fashion products with 7,500 variants in total. Every product has six, one for each pairing of blue, aqua-blue, or black with size M or L. None is missing a material, color, or size. A separate count of the fashion documents and their variants arrived at the same two totals. The first product is shown below.

| Product ID | Name | Material | Variants (ID, color, size) |
|---|---|---|---|
| 1 | Summer Dress 1 | polyester | (1, blue, M), (2, blue, L), (3, aqua-blue, M), (4, aqua-blue, L), (5, black, M), (6, black, L) |

Runtime (seconds), runs 1-3: 0.018240, 0.015160, 0.012267; median: 0.015160.

Execution plan (condensed):

```text
PROJECTION_DEFAULT
  FETCH
    IXSCAN idx_catalog_category_product   (category_name = "fashion")
```

Because the index already orders fashion products by `product_id`, MongoDB skips a separate sort and fetches only those 1,250 of the 5,000 catalog documents.

### Q2. Sarah's Five Most Recently Viewed Products in the Past Six Months

Database(s): MySQL, Redis, and MongoDB.

The application first finds Sarah's `user_id` in MySQL with `SELECT user_id FROM users WHERE name = 'Sarah'`. It then checks `recent_views:{user_id}` in Redis. A hit returns the cached JSON list. On a miss, `recent_views(db, user_id)` matches VIEW events within the past six calendar months, groups by product to retain the latest view, sorts by timestamp descending and product ID ascending, limits to five, and looks up product names in MongoDB's `catalog`. The application converts IDs and times to the shared JSON format and stores the result with `SET ... EX 300`. An empty list is cached as a valid result.

The cross-store logic in `queries/q02.py` is summarized below. The module imports the Redis `client`, `get_sarah_user_id`, `recent_views`, and `format_utc` helpers used here:

```python
user_id = get_sarah_user_id(mysql_connection)
key = f"recent_views:{user_id}"
cached = client.get(key)
if cached is not None:
    return json.loads(cached)["items"]

mongo_items = recent_views(mongo_db, user_id)
items = [
    {
        "product_id": str(item["product_id"]),
        "name": item["name"],
        "last_viewed_at": format_utc(item["last_viewed_at"]),
    }
    for item in mongo_items
]
client.set(key, json.dumps({"items": items}), ex=300)
return items
```

Results from the full-data run:

| Product ID | Product | Last viewed at (UTC) |
|---:|---|---|
| 8 | Headphone Case 8 | 2026-12-03T20:52:58.557Z |
| 4885 | Summer Dress 4885 | 2026-12-03T03:32:31.978Z |
| 9 | Summer Dress 9 | 2026-11-26T20:50:57.267Z |
| 4 | Headphone Case 4 | 2026-11-12T04:20:05.222Z |
| 3 | Ceramic Vase 3 | 2026-11-11T11:46:49.878Z |

Each row is a distinct product, ordered by its most recent qualifying view. The full cross-store cache-miss runtimes were 0.009909, 0.005777, and 0.006782 seconds; the median was 0.006782 seconds. The runner clears Sarah's cache before each timed run, so all three runs use the same miss condition. These timings include the MySQL Sarah lookup, Redis read and write, MongoDB aggregation, and Python result conversion; connection setup and plan collection are outside the timed section.

Execution plans: MySQL filters Sarah by name with a table scan (estimated 10,001 user rows). MongoDB uses `IXSCAN idx_events_user_type_time` for `user_id`, `event_type`, and the six-month `occurred_at` range, followed by FETCH/GROUP, sort/limit, and a catalog lookup. Redis does not provide a query execution plan.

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

Code: `queries/q04.py`.

Step 1, MongoDB:

```javascript
db.catalog.aggregate([
  { $match: { category_name: "fashion" } },
  { $unwind: "$variants" },
  { $match: { $or: [
      { "variants.attributes.color": { $in: ["blue", "aqua-blue"] } },
      { "variants.attributes.size_code": "L" } ] } },
  { $project: { _id: 0, product_id: 1, variant_id: "$variants.variant_id", name: 1 } }
])
```

Step 2, MySQL: `product_variants_by_ids` in `mysql/interfaces.py` loads the candidate products' variants along with their `stock_qty`. Python keeps only the `(product_id, variant_id)` pairs with stock above zero and returns each product once, as `product_id` and `name`, sorted by ID.

Here "blue" covers both `blue` and `aqua-blue`, and "large" means size `L`; a variant qualifies if it satisfies either condition. Stock lives in MySQL, which is why the second step is needed. The check is made on the same variant that matched in MongoDB, so a product cannot qualify through one variant's color and another variant's stock.

Results: MongoDB returns 6,250 candidate variants across 1,250 products. Five of each product's six variants qualify: blue and aqua-blue in both sizes, plus black in L, which matches by size. Only black M is left out. After the stock check, all 1,250 fashion products remain, so every one has at least one qualifying variant in stock. An independent join of the catalog against a direct MySQL query on `stock_qty > 0` produced the same product IDs.

| Product ID | Name |
|---|---|
| 1 | Summer Dress 1 |
| 5 | Summer Dress 5 |
| 9 | Summer Dress 9 |

The full list has 1,250 products.

Runtime (seconds), runs 1-3: 0.102157, 0.087126, 0.073393; median: 0.087126. It includes the MongoDB aggregation, the MySQL lookup, and the Python combination.

Execution plans (condensed):

```text
MongoDB: IXSCAN idx_catalog_category_product (category_name = "fashion") -> FETCH -> PROJECTION_SIMPLE
         then $unwind, $match (color / size), $project run in the pipeline
MySQL:   SELECT ... FROM product_variants WHERE product_id IN (1, 5, 9, ..., 4997)
```

The index restricts the first stage to fashion products. The color and size filter has to wait until after `$unwind`, since those fields sit inside the variants array. The MySQL plan is the `EXPLAIN` of the lookup by product ID.

### Q5. Product Page View Counts

Database(s): MongoDB.

Code: `queries/q05.py`.

```javascript
db.catalog.aggregate([
  { $lookup: {
      from: "events",
      let: { pid: "$product_id" },
      pipeline: [
        { $match: { $expr: { $and: [ { $eq: ["$event_type", "VIEW"] },
                                     { $eq: ["$product_id", "$$pid"] } ] } } },
        { $count: "cnt" } ],
      as: "view_stats" } },
  { $project: { _id: 0, product_id: 1, name: 1,
      view_count: { $ifNull: [ { $arrayElemAt: ["$view_stats.cnt", 0] }, 0 ] } } },
  { $sort: { view_count: -1, product_id: 1 } }
])
```

Starting from `catalog` guarantees that every product appears. For each one, the `$lookup` counts its `VIEW` events with no time limit, and `$ifNull` turns a missing count into 0. The output lists `product_id`, `name`, and `view_count`, ordered by views from highest to lowest and then by `product_id`.

Results: all 5,000 products are returned, and their view counts add up to 300,072, exactly the number of `VIEW` events, so no view is lost or counted twice. Product 29, "Summer Dress 29", leads with 12,810 views, while the least viewed product has just 2. Every product has at least one view, so the zero-count case never occurs in this dataset. The distribution is strongly skewed: the average is only about 60 views per product, yet the top five each exceed 12,500. A separate tally of `VIEW` events by product in Python gave the same order and values.

| Rank | Product ID | Name | Views |
|---|---|---|---|
| 1 | 29 | Summer Dress 29 | 12,810 |
| 2 | 9 | Summer Dress 9 | 12,746 |
| 3 | 21 | Summer Dress 21 | 12,711 |
| 4 | 17 | Summer Dress 17 | 12,605 |
| 5 | 25 | Summer Dress 25 | 12,554 |

Runtime (seconds), runs 1-3: 0.667860, 0.725452, 0.616732; median: 0.667860. This is the slowest of the MongoDB queries, yet it stays well under the two-second target.

Execution plans (condensed):

```text
catalog: PROJECTION_SIMPLE -> COLLSCAN (all 5,000 products)
$lookup, once per product: GROUP -> COUNT_SCAN idx_events_type_product
then $project, $sort
```

Since every product must be returned, scanning the whole catalog is unavoidable. For each product, the lookup counts entries in `idx_events_type_product` without opening a single event document. That work grows with both the number of products and the number of entries counted, which is why this query takes longer than the others.

### Q6. Sarah's Search Terms in the Past 30 Days by Frequency and Time of Day

Database(s): MySQL and MongoDB.

The four UTC periods are night 00:00-05:59, morning 06:00-11:59, afternoon 12:00-17:59, and evening 18:00-23:59.

Code: `queries/q06.py` and `queries/context.py`.

Step 1, MySQL finds Sarah's ID: `SELECT user_id FROM users WHERE name = 'Sarah';`

Step 2, MongoDB (the user ID, `start`, and `end` come from step 1 and the current UTC time; `start` is `end` minus 30 days):

```javascript
db.events.aggregate([
  { $match: { user_id: <sarah_id>, event_type: "SEARCH",
              occurred_at: { $gte: start, $lte: end } } },
  { $project: { normalized_term: { $toLower: { $trim: { input: "$search_term" } } },
                utc_hour: { $hour: "$occurred_at" } } },
  { $group: { _id: "$normalized_term",
      total_count:     { $sum: 1 },
      night_count:     { $sum: { $cond: [ { $and: [ {$gte:["$utc_hour",0]},  {$lt:["$utc_hour",6]}  ] }, 1, 0 ] } },
      morning_count:   { $sum: { $cond: [ { $and: [ {$gte:["$utc_hour",6]},  {$lt:["$utc_hour",12]} ] }, 1, 0 ] } },
      afternoon_count: { $sum: { $cond: [ { $and: [ {$gte:["$utc_hour",12]}, {$lt:["$utc_hour",18]} ] }, 1, 0 ] } },
      evening_count:   { $sum: { $cond: [ { $and: [ {$gte:["$utc_hour",18]}, {$lt:["$utc_hour",24]} ] }, 1, 0 ] } } } },
  { $project: { _id: 0, search_term: "$_id", total_count: 1, night_count: 1,
                morning_count: 1, afternoon_count: 1, evening_count: 1 } },
  { $sort: { total_count: -1, search_term: 1 } }
])
```

The match keeps only Sarah's searches from the last 30 days. Terms are trimmed and lowercased, so the same phrase typed with different spacing or capitalization is counted together. Each search then falls into one of the four UTC periods according to its hour. The output has one row per term, giving its total and the four period counts, sorted by total and then by term.

Results: Sarah has 13 search events in all, but only eight fall within the last 30 days, covering two terms. Each term was searched four times, once in every period. Recomputing the same table in Python from the raw events gave identical rows.

| Search term | Total | Night | Morning | Afternoon | Evening |
|---|---|---|---|---|---|
| blue dress | 4 | 1 | 1 | 1 | 1 |
| wireless headphones | 4 | 1 | 1 | 1 | 1 |

The two terms tie on total, so alphabetical order decides which comes first. The other five searches are older than 30 days and are excluded. With only eight searches in the window, the table shows that the query works correctly more than it reveals a trend in Sarah's behavior.

Runtime (seconds), runs 1-3: 0.006806, 0.005418, 0.005848; median: 0.005848. It includes the MySQL lookup of Sarah's ID and the MongoDB aggregation.

Execution plans (condensed):

```text
MySQL:   Filter: users.name = 'Sarah' -> Table scan on users (estimated 9,987 rows)
MongoDB: IXSCAN idx_events_user_type_time
           user_id [1, 1], event_type ["SEARCH", "SEARCH"], occurred_at [start, end]
         -> FETCH -> PROJECTION_DEFAULT -> GROUP, then $sort
```

MongoDB reads only Sarah's search events in the time range, using all three parts of the index. The MySQL step scans the users table because `users.name` has no index. With 10,000 users that is cheap, and its cost does not grow with the number of events.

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

Code: `queries/q12.cypher`.

```cypher
MATCH (headphone:Product)-[:IN_CATEGORY]->(category:Category)
WHERE category.name = 'headphones'

MATCH (o:Order)-[:CONTAINS]->(headphone)
MATCH (o)-[:CONTAINS]->(candidate:Product)
WHERE candidate.product_id <> headphone.product_id

RETURN candidate.product_id AS product_id,
       candidate.name AS name,
       COUNT(DISTINCT o) AS order_count
ORDER BY order_count DESC, product_id ASC
LIMIT 3;
```

The query starts from products in the `headphones` category, follows `CONTAINS` edges to their orders, and follows the same orders to candidate products. It excludes the same headphone product and counts each order once per candidate, even if multiple paths connect that candidate to headphones in one order. Other headphone products are valid candidates. The final ordering uses order count descending and product ID ascending for ties.

Results from the full-data run:

| Rank | Product ID | Product | Orders with a headphones product |
|---:|---:|---|---:|
| 1 | 73 | Summer Dress 73 | 1,037 |
| 2 | 85 | Summer Dress 85 | 1,034 |
| 3 | 81 | Summer Dress 81 | 991 |

The full-data runtimes were 0.197382, 0.282965, and 0.193564 seconds; the median was 0.197382 seconds, below the two-second target.

The Neo4j `EXPLAIN` plan begins with a unique index seek on `Category.name = 'headphones'`, expands through `IN_CATEGORY` and `CONTAINS` relationships, filters out the identical headphone product, aggregates with `COUNT(DISTINCT o)`, then applies a top-three operation. The plan's row counts are optimizer estimates, not measured result counts.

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

PCI Security Standards Council. [PCI DSS Tokenization Guidelines](https://www.pcisecuritystandards.org/documents/Tokenization_Guidelines_Info_Supplement.pdf): tokenization replaces card numbers with tokens but does not remove PCI DSS obligations.
We store simulated provider tokens, never full card numbers or CVV; this project does not claim PCI DSS compliance.

OpenAI ChatGPT recommended best-effort Redis invalidation after MongoDB VIEW writes. We adopted it: log Redis errors, propagate others, and let the five-minute TTL bound staleness.

OpenAI ChatGPT recommended refreshing Neo4j from one repeatable-read MySQL snapshot in a single transaction. We adopted this to prevent mixed snapshots and partial updates.

OpenAI ChatGPT helped plan a cross-device cart test by suggesting that we compare Sarah’s laptop and tablet sessions. We adopted this check and confirmed that both sessions resolve to cart 100001.
