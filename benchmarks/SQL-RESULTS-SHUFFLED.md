# SQL and persistent storage benchmark

10,000 rows, 1,000 point reads, 1,000 rows per INSERT, category threshold 50, and shuffled key insertion order.
The harness uses 5 recorded trials and 1 warmup trial(s) per engine.
All recorded trials passed the result, transaction, rollback and reopen checks.
Every engine also passed a separate forced-process-interruption check.

All times are median milliseconds.

| Engine | Load transaction | Insert SQL | Load COMMIT | Point SQL | Filtered SUM | Single-row COMMIT | ROLLBACK | Reopen + count |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| BloodDB | 5.370 | 4.344 | 0.845 | 71.474 | 0.099 | 0.444 | 0.046 | 11.524 |
| SQLite | 17.134 | 16.281 | 0.366 | 90.518 | 0.463 | 0.148 | 0.086 | 259.718 |
| DuckDB | 213.272 | 210.410 | 2.494 | 691.955 | 0.799 | 0.499 | 0.232 | 743.818 |

## Relative performance

Values above 1.00 indicate a lower BloodDB median time. Values below 1.00 indicate a higher BloodDB median time.

| Operation | SQLite time / BloodDB time | DuckDB time / BloodDB time |
|---|---:|---:|
| Load transaction | 3.19× | 39.71× |
| Insert SQL | 3.75× | 48.43× |
| Load COMMIT | 0.43× | 2.95× |
| Point SQL | 1.27× | 9.68× |
| Filtered SUM | 4.66× | 8.04× |
| Single-row COMMIT | 0.33× | 1.12× |
| ROLLBACK | 1.90× | 5.10× |
| Reopen + count | 22.54× | 64.55× |

| Engine | Close (ms) | Files after close (KiB) | Peak worker RSS (MiB) |
|---|---:|---:|---:|
| BloodDB | 3.237 | 234.4 | 3.2 |
| SQLite | 15.673 | 148.0 | 24.2 |
| DuckDB | 31.773 | 780.0 | 80.3 |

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
- Measured at (UTC): 2026-12-30T16:14:10.284425+00:00
- BloodDB binary SHA-256: `79f8da0df49cf6fd0e25e8b148fc9d8f5ab00e241e83f93eca84b4c21a71dc0b`
- Blood source SHA-256: `12e2754d9312f01719646753eb6265884d6ed155c8f244a6860b5a51e3563fea`
- Git commit at run time: `1ed727c650dc787c9ba624eade2cdb429f1c5a70`
- Uncommitted engine or harness changes at run time: no recorded changes

See `sql-results-shuffled.json` for all recorded trials and correctness checks.
