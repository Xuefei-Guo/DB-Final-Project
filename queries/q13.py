"""Q13: Retrieve each user's order count and days since their last purchase."""

from pprint import pprint
import sys

import pymysql

from mysql.db import get_connection


SQL = """
    -- Find each user's order count and last valid purchase time.
    WITH user_summary AS (
        SELECT
            u.user_id,
            COUNT(o.order_id) AS order_count,
            MAX(p.approved_at) AS last_purchase_at
        FROM users AS u
        LEFT JOIN carts AS c ON c.user_id = u.user_id
        LEFT JOIN orders AS o ON o.cart_id = c.cart_id
        -- Cancelled orders count as orders, but their payments are excluded.
        LEFT JOIN payments AS p
            ON p.order_id = o.order_id
            AND o.status <> 'CANCELLED'
        GROUP BY u.user_id
    )
    -- Calculate complete 24-hour days since the last purchase.
    SELECT
        user_id,
        order_count,
        TIMESTAMPDIFF(DAY, last_purchase_at, UTC_TIMESTAMP(6))
            AS days_since_last_purchase
    FROM user_summary
    ORDER BY user_id;
"""


def q13(connection) -> list[dict]:
    """Include all users and count all orders, including cancelled orders.

    Recency is the number of complete 24-hour days since the last approved
    payment on a non-cancelled order, using UTC. The caller owns the connection.
    """
    with connection.cursor() as cursor:
        cursor.execute(SQL)
        return list(cursor.fetchall())


if __name__ == "__main__":
    try:
        with get_connection() as connection:
            results = q13(connection)
        pprint(results, sort_dicts=False)
    except (pymysql.MySQLError, OSError, ValueError, KeyError) as error:
        print(f"Q13 failed: {error}", file=sys.stderr)
        sys.exit(1)
