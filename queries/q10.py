"""Q10: Calculate Sarah's average number of days between purchases."""

from pprint import pprint
import sys

import pymysql

from mysql.db import get_connection


SQL = """
    -- Find the previous purchase for each of Sarah's paid orders.
    WITH purchases AS (
        SELECT
            p.approved_at,
            LAG(p.approved_at) OVER (
                ORDER BY p.approved_at, p.order_id
            ) AS previous_purchase_at
        FROM payments AS p
        JOIN orders AS o ON o.order_id = p.order_id
        JOIN carts AS c ON c.cart_id = o.cart_id
        JOIN users AS u ON u.user_id = c.user_id
        WHERE u.name = 'Sarah' AND o.status <> 'CANCELLED'
    ),
    -- Calculate each interval in seconds, excluding the first purchase.
    purchase_intervals AS (
        SELECT
            TIMESTAMPDIFF(MICROSECOND, previous_purchase_at, approved_at)
                / 1000000.0 AS interval_seconds
        FROM purchases
        WHERE previous_purchase_at IS NOT NULL
    )
    -- Average the intervals and convert seconds to 24-hour days.
    SELECT AVG(interval_seconds) / 86400.0 AS average_days_between_purchases
    FROM purchase_intervals;
"""


def q10(connection) -> list[dict]:
    """Average elapsed UTC time between purchases in fractional 24-hour days.

    Cancelled orders are excluded. Fewer than two purchases returns None.
    The caller owns the connection and transaction; this function manages its cursor.
    """
    with connection.cursor() as cursor:
        cursor.execute(SQL)
        result = cursor.fetchone()
    if result["average_days_between_purchases"] is not None:
        result["average_days_between_purchases"] = float(result["average_days_between_purchases"])
    return [result]


if __name__ == "__main__":
    try:
        with get_connection() as connection:
            results = q10(connection)
        pprint(results, sort_dicts=False)
    except (pymysql.MySQLError, OSError, ValueError, KeyError) as error:
        print(f"Q10 failed: {error}", file=sys.stderr)
        sys.exit(1)
