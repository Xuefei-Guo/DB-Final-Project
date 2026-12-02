"""Resolve the fixed user named in the assignment's queries."""


def get_sarah_user_id(connection) -> int:
    """Find Sarah in MySQL; the caller owns the connection."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT user_id FROM users WHERE name = 'Sarah';")
        user = cursor.fetchone()
    if user is None:
        raise ValueError("The dataset must contain a user named Sarah.")
    return int(user["user_id"])
