<p align="center">
  <img src="assets/mascot.png" width="180" alt="BloodDB mascot">
</p>

<h1 align="center">BloodDB</h1>
<p align="center">An embedded database engine written in Blood.</p>

[![BloodDB verification](https://github.com/wxkesh07/BloodDB/actions/workflows/ci.yml/badge.svg)](https://github.com/wxkesh07/BloodDB/actions/workflows/ci.yml)

BloodDB aims to become a competitive database for native applications and browsers. Its engine uses the Blood programming language. The project measures performance against SQLite, DuckDB, PostgreSQL and MariaDB with repeatable workloads and checks the results for correctness.

## Latest development verification — 31 Dec 2026

> Experimental general SQL development build, **not v0.2.0 release results**.
> Local Linux x86-64 test evidence; not an assertion that GitHub CI has passed or
> that BloodDB is production-ready.

| Verification | Observed result |
|---|---|
| Native release tests | **39/39 passed**; zero lint findings |
| General SQL capacity | **10,000,000 rows** loaded, checkpointed, reopened and verified exactly; next row rejected |
| Concurrent clients | **256 configured clients**, five writes each, exact reopened rows, overload and duplicate-key rejection |
| Recovery and compatibility | WAL/checkpoint recovery, previous-format upgrade, SQLite differential, gateway TLS/rollback, WASM smoke passed |

### Five-engine relational benchmark

100,000 input rows, 1,000 point reads, 25 single-update commits, three trials per
engine. Median milliseconds; lower is better. Every engine passed exact result
verification (99,900 retained rows per trial).

| Engine | Bulk load | 1,000 point reads | Filtered SUM | Join + group | Commit p50 |
|---|---:|---:|---:|---:|---:|
| BloodDB | 296.696 | 170.492 | 3.406 | 18.029 | 0.185 |
| SQLite | 698.390 | 175.563 | 8.677 | 36.485 | 0.076 |
| DuckDB | 4,227.629 | 1,166.492 | 6.705 | 9.156 | 0.905 |
| PostgreSQL | 1,489.083 | 813.876 | 11.322 | 29.762 | 1.358 |
| MariaDB | 1,380.161 | 607.422 | 15.430 | 83.516 | 1.165 |

BloodDB had the lowest observed median bulk-load, point-read and filtered-SUM
latencies in this specific workload. DuckDB led join/group and SQLite led
single-update commit p50. BloodDB uses the native line-JSON CLI, SQLite/DuckDB
use embedded adapters, and PostgreSQL/MariaDB use local TCP. Results include
client overhead and are not universal speed rankings.

### Paired query optimisation (100,000-row fixture)

| Query | Before | After | Observed speedup |
|---|---:|---:|---:|
| COUNT(*) | 1.150 ms | 0.344 ms | 3.3× |
| Filtered LIMIT/OFFSET | 34.266 ms | 0.346 ms | 99.0× |
| Indexed JOIN | 21.633 ms | 1.209 ms | 17.9× |

### Capacity and limitations

- 10M-row load/commit: 35.79 s; checkpoint: 1.13 s;
  exact reopened verification: 15.18 s; peak child RSS ≈ 2.20 GiB.
- 256-client p99: 7.33 s; high-concurrency latency remains a bottleneck.
- General SQL is still memory-resident; disk-backed page cache, full cost-based optimizer,
  hardware SIMD, shared native MVCC and production power-loss/soak testing remain unfinished.

**Evidence:** [technical report](docs/PRODUCTION-FOUNDATION.md) ·
[raw five-engine trials](benchmarks/development/optimisation/production-five-engine-100k.json) ·
[capacity test](benchmarks/development/optimisation/production-capacity-10m.json) ·
[256-client stress results](benchmarks/development/optimisation/production-scale-256.json) ·
[paired query trials](benchmarks/development/optimisation/production-query-paired.json) ·
[verification gates](benchmarks/development/optimisation/production-gates.txt).

## Project goals

- Build the storage and query engine in Blood.
- Support fast point lookups and analytical scans.
- Compile the core engine for WebAssembly and native targets.
- Publish measured results, the workloads and the software versions.

## Releases

BloodDB v0.1.0 introduced an in-memory columnar engine. It stores integer amounts and categories in separate contiguous columns. A hash index maps each unique integer ID to its row position.

Version 0.2.0 adds SQL execution and persistent transactions. General schemas and wider SQL compatibility remain future milestones.

See the [SQL reference](docs/SQL.md) and [product roadmap](docs/ROADMAP.md).

## Build

Install [Blood 0.0.28](https://github.com/anomalyco/blood/releases/tag/v0.0.28), Clang and LLD. On Windows, use WSL for the Linux build or follow the Blood Windows toolchain instructions.

```sh
blood check
blood test
mkdir -p build
blood build --release -o build/blooddb
./build/blooddb benchmark 100000 1000 50
```

The last command emits verified operation counts and timing fields as JSON.

## SQL quick start

```sh
./build/blooddb sql events.bdb <<'SQL'
CREATE TABLE events (id INTEGER PRIMARY KEY, amount BIGINT NOT NULL, category BIGINT NOT NULL);
BEGIN;
INSERT INTO events VALUES (1, 40, 2), (2, 60, 8);
COMMIT;
SELECT SUM(amount) FROM events WHERE category >= 5;
SQL
```

Queries return JSON results. Changes outside explicit transactions commit automatically. The `:memory:` path starts an in-memory database session.

Run the CLI integration tests with `python tests/sql_cli.py build/blooddb`.

On Linux, run `python tests/memory_pressure.py build/blooddb` to verify that an allocation failure during a transaction preserves the previously committed file.

For the browser recovery test, install Playwright with `npm install --no-save --package-lock=false playwright@1.66.1`, run `npx playwright install chromium`, build the WASM module and run `node tests/browser.cjs`.

## Development: CRUD, migration and stress verification

The development branch extends v0.2 with primary-key UPDATE/DELETE, transactional rollback of destructive changes, bounded SELECT scans, a synchronous Python client and CSV/read-only SQLite migration for the supported three-column schema.

```sh
python tests/stress.py build/blooddb --transactions 500 --operations 50 --writers 8 --races 50 --crashes 60
python tests/bulk_stress.py build/blooddb --rows 1000000 --lookups 5000
```

The differential suite compares results to SQLite, tests competing writers and interrupts commits using disposable databases. The bulk suite checks every reopened row. See [SQL documentation](docs/SQL.md) and [verification results](docs/VERIFICATION.md). BloodDB is still experimental; these capabilities do not provide general SQL compatibility or enterprise-ready durability.

## Development: general SQL, incremental WAL and concurrent sessions

The experimental `general` mode adds arbitrary typed tables, primary keys,
NULL, joins, grouping, checksummed incremental redo and checkpoints, and
optimistic snapshot transactions with row-level undo. Version-2 binary redo and 16 KiB checksummed checkpoint pages retain support for reading earlier general-mode files. Optional gateway group commit batches concurrent autocommit DML. A limited PostgreSQL protocol gateway
supports real psycopg clients. The original `sql` mode and file format remain
unchanged.

See the [general SQL and gateway reference](docs/GENERAL.md) for examples,
verification commands, and explicit compatibility and durability limits. See [actual general-engine test results](docs/GENERAL-VERIFICATION.md) and [optimisation review](docs/STORAGE-OPTIMISATION.md).

## Browser playground

Compile the WebAssembly module with the browser-compatible target and start a local HTTP server from the project root.

```sh
blood build --release --target wasm32-unknown-unknown --emit cdylib -o web/blooddb.wasm
node web/smoke.mjs
python -m http.server 8000
```

Open [http://localhost:8000/web/](http://localhost:8000/web/) to insert sample rows, look up records and calculate filtered sums. The browser executes the Blood engine in WebAssembly.

![BloodDB browser playground](assets/playground.png)

## Benchmarks

The [benchmark harness](benchmarks/README.md) creates equivalent data and checks result values against an independent calculation.

### SQL and persistence (v0.2.0)

100,000 rows, 1,000 SQL point reads, 1,000 rows per INSERT, and five measured trials. Times are medians in milliseconds. Each engine executes SQL against a persistent file.

| Engine | Load transaction | SQL point reads | Filtered SUM | Single-row COMMIT |
| --- | ---: | ---: | ---: | ---: |
| BloodDB | **25.941** | **63.851** | **0.168** | 3.040 |
| SQLite 3.46.1 | 92.765 | 129.765 | 3.775 | **0.176** |
| DuckDB 2.0.1 | 2340.062 | 769.268 | 1.416 | 0.645 |

BloodDB leads this workload in bulk SQL loading, point queries and filtered aggregation. Single-row commits cost more because the current storage engine rewrites the complete snapshot. The SQLite and DuckDB worker processes use their Python database APIs. BloodDB uses its native SQL CLI. These measurements include parsing and process communication.

- [10,000-row SQL report](benchmarks/SQL-RESULTS.md) and [raw trials](benchmarks/sql-results.json)
- [100,000-row SQL report](benchmarks/SQL-RESULTS-100K.md) and [raw trials](benchmarks/sql-results-100k.json)
- [100,000-row repeat with memory measurements](benchmarks/SQL-RESULTS-100K-MEMORY.md) and [raw trials](benchmarks/sql-results-100k-memory.json)
- [Shuffled-key SQL report](benchmarks/SQL-RESULTS-SHUFFLED.md) and [raw trials](benchmarks/sql-results-shuffled.json)
- [v0.2 in-memory regression report](benchmarks/V02-INMEMORY.md)

The repeat used the same binary and recorded a BloodDB load time of 45.546 ms. SQLite took 91.671 ms and DuckDB took 2432.731 ms. The 35% timing regression gate flagged load and INSERT variation between the two runs. Peak worker RSS was 11.5 MiB for BloodDB, 37.1 MiB for SQLite and 88.0 MiB for DuckDB, including runtime and adapter memory.

### One million rows (v0.1.0)

Five recorded trials on an Intel Core i5-13450HX with WSL Linux. All operation results matched the expected values. Times are medians in milliseconds.

| Engine | Insert | 5,000 point lookups | Filtered sum |
| --- | ---: | ---: | ---: |
| BloodDB | **72.868** | **0.401** | **1.106** |
| SQLite 3.46.1 | 345.156 | 12.585 | 45.950 |
| DuckDB 2.0.1 | 457.084 | 2,332.874 | 4.156 |

The SQL engines also perform batched lookups. SQLite takes 5.272 ms and DuckDB takes 9.092 ms for this test.

- [100,000-row report](benchmarks/RESULTS.md) and [raw trials](benchmarks/results.json)
- [One-million-row report](benchmarks/RESULTS-1M.md) and [raw trials](benchmarks/results-1m.json)

The v0.1 tests compare in-memory fixed-schema operations. SQLite and DuckDB execute SQL through their Python APIs. BloodDB runs its native integer interface. General SQL performance requires equivalent features and interfaces.

## License

BloodDB uses the [Apache License 2.0](LICENSE).
