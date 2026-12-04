# Revision Log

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

### Revision 3. Define the cross-database design for recent views — Jingyi Xiang / Philia Juang

- Date: 2026-11-24
- Component: Q2 recent-view data flow across MongoDB and Redis.
- Previous design: The MongoDB recent-view query and Redis cache were implemented as separate components, without a defined interface for cache misses.
- Revised design: Keep VIEW events in MongoDB and use its `recent_views` interface to compute the result. Q2 checks Redis first, caches the derived result for five minutes, and calls MongoDB on a cache miss.
- Rationale: MongoDB retains the queryable event history, while Redis speeds up repeated reads of the derived result. The result can be rebuilt from MongoDB after the cache expires.


### Revision 4. Make purchase-graph synchronization atomic

- Date: 2026-12-01
- Design Component: MySQL-to-Neo4j synchronization.
- Previous design: The synchronization requirements specified reading a MySQL snapshot and removing stale graph data after writing, but did not define how to prevent a failed refresh from leaving a partially updated graph.
- Revised design: Read products and eligible purchases from one repeatable-read MySQL snapshot, then write the graph and remove stale nodes and relationships within one Neo4j transaction. Record the successful run metadata after the graph update.
- Rationale: If a graph write fails, the transaction rolls back the update and cleanup together. The same source snapshot can be retried without leaving a partial graph.

### Revision 5. Make recent-view cache invalidation best-effort

- Date: 2026-12-01
- Design Component: MongoDB VIEW event and Redis cache consistency.
- Previous design: Cache invalidation occurred only when the caller supplied a callback. A new VIEW event could be stored without clearing the user's cached result.
- Revised design: A newly inserted VIEW event uses Redis invalidation by default. Redis errors are logged without treating the already-persisted MongoDB event as failed; other errors still propagate.
- Rationale: This keeps the MongoDB event as the source of truth. If Redis is unavailable, the five-minute cache TTL bounds how long the old result can remain.
