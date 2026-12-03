"""Provide read-only MySQL interfaces for the other database modules."""

import json

from pymysql.connections import Connection


def product_catalog(connection: Connection) -> list[dict]:
    """Return product_id, name, and category_name for every product.

    Use a connection from mysql.db.get_connection() for dictionary rows.
    The caller owns the connection and handles any errors.
    """
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT
                p.product_id,
                p.name,
                c.name AS category_name
            FROM products AS p
            INNER JOIN categories AS c
                ON c.category_id = p.category_id
            ORDER BY p.product_id;
        """)
        return list(cursor.fetchall())


def product_variants_by_ids(
    connection: Connection, product_ids: list[int], *, explain: bool = False
) -> list[dict] | dict | None:
    """Return variants and stock, or the execution plan when explain is true."""
    if not product_ids:
        return None if explain else []

    # Only placeholders are inserted into SQL; bind the ID values separately.
    placeholders = ", ".join(["%s"] * len(product_ids))
    sql = f"""
        SELECT
            product_id,
            variant_id,
            sku,
            unit_price_cents,
            stock_qty
        FROM product_variants
        WHERE product_id IN ({placeholders})
        ORDER BY product_id, variant_id;
    """
    with connection.cursor() as cursor:
        if explain:
            cursor.execute("EXPLAIN FORMAT=JSON " + sql, tuple(product_ids))
            return json.loads(cursor.fetchone()["EXPLAIN"])
        cursor.execute(sql, tuple(product_ids))
        return list(cursor.fetchall())


def purchased_order_products(connection: Connection) -> list[dict]:
    """Return paid, non-cancelled order products with variant quantities combined.

    For a graph snapshot, call this and product_catalog with the same connection
    in one REPEATABLE READ transaction.
    """
    with connection.cursor() as cursor:
        # Return the summed quantity as an integer for Neo4j properties.
        cursor.execute("""
            SELECT
                o.order_id,
                pv.product_id,
                CAST(SUM(oi.quantity) AS SIGNED) AS quantity
            FROM orders AS o
            INNER JOIN payments AS pay
                ON pay.order_id = o.order_id
            INNER JOIN order_items AS oi
                ON oi.order_id = o.order_id
            INNER JOIN product_variants AS pv
                ON pv.variant_id = oi.variant_id
            WHERE o.status IN ('CONFIRMED', 'SHIPPED', 'DELIVERED')
            GROUP BY o.order_id, pv.product_id
            ORDER BY o.order_id, pv.product_id;
        """)
        return list(cursor.fetchall())


def get_active_cart(connection: Connection, user_id: int) -> dict | None:
    """Read the user's active cart, items, and current merchandise subtotal.

    The caller owns the connection and transaction. Empty carts are included;
    tax and shipping are determined at checkout.
    """
    with connection.cursor() as cursor:
        # One statement keeps the cart summary and items in the same read snapshot.
        cursor.execute("""
            SELECT
                c.cart_id, c.user_id, c.status, c.created_at, c.updated_at,
                c.last_device, c.item_count, c.version,
                ci.variant_id, ci.quantity, pv.product_id, pv.sku,
                pv.unit_price_cents, pv.stock_qty, p.name
            FROM carts AS c
            LEFT JOIN cart_items AS ci ON ci.cart_id = c.cart_id
            LEFT JOIN product_variants AS pv ON pv.variant_id = ci.variant_id
            LEFT JOIN products AS p ON p.product_id = pv.product_id
            WHERE c.user_id = %s AND c.status = 'ACTIVE'
            ORDER BY ci.variant_id;
        """, (user_id,))
        rows = list(cursor.fetchall())
    if not rows:
        return None
    cart = {name: rows[0][name] for name in (
        "cart_id", "user_id", "status", "created_at", "updated_at",
        "last_device", "item_count", "version",
    )}
    cart["items"] = []
    for row in rows:
        if row["variant_id"] is not None:
            item = {name: row[name] for name in (
                "product_id", "variant_id", "name", "sku", "quantity",
                "unit_price_cents", "stock_qty",
            )}
            item["line_total_cents"] = item["quantity"] * item["unit_price_cents"]
            cart["items"].append(item)
    cart["subtotal_cents"] = sum(item["line_total_cents"] for item in cart["items"])
    return cart
