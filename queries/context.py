"""Resolve the fixed user named in the assignment's queries."""


SARAH_SQL = "SELECT user_id FROM users WHERE name = 'Sarah';"


def get_sarah_user_id(connection) -> int:
    """Find Sarah in MySQL; the caller owns the connection."""
    with connection.cursor() as cursor:
        cursor.execute(SARAH_SQL)
        user = cursor.fetchone()
    if user is None:
        raise ValueError("The dataset must contain a user named Sarah.")
    return int(user["user_id"])
