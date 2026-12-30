# Benchmark results

1,000,000 rows, 5,000 point lookups, category threshold 50, 5 recorded trials, and 1 warmup trial(s) per engine.

All times are median milliseconds. Every recorded result matched the expected row count and checksums.

| Engine | Insert (ms) | Point lookups (ms) | Batched lookup (ms) | Filtered sum (ms) |
|---|---:|---:|---:|---:|
| BloodDB | 72.868 | 0.401 | — | 1.106 |
| SQLite | 345.156 | 12.585 | 5.272 | 45.950 |
| DuckDB | 457.084 | 2,332.874 | 9.092 | 4.156 |

## Conditions

- In-memory, fixed-schema workload. The SQL engines use a primary-key index and explicit insert transactions.
- Input generation and process startup are outside the timers. The SQL engines insert from a staged relation.
- BloodDB uses its native engine API. The SQL engines use the Python SQL APIs. Their point lookup times include one API call and SQL execution per key.
- The batched lookup column for the SQL engines uses one set-oriented query and preloaded keys. It provides an additional comparison with lower client overhead.
- The filtered sum is a single query. The reported times do not include result formatting.
- The prototype has no durable transactions, so these figures measure memory-resident operations only. They do not establish overall database performance or ACID equivalence.
- DuckDB uses one execution thread. Trials use fresh databases and rotate engine order.

## Environment

- Platform: Linux-6.18.58.1-microsoft-standard-WSL2-x86_64-with-glibc2.43
- CPU: 13th Gen Intel(R) Core(TM) i5-13450HX (16 logical CPUs)
- Python: 3.14.4
- Blood compiler pin: 0.0.28
- SQLite: 3.46.1
- DuckDB: 2.0.1
- Measured at: 2026-12-30T15:04:14.620477+00:00
- BloodDB binary SHA-256: `e0a94d9e19ccb68524d9978857b6ba6bff90575857b38b5656ddc9141ffb57bf`
- Blood source SHA-256: `0cf16d8c58143e7685115453081faf1ea1371ad6186f495a64da9ee19e06786b`
- Git commit at run time: `662cf60b0e909d6e17b55f969f4eb8bb82eebd9a`
- Uncommitted engine or harness changes at run time: no recorded changes

See `results-1m.json` for individual trials, configuration, and result checksums.
