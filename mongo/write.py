import json
import logging
from datetime import datetime, timezone
from bson import Int64, ObjectId


logger = logging.getLogger(__name__)


def sync_products(db, mysql_products, new_product_specs=None):
    """
    Sync product_id, name, and category_name from A's product_catalog.
    New products and category changes require complete attributes and variants.
    Supplied specifications also update products whose category is unchanged.
    """
    new_product_specs = new_product_specs or {}
    for item in mysql_products:
        pid = Int64(item["product_id"])
        existing = db.catalog.find_one({"product_id": pid})
        if existing:
            fields = {"name": item["name"], "category_name": item["category_name"]}
            spec = new_product_specs.get(int(pid))
            if existing["category_name"] != item["category_name"] and not spec:
                raise ValueError(f"Missing attributes/variants for category change of product_id={pid}")
            if spec:
                variants = [
                    {"variant_id": Int64(v["variant_id"]), "attributes": v["attributes"]}
                    for v in spec["variants"]
                ]
                _validate_unique_variants(variants)
                # Update the category, attributes, and variants in one document operation.
                fields.update({"attributes": spec["attributes"], "variants": variants})
            db.catalog.update_one(
                {"product_id": pid},
                {"$set": fields},
            )
        else:
            spec = new_product_specs.get(int(pid))
            if not spec:
                raise ValueError(f"Missing initial attributes/variants for new product_id={pid}")
            variants = [
                {"variant_id": Int64(v["variant_id"]), "attributes": v["attributes"]}
                for v in spec["variants"]
            ]
            _validate_unique_variants(variants)
            db.catalog.insert_one(
                {
                    "product_id": pid,
                    "name": item["name"],
                    "category_name": item["category_name"],
                    "attributes": spec["attributes"],
                    "variants": variants,
                }
            )


def _validate_unique_variants(variants):
    """Ensure variant_id and attribute combinations are unique within a single product."""
    seen_ids = set()
    seen_attrs = set()
    for v in variants:
        vid = int(v["variant_id"])
        if vid in seen_ids:
            raise ValueError(f"Duplicate variant_id={vid} within the same product.")
        seen_ids.add(vid)

        attr_sig = json.dumps(v["attributes"], sort_keys=True)
        if attr_sig in seen_attrs:
            raise ValueError(f"Duplicate variant attributes {attr_sig} within the same product.")
        seen_attrs.add(attr_sig)


def write_variant_specs(db, product_id, variants_input, mysql_variants):
    """
    Verify variant IDs match A's product_variants_by_ids(product_ids) and update variant specs.
    """
    pid = Int64(product_id)
    mysql_vids = {int(v["variant_id"]) for v in mysql_variants if int(v["product_id"]) == int(pid)}
    input_vids = {int(v["variant_id"]) for v in variants_input}

    if mysql_vids != input_vids:
        raise ValueError(
            f"Variant ID mismatch for product_id={pid}: MySQL={mysql_vids}, Input={input_vids}"
        )

    formatted_variants = [
        {"variant_id": Int64(v["variant_id"]), "attributes": v["attributes"]}
        for v in variants_input
    ]
    _validate_unique_variants(formatted_variants)

    result = db.catalog.update_one(
        {"product_id": pid},
        {"$set": {"variants": formatted_variants}},
    )
    if not result.matched_count:
        raise ValueError("The product does not exist in MongoDB; synchronize it first.")


def record_event(db, event_doc, invalidate_recent_views_fn=None):
    """
    Idempotent event logging using pre-generated _id.
    Triggers C's invalidate_recent_views(user_id) after a new VIEW event is saved.
    """
    doc = dict(event_doc)
    event_id = ObjectId(doc.get("_id"))
    doc["_id"] = event_id
    doc["user_id"] = Int64(doc["user_id"])

    if "product_id" in doc and doc["product_id"] is not None:
        doc["product_id"] = Int64(doc["product_id"])
    if "cart_id" in doc and doc["cart_id"] is not None:
        doc["cart_id"] = Int64(doc["cart_id"])
    if "variant_id" in doc and doc["variant_id"] is not None:
        doc["variant_id"] = Int64(doc["variant_id"])
    if doc["event_type"] == "SEARCH" and "search_term" in doc:
        doc["search_term"] = doc["search_term"].strip().lower()

    occurred_at = doc["occurred_at"]
    if isinstance(occurred_at, str):
        occurred_at = datetime.fromisoformat(occurred_at.replace("Z", "+00:00"))
    if not isinstance(occurred_at, datetime) or occurred_at.utcoffset() is None:
        raise ValueError("occurred_at must include a timezone.")
    doc["occurred_at"] = occurred_at.astimezone(timezone.utc)

    result = db.events.update_one({"_id": event_id}, {"$setOnInsert": doc}, upsert=True)

    if result.upserted_id is not None and doc["event_type"] == "VIEW":
        if invalidate_recent_views_fn is None:
            # Import lazily so non-VIEW event writes do not depend on Redis.
            from redis_store.interfaces import invalidate_recent_views

            invalidate_recent_views_fn = invalidate_recent_views
        from redis.exceptions import RedisError

        try:
            invalidate_recent_views_fn(int(doc["user_id"]))
        except RedisError:
            logger.warning(
                "Could not invalidate recent-view cache for user_id=%s; "
                "the cache will expire by TTL.",
                int(doc["user_id"]),
                exc_info=True,
            )

    return event_id


def update_view_duration(db, event_id, duration_ms):
    """Update duration_ms on an existing VIEW event when the user leaves the product page."""
    if type(duration_ms) is not int or not 0 <= duration_ms <= 2**31 - 1:
        raise ValueError("duration_ms must be a nonnegative Int32 integer.")
    if event_id is None:
        raise ValueError("event_id is required.")
    result = db.events.update_one(
        {"_id": ObjectId(event_id), "event_type": "VIEW"},
        {"$set": {"duration_ms": int(duration_ms)}},
    )
    if not result.matched_count:
        raise ValueError("No matching VIEW event exists.")
