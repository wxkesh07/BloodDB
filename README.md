<p align="center">
  <img src="assets/mascot.png" width="180" alt="BloodDB mascot">
</p>

<h1 align="center">BloodDB</h1>
<p align="center">An experimental embedded database engine written in Blood.</p>

BloodDB explores fast, compact database execution for native applications and browsers. Its engine uses the Blood programming language. The project measures performance against SQLite and DuckDB with repeatable workloads and checks the results for correctness.

## Project goals

- Build the storage and query engine in Blood.
- Support fast point lookups and analytical scans.
- Compile the core engine for WebAssembly and native targets.
- Publish measured results, the workloads and the software versions.

## Development status

BloodDB v0.1.0 is an early experimental engine. It stores integer amounts and categories in separate contiguous columns. A hash index maps each unique integer ID to its row position. The engine supports inserts, point lookups, row counts and filtered sums.

SQL compatibility, general schemas, persistence, transactions and crash recovery are future milestones.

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

## Browser playground

Compile the WebAssembly module with the browser-compatible target and start a local HTTP server from the project root.

```sh
blood build --release --target wasm32-unknown-unknown --emit cdylib -o web/blooddb.wasm
node web/smoke.mjs
python -m http.server 8000
```

Open [http://localhost:8000/web/](http://localhost:8000/web/) to insert sample rows, look up records and calculate filtered sums. The browser executes the Blood engine in WebAssembly.

## Benchmarks

The [benchmark harness](benchmarks/README.md) creates equivalent data and checks result values against an independent calculation. See [measured results](benchmarks/RESULTS.md) and the [raw trials](benchmarks/results.json).

The current tests compare in-memory fixed-schema operations. SQLite and DuckDB execute SQL through their Python APIs. BloodDB runs its native integer interface. These benchmarks establish a baseline for this prototype. General SQL and durable transaction performance require equivalent features first.

## License

BloodDB uses the [Apache License 2.0](LICENSE).
