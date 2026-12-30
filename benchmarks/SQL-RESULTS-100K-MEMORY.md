# SQL and persistent storage benchmark

100,000 rows, 1,000 point reads, 1,000 rows per INSERT, category threshold 50, and sequential key insertion order.
The harness uses 5 recorded trials and 1 warmup trial(s) per engine.
All recorded trials passed the result, transaction, rollback and reopen checks.
Every engine also passed a separate forced-process-interruption check.

All times are median milliseconds.

| Engine | Load transaction | Insert SQL | Load COMMIT | Point SQL | Filtered SUM | Single-row COMMIT | ROLLBACK | Reopen + count |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| BloodDB | 45.546 | 42.336 | 3.444 | 56.527 | 0.152 | 2.775 | 0.045 | 20.527 |
| SQLite | 91.671 | 89.778 | 1.075 | 103.172 | 3.668 | 0.107 | 0.088 | 226.189 |
| DuckDB | 2,432.731 | 2,405.685 | 18.856 | 679.143 | 1.114 | 0.520 | 0.258 | 784.063 |

## Relative performance

Values above 1.00 indicate a lower BloodDB median time. Values below 1.00 indicate a higher BloodDB median time.

| Operation | SQLite time / BloodDB time | DuckDB time / BloodDB time |
|---|---:|---:|
| Load transaction | 2.01× | 53.41× |
| Insert SQL | 2.12× | 56.82× |
| Load COMMIT | 0.31× | 5.47× |
| Point SQL | 1.83× | 12.01× |
| Filtered SUM | 24.14× | 7.33× |
| Single-row COMMIT | 0.04× | 0.19× |
| ROLLBACK | 1.97× | 5.75× |
| Reopen + count | 11.02× | 38.20× |

| Engine | Close (ms) | Files after close (KiB) | Peak worker RSS (MiB) |
|---|---:|---:|---:|
| BloodDB | 3.295 | 2,343.8 | 11.5 |
| SQLite | 15.735 | 1,332.0 | 37.1 |
| DuckDB | 63.950 | 1,548.0 | 88.0 |

## Conditions

- All engines execute identical SQL statements against fresh file databases on the same host filesystem. The input rows and statement strings are deterministic.
- BloodDB writes a full checksummed snapshot on each write commit. It flushes the staged file, atomically replaces the database file and flushes the parent directory.
- SQLite uses the DELETE rollback journal and synchronous EXTRA. DuckDB uses its default file-backed commit behavior and one execution thread.
- The client uses one persistent child process per open database. BloodDB responds directly to SQL over standard input and output. The SQLite and DuckDB worker adapters call their Python APIs and return the same JSON response structure.
- Timed SQL operations include text parsing, execution, inter-process communication and response parsing. Input construction and initial schema creation are outside the load timing.
- A load transaction consists of BEGIN, all INSERT statements, and COMMIT. The report also gives the initial load COMMIT time and a COMMIT that adds one row to an existing database.
- Point reads use one SELECT per key. The filtered sum uses one SELECT. The harness verifies independent expected checksums.
- The rollback check inserts a row inside a transaction and confirms its absence before and after reopen. The harness also verifies the single-row commit after reopen.
- The interruption check commits one row, starts another transaction, and abruptly terminates the database process. After reopen, it verifies the first row and the absence of the uncommitted row. This check is outside the timed trials.
- Reopen timing includes a new process launch, database open and the first COUNT query. The report gives close time separately because engines can perform additional I/O at close.
- File size includes all regular files left in each database directory after clean close. The operating system page cache stays enabled.
- Peak worker RSS is the Linux VmHWM value before the first close. It includes the engine, runtime and worker adapter. This metric excludes the parent harness and reports no value on hosts that lack /proc.
- These results cover the implemented fixed-schema SQL subset and clean reopen behavior. They establish neither crash recovery under power loss nor feature parity with either SQL baseline.

## Environment

- Platform: Linux-6.18.58.1-microsoft-standard-WSL2-x86_64-with-glibc2.43
- CPU: 13th Gen Intel(R) Core(TM) i5-13450HX (16 logical CPUs)
- Python: 3.14.4
- Blood compiler: 0.0.28
- SQLite: 3.46.1
- DuckDB: 2.0.1
- Temporary database directory: `/tmp`
- Measured at (UTC): 2026-12-30T16:12:50.233908+00:00
- BloodDB binary SHA-256: `79f8da0df49cf6fd0e25e8b148fc9d8f5ab00e241e83f93eca84b4c21a71dc0b`
- Blood source SHA-256: `12e2754d9312f01719646753eb6265884d6ed155c8f244a6860b5a51e3563fea`
- Git commit at run time: `9c1ca44737c7809cc9f19efe97351d6cbd44ef39`
- Uncommitted engine or harness changes at run time: no recorded changes

See `sql-results-100k-memory.json` for all recorded trials and correctness checks.

## Regression threshold

Baseline: `sql-results-100k.json`. Limit: 35% above the matching BloodDB median.
Result: Failed: load_transaction_ns, insert_ns.
