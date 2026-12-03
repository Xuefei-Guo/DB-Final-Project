"""Run project queries three times and save results, timings, and plans."""

import argparse
from contextlib import ExitStack
import json
import os
import sys
import time
from pathlib import Path
from statistics import median

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env", override=False, interpolate=False)

# Load project queries after .env so module-level Redis clients get REDIS_URL.
from mysql.db import get_connection
from mysql.interfaces import product_variants_by_ids
from mongo.interfaces import recent_views
from neo4j_store.interfaces import get_database_name, get_driver
from pymongo import MongoClient
from queries.context import SARAH_SQL, get_sarah_user_id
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
SQL_QUERIES = {
    "q03": (q03_module.q03, q03_module.SQL),
    "q07": (q07_module.q07, q07_module.SQL),
    "q08": (q08_module.q08, q08_module.SQL),
    "q09": (q09_module.q09, q09_module.SQL),
    "q10": (q10_module.q10, q10_module.SQL),
    "q11": (q11_module.q11, q11_module.SQL),
    "q13": (q13_module.q13, q13_module.SQL),
}
MYSQL_QUERIES = set(SQL_QUERIES) | {"q02", "q04", "q06"}
MONGO_QUERIES = {"q01", "q02", "q04", "q05", "q06"}
RESULTS_PATH = PROJECT_ROOT / "reports" / "query_results.json"
PERFORMANCE_PATH = PROJECT_ROOT / "reports" / "query_performance.json"
PLANS_PATH = PROJECT_ROOT / "reports" / "query_plans.json"
Q12_CYPHER = (PROJECT_ROOT / "queries" / "q12.cypher").read_text(
    encoding="utf-8"
).strip().rstrip(";")


def _query_q12(driver) -> list[dict]:
    with driver.session(database=get_database_name()) as session:
        return [record.data() for record in session.run(Q12_CYPHER)]


def execute_query(
    query_name: str,
    mysql_connection=None,
    mongo_db=None,
    neo4j_driver=None,
) -> tuple[list[dict], float]:
    """Execute one query and return its rows and elapsed query time."""
    start = time.perf_counter()

    if query_name in SQL_QUERIES:
        query, _ = SQL_QUERIES[query_name]
        rows = query(mysql_connection)
    elif query_name == "q01":
        rows = q01_module.q01(mongo_db)
    elif query_name == "q02":
        rows = q02_module.q02(mongo_db, mysql_connection)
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
    elif query_name == "q12":
        rows = _query_q12(neo4j_driver)
    else:
        raise ValueError(f"Unknown query: {query_name}")

    return rows, time.perf_counter() - start


def _mysql_plan(connection, sql):
    """Collect a SQL plan separately from the timed query runs."""
    with connection.cursor() as cursor:
        cursor.execute("EXPLAIN FORMAT=JSON " + sql)
        return json.loads(cursor.fetchone()["EXPLAIN"])


def execution_plans(name, mysql_connection, mongo_db, neo4j_driver):
    """Reuse each query's SQL or pipeline to explain the stores it reads."""
    if name in SQL_QUERIES:
        _, sql = SQL_QUERIES[name]
        return {"mysql": _mysql_plan(mysql_connection, sql)}
    if name == "q01":
        return {"mongodb": q01_module.q01(mongo_db, explain=True)}
    if name == "q02":
        user_id = get_sarah_user_id(mysql_connection)
        return {
            "mysql": _mysql_plan(mysql_connection, SARAH_SQL),
            "mongodb": recent_views(mongo_db, user_id, explain=True),
            # Redis does not provide query execution plans.
            "redis": None,
        }
    if name == "q04":
        return q04_module.q04(
            mongo_db,
            lambda product_ids, *, explain=False: product_variants_by_ids(
                mysql_connection, product_ids, explain=explain
            ),
            explain=True,
        )
    if name == "q05":
        return {"mongodb": q05_module.q05(mongo_db, explain=True)}
    if name == "q06":
        return {
            "mysql": _mysql_plan(mysql_connection, SARAH_SQL),
            "mongodb": q06_module.q06(mongo_db, mysql_connection, explain=True),
        }
    if name == "q12":
        with neo4j_driver.session(database=get_database_name()) as session:
            return {"neo4j": session.run("EXPLAIN " + Q12_CYPHER).consume().plan}
    raise ValueError(f"Unknown query: {name}")


def run_queries(query_name: str = "all") -> list[dict]:
    """Measure one query or all 13; connection setup and plans are not timed."""
    selected = list(QUERY_NAMES) if query_name == "all" else [query_name]
    needs_mysql = any(name in MYSQL_QUERIES for name in selected)
    needs_mongo = any(name in MONGO_QUERIES for name in selected)
    needs_neo4j = "q12" in selected

    # Close every acquired connection, even if another cleanup step fails.
    with ExitStack() as connections:
        mysql_connection = None
        mongo_db = None
        graph_driver = None
        if needs_mysql:
            mysql_connection = get_connection()
            connections.callback(mysql_connection.close)
            connections.callback(mysql_connection.rollback)
        if needs_mongo:
            mongo_uri = os.getenv("MONGO_URI", "mongodb://localhost:27017")
            mongo_database = os.getenv("MONGO_DATABASE", "shop_catalog")
            mongo_client = MongoClient(mongo_uri, serverSelectionTimeoutMS=5000)
            connections.callback(mongo_client.close)
            mongo_client.admin.command("ping")
            mongo_db = mongo_client[mongo_database]

        if needs_neo4j:
            graph_driver = get_driver()
            connections.callback(graph_driver.close)
            graph_driver.verify_connectivity()

        if "q02" in selected:
            connections.callback(q02_module.client.close)
            q02_module.client.ping()
            user_id = get_sarah_user_id(mysql_connection)
            cache_key = f"recent_views:{user_id}"

        output = []
        for name in selected:
            durations = []
            for _ in range(3):
                # Measure Q2 with a cache miss on every run; keep other keys.
                if name == "q02":
                    q02_module.client.delete(cache_key)
                rows, elapsed = execute_query(
                    name,
                    mysql_connection=mysql_connection,
                    mongo_db=mongo_db,
                    neo4j_driver=graph_driver,
                )
                durations.append(elapsed)
            median_seconds = median(durations)
            result = {
                "query": name.upper(),
                "rows": rows,
                "runs_seconds": durations,
                "median_seconds": median_seconds,
                "within_two_seconds": median_seconds <= 2,
                "execution_plans": execution_plans(
                    name, mysql_connection, mongo_db, graph_driver
                ),
            }
            if name == "q02":
                result["cache_condition"] = "miss"
            output.append(result)
            print(f"{name.upper()}: median {median_seconds:.6f} s")

        query_results = [{"query": item["query"], "rows": item["rows"]} for item in output]
        performance = [
            {key: value for key, value in item.items() if key not in ("rows", "execution_plans")}
            for item in output
        ]
        plans = [
            {"query": item["query"], "execution_plans": item["execution_plans"]}
            for item in output
        ]
        RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        RESULTS_PATH.write_text(
            json.dumps(query_results, default=str, indent=2) + "\n", encoding="utf-8"
        )
        PERFORMANCE_PATH.write_text(
            json.dumps(performance, default=str, indent=2) + "\n", encoding="utf-8"
        )
        PLANS_PATH.write_text(
            json.dumps(plans, default=str, indent=2) + "\n", encoding="utf-8"
        )
        print(f"Saved results to {RESULTS_PATH}")
        print(f"Saved performance to {PERFORMANCE_PATH}")
        print(f"Saved plans to {PLANS_PATH}")
        return output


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
