from datetime import datetime, timedelta, timezone
from bson import Int64

from queries.context import get_sarah_user_id


def q06(db, connection, *, explain=False):
    """
    Q6: Search term frequency and UTC time-of-day distribution
    for Sarah over the last 30 UTC days. Only database dependencies are passed.
    """
    user_id = get_sarah_user_id(connection)
    end_dt = datetime.now(timezone.utc)
    end_dt = end_dt.replace(microsecond=end_dt.microsecond // 1000 * 1000)
    start_dt = end_dt - timedelta(days=30)

    pipeline = [
        {
            "$match": {
                "user_id": Int64(user_id),
                "event_type": "SEARCH",
                "occurred_at": {"$gte": start_dt, "$lte": end_dt},
            }
        },
        {
            "$project": {
                "normalized_term": {"$toLower": {"$trim": {"input": "$search_term"}}},
                "utc_hour": {"$hour": "$occurred_at"},
            }
        },
        {
            "$group": {
                "_id": "$normalized_term",
                "total_count": {"$sum": 1},
                "night_count": {
                    "$sum": {
                        "$cond": [
                            {"$and": [{"$gte": ["$utc_hour", 0]}, {"$lt": ["$utc_hour", 6]}]},
                            1,
                            0,
                        ]
                    }
                },
                "morning_count": {
                    "$sum": {
                        "$cond": [
                            {"$and": [{"$gte": ["$utc_hour", 6]}, {"$lt": ["$utc_hour", 12]}]},
                            1,
                            0,
                        ]
                    }
                },
                "afternoon_count": {
                    "$sum": {
                        "$cond": [
                            {"$and": [{"$gte": ["$utc_hour", 12]}, {"$lt": ["$utc_hour", 18]}]},
                            1,
                            0,
                        ]
                    }
                },
                "evening_count": {
                    "$sum": {
                        "$cond": [
                            {"$and": [{"$gte": ["$utc_hour", 18]}, {"$lt": ["$utc_hour", 24]}]},
                            1,
                            0,
                        ]
                    }
                },
            }
        },
        {
            "$project": {
                "_id": 0,
                "search_term": "$_id",
                "total_count": 1,
                "night_count": 1,
                "morning_count": 1,
                "afternoon_count": 1,
                "evening_count": 1,
            }
        },
        {"$sort": {"total_count": -1, "search_term": 1}},
    ]

    if explain:
        return db.command(
            "explain",
            {"aggregate": "events", "pipeline": pipeline, "cursor": {}},
            verbosity="queryPlanner",
        )

    return list(db.events.aggregate(pipeline))
