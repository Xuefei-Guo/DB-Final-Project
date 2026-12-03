"""Reset the configured project databases and load one generated batch.

Run from the project root: python -m load
"""

import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"


def load_databases(data_dir=DATA_DIR):
    """Check the incoming batch and connections, then unconditionally reset targets."""
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env", override=False, interpolate=False)
    from generator.generate import validate_dataset
    from mongo.load import load_data as load_mongo
    from mysql.load import load_data as load_mysql
    from neo4j_store.interfaces import get_database_name, get_driver, sync_purchase_graph
    from pymongo import MongoClient
    from redis_store.interfaces import client as redis_client
    from redis_store.load import load_sessions
    import pymysql

    data_dir = Path(data_dir)
    manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    mongo_client = MongoClient(
        os.getenv("MONGO_URI", "mongodb://localhost:27017"), serverSelectionTimeoutMS=5000,
    )
    driver = None
    try:
        mongo_db = mongo_client[os.getenv("MONGO_DATABASE", "shop_catalog")]
        if not os.environ.get("MYSQL_DATABASE", "").strip():
            raise ValueError("MYSQL_DATABASE must be set in .env.")
        # Check the server, not an old database or table: first-time loads are valid.
        with pymysql.connect(
            host=os.environ["MYSQL_HOST"], port=int(os.environ["MYSQL_PORT"]),
            user=os.environ["MYSQL_USER"], password=os.environ["MYSQL_PASSWORD"],
            charset="utf8mb4", connect_timeout=5,
        ) as server:
            with server.cursor() as cursor:
                cursor.execute("SELECT 1")
        mongo_db.command("ping")
        redis_client.ping()
        driver = get_driver()
        driver.verify_connectivity()
        with driver.session(database=get_database_name()) as session:
            session.run("RETURN 1").consume()
        print("Checking the incoming data batch...", flush=True)
        validate_dataset(data_dir, manifest)

        # No old-data existence checks: reset directly after validating the inputs.
        print("Recreating MySQL and loading CSV files...", flush=True)
        mysql_counts = load_mysql(data_dir / "mysql")
        print("Recreating MongoDB and loading JSONL files...", flush=True)
        mongo_counts = load_mongo(mongo_db, data_dir / "mongo")
        print("Clearing and rebuilding the Neo4j graph...", flush=True)
        with driver.session(database=get_database_name()) as session:
            session.run("MATCH (n) DETACH DELETE n").consume()
        graph_counts = sync_purchase_graph()
        print("Clearing Redis and creating sessions...", flush=True)
        redis_client.flushdb()
        with redirect_stdout(None):
            sessions = load_sessions(data_dir / "redis" / "sessions.jsonl")
        return {"mysql": mysql_counts, "mongo": mongo_counts,
                "neo4j": graph_counts, "redis_sessions": len(sessions)}
    finally:
        mongo_client.close()
        if driver is not None:
            driver.close()
        redis_client.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR, help="Directory containing one complete batch.")
    args = parser.parse_args()
    try:
        result = load_databases(args.data_dir)
    except Exception as error:
        print(f"Database reload failed: {error}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result, indent=2))
    print("All four databases have been reloaded.")
