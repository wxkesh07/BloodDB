# CRUD and stress development verification

Historical fixed-schema results. See [new general-engine verification](GENERAL-VERIFICATION.md) for the subsequent WAL, general SQL and gateway work.

**Status:** tested development branch, not a complete 0.3 milestone or production release.

Base: main `f71064ea9380f806f2a8051ca394625c7bea606f` (BloodDB 0.2.0).
Verification host: Linux x86_64, AMD EPYC 9V74, 9 exposed logical CPUs.
Toolchain: Blood 0.0.28 (release archive SHA-256 matched the existing CI pin), Clang/LLD 19.1.7.
Native executable SHA-256: `ca63b12e91ebbfef853d5cb833cc02301db916edd8b369181cd13b8ac0fd0ca0`.
Benchmark source SHA-256: `c095c132f947dc0fe81eedc0905ae1bcd7f7e60dfe8618440a2da9557532c68e`.
The executable was built from working-tree changes on top of the base commit, not from the unmodified base.

## Verification conducted

| Gate | Outcome |
|---|---|
| Blood type check and lint | Passed; zero lint findings |
| Native release tests | 25/25 passed |
| SQL CLI integration | Passed |
| Memory-limited writer | Passed; original committed snapshot unchanged |
| WASM release build and Node smoke test | Passed; 37,045 bytes |
| Differential in-memory and persistent SQL | 50,000 statements (25,000 each) compared against SQLite; 1,000 transaction boundaries, 271 rollbacks, 4,056 duplicate rejections; tentative and committed row sets checked |
| Competing writers | 50 races × 8 processes; exactly 50 commits and 350 expected stale-writer conflicts |
| Forced process exits | 60 exits, including 30 acknowledged commits; correct state after reopen |
| Interruptions during submitted COMMIT | 40 attempts; 31 old snapshots, 9 new snapshots; every reopened count and sum matched a fully published state |
| CSV migration | Full uint64 round-trip and two failed-import atomicity checks passed |
| Second independent seed (2718) | 10,000 additional differential statements, 200 transactions, 45 rollbacks, 652 duplicate rejections, 40 competing-writer attempts, 12 process exits, 12 commit interruptions and stale destructive-writer rollback passed |
| SQLite migration | Read-only source import integration passed (source file unchanged) |
| Persistent 1M-row bulk test | 1,000,000 reopened rows independently verified, 5,000 point lookups, aggregate checked |
| Persistent 10M-row maximum-capacity test | 10,000,000 reopened rows independently verified, 10,000 point lookups, aggregate checked; 240,000,036 byte snapshot |
| Native 10M-row benchmark | 10,000,000 rows; 100,000 point lookups; independent Python expected count and checksums matched |

Machine-readable evidence: [mixed stress](../benchmarks/development/stress.json), [second-seed stress](../benchmarks/development/stress-second-seed.json), [1M bulk](../benchmarks/development/bulk-1m.json), [persistent 10M](../benchmarks/development/bulk-10m.json), [native 10M](../benchmarks/development/native-10m.json), [SQL benchmark](../benchmarks/development/SQL-100K.md) and [raw report](../benchmarks/development/sql-100k.json).

The one-million-row test stored a 24,000,036 byte snapshot. The 10-million-row test reached the existing maximum supported database size: loading and committing took 24.288 seconds, reopening/count took 4.823 seconds, 10,000 point lookups took 0.827 seconds and verifying all stored rows took 14.116 seconds. Both tests checked every reopened key/amount/category triple and uniqueness rather than relying on aggregate equality alone. These execution times include client and validation overhead where relevant, not isolated kernel performance.

## Comparative benchmark on this host

100,000 shuffled rows, 1,000 point reads, 1,000 rows per INSERT, three recorded trials plus one warmup, persistent SQL over a common line protocol. Median milliseconds:

| Operation | BloodDB | SQLite 3.55.0 | DuckDB 2.0.1 |
|---|---:|---:|---:|
| Load transaction | 75.415 | 410.193 | 3,964.333 |
| Point SQL | 71.048 | 94.053 | 567.515 |
| Filtered SUM | 0.641 | 6.649 | 1.044 |
| Single-row COMMIT | 14.809 | 0.097 | 0.424 |
| Reopen and count | 47.540 | 119.231 | 188.416 |

The database worker interfaces and durability configurations differ. This benchmark does not demonstrate general superiority or feature parity. Full snapshot rewriting makes BloodDB's single-row commit significantly slower; the next storage milestone is WAL and incremental paged commits. The development branch's lazy rollback copy adds O(n) time/memory for the first destructive mutation in a transaction.

## Reproduce

```sh
blood check
blood lint
blood test --release
mkdir -p build
blood build --release -o build/blooddb
python tests/sql_cli.py build/blooddb
python tests/memory_pressure.py build/blooddb
python tests/stress.py build/blooddb --transactions 500 --operations 50 --writers 8 --races 50 --crashes 60
python tests/bulk_stress.py build/blooddb --rows 1000000 --batch 20000 --lookups 5000
# Maximum-capacity test requires substantial RAM, disk and execution time.
python tests/bulk_stress.py build/blooddb --rows 10000000 --batch 100000 --lookups 10000
python -m pip install -r benchmarks/requirements.txt
python benchmarks/sql_benchmark.py --blooddb build/blooddb --rows 100000 --lookups 1000 --repeat 3 --warmup 1 --order shuffled
blood build --release --target wasm32-unknown-unknown --emit cdylib -o web/blooddb.wasm
node web/smoke.mjs
```

## Outstanding release requirements

- General schema/catalog/type support, arbitrary SQL, NULL values, joins, planner and secondary indexes.
- Page storage, incremental WAL, checkpoint/recovery format and file version migration.
- MVCC or other production concurrency control, multiple concurrent writers and retry semantics. Current stale writers are rejected, not transparently merged.
- PostgreSQL wire protocol, standard language driver compatibility, network authentication, permissions, TLS, backup/restore and observability.
- Real power-loss or hardware fault tests, fuzzing and sanitizers, production workload pilots, independent security review and cross-platform release validation.
- Interactive browser recovery test and native Windows build were not rerun in this Linux verification.

No deployment against a live customer database is implied. The test files were disposable and all migrated source data were synthetic.
