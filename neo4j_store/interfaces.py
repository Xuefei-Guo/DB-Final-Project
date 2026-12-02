"""Synchronize the Neo4j purchase graph from a consistent MySQL snapshot."""

import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase

from mysql.db import get_connection
from mysql.interfaces import product_catalog, purchased_order_products


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = Path(__file__).with_name("schema.cypher")
DEFAULT_BATCH_SIZE = 1000
MAX_SHARED_ID = 2**63 - 1

load_dotenv(PROJECT_ROOT / ".env", override=False, interpolate=False)


PRODUCT_AND_CATEGORY_QUERY = """
UNWIND $rows AS row
MERGE (c:Category {name: row.category_name})
SET c.sync_run_id = $run_id
MERGE (p:Product {product_id: row.product_id})
SET p.name = row.name,
    p.sync_run_id = $run_id
"""

DELETE_CURRENT_CATEGORY_RELATIONS_QUERY = """
UNWIND $rows AS row
MATCH (p:Product {product_id: row.product_id})-[old:IN_CATEGORY]->()
DELETE old
"""

PRODUCT_CATEGORY_RELATION_QUERY = """
UNWIND $rows AS row
MATCH (p:Product {product_id: row.product_id})
MATCH (c:Category {name: row.category_name})
MERGE (p)-[r:IN_CATEGORY]->(c)
SET r.sync_run_id = $run_id
"""

DELETE_CURRENT_CONTAINS_RELATIONS_QUERY = """
UNWIND $rows AS row
MATCH (o:Order {order_id: row.order_id})-[old:CONTAINS]->(p:Product {product_id: row.product_id})
DELETE old
"""

ORDER_QUERY = """
UNWIND $rows AS row
MERGE (o:Order {order_id: row.order_id})
SET o.sync_run_id = $run_id
"""

CONTAINS_QUERY = """
UNWIND $rows AS row
MATCH (o:Order {order_id: row.order_id})
MATCH (p:Product {product_id: row.product_id})
MERGE (o)-[r:CONTAINS]->(p)
SET r.quantity = row.quantity,
    r.sync_run_id = $run_id
"""

CLEANUP_QUERIES = (
    """
    MATCH ()-[r:IN_CATEGORY]->()
    WHERE r.sync_run_id IS NULL OR r.sync_run_id <> $run_id
    DELETE r
    """,
    """
    MATCH ()-[r:CONTAINS]->()
    WHERE r.sync_run_id IS NULL OR r.sync_run_id <> $run_id
    DELETE r
    """,
    """
    MATCH (o:Order)
    WHERE o.sync_run_id IS NULL OR o.sync_run_id <> $run_id
    DETACH DELETE o
    """,
    """
    MATCH (p:Product)
    WHERE p.sync_run_id IS NULL OR p.sync_run_id <> $run_id
    DETACH DELETE p
    """,
    """
    MATCH (c:Category)
    WHERE NOT EXISTS {
        MATCH (:Product)-[:IN_CATEGORY]->(c)
    }
    DETACH DELETE c
    """,
)


def _positive_shared_id(value, field_name: str) -> int:
    """Convert a database value to a valid shared signed-64-bit ID."""
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer ID.")
    try:
        result = int(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{field_name} must be an integer ID.") from error
    if not 1 <= result <= MAX_SHARED_ID:
        raise ValueError(f"{field_name} is outside the shared ID range.")
    return result


def _normalize_snapshot(products: list[dict], purchases: list[dict]) -> tuple[list[dict], list[dict]]:
    normalized_products = []
    product_ids = set()
    for row in products:
        product_id = _positive_shared_id(row["product_id"], "product_id")
        if product_id in product_ids:
            raise ValueError(f"Duplicate product_id in catalog snapshot: {product_id}")
        product_ids.add(product_id)
        name = row["name"]
        category_name = row["category_name"]
        if not isinstance(name, str) or not name:
            raise ValueError(f"Product {product_id} has an invalid name.")
        if not isinstance(category_name, str) or not category_name:
            raise ValueError(f"Product {product_id} has an invalid category.")
        normalized_products.append(
            {
                "product_id": product_id,
                "name": name,
                "category_name": category_name,
            }
        )

    normalized_purchases = []
    seen_pairs = set()
    for row in purchases:
        order_id = _positive_shared_id(row["order_id"], "order_id")
        product_id = _positive_shared_id(row["product_id"], "product_id")
        quantity = _positive_shared_id(row["quantity"], "quantity")
        if product_id not in product_ids:
            raise ValueError(
                f"Order {order_id} references product {product_id} outside the catalog snapshot."
            )
        key = (order_id, product_id)
        if key in seen_pairs:
            raise ValueError(f"Duplicate order/product pair in snapshot: {key}")
        seen_pairs.add(key)
        normalized_purchases.append(
            {"order_id": order_id, "product_id": product_id, "quantity": quantity}
        )

    return normalized_products, normalized_purchases


def _read_mysql_snapshot() -> tuple[list[dict], list[dict]]:
    """Read both source interfaces in one repeatable-read snapshot."""
    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ;"
            )
            cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT;")

        products = product_catalog(connection)
        purchases = purchased_order_products(connection)
        return _normalize_snapshot(products, purchases)
    finally:
        # The snapshot is read-only; do not leave its transaction open.
        try:
            connection.rollback()
        finally:
            connection.close()


