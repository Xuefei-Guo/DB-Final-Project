
# Redis Key Design

## Overview

Redis is used for session management and recent product
view caching in the e-commerce database project.

## 1. Session Storage

Key pattern: `session:{session_id}`

Data type: String (JSON)

TTL: 1800 seconds (30 minutes of inactivity)

Fields:
- `user_id`: Decimal string identifying the user.
- `device`: One of phone, tablet, laptop, desktop.
- `issued_at`: Session creation time in UTC.
- `last_seen_at`: Last valid session access time in UTC.

Example:

```json
{
  "user_id": "105",
  "device": "phone",
  "issued_at": "2026-11-23T18:00:00.000Z",
  "last_seen_at": "2026-11-23T18:00:00.000Z"
}
```

Each device has an independent session ID.

Reading a valid session atomically updates last_seen_at
and resets the TTL to 1800 seconds.

Logging out deletes only the current device's session.

## 2. Recent Views Cache

Key pattern: `recent_views:{user_id}`

Data type: String (JSON)

TTL: 300 seconds (5 minutes)

Fields:
- `items`: Array containing at most five recently viewed products.

Each item contains:
- `product_id`: Decimal string.
- `name`: Product name.
- `last_viewed_at`: Last view timestamp in UTC.

Example:

```json
{
  "items": [
    {
      "product_id": "101",
      "name": "Wireless Headphones",
      "last_viewed_at": "2026-11-22T15:30:00.000Z"
    }
  ]
}
```

## 3. Cache Policy

Cache hit:
- The Redis key exists.
- The key has not expired.
- Return the cached items.

Cache miss:
- Find Sarah automatically in MySQL, then query MongoDB through
  `recent_views(db, user_id)`, which uses the current UTC time internally.
- Store the result in Redis with a 300-second TTL.
- Return the result.

An empty result array is also cached. No user ID or cutoff time is entered
when running Q2. Cached results can be up to five minutes old.

Cache invalidation:
- When a new VIEW event is successfully written to MongoDB,
  delete the corresponding recent_views key.
- Clear recent views caches when reloading the dataset.

If cache invalidation fails, stale results may remain
until the cache expires.

## 4. Dataset Session Initialization

Run the loader from the project root after MySQL has been loaded:

```sh
python -m redis_store.load
```

The loader reads `data/redis/sessions.jsonl`, verifies that every user exists
in MySQL, and requires Sarah to have at least two devices. It creates each
session with a new ID and starts the 30-minute inactivity TTL at load time.
It clears `recent_views:*` keys after the session set is created. Existing
sessions are preserved by default; pass `--replace-sessions` to remove older
session keys after successfully creating the new set. The command prints the
created session IDs as JSON lines so they can be used for the cross-device
walkthrough.

The loader does not modify MySQL carts. To look up the current cart,
`active_cart_for_session(session_id, connection)` validates and refreshes the
Redis session, then calls MySQL's `get_active_cart(connection, user_id)` interface.
The result includes the same `cart_id` for sessions from either device, or
`null` when no active cart exists. When the application opens a cart,
`open_cart_for_session(session_id)` calls MySQL's `open_cart(user_id, device)`
transaction. MySQL creates a cart if needed and updates `last_device` and
`updated_at` on the restored cart.
