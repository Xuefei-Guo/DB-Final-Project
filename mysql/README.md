# MySQL setup and query instructions

Run all commands from the project root.

Local development versions: Python 3.13.7 and MySQL 9.7.2. Python dependencies and their versions are listed in `mysql/requirements.txt`.

## 1. Install Python dependencies

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r mysql/requirements.txt
```

Use the activated environment for the remaining commands. The MySQL server must be running.

## 2. Configure the connection

Create `.env` only if it does not already exist:

```sh
test -e .env || cp .env.example .env
```

Edit `.env` and set `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, and `MYSQL_PASSWORD`. Keep `MYSQL_DATABASE=shop`, because `mysql/schema.sql` creates and selects `shop`. The account needs permission to create the database and tables, load data, and run queries. Keep local credentials out of Git.

## 3. Create the schema

```sh
python -m mysql.setup
```

This executes the SQL DDL in `mysql/schema.sql`. Existing tables are left in place; this command does not migrate an older table definition.

## 4. Import the dataset

Place the 13 CSV files from the same generated batch in `data/mysql/`, with one `<table>.csv` file for each table in `mysql/schema.sql`. Follow the format documented at the top of `mysql/load.py`:

- Use UTF-8 CSV with a header containing all ordinary columns, excluding the generated `carts.active_user_id`. Header order can vary. Empty tables still need a header-only file.
- Preserve the generated IDs as positive signed 64-bit integers (`1` to `2^63 - 1`). Money uses integer cents, quantities use integers, and booleans use `0` or `1`.
- Write UTC timestamps as `YYYY-MM-DD HH:MM:SS.ffffff`, with the last three fractional digits set to `000`.
- An empty cell means SQL NULL; non-nullable fields cannot be empty. Do not use the words `NULL` or `None` to represent missing values.

```sh
python -m mysql.load
```

The loader inserts parent tables before their children, commits all 13 files together, and prints each imported row count. An error rolls back the import. Existing rows are not overwritten; duplicate keys fail the import.

Compare the printed counts with `data/manifest.json`. Also check the derived cart counts and order/payment totals against the corresponding detail rows; the loader's format checks do not perform every cross-table consistency check.

## 5. Run MySQL queries

```sh
python -m queries.q03
python -m queries.q07
python -m queries.q08
python -m queries.q09
python -m queries.q10
python -m queries.q11
python -m queries.q13
```

These commands require no business parameters and print the full results. Q8–Q10 select the designated user whose name is `Sarah`. Q11 and Q13 use the database's current UTC time. All time calculations use UTC directly in SQL. Q10 returns the average elapsed interval in fractional 24-hour days; Q13 returns complete 24-hour days since the last purchase.

## 6. Record query performance

Before measurement, load the full shared dataset and verify at least 10,000 users, 5,000 products, and 100,000 orders. Check these counts during data loading.

```sh
python -m mysql.benchmark
```

Each of the seven MySQL query functions runs exactly three times. Timing includes SQL execution, fetching all rows, and Python result calculations. Connection setup, `EXPLAIN`, and report-file preparation are outside the timed section. Keep the dataset unchanged during measurement; Q11 and Q13 still read the current time for each run.

The script prints the median runtime and saves `reports/mysql_performance.json`. Each question has:

- `runs_seconds`: the three runtimes in seconds.
- `median_seconds`: their median.
- `execution_plan`: the separately collected `EXPLAIN FORMAT=JSON` plan for the same SQL.

Use the query commands in Section 5 to collect the query results for the report. The execution plan describes SQL work; the timings also cover Python processing.

Compare each median with the two-second target. Preserve the baseline performance file before testing an optimization, because each successful run replaces it. After a change, rerun the benchmark on the same dataset and record the runtime improvement.
