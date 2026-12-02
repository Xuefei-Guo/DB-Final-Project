from pymongo import MongoClient, ASCENDING
from pymongo.errors import CollectionInvalid


def create_collections(db):
    """Create catalog and events collections with strict JSON Schema validation and indexes."""
    # 1. Catalog collection schema
    catalog_validator = {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["product_id", "name", "category_name", "attributes", "variants"],
            "properties": {
                "product_id": {"bsonType": "long"},
                "name": {"bsonType": "string"},
                "category_name": {"bsonType": "string"},
                "attributes": {"bsonType": "object"},
                "variants": {
                    "bsonType": "array",
                    "minItems": 1,
                    "items": {
                        "bsonType": "object",
                        "required": ["variant_id", "attributes"],
                        "properties": {
                            "variant_id": {"bsonType": "long"},
                            "attributes": {"bsonType": "object"},
                        },
                    },
                },
            },
            "oneOf": [
                {
                    "properties": {
                        "category_name": {"enum": ["fashion"]},
                        "attributes": {
                            "required": ["material"],
                            "properties": {"material": {"bsonType": "string"}},
                        },
                        "variants": {
                            "items": {
                                "properties": {
                                    "attributes": {
                                        "anyOf": [
                                            {"maxProperties": 0},
                                            {
                                                "required": ["color", "size_code"],
                                                "properties": {
                                                    "color": {"bsonType": "string"},
                                                    "size_code": {"bsonType": "string"},
                                                },
                                            },
                                        ]
                                    }
                                }
                            }
                        },
                    }
                },
                {
                    "properties": {
                        "category_name": {"enum": ["headphones"]},
                        "attributes": {
                            "required": ["battery_minutes", "connectivity", "weight_g"],
                            "properties": {
                                "battery_minutes": {"bsonType": "int"},
                                "connectivity": {
                                    "bsonType": "array",
                                    "items": {"bsonType": "string"},
                                },
                                "weight_g": {"bsonType": "int"},
                            },
                        },
                        "variants": {
                            "items": {
                                "properties": {
                                    "attributes": {
                                        "properties": {"color": {"bsonType": "string"}}
                                    }
                                }
                            }
                        },
                    }
                },
                {
                    "properties": {
                        "category_name": {"enum": ["home_decor"]},
                        "attributes": {
                            "required": ["ceramic_type", "care_instructions", "weight_g"],
                            "properties": {
                                "ceramic_type": {"bsonType": "string"},
                                "care_instructions": {"bsonType": "string"},
                                "weight_g": {"bsonType": "int"},
                                "width_mm": {"bsonType": "int", "minimum": 1},
                                "height_mm": {"bsonType": "int", "minimum": 1},
                                "depth_mm": {"bsonType": "int", "minimum": 1},
                            },
                        },
                        "variants": {
                            "items": {
                                "properties": {
                                    "attributes": {
                                        "properties": {
                                            "width_mm": {"bsonType": "int", "minimum": 1},
                                            "height_mm": {"bsonType": "int", "minimum": 1},
                                            "depth_mm": {"bsonType": "int", "minimum": 1},
                                        }
                                    }
                                }
                            }
                        },
                    }
                },
                {
                    "properties": {
                        "category_name": {
                            "not": {"enum": ["fashion", "headphones", "home_decor"]}
                        }
                    }
                },
            ],
        }
    }

    try:
        db.create_collection("catalog", validator=catalog_validator)
    except CollectionInvalid:
        db.command("collMod", "catalog", validator=catalog_validator)

    # Catalog indexes
    db.catalog.create_index([("product_id", ASCENDING)], unique=True, name="idx_catalog_product_id")
    db.catalog.create_index(
        [("category_name", ASCENDING), ("product_id", ASCENDING)],
        name="idx_catalog_category_product",
    )

    # 2. Events collection schema
    events_validator = {
        "$jsonSchema": {
            "bsonType": "object",
            "required": ["user_id", "event_type", "occurred_at", "device"],
            "properties": {
                "user_id": {"bsonType": "long"},
                "event_type": {"enum": ["VIEW", "SEARCH", "CLICK", "CART_ACTION"]},
                "occurred_at": {"bsonType": "date"},
                "device": {"enum": ["tablet", "laptop", "phone", "desktop"]},
                "product_id": {"bsonType": "long"},
                "search_term": {"bsonType": "string"},
                "duration_ms": {"bsonType": ["int", "null"], "minimum": 0},
                "cart_id": {"bsonType": "long"},
                "variant_id": {"bsonType": "long"},
                "cart_action": {"enum": ["ADD", "SET_QUANTITY", "REMOVE"]},
            },
            "oneOf": [
                {
                    "properties": {"event_type": {"enum": ["VIEW", "CLICK"]}},
                    "required": ["product_id"],
                },
                {
                    "properties": {"event_type": {"enum": ["SEARCH"]}},
                    "required": ["search_term"],
                },
                {
                    "properties": {"event_type": {"enum": ["CART_ACTION"]}},
                    "required": ["cart_id", "variant_id", "cart_action"],
                },
            ],
        }
    }

    try:
        db.create_collection("events", validator=events_validator)
    except CollectionInvalid:
        db.command("collMod", "events", validator=events_validator)

    # Events indexes for Q2, Q6, and Q5
    db.events.create_index(
        [("user_id", ASCENDING), ("event_type", ASCENDING), ("occurred_at", ASCENDING)],
        name="idx_events_user_type_time",
    )
    db.events.create_index(
        [("event_type", ASCENDING), ("product_id", ASCENDING)],
        name="idx_events_type_product",
    )


if __name__ == "__main__":
    client = MongoClient("mongodb://localhost:27017/")
    db = client["shop_catalog"]
    create_collections(db)
    print("MongoDB collections, validators, and indexes created successfully.")
