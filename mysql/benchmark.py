"""Record three-run timings and execution plans for seven MySQL queries."""

import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

import pymysql

from mysql.db import get_connection
from queries import q03, q07, q08, q09, q10, q11, q13


OUTPUT_PATH = Path(__file__).resolve().parents[1] / "reports" / "mysql_performance.json"
QUERIES = (
    ("Q3", q03.q03, q03.SQL),
    ("Q7", q07.q07, q07.SQL),
    ("Q8", q08.q08, q08.SQL),
    ("Q9", q09.q09, q09.SQL),
    ("Q10", q10.q10, q10.SQL),
    ("Q11", q11.q11, q11.SQL),
    ("Q13", q13.q13, q13.SQL),
)


def benchmark(connection) -> dict:
    """Measure complete query functions; the caller owns the connection."""
    report = {}
    for name, query, sql in QUERIES:
        durations = []
        # Include fetching rows and Python calculations in the measured time.
        for _ in range(3):
            started = perf_counter()
            query(connection)
            durations.append(perf_counter() - started)

        # Collect the plan separately so EXPLAIN does not affect the timings.
        with connection.cursor() as cursor:
            cursor.execute("EXPLAIN FORMAT=JSON " + sql)
            plan = json.loads(cursor.fetchone()["EXPLAIN"])
        report[name] = {
            "runs_seconds": durations,
            "median_seconds": median(durations),
            "execution_plan": plan,
        }
    return report


def main() -> None:
    with get_connection() as connection:
        report = benchmark(connection)

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name, result in report.items():
        print(f"{name}: median {result['median_seconds']:.6f} s")
    print(f"Saved results to {OUTPUT_PATH}")


if __name__ == "__main__":
    try:
        main()
    except (pymysql.MySQLError, OSError, ValueError, KeyError) as error:
        print(f"MySQL benchmark failed: {error}", file=sys.stderr)
        sys.exit(1)
