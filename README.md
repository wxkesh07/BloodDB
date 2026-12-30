<p align="center">
  <img src="assets/mascot.png" width="180" alt="BloodDB mascot">
</p>

<h1 align="center">BloodDB</h1>
<p align="center">An embedded database engine written in Blood.</p>

BloodDB aims to become a competitive database for native applications and browsers. Its engine uses the Blood programming language. The project measures performance against SQLite and DuckDB with repeatable workloads and checks the results for correctness.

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

### One million rows

Five recorded trials on an Intel Core i5-13450HX with WSL Linux. All operation results matched the expected values. Times are medians in milliseconds.

| Engine | Insert | 5,000 point lookups | Filtered sum |
| --- | ---: | ---: | ---: |
| BloodDB | **72.868** | **0.401** | **1.106** |
| SQLite 3.46.1 | 345.156 | 12.585 | 45.950 |
| DuckDB 2.0.1 | 457.084 | 2,332.874 | 4.156 |

The SQL engines also perform batched lookups. SQLite takes 5.272 ms and DuckDB takes 9.092 ms for this test.

- [100,000-row report](benchmarks/RESULTS.md) and [raw trials](benchmarks/results.json)
- [One-million-row report](benchmarks/RESULTS-1M.md) and [raw trials](benchmarks/results-1m.json)

The current tests compare in-memory fixed-schema operations. SQLite and DuckDB execute SQL through their Python APIs. BloodDB runs its native integer interface. These benchmarks establish a baseline for this prototype. General SQL and durable transaction performance require equivalent features first.

## License

BloodDB uses the [Apache License 2.0](LICENSE).