def get_driver():
    """Create a Neo4j driver from the shared .env settings."""
    uri = os.environ.get("NEO4J_URI", "bolt://localhost:7687").strip()
    username = os.environ.get("NEO4J_USER", "neo4j").strip()
    password = os.environ.get("NEO4J_PASSWORD", "")
    if not uri or not username or not password:
        raise ValueError("Set NEO4J_URI, NEO4J_USER, and NEO4J_PASSWORD in .env.")
    return GraphDatabase.driver(uri, auth=(username, password))


def get_database_name() -> str:
    """Return the configured Neo4j database name."""
    return os.environ.get("NEO4J_DATABASE", "neo4j").strip() or "neo4j"


def create_schema(driver=None) -> None:
    """Create the graph's required uniqueness constraints."""
    owns_driver = driver is None
    if owns_driver:
        driver = get_driver()
    try:
        statements = [
            statement.strip()
            for statement in SCHEMA_PATH.read_text(encoding="utf-8").split(";")
            if statement.strip()
        ]
        with driver.session(database=get_database_name()) as session:
            for statement in statements:
                session.run(statement).consume()
    finally:
        if owns_driver:
            driver.close()


def _chunks(rows: list[dict], batch_size: int):
    for start in range(0, len(rows), batch_size):
        yield rows[start : start + batch_size]


def _write_query_batches(tx, query: str, rows: list[dict], run_id: str, batch_size: int):
    for batch in _chunks(rows, batch_size):
        tx.run(query, rows=batch, run_id=run_id).consume()


def _write_graph_snapshot(
    tx,
    products: list[dict],
    purchases: list[dict],
    orders: list[dict],
    run_id: str,
    synced_at: str,
    batch_size: int,
) -> None:
    _write_query_batches(tx, PRODUCT_AND_CATEGORY_QUERY, products, run_id, batch_size)
    _write_query_batches(tx, ORDER_QUERY, orders, run_id, batch_size)
    _write_query_batches(
        tx,
        DELETE_CURRENT_CATEGORY_RELATIONS_QUERY,
        products,
        run_id,
        batch_size,
    )
    _write_query_batches(tx, PRODUCT_CATEGORY_RELATION_QUERY, products, run_id, batch_size)
    _write_query_batches(
        tx,
        DELETE_CURRENT_CONTAINS_RELATIONS_QUERY,
        purchases,
        run_id,
        batch_size,
    )
    _write_query_batches(tx, CONTAINS_QUERY, purchases, run_id, batch_size)

    # Pruning is inside the same Neo4j transaction, so an error rolls back both
    # writes and cleanup instead of exposing a partially synchronized graph.
    for query in CLEANUP_QUERIES:
        tx.run(query, run_id=run_id).consume()

    tx.run(
        """
        MERGE (sync:SyncMetadata {name: 'purchase_graph'})
        SET sync.run_id = $run_id,
            sync.last_synced_at = $synced_at,
            sync.product_count = $product_count,
            sync.order_count = $order_count,
            sync.purchase_edge_count = $purchase_edge_count
        """,
        run_id=run_id,
        synced_at=synced_at,
        product_count=len(products),
        order_count=len(orders),
        purchase_edge_count=len(purchases),
    ).consume()


def _order_rows(purchases: list[dict]) -> list[dict]:
    return [{"order_id": order_id} for order_id in sorted({row["order_id"] for row in purchases})]


def sync_purchase_graph(batch_size: int | None = None) -> dict:
    """Build or refresh the purchase graph from one consistent MySQL snapshot.

    All graph updates and stale-data cleanup run in one Neo4j transaction.
    Repeating the same source snapshot is idempotent.
    """
    if batch_size is None:
        batch_size = int(os.environ.get("NEO4J_BATCH_SIZE", DEFAULT_BATCH_SIZE))
    if type(batch_size) is not int or batch_size < 1:
        raise ValueError("batch_size must be a positive integer.")

    products, purchases = _read_mysql_snapshot()
    orders = _order_rows(purchases)
    run_id = uuid.uuid4().hex
    synced_at = (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )

    driver = get_driver()
    try:
        driver.verify_connectivity()
        create_schema(driver)
        with driver.session(database=get_database_name()) as session:
            session.execute_write(
                _write_graph_snapshot,
                products,
                purchases,
                orders,
                run_id,
                synced_at,
                batch_size,
            )
    finally:
        driver.close()

    return {
        "run_id": run_id,
        "last_synced_at": synced_at,
        "product_count": len(products),
        "order_count": len(orders),
        "purchase_edge_count": len(purchases),
    }


if __name__ == "__main__":
    try:
        print(json.dumps(sync_purchase_graph(), indent=2))
    except Exception as error:
        print(f"Neo4j synchronization failed: {error}", file=sys.stderr)
        raise SystemExit(1)
