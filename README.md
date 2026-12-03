# E-commerce Database Project

## 1. Software

- Python 3.13.7
- MySQL 9.7.2
- MongoDB 9.0.8
- Redis 8.10.3
- Neo4j 5.26.19

## 2. Setup

Run commands from the project root.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
test -e .env || cp .env.example .env
```

Edit `.env` with the database addresses, database names, and credentials listed in `.env.example`.

Start the MySQL, MongoDB, Redis, and Neo4j servers.

## 3. Data

Extract the included dataset:

```sh
tar -xzf data/dataset.tar.gz -C data
```

Or generate and automatically validate new data in `data/`:

```sh
python -m generator.generate
```

Check the data and connections, then reset the project databases and load:

```sh
python -m load
```

## 4. Queries

Run all 13 queries:

```sh
python -m queries.run_queries
```

Run an individual query:

```sh
python -m queries.run_queries --query q01
python -m queries.run_queries --query q02
python -m queries.run_queries --query q03
python -m queries.run_queries --query q04
python -m queries.run_queries --query q05
python -m queries.run_queries --query q06
python -m queries.run_queries --query q07
python -m queries.run_queries --query q08
python -m queries.run_queries --query q09
python -m queries.run_queries --query q10
python -m queries.run_queries --query q11
python -m queries.run_queries --query q12
python -m queries.run_queries --query q13
```

Each selected query runs three times and prints only its median runtime. Query results are saved to `reports/query_results.json`, timings to `reports/query_performance.json`, and execution plans to `reports/query_plans.json`. After all selected queries and plans are collected, all three files are overwritten. If query execution or plan collection fails before saving, the previous files remain. Connection setup and plan collection are excluded from query timings. Q2 clears only Sarah's recent-views cache before each run so all three runs measure a cache miss.
