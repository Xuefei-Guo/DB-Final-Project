"""Run any project query, or all 13 queries, without business parameters."""

import argparse
import json
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env", override=False, interpolate=False)

# Load project queries after .env so module-level Redis clients get REDIS_URL.
from mysql.db import get_connection
from mysql.interfaces import product_variants_by_ids
from neo4j_store.interfaces import get_database_name, get_driver
from pymongo import MongoClient
from queries import q01 as q01_module
from queries import q02 as q02_module
from queries import q03 as q03_module
from queries import q04 as q04_module
from queries import q05 as q05_module
from queries import q06 as q06_module
from queries import q07 as q07_module
from queries import q08 as q08_module
from queries import q09 as q09_module
from queries import q10 as q10_module
from queries import q11 as q11_module
from queries import q13 as q13_module


QUERY_NAMES = tuple(f"q{number:02}" for number in range(1, 14))
MYSQL_QUERIES = {
    "q02", "q03", "q04", "q06", "q07", "q08", "q09", "q10", "q11", "q13"
}
MONGO_QUERIES = {"q01", "q02", "q04", "q05", "q06"}


def _query_q12(driver) -> list[dict]:
    cypher_path = PROJECT_ROOT / "queries" / "q12.cypher"
    cypher = cypher_path.read_text(encoding="utf-8").strip().rstrip(";")
    with driver.session(database=get_database_name()) as session:
        return [record.data() for record in session.run(cypher)]


def execute_query(
    query_name: str,
    mysql_connection=None,
    mongo_db=None,
    neo4j_driver=None,
) -> tuple[list[dict], float]:
    """Execute one query and return its rows and elapsed query time."""
    start = time.perf_counter()

    if query_name == "q01":
        rows = q01_module.q01(mongo_db)
    elif query_name == "q02":
        rows = q02_module.q02(mongo_db, mysql_connection)
    elif query_name == "q03":
        rows = q03_module.q03(mysql_connection)
    elif query_name == "q04":
        rows = q04_module.q04(
            mongo_db,
            lambda product_ids: product_variants_by_ids(
                mysql_connection, product_ids
            ),
        )
    elif query_name == "q05":
        rows = q05_module.q05(mongo_db)
    elif query_name == "q06":
        rows = q06_module.q06(mongo_db, mysql_connection)
    elif query_name == "q07":
        rows = q07_module.q07(mysql_connection)
    elif query_name == "q08":
        rows = q08_module.q08(mysql_connection)
    elif query_name == "q09":
        rows = q09_module.q09(mysql_connection)
    elif query_name == "q10":
        rows = q10_module.q10(mysql_connection)
    elif query_name == "q11":
        rows = q11_module.q11(mysql_connection)
    elif query_name == "q12":
        rows = _query_q12(neo4j_driver)
    elif query_name == "q13":
        rows = q13_module.q13(mysql_connection)
    else:
        raise ValueError(f"Unknown query: {query_name}")

    return rows, time.perf_counter() - start


def run_queries(query_name: str = "all") -> list[dict]:
    """Run one query or the full Q1-Q13 set, opening only required stores."""
    selected = list(QUERY_NAMES) if query_name == "all" else [query_name]
    needs_mysql = any(name in MYSQL_QUERIES for name in selected)
    needs_mongo = any(name in MONGO_QUERIES for name in selected)
    needs_neo4j = "q12" in selected

    mysql_connection = get_connection() if needs_mysql else None
    mongo_client = None
    graph_driver = None
    try:
        mongo_db = None
        if needs_mongo:
            mongo_uri = os.getenv("MONGO_URI", "mongodb://localhost:27017")
            mongo_database = os.getenv("MONGO_DATABASE", "shop_catalog")
            mongo_client = MongoClient(mongo_uri, serverSelectionTimeoutMS=5000)
            mongo_client.admin.command("ping")
            mongo_db = mongo_client[mongo_database]

        if needs_neo4j:
            graph_driver = get_driver()
            graph_driver.verify_connectivity()

        if "q02" in selected:
            q02_module.client.ping()

        output = []
        for name in selected:
            rows, elapsed = execute_query(
                name,
                mysql_connection=mysql_connection,
                mongo_db=mongo_db,
                neo4j_driver=graph_driver,
            )
            result = {
                "query": name.upper(),
                "elapsed_seconds": round(elapsed, 6),
                "rows": rows,
            }
            output.append(result)
            print(json.dumps(result, default=str, indent=2))
        return output
    finally:
        if mysql_connection is not None:
            try:
                mysql_connection.rollback()
            finally:
                mysql_connection.close()
        if mongo_client is not None:
            mongo_client.close()
        if graph_driver is not None:
            graph_driver.close()
        if "q02" in selected:
            q02_module.client.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--query",
        choices=("all", *QUERY_NAMES),
        default="all",
        help="Run one query (q01-q13) or all queries (default).",
    )
    args = parser.parse_args()

    try:
        run_queries(args.query)
    except Exception as error:
        print(f"Query run failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
