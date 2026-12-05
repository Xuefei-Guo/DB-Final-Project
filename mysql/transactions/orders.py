"""Create a paid order and deduct its stock in one MySQL transaction."""

from datetime import datetime, timedelta, timezone

from mysql.db import get_connection


def checkout(
    user_id, cart_id, shipping_option_id, payment_method, provider_token,
    tax_cents=0,
) -> int:
    """Approve a simulated token payment and convert the owner's active cart."""
    # Validate input parameters.
    if payment_method not in {"CARD", "BANK_ACCOUNT"}:
        raise ValueError("payment_method must be CARD or BANK_ACCOUNT.")
    if not isinstance(provider_token, str) or not provider_token.startswith("tok_") or len(provider_token) <= 4:
        raise ValueError("Use a simulated provider token starting with tok_.")
    if type(tax_cents) is not int or tax_cents < 0:
        raise ValueError("tax_cents must be a nonnegative integer.")

    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            # Get the user's active cart and lock it to prevent concurrent modifications.
            cursor.execute("""
                SELECT cart_id FROM carts
                WHERE cart_id = %s AND user_id = %s AND status = 'ACTIVE'
                FOR UPDATE;
            """, (cart_id, user_id))
            if cursor.fetchone() is None:
                raise ValueError("The user does not own an active cart with this ID.")

            # Get the cart items, their product details, and lock them to prevent concurrent stock deductions.
            cursor.execute("""
                SELECT ci.variant_id, ci.quantity, pv.unit_price_cents,
                       p.name, p.return_window_days, p.restocking_fee_cents
                FROM cart_items AS ci
                JOIN product_variants AS pv ON pv.variant_id = ci.variant_id
                JOIN products AS p ON p.product_id = pv.product_id
                WHERE ci.cart_id = %s
                ORDER BY ci.variant_id
                FOR UPDATE;
            """, (cart_id,))
            items = list(cursor.fetchall())
            if not items:
                raise ValueError("An empty cart cannot be checked out.")

            # Get the shipping option and lock it.
            cursor.execute("""
                SELECT name, fee_cents, dispatch_days, transit_days
                FROM shipping_options
                WHERE shipping_option_id = %s AND is_enabled = 1
                FOR SHARE;
            """, (shipping_option_id,))
            shipping = cursor.fetchone()
            if shipping is None:
                raise ValueError("The shipping option does not exist or is disabled.")

            # Calculate the order totals and estimated shipping/delivery dates.
            subtotal = sum(item["quantity"] * item["unit_price_cents"] for item in items)
            total = subtotal + tax_cents + shipping["fee_cents"]
            now = datetime.now(timezone.utc)
            now = now.replace(microsecond=now.microsecond // 1000 * 1000, tzinfo=None)
            estimated_ship = now + timedelta(days=shipping["dispatch_days"])
            estimated_delivery = estimated_ship + timedelta(days=shipping["transit_days"])

            # Update the stock quantities for each item in the order.
            # A failed deduction rolls back every earlier deduction and insert.
            for item in items:
                cursor.execute("""
                    UPDATE product_variants SET stock_qty = stock_qty - %s
                    WHERE variant_id = %s AND stock_qty >= %s;
                """, (item["quantity"], item["variant_id"], item["quantity"]))
                if cursor.rowcount != 1:
                    raise ValueError(f"Insufficient stock for variant {item['variant_id']}.")

            # Create the order, its items, and the payment record in the database.
            cursor.execute("""
                INSERT INTO orders (
                    cart_id, shipping_option_id, shipping_name_snapshot, status,
                    placed_at, subtotal_cents, tax_cents, shipping_fee_cents,
                    total_cents, estimated_ship_at, estimated_delivery_at
                ) VALUES (%s, %s, %s, 'CONFIRMED', %s, %s, %s, %s, %s, %s, %s);
            """, (
                cart_id, shipping_option_id, shipping["name"], now, subtotal,
                tax_cents, shipping["fee_cents"], total, estimated_ship, estimated_delivery,
            ))
            order_id = cursor.lastrowid

            # Insert the order items in a single batch operation for efficiency.
            cursor.executemany("""
                INSERT INTO order_items (
                    order_id, variant_id, quantity, product_name_snapshot,
                    unit_price_cents, return_window_days, restocking_fee_cents
                ) VALUES (%s, %s, %s, %s, %s, %s, %s);
            """, [(
                order_id, item["variant_id"], item["quantity"], item["name"],
                item["unit_price_cents"], item["return_window_days"], item["restocking_fee_cents"],
            ) for item in items])

            # This project approves simulated tokens locally; no card data is stored.
            cursor.execute("""
                INSERT INTO payments (order_id, method, provider_token, amount_cents, approved_at)
                VALUES (%s, %s, %s, %s, %s);
            """, (order_id, payment_method, provider_token, total, now))
            # After the order is created, update the cart's status to 'CONVERTED' and its item_count, version, last_device, and updated_at timestamp.
            cursor.execute("""
                UPDATE carts
                SET status = 'CONVERTED', item_count = %s, updated_at = %s, version = version + 1
                WHERE cart_id = %s;
            """, (sum(item["quantity"] for item in items), now, cart_id))
        # Commit the transaction and return the order ID.
        connection.commit()
        return order_id
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
