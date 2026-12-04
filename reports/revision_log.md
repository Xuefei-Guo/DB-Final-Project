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

### Revision 3 — Jingyi Xiang / Philia Juang

- Date: TODO
- Design component: TODO
- Change: TODO
- Rationale: TODO

### Revision 4 — Philia Juang / Philia Juang

- Date: TODO
- Design component: TODO
- Change: TODO
- Rationale: TODO

### Revision 5 — Philia Juang / Philia Juang

- Date: TODO
- Design component: TODO
- Change: TODO
- Rationale: TODO

###@ TODO If More
