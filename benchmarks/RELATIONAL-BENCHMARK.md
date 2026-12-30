# General-purpose relational comparison

This suite benchmarks the **new general-mode BloodDB engine**, not the legacy
fixed-schema column engine. It measures five actual running database engines on
the same host, with one sequential client, common SQL strings and deterministic
shuffled data. SQLite and DuckDB are embedded; PostgreSQL and MariaDB run on
loopback TCP. Their protocol costs and adapter overhead are included, so it is
not a pure engine-kernel benchmark. MariaDB is a member of the MySQL family, not
Oracle MySQL itself.

## Reproduce

Use a disposable local instance for each server engine. PostgreSQL needs fsync
and full_page_writes enabled; the harness sets synchronous_commit to on.
MariaDB requires InnoDB and innodb_flush_log_at_trx_commit=1. The harness creates
and removes UUID-named temporary schemas/databases. Never run against a
production instance. For embedded engines it creates temporary file databases.

```sh
blood build --release -o build/blooddb
python -m pip install duckdb==2.0.1 'psycopg[binary]==3.3.11' pymysql==1.2.4
export BLOODDB_BENCH_PG_DSN='host=127.0.0.1 port=55439 dbname=postgres user=benchmark'
export BLOODDB_BENCH_MYSQL_PORT=55440
export BLOODDB_BENCH_MYSQL_USER=benchmark
# Set BLOODDB_BENCH_MYSQL_PASSWORD if necessary.
python benchmarks/relational_benchmark.py --engines BloodDB SQLite DuckDB PostgreSQL MariaDB \
  --rows 100000 --lookups 1000 --commits 25 --batch 500 --repeat 3 \
  --output relational-comparison.json
```

Omit server engines from `--engines` to run the embedded-only comparison.

## Method

- 100 category rows and 100,000 events; shuffled primary keys and deterministic
  integer values. Every engine sees the same data and SQL for each seed.
- 500 rows per INSERT, one explicit durable load commit.
- 1,000 random indexed reads, filtered SUM, and two-table INNER JOIN + GROUP BY.
- 25 independent autocommit UPDATEs; median and maximum latencies.
- Transaction with 100 updates and a 100-row DELETE, followed by one commit.
- UPDATE and rollback; verify the original value.
- Close client and reconnect to persistent data, count rows and independently
  validate every remaining key and its two values (99,900 rows per trial).
- Three measured trials with rotating engine order, no discarded measurements.
  The 1,000-row smoke trial is separate; it is not a 100k warmup.
- SQLite WAL/FULL; native BloodDB durable segmented redo; DuckDB persistent with
  one thread; PostgreSQL synchronous_commit/fsync/full_page_writes on; MariaDB
  InnoDB flush at each commit. Durability semantics are not identical. No cold
  server restart, replication, concurrency, power-loss or production load is
  measured by this benchmark. BloodDB retains redo across reconnects; a manual
  checkpoint is not performed in any trial.

All correctness checks must complete before a trial is recorded. Results include
SQL parsing, Python/JSON and IPC/TCP overhead, query and result validation;
they do not establish broad SQL compatibility or production readiness.

## Actual results

Linux x86-64; AMD EPYC 9V74, 9 visible logical CPUs. BloodDB engine commit `3225729`. SQLite 3.55.0, DuckDB 2.0.1, PostgreSQL 16.2, MariaDB 11.8.9. PostgreSQL and MariaDB ran as actual local server processes. All 15 measured trials passed, checking 1,498,500 reopened rows (299,700 per engine). Five small smoke trials also passed (4,500 reopened rows total).

Times are milliseconds; median of three measured trials. Lower is better. Bold denotes the lowest median for that operation.

| Operation | BloodDB | SQLite | DuckDB | PostgreSQL | MariaDB |
|---|---:|---:|---:|---:|---:|
| Load and commit 100k rows | **614.125** | 694.762 | 4505.093 | 1570.558 | 1562.635 |
| 1,000 indexed point reads | 150.686 | **115.040** | 997.888 | 617.709 | 676.460 |
| Filtered SUM | 13.071 | 6.608 | **2.386** | 10.400 | 21.595 |
| JOIN + GROUP BY | 103.278 | 61.095 | **13.994** | 38.618 | 168.226 |
| Single UPDATE autocommit (median) | 4.329 | **0.136** | 0.558 | 1.510 | 1.604 |
| 100 UPDATEs + 100-row DELETE + COMMIT | 504.139 | **10.439** | 74.741 | 48.678 | 69.937 |
| ROLLBACK | 9.725 | **0.041** | 0.203 | 0.319 | 0.264 |
| Reconnect + count | 419.314 | **119.939** | 230.585 | 296.662 | 189.847 |
| Exact 99,900-row validation | 663.607 | **382.004** | 758.007 | 652.930 | 1025.122 |

### Interpretation

- BloodDB had the fastest bulk load in this specific multi-row INSERT workload. PostgreSQL and MariaDB support other bulk loaders which were not tested.
- BloodDB point reads beat PostgreSQL, MariaDB and DuckDB, but SQLite finished fastest. IPC and TCP overhead are part of these results.
- DuckDB won SUM and JOIN + GROUP BY. BloodDB currently clones matching rows and materializes groups; vectorized, streaming aggregates are a priority.
- SQLite won durable autocommit UPDATE, mixed mutation, rollback, reconnect and exact validation. BloodDB UPDATE currently scans all rows even for equality on a primary key. Direct index-based mutation, avoiding whole-catalog transaction copies, and checkpoint/prune strategies are key improvements.
- This is one workload and one host; three trials showed variability. Do not extrapolate to all queries, parallel workloads, full compatibility or production readiness.

Raw results: [100k trials](development/comparison/relational-100k.json), [1k smoke](development/comparison/relational-smoke.json).
