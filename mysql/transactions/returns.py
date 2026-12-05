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
    # Validate input parameters.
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
            # Get the order item, its order, and the cart to ensure the user owns it and lock it for processing.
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
            # check all conditions for a valid return request: delivered, within return window, and quantity does not exceed purchased quantity.
            if item["status"] != "DELIVERED" or item["delivered_at"] is None:
                raise ValueError("Only delivered items can be returned.")
            if not item["delivered_at"] <= now <= item["delivered_at"] + timedelta(days=item["return_window_days"]):
                raise ValueError("The item is outside its return window.")
            if quantity > item["quantity"]:
                raise ValueError("The return quantity exceeds the purchased quantity.")

            # If the resolution is an exchange, validate the exchange variant.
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

            # Insert the return request and its associated refund or exchange details.
            cursor.execute("""
                INSERT INTO returns (
                    order_item_id, quantity, resolution, status, reason, requested_at, updated_at
                ) VALUES (%s, %s, %s, 'REQUESTED', %s, %s, %s);
            """, (order_item_id, quantity, resolution, reason, now, now))
            return_id = cursor.lastrowid
            # Insert the refund or exchange details based on the resolution type.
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
        # Commit the transaction and return the return request ID.
        connection.commit()
        return return_id
    except Exception:
        # Any exception will roll back the transaction and propagate the error.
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
            # Get the return request, its order item, and the cart to ensure the user owns it and lock it for processing.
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
            # Check that the return request exists, belongs to the user, and is still pending approval.
            if request is None:
                raise ValueError("The return does not belong to this user.")
            if request["status"] in {"COMPLETED", "REJECTED"}:
                raise ValueError("The return has already been completed or rejected.")
            now = _utc_now()

            # If the resolution is a refund, calculate the refund amount and restocking fee, and update the return_refunds table.
            if request["resolution"] == "REFUND":
                # Calculate the gross refund amount and the restocking fee, ensuring the fee does not exceed the gross amount.
                gross = request["quantity"] * request["unit_price_cents"]
                fee = min(request["restocking_fee_cents"], gross)
                # Update the return_refunds table with the calculated refund amount and restocking fee, ensuring that the update affects exactly one row.
                cursor.execute("""
                    UPDATE return_refunds SET refund_amount_cents = %s, restocking_fee_cents = %s
                    WHERE return_id = %s;
                """, (gross - fee, fee, return_id))
                if cursor.rowcount != 1:
                    raise ValueError("Refund details are missing or already settled.")
            else:
                # If the resolution is an exchange, validate the exchange variant and lock both the original and replacement variants.
                cursor.execute("""
                    SELECT re.exchange_variant_id, original.product_id AS original_product_id,
                           replacement.product_id AS replacement_product_id
                    FROM return_exchanges AS re
                    JOIN product_variants AS original ON original.variant_id = %s
                    JOIN product_variants AS replacement ON replacement.variant_id = re.exchange_variant_id
                    WHERE re.return_id = %s;
                """, (request["variant_id"], return_id))
                exchange = cursor.fetchone()
                # Check that the exchange details are valid: the exchange variant must exist, be different from the original variant, and belong to the same product.
                if (exchange is None or exchange["exchange_variant_id"] == request["variant_id"]
                        or exchange["original_product_id"] != exchange["replacement_product_id"]):
                    raise ValueError("Exchange details must identify a different variant of the same product.")
                # Opposite exchanges lock both SKUs in the same ID order.
                for variant_id in sorted((request["variant_id"], exchange["exchange_variant_id"])):
                    cursor.execute("""
                        SELECT variant_id FROM product_variants WHERE variant_id = %s FOR UPDATE;
                    """, (variant_id,))
                    cursor.fetchone()
                # Update the stock quantities for the exchange: deduct the replacement variant and optionally restock the returned variant.
                cursor.execute("""
                    UPDATE product_variants SET stock_qty = stock_qty - %s
                    WHERE variant_id = %s AND stock_qty >= %s;
                """, (request["quantity"], exchange["exchange_variant_id"], request["quantity"]))
                if cursor.rowcount != 1:
                    raise ValueError("Insufficient replacement stock.")
                cursor.execute("""
                    UPDATE return_exchanges SET shipped_at = %s WHERE return_id = %s;
                """, (now, return_id))

            # If the return is being restocked, update the stock quantity of the returned variant.
            if restock_returned:
                cursor.execute("""
                    UPDATE product_variants SET stock_qty = stock_qty + %s WHERE variant_id = %s;
                """, (request["quantity"], request["variant_id"]))
            # Update the return request's status to 'COMPLETED' and its updated_at timestamp.
            cursor.execute("""
                UPDATE returns SET status = 'COMPLETED', updated_at = %s WHERE return_id = %s;
            """, (now, return_id))
        # Commit the transaction and return the return request ID.
        connection.commit()
        return return_id
    except Exception:
        # Any exception will roll back the transaction and propagate the error.
        connection.rollback()
        raise
    finally:
        connection.close()
