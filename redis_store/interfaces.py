
import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path

import redis
from dotenv import load_dotenv


# Load the shared project configuration before creating the Redis client.
load_dotenv(
    Path(__file__).resolve().parents[1] / ".env",
    override=False,
    interpolate=False,
)


SESSION_TTL = 1800
RECENT_VIEWS_TTL = 300

VALID_DEVICES = {"phone", "tablet", "laptop", "desktop"}

client = redis.Redis.from_url(
    os.getenv("REDIS_URL", "redis://localhost:6379/0"),
    decode_responses=True,
)


def utc_now():
    """Return the current UTC time in RFC 3339 format."""
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def create_session(user_id: int, device: str) -> str:
    """Create a session for an authenticated user."""

    if type(user_id) is not int or not 1 <= user_id <= 2**63 - 1:
        raise ValueError("user_id must be a positive integer no greater than 2^63 - 1.")

    if device not in VALID_DEVICES:
        raise ValueError("Invalid device")

    session_id = secrets.token_urlsafe(32)
    now = utc_now()

    session_data = {
        "user_id": str(user_id),
        "device": device,
        "issued_at": now,
        "last_seen_at": now,
    }

    created = client.set(
        f"session:{session_id}",
        json.dumps(session_data),
        ex=SESSION_TTL,
        nx=True,
    )
    if not created:
        raise RuntimeError("Redis could not create the session key.")

    return session_id


READ_SESSION_SCRIPT = """
local value = redis.call('GET', KEYS[1])

if not value then
    return nil
end

local session = cjson.decode(value)

session['last_seen_at'] = ARGV[1]

redis.call(
    'SET',
    KEYS[1],
    cjson.encode(session),
    'EX',
    tonumber(ARGV[2])
)

return cjson.encode(session)
"""


def read_session(session_id: str):
    """Read a session and atomically refresh its inactivity TTL."""

    key = f"session:{session_id}"

    result = client.eval(
        READ_SESSION_SCRIPT,
        1,
        key,
        utc_now(),
        SESSION_TTL,
    )

    if result is None:
        return None

    return json.loads(result)


def end_session(session_id: str) -> None:
    """Delete the current device's session."""

    client.delete(f"session:{session_id}")


def invalidate_recent_views(user_id: int) -> None:
    """Invalidate cached recent views after a new VIEW event."""

    client.delete(f"recent_views:{user_id}")


def active_cart_for_session(session_id: str, connection) -> dict | None:
    """Resolve a valid Redis session to its user's active MySQL cart.

    The returned dictionary contains ``user_id``, ``device``, and ``cart_id``.
    ``cart_id`` is None when the user does not yet have an active cart. The
    caller owns the MySQL connection and its transaction.
    """
    if not isinstance(session_id, str) or not session_id:
        raise ValueError("session_id must be a non-empty string.")

    session = read_session(session_id)
    if session is None:
        return None

    raw_user_id = session.get("user_id")
    if not isinstance(raw_user_id, str) or not raw_user_id.isdecimal():
        raise ValueError("The stored session has an invalid user_id.")
    user_id = int(raw_user_id)
    if str(user_id) != raw_user_id or not 1 <= user_id <= 2**63 - 1:
        raise ValueError("The stored session has an invalid user_id.")

    device = session.get("device")
    if device not in VALID_DEVICES:
        raise ValueError("The stored session has an invalid device.")

    from mysql.interfaces import get_active_cart

    cart = get_active_cart(connection, user_id)
    cart_id = cart["cart_id"] if cart is not None else None
    return {"user_id": user_id, "device": device, "cart_id": cart_id}


def clear_recent_views_cache() -> int:
    """Delete all recent-view cache keys when reloading a dataset.

    SCAN avoids blocking Redis with a KEYS command. The return value is the
    number of cache keys deleted.
    """
    keys = list(client.scan_iter(match="recent_views:*"))
    deleted_count = 0
    for start in range(0, len(keys), 500):
        deleted_count += client.delete(*keys[start : start + 500])
    return deleted_count


def open_cart_for_session(session_id: str) -> dict | None:
    """Open the persistent MySQL cart belonging to a valid Redis session.

    ``mysql.transactions.carts.open_cart`` creates the cart when needed or
    restores the user's existing active cart. It also records the device and
    access time, so sessions from different devices resolve to the same cart.
    The function returns ``None`` for an expired or unknown session.
    """
    if not isinstance(session_id, str) or not session_id:
        raise ValueError("session_id must be a non-empty string.")

    session = read_session(session_id)
    if session is None:
        return None

    raw_user_id = session.get("user_id")
    if not isinstance(raw_user_id, str) or not raw_user_id.isdecimal():
        raise ValueError("The stored session has an invalid user_id.")
    user_id = int(raw_user_id)
    if str(user_id) != raw_user_id or not 1 <= user_id <= 2**63 - 1:
        raise ValueError("The stored session has an invalid user_id.")

    device = session.get("device")
    if device not in VALID_DEVICES:
        raise ValueError("The stored session has an invalid device.")

    # Import at call time to keep the Redis primitives independent from MySQL.
    from mysql.db import get_connection
    from mysql.interfaces import get_active_cart
    from mysql.transactions.carts import open_cart

    cart_id = open_cart(user_id, device)
    with get_connection() as connection:
        cart = get_active_cart(connection, user_id)
    if cart is None or cart["cart_id"] != cart_id:
        raise ValueError("The cart changed while opening it; try again.")
    return cart
