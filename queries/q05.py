"""Q5: Count all product-page views, including products with zero views."""


def q05(db, *, explain=False):
    """
    Q5: Count all product-page views without a time filter.
    Returns every catalog product with product_id, name, and view_count (0 if never viewed),
    sorted by view_count DESC, product_id ASC.
    """
    pipeline = [
        {
            "$lookup": {
                "from": "events",
                "let": {"pid": "$product_id"},
                "pipeline": [
                    {
                        "$match": {
                            "$expr": {
                                "$and": [
                                    {"$eq": ["$event_type", "VIEW"]},
                                    {"$eq": ["$product_id", "$$pid"]},
                                ]
                            }
                        }
                    },
                    {"$count": "cnt"},
                ],
                "as": "view_stats",
            }
        },
        {
            "$project": {
                "_id": 0,
                "product_id": 1,
                "name": 1,
                "view_count": {
                    "$ifNull": [{"$arrayElemAt": ["$view_stats.cnt", 0]}, 0]
                },
            }
        },
        {"$sort": {"view_count": -1, "product_id": 1}},
    ]

    if explain:
        return db.command(
            "explain",
            {"aggregate": "catalog", "pipeline": pipeline, "cursor": {}},
            verbosity="queryPlanner",
        )

    results = list(db.catalog.aggregate(pipeline))
    for r in results:
        r["product_id"] = int(r["product_id"])
        r["view_count"] = int(r["view_count"])
    return results
