# SQL and persistent storage benchmark

100,000 rows, 1,000 point reads, 1,000 rows per INSERT, category threshold 50, and shuffled key insertion order.
The harness uses 3 recorded trials and 1 warmup trial(s) per engine.
All recorded trials passed the result, transaction, rollback and reopen checks.
Every engine also passed a separate forced-process-interruption check.

All times are median milliseconds.

| Engine | Load transaction | Insert SQL | Load COMMIT | Point SQL | Filtered SUM | Single-row COMMIT | ROLLBACK | Reopen + count |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| BloodDB | 75.415 | 52.225 | 5.414 | 71.048 | 0.641 | 14.809 | 0.065 | 47.540 |
| SQLite | 410.193 | 406.744 | 10.628 | 94.053 | 6.649 | 0.097 | 0.070 | 119.231 |
| DuckDB | 3,964.333 | 3,923.398 | 29.665 | 567.515 | 1.044 | 0.424 | 0.147 | 188.416 |

## Relative performance

Values above 1.00 indicate a lower BloodDB median time. Values below 1.00 indicate a higher BloodDB median time.

| Operation | SQLite time / BloodDB time | DuckDB time / BloodDB time |
|---|---:|---:|
| Load transaction | 5.44× | 52.57× |
| Insert SQL | 7.79× | 75.12× |
| Load COMMIT | 1.96× | 5.48× |
| Point SQL | 1.32× | 7.99× |
| Filtered SUM | 10.38× | 1.63× |
| Single-row COMMIT | 0.01× | 0.03× |
| ROLLBACK | 1.07× | 2.25× |
| Reopen + count | 2.51× | 3.96× |

| Engine | Close (ms) | Files after close (KiB) | Peak worker RSS (MiB) |
|---|---:|---:|---:|
| BloodDB | 3.091 | 2,343.8 | 10.5 |
| SQLite | 32.885 | 1,460.0 | 30.1 |
| DuckDB | 115.183 | 2,060.0 | 84.2 |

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

- Platform: Linux-6.18.64-x86_64-with-glibc2.41
- CPU: AMD EPYC 9V74 80-Core Processor (9 logical CPUs)
- Python: 3.12.16
- Blood compiler: 0.0.28
- SQLite: 3.55.0
- DuckDB: 2.0.1
- Temporary database directory: `/tmp`
- Measured at (UTC): 2026-12-30T21:43:25.867620+00:00
- BloodDB binary SHA-256: `ca63b12e91ebbfef853d5cb833cc02301db916edd8b369181cd13b8ac0fd0ca0`
- Blood source SHA-256: `c095c132f947dc0fe81eedc0905ae1bcd7f7e60dfe8618440a2da9557532c68e`
- Git commit at run time: `f71064ea9380f806f2a8051ca394625c7bea606f`
- Uncommitted engine or harness changes at run time: yes

See `sql-100k.json` for all recorded trials and correctness checks.
