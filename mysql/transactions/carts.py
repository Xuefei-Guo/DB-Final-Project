"""Create and update persistent carts using MySQL transactions."""

from mysql.db import get_connection


def open_cart(user_id: int, device: str) -> int:
    """Create or restore the user's active cart and record the current device."""
    # device should be one of the four device types: tablet, laptop, phone, or desktop.
    if device not in ("tablet", "laptop", "phone", "desktop"):
        raise ValueError("Invalid device.")

    with get_connection() as connection:
        try:
            with connection.cursor() as cursor:
                # Serialize creation for the same user before looking for a cart.
                # Ensure the user exists and lock the row to prevent concurrent cart creation.
                cursor.execute("""
                    SELECT user_id FROM users
                    WHERE user_id = %s FOR UPDATE;
                """, (user_id,))
                if cursor.fetchone() is None:
                    raise ValueError("The user does not exist.")
                # Get the user's active cart, locking it.
                cursor.execute("""
                    SELECT cart_id FROM carts
                    WHERE user_id = %s AND status = 'ACTIVE'
                    FOR UPDATE;
                """, (user_id,))
                cart = cursor.fetchone()
                # If no active cart exists, create one.
                if cart is None:
                    cursor.execute("""
                        INSERT INTO carts
                            (user_id, status, created_at, updated_at, last_device)
                        VALUES (%s, 'ACTIVE', UTC_TIMESTAMP(3), UTC_TIMESTAMP(3), %s);
                    """, (user_id, device))
                    cart_id = cursor.lastrowid
                else:
                    # If an active cart exists, update its last device and updated_at timestamp.
                    cart_id = cart["cart_id"]
                    cursor.execute("""
                        UPDATE carts
                        SET last_device = %s, updated_at = UTC_TIMESTAMP(3)
                        WHERE cart_id = %s;
                    """, (device, cart_id))
            # Commit the transaction and return the cart ID.
            connection.commit()
            return cart_id
        except Exception:
            # Any exception will roll back the transaction and propagate the error.
            connection.rollback()
            raise


def set_cart_item_quantity(
    user_id: int, cart_id: int, variant_id: int, quantity: int, device: str,
) -> int:
    """Set the final quantity, deleting zero quantities, and return total units."""

    # Validate input parameters.
    if type(quantity) is not int or quantity < 0:
        raise ValueError("quantity must be a nonnegative integer.")
    if device not in ("tablet", "laptop", "phone", "desktop"):
        raise ValueError("Invalid device.")

    with get_connection() as connection:
        try:
            with connection.cursor() as cursor:
                # Cart writers lock the owner cart before touching its item rows.
                cursor.execute("""
                    SELECT cart_id FROM carts
                    WHERE cart_id = %s AND user_id = %s AND status = 'ACTIVE'
                    FOR UPDATE;
                """, (cart_id, user_id))
                if cursor.fetchone() is None:
                    raise ValueError("The active cart does not exist or belongs to another user.")
                
                # Get the current quantity of the item in the cart.
                cursor.execute("""
                    SELECT quantity FROM cart_items
                    WHERE cart_id = %s AND variant_id = %s;
                """, (cart_id, variant_id))
                item = cursor.fetchone()
                # If the item is not in the cart, the quantity is 0.
                old_quantity = item["quantity"] if item else 0
                # Check if the quantity has changed. Just update the cart if it has changed.
                changed = old_quantity != quantity
                if changed:
                    # Update the cart item quantity or delete it if the quantity is zero.
                    if quantity == 0:
                        cursor.execute("""
                            DELETE FROM cart_items
                            WHERE cart_id = %s AND variant_id = %s;
                        """, (cart_id, variant_id))
                    else:
                        cursor.execute("""
                            INSERT INTO cart_items (cart_id, variant_id, quantity)
                            VALUES (%s, %s, %s)
                            ON DUPLICATE KEY UPDATE quantity = %s;
                        """, (cart_id, variant_id, quantity, quantity))
                # Update the cart's item_count, version, last_device, and updated_at timestamp.
                cursor.execute("""
                    SELECT COALESCE(SUM(quantity), 0) AS item_count
                    FROM cart_items WHERE cart_id = %s;
                """, (cart_id,))
                item_count = int(cursor.fetchone()["item_count"])
                # Update the cart's item_count, version, last_device, and updated_at timestamp.
                cursor.execute("""
                    UPDATE carts
                    SET item_count = %s, version = version + %s,
                        last_device = %s, updated_at = UTC_TIMESTAMP(3)
                    WHERE cart_id = %s;
                """, (item_count, int(changed), device, cart_id))
            # Commit the transaction and return the total item count.
            connection.commit()
            return item_count
        except Exception:
            # Any exception will roll back the transaction and propagate the error.
            connection.rollback()
            raise
