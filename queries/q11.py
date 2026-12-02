"""Q11: Calculate the percentage of recent carts that did not become orders."""

from pprint import pprint
import sys

import pymysql

from mysql.db import get_connection


SQL = """
    -- Count recent carts and those without an order by the current UTC time.
    WITH cart_counts AS (
        SELECT
            COUNT(*) AS cart_count,
            COUNT(CASE WHEN o.order_id IS NULL THEN 1 END)
                AS unconverted_cart_count
        FROM carts AS c
        LEFT JOIN orders AS o
            ON o.cart_id = c.cart_id
            AND o.placed_at <= UTC_TIMESTAMP(6)
        WHERE c.created_at BETWEEN UTC_TIMESTAMP(6) - INTERVAL 30 DAY
                               AND UTC_TIMESTAMP(6)
    )
    -- Calculate the percentage; return NULL when there are no recent carts.
    SELECT
        cart_count,
        unconverted_cart_count,
        100.0 * unconverted_cart_count / NULLIF(cart_count, 0)
            AS unconverted_pct
    FROM cart_counts;
"""


def q11(connection) -> list[dict]:
    """Count carts created in the past 30 UTC days and their unconverted share.

    Cancelled orders still count as conversions. An empty cohort returns None
    for the percentage. The caller owns the connection and transaction.
    """
    with connection.cursor() as cursor:
        cursor.execute(SQL)
        result = cursor.fetchone()
    if result["unconverted_pct"] is not None:
        result["unconverted_pct"] = float(result["unconverted_pct"])
    return [result]


if __name__ == "__main__":
    try:
        with get_connection() as connection:
            results = q11(connection)
        pprint(results, sort_dicts=False)
    except (pymysql.MySQLError, OSError, ValueError, KeyError) as error:
        print(f"Q11 failed: {error}", file=sys.stderr)
        sys.exit(1)
