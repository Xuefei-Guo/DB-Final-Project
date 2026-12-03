"""Recreate the configured MongoDB database and load generated files."""

from datetime import datetime, timezone
import json
from pathlib import Path

from bson import Int64, ObjectId
from bson.errors import InvalidId

from mongo.schema import create_collections


BATCH_SIZE = 1000
COLLECTIONS = ("catalog", "events")


def _read_documents(path: Path, collection_name: str):
    """Read JSONL rows and convert their file representations to BSON types."""
    with path.open(encoding="utf-8") as file:
        for line_number, line in enumerate(file, 1):
            if not line.strip():
                raise ValueError(f"{path}:{line_number}: blank JSONL line")
            try:
                document = json.loads(line)
                if not isinstance(document, dict):
                    raise TypeError("each JSONL row must be an object")
                if collection_name == "catalog":
                    document["product_id"] = Int64(document["product_id"])
                    for variant in document["variants"]:
                        variant["variant_id"] = Int64(variant["variant_id"])
                else:
                    for field in ("user_id", "product_id", "cart_id", "variant_id"):
                        if field in document:
                            document[field] = Int64(document[field])
                    timestamp = datetime.fromisoformat(
                        document["occurred_at"].replace("Z", "+00:00")
                    )
                    if timestamp.utcoffset() is None:
                        raise ValueError("occurred_at must include a timezone")
                    document["occurred_at"] = timestamp.astimezone(timezone.utc)
                    document["_id"] = ObjectId(document["_id"])
            except (ValueError, TypeError, KeyError, InvalidId) as error:
                raise ValueError(f"{path}:{line_number}: {error}") from error
            yield document


def load_data(db, data_dir) -> dict[str, int]:
    """Reload catalog and events; a failure may leave partially loaded data.

    The generator has already validated the complete dataset.
    The caller owns the database connection.
    """
    data_dir = Path(data_dir)
    db.client.drop_database(db.name)
    create_collections(db)

    counts = {}
    for name in COLLECTIONS:
        collection = db[name]
        count = 0
        batch = []
        for document in _read_documents(data_dir / f"{name}.jsonl", name):
            batch.append(document)
            if len(batch) == BATCH_SIZE:
                collection.insert_many(batch)
                count += len(batch)
                batch.clear()
        if batch:
            collection.insert_many(batch)
            count += len(batch)
        counts[name] = count
    return counts
