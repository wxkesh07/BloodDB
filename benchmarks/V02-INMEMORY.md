# Benchmark results

100,000 rows, 1,000 point lookups, category threshold 50, 5 recorded trials, and 1 warmup trial(s) per engine.

All times are median milliseconds. Every recorded result matched the expected row count and checksums.

| Engine | Insert (ms) | Point lookups (ms) | Batched lookup (ms) | Filtered sum (ms) |
|---|---:|---:|---:|---:|
| BloodDB | 8.250 | 0.056 | — | 0.138 |
| SQLite | 24.506 | 2.121 | 0.598 | 3.560 |
| DuckDB | 40.255 | 393.082 | 2.225 | 0.879 |

## Conditions

- In-memory, fixed-schema workload. The SQL engines use a primary-key index and explicit insert transactions.
- Input generation and process startup are outside the timers. The SQL engines insert from a staged relation.
- BloodDB uses its native engine API. The SQL engines use the Python SQL APIs. Their point lookup times include one API call and SQL execution per key.
- The batched lookup column for the SQL engines uses one set-oriented query and preloaded keys. It provides an additional comparison with lower client overhead.
- The filtered sum is a single query. The reported times do not include result formatting.
- The BloodDB benchmark uses memory-resident operations without durable transactions. These figures do not establish overall database performance or ACID equivalence.
- DuckDB uses one execution thread. Trials use fresh databases and rotate engine order.

## Environment

- Platform: Linux-6.18.58.1-microsoft-standard-WSL2-x86_64-with-glibc2.43
- CPU: 13th Gen Intel(R) Core(TM) i5-13450HX (16 logical CPUs)
- Python: 3.14.4
- Blood compiler pin: 0.0.28
- SQLite: 3.46.1
- DuckDB: 2.0.1
- Measured at: 2026-12-30T16:08:16.387680+00:00
- BloodDB binary SHA-256: `79f8da0df49cf6fd0e25e8b148fc9d8f5ab00e241e83f93eca84b4c21a71dc0b`
- Blood source SHA-256: `12e2754d9312f01719646753eb6265884d6ed155c8f244a6860b5a51e3563fea`
- Git commit at run time: `c30bdff53868f0727c47de6b6e11032aeb90ea74`
- Uncommitted engine or harness changes at run time: no recorded changes

See `v02-inmemory.json` for individual trials, configuration, and result checksums.
