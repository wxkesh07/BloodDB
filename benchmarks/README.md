# BloodDB benchmarks

The harness compares an experimental BloodDB engine with SQLite and DuckDB. It verifies the result of every operation before it records timings.

## Run

Install Python 3.11 or newer. Build BloodDB in release mode first.

```sh
python -m pip install -r benchmarks/requirements.txt
mkdir -p build
blood build --release -o build/blooddb
python benchmarks/benchmark.py --blooddb build/blooddb --json-output benchmarks/results.json --markdown-output benchmarks/RESULTS.md
```

Use the compiled executable path for your platform. On Windows, specify the `.exe` file. Use `--help` to see dataset and trial settings.

## Workloads

Each engine receives rows with sequential integer IDs, deterministic amounts, and 100 categories. The harness compares these operations:

- Insert all rows into an empty table with a primary key.
- Retrieve the amount for each deterministic lookup key. Sum the retrieved amounts to verify the result.
- Scan rows with categories at or above a threshold. Verify the sum of their amounts.
- For SQLite and DuckDB, execute an additional batch lookup query over preloaded keys.

The default dataset contains 100,000 rows. The point lookup workload contains 1,000 requests. The benchmark uses one warmup and takes the median of five recorded trials per engine.

## Scope

The database contents stay in memory. The SQL engines insert within an explicit transaction and execute SQL through Python. BloodDB calls its native engine API. The timed sections exclude input data generation and process startup. Set-oriented lookup queries show the SQL engines with one client call instead of one call per key.

The results are useful for tracking this fixed schema and these operations. A direct comparison of general SQL execution or durable transactions requires equivalent BloodDB features.
