"""Create and update persistent carts using MySQL transactions."""

from mysql.db import get_connection


def open_cart(user_id: int, device: str) -> int:
    """Create or restore the user's active cart and record the current device."""
    if device not in ("tablet", "laptop", "phone", "desktop"):
        raise ValueError("Invalid device.")

    with get_connection() as connection:
        try:
            with connection.cursor() as cursor:
                # Serialize creation for the same user before looking for a cart.
                cursor.execute("""
                    SELECT user_id FROM users
                    WHERE user_id = %s FOR UPDATE;
                """, (user_id,))
                if cursor.fetchone() is None:
                    raise ValueError("The user does not exist.")
                cursor.execute("""
                    SELECT cart_id FROM carts
                    WHERE user_id = %s AND status = 'ACTIVE'
                    FOR UPDATE;
                """, (user_id,))
                cart = cursor.fetchone()
                if cart is None:
                    cursor.execute("""
                        INSERT INTO carts
                            (user_id, status, created_at, updated_at, last_device)
                        VALUES (%s, 'ACTIVE', UTC_TIMESTAMP(3), UTC_TIMESTAMP(3), %s);
                    """, (user_id, device))
                    cart_id = cursor.lastrowid
                else:
                    cart_id = cart["cart_id"]
                    cursor.execute("""
                        UPDATE carts
                        SET last_device = %s, updated_at = UTC_TIMESTAMP(3)
                        WHERE cart_id = %s;
                    """, (device, cart_id))
            connection.commit()
            return cart_id
        except Exception:
            connection.rollback()
            raise


def set_cart_item_quantity(
    user_id: int, cart_id: int, variant_id: int, quantity: int, device: str,
) -> int:
    """Set the final quantity, deleting zero quantities, and return total units."""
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
                cursor.execute("""
                    SELECT quantity FROM cart_items
                    WHERE cart_id = %s AND variant_id = %s;
                """, (cart_id, variant_id))
                item = cursor.fetchone()
                old_quantity = item["quantity"] if item else 0
                changed = old_quantity != quantity
                if changed:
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
                cursor.execute("""
                    SELECT COALESCE(SUM(quantity), 0) AS item_count
                    FROM cart_items WHERE cart_id = %s;
                """, (cart_id,))
                item_count = int(cursor.fetchone()["item_count"])
                cursor.execute("""
                    UPDATE carts
                    SET item_count = %s, version = version + %s,
                        last_device = %s, updated_at = UTC_TIMESTAMP(3)
                    WHERE cart_id = %s;
                """, (item_count, int(changed), device, cart_id))
            connection.commit()
            return item_count
        except Exception:
            connection.rollback()
            raise
