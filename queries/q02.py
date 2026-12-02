"""Q2: Sarah's five most recently viewed products, with a five-minute cache."""

import json
import os
from datetime import datetime, timezone

import redis

from mongo.interfaces import recent_views
from queries.context import get_sarah_user_id


CACHE_TTL = 300

client = redis.Redis.from_url(
    os.getenv("REDIS_URL", "redis://localhost:6379/0"),
    decode_responses=True,
)


def format_utc(value):
    """Convert a datetime or timestamp to UTC milliseconds."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime):
        raise TypeError("Expected a datetime or timestamp")
    if value.utcoffset() is None:
        raise ValueError("Timestamp must include a timezone")
    return (
        value.astimezone(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def q02(db, connection):
    """Resolve Sarah automatically and return recent views using Redis cache-aside.

    db and connection are MongoDB and MySQL dependencies, not business inputs.
    The caller owns both connections. Cached results can be up to five minutes old.
    """
    user_id = get_sarah_user_id(connection)
    key = f"recent_views:{user_id}"

    # 1. Return an unexpired cached result, including an empty result.
    cached = client.get(key)
    if cached is not None:
        return json.loads(cached)["items"]

    # 2. On a cache miss, query MongoDB using the current UTC time.
    mongo_items = recent_views(db, user_id)

    # 3. Convert BSON IDs and dates to JSON-friendly data.
    items = []
    for item in mongo_items:
        items.append({
            "product_id": str(item["product_id"]),
            "name": item["name"],
            "last_viewed_at": format_utc(item["last_viewed_at"]),
        })

    # 4. Cache the result for five minutes.
    payload = {"items": items}
    client.set(key, json.dumps(payload), ex=CACHE_TTL)
    return items
