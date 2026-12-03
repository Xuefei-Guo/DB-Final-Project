"""Recreate the configured MySQL database and load the generated CSV files."""

import csv
from datetime import datetime
from pathlib import Path
import sys

import pymysql

from mysql.db import get_connection
from mysql.setup import main as setup_schema


# CSV requirements for the shared generator:
# - Write one comma-separated UTF-8 file per table to data/mysql/<table>.csv.
#   A UTF-8 BOM is accepted. Use standard CSV quoting for commas and newlines.
# - Include a header with every schema.sql column, in any order, except the
#   generated carts.active_user_id. Include a header even when a table has no rows.
# - All *_id values must be positive decimal integers up to 2^63 - 1. Include
#   the original IDs explicitly; the loader must not generate replacement IDs.
# - Write integer money amounts in cents and BOOLEAN values as 0 or 1.
# - Write UTC dates as YYYY-MM-DD HH:MM:SS.ffffff, without a timezone suffix.
#   Keep millisecond precision: the last three fractional digits must be 000.
# - An empty cell means SQL NULL, including a quoted empty string. Do not write
#   the words NULL or None. Nonempty text fields are preserved without trimming.
# - ENUM values must match schema.sql. Use simulated payment-provider tokens,
#   never full card numbers, for payments.provider_token.
# Loading drops and recreates the configured database before importing.
# A failure rolls back new rows, but cannot restore the dropped database.
# Run from the project root with: python -m mysql.load
DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "mysql"
BATCH_SIZE = 1000
DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S.%f"

# Parent tables must be loaded before tables that reference them.
TABLES = (
    "users", "categories", "shipping_options",
    "products", "product_variants", "carts", "cart_items",
    "orders", "order_items", "payments", "returns",
    "return_refunds", "return_exchanges",
)


def load_data(data_dir: Path = DATA_DIR) -> dict[str, int]:
    """Recreate the database, validate CSV rows, and import the new batch."""
    setup_schema(reset=True)
    data_dir = Path(data_dir)
    counts = {}
    with get_connection() as connection:
        try:
            with connection.cursor() as cursor:
                # Reject truncation and out-of-range values instead of silently changing them.
                cursor.execute("SET SESSION sql_mode = CONCAT_WS(',', @@SESSION.sql_mode, 'STRICT_TRANS_TABLES')")
                for table in TABLES:
                    cursor.execute(f"SHOW COLUMNS FROM `{table}`")
                    fields = {
                        column["Field"]: column for column in cursor.fetchall()
                        if not column["Extra"].startswith(("VIRTUAL GENERATED", "STORED GENERATED"))
                    }
                    expected_columns = list(fields)
                    path = data_dir / f"{table}.csv"
                    with path.open(encoding="utf-8-sig", newline="") as file:
                        reader = csv.reader(file, strict=True)
                        header = next(reader, None)
                        if header is None or len(header) != len(expected_columns) or set(header) != set(expected_columns):
                            raise ValueError(f"{path.name}: header must contain {expected_columns} exactly once.")
                        # Identifiers come from the fixed table list and validated header.
                        columns = ", ".join(f"`{name}`" for name in header)
                        placeholders = ", ".join(["%s"] * len(header))
                        sql = f"INSERT INTO `{table}` ({columns}) VALUES ({placeholders})"
                        batch = []
                        count = 0
                        for row in reader:
                            if len(row) != len(header):
                                raise ValueError(f"{path.name}:{reader.line_num}: incorrect number of columns.")
                            values = [None if value == "" else value for value in row]
                            # Validate formats that MySQL might otherwise normalize automatically.
                            for index, name in enumerate(header):
                                field = fields[name]
                                value = values[index]
                                column_type = field["Type"]
                                try:
                                    if value is None:
                                        if field["Null"] == "NO":
                                            raise ValueError("must not be empty")
                                        continue
                                    if column_type.startswith(("tinyint", "smallint", "mediumint", "int", "bigint")):
                                        # All integer columns in this schema are nonnegative.
                                        if not value.isascii() or not value.isdecimal():
                                            raise ValueError("must be a nonnegative integer")
                                        value = int(value)
                                        if name.endswith("_id") and not 1 <= value <= 2**63 - 1:
                                            raise ValueError("must be a positive ID up to 2^63 - 1")
                                    elif column_type.startswith("datetime"):
                                        timestamp = datetime.strptime(value, DATETIME_FORMAT)
                                        if timestamp.strftime(DATETIME_FORMAT) != value or timestamp.microsecond % 1000:
                                            raise ValueError("must use YYYY-MM-DD HH:MM:SS.ffffff with millisecond precision")
                                        value = timestamp
                                    elif column_type.startswith("enum("):
                                        if value not in column_type.split("'")[1::2]:
                                            raise ValueError(f"must match {column_type} exactly")
                                except ValueError as error:
                                    raise ValueError(f"{path.name}:{reader.line_num}: {name} {error}.") from None
                                values[index] = value
                            batch.append(tuple(values))
                            if len(batch) == BATCH_SIZE:
                                cursor.executemany(sql, batch)
                                count += len(batch)
                                batch.clear()
                        if batch:
                            cursor.executemany(sql, batch)
                            count += len(batch)
                        counts[table] = count
            connection.commit()
            return counts
        except Exception:
            connection.rollback()
            raise


if __name__ == "__main__":
    try:
        for table, count in load_data().items():
            print(f"{table}: {count} rows imported")
    except (pymysql.MySQLError, OSError, ValueError, KeyError, csv.Error, StopIteration) as error:
        print(f"Data import failed: {error}", file=sys.stderr)
        sys.exit(1)
