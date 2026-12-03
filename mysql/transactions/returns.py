"""Request and complete a refund or exchange with atomic inventory changes."""

from datetime import datetime, timedelta, timezone

from mysql.db import get_connection


def _utc_now():
    now = datetime.now(timezone.utc)
    return now.replace(microsecond=now.microsecond // 1000 * 1000, tzinfo=None)


def request_return(
    user_id, order_item_id, quantity, resolution, reason, exchange_variant_id=None,
) -> int:
    """Create one return request and its refund or exchange details."""
    if type(quantity) is not int or quantity <= 0:
        raise ValueError("quantity must be a positive integer.")
    if resolution not in {"REFUND", "EXCHANGE"}:
        raise ValueError("resolution must be REFUND or EXCHANGE.")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("A return reason is required.")
    if resolution == "REFUND" and exchange_variant_id is not None:
        raise ValueError("A refund cannot specify an exchange variant.")

    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT oi.quantity, oi.variant_id, oi.return_window_days,
                       o.status, o.delivered_at
                FROM order_items AS oi
                JOIN orders AS o ON o.order_id = oi.order_id
                JOIN carts AS c ON c.cart_id = o.cart_id
                WHERE oi.order_item_id = %s AND c.user_id = %s
                FOR UPDATE;
            """, (order_item_id, user_id))
            item = cursor.fetchone()
            if item is None:
                raise ValueError("The purchased item does not belong to this user.")
            now = _utc_now()
            if item["status"] != "DELIVERED" or item["delivered_at"] is None:
                raise ValueError("Only delivered items can be returned.")
            if not item["delivered_at"] <= now <= item["delivered_at"] + timedelta(days=item["return_window_days"]):
                raise ValueError("The item is outside its return window.")
            if quantity > item["quantity"]:
                raise ValueError("The return quantity exceeds the purchased quantity.")

            if resolution == "EXCHANGE":
                cursor.execute("""
                    SELECT replacement.variant_id, replacement.product_id,
                           original.product_id AS original_product_id
                    FROM product_variants AS original
                    JOIN product_variants AS replacement ON replacement.variant_id = %s
                    WHERE original.variant_id = %s;
                """, (exchange_variant_id, item["variant_id"]))
                replacement = cursor.fetchone()
                if (replacement is None or replacement["variant_id"] == item["variant_id"]
                        or replacement["product_id"] != replacement["original_product_id"]):
                    raise ValueError("Choose a different variant of the same product.")

            cursor.execute("""
                INSERT INTO returns (
                    order_item_id, quantity, resolution, status, reason, requested_at, updated_at
                ) VALUES (%s, %s, %s, 'REQUESTED', %s, %s, %s);
            """, (order_item_id, quantity, resolution, reason, now, now))
            return_id = cursor.lastrowid
            if resolution == "REFUND":
                cursor.execute("""
                    INSERT INTO return_refunds (return_id, refund_amount_cents, restocking_fee_cents)
                    VALUES (%s, NULL, 0);
                """, (return_id,))
            else:
                cursor.execute("""
                    INSERT INTO return_exchanges (return_id, exchange_variant_id, shipped_at)
                    VALUES (%s, %s, NULL);
                """, (return_id, exchange_variant_id))
        connection.commit()
        return return_id
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def complete_return(user_id, return_id, *, restock_returned=False) -> int:
    """Record staff approval after receipt, optionally restocking inspected goods."""
    if type(restock_returned) is not bool:
        raise ValueError("restock_returned must be a boolean.")
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT r.quantity, r.resolution, r.status, oi.variant_id,
                       oi.unit_price_cents, oi.restocking_fee_cents
                FROM returns AS r
                JOIN order_items AS oi ON oi.order_item_id = r.order_item_id
                JOIN orders AS o ON o.order_id = oi.order_id
                JOIN carts AS c ON c.cart_id = o.cart_id
                WHERE r.return_id = %s AND c.user_id = %s
                FOR UPDATE;
            """, (return_id, user_id))
            request = cursor.fetchone()
            if request is None:
                raise ValueError("The return does not belong to this user.")
            if request["status"] in {"COMPLETED", "REJECTED"}:
                raise ValueError("The return has already been completed or rejected.")
            now = _utc_now()

            if request["resolution"] == "REFUND":
                gross = request["quantity"] * request["unit_price_cents"]
                fee = min(request["restocking_fee_cents"], gross)
                cursor.execute("""
                    UPDATE return_refunds SET refund_amount_cents = %s, restocking_fee_cents = %s
                    WHERE return_id = %s;
                """, (gross - fee, fee, return_id))
                if cursor.rowcount != 1:
                    raise ValueError("Refund details are missing or already settled.")
            else:
                cursor.execute("""
                    SELECT re.exchange_variant_id, original.product_id AS original_product_id,
                           replacement.product_id AS replacement_product_id
                    FROM return_exchanges AS re
                    JOIN product_variants AS original ON original.variant_id = %s
                    JOIN product_variants AS replacement ON replacement.variant_id = re.exchange_variant_id
                    WHERE re.return_id = %s;
                """, (request["variant_id"], return_id))
                exchange = cursor.fetchone()
                if (exchange is None or exchange["exchange_variant_id"] == request["variant_id"]
                        or exchange["original_product_id"] != exchange["replacement_product_id"]):
                    raise ValueError("Exchange details must identify a different variant of the same product.")
                # Opposite exchanges lock both SKUs in the same ID order.
                for variant_id in sorted((request["variant_id"], exchange["exchange_variant_id"])):
                    cursor.execute("""
                        SELECT variant_id FROM product_variants WHERE variant_id = %s FOR UPDATE;
                    """, (variant_id,))
                    cursor.fetchone()
                cursor.execute("""
                    UPDATE product_variants SET stock_qty = stock_qty - %s
                    WHERE variant_id = %s AND stock_qty >= %s;
                """, (request["quantity"], exchange["exchange_variant_id"], request["quantity"]))
                if cursor.rowcount != 1:
                    raise ValueError("Insufficient replacement stock.")
                cursor.execute("""
                    UPDATE return_exchanges SET shipped_at = %s WHERE return_id = %s;
                """, (now, return_id))

            if restock_returned:
                cursor.execute("""
                    UPDATE product_variants SET stock_qty = stock_qty + %s WHERE variant_id = %s;
                """, (request["quantity"], request["variant_id"]))
            cursor.execute("""
                UPDATE returns SET status = 'COMPLETED', updated_at = %s WHERE return_id = %s;
            """, (now, return_id))
        connection.commit()
        return return_id
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
