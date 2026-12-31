# General engine verification

**Status:** experimental development milestone; not a production release.
Native Linux x86-64, Blood 0.0.28 / LLVM 19, glibc 2.41.
Native binary SHA256: `51df8196ec471fc615f41732acdc9c1e0a03a8f2213e42d1e7feb00a654c98e9`.
WASM SHA256: `ffa5b2182d02a563772141303a44119853acefafc8b70ec3bec0136ac39eaf02`.

| Gate | Actual result |
|---|---|
| Type check and lint | Passed; zero lint findings |
| Native release unit tests | 29/29 |
| General SQL comparison to SQLite | 2,000 deterministic mixed operations; joins, grouping, signed integers, Unicode, NULL, invalid types, duplicate/NOT NULL constraints and full row sets |
| Concurrency | 80 successful disjoint-key commits across four simultaneous connections; overlapping, ABA, stale schema and keyless transactions rejected |
| General durable row check | All 100,000 rows verified after checkpoint and later redo; 1,000 random indexed reads |
| Process interruption | Six attempts, one old and five new complete states |
| Corruption/missing files | Four rejected cases (manifest, checkpoint, redo checksum and missing required redo) |
| Orphan redo | Ignored and replaced by the next published write |
| Real driver | psycopg 3.3.11: TLS verify-full, incorrect-password rejection, binary/text parameters, repeated prepared SELECT, concurrent transactions, rollback, NULL |
| Legacy engine | SQL CLI and constrained-memory recovery passed; 6,000 mixed statements, 40 competing writers, 12 process exits, 12 in-flight interruptions, CSV and SQLite migration passed |
| Legacy bulk | 1,000,000 reopened rows independently checked, 5,000 point reads |
| WASM | Existing fixed-schema WASM built and Node smoke test passed |

## General-mode measured workload

100,000 keyed integer pairs, one transaction with 500 rows per INSERT, followed
by checkpoint, single-row durable UPDATE, reopen and exact verification.
These are a single observed run with other tests running concurrently, not
controlled cross-engine benchmarks.

| Measurement | Result |
|---|---:|
| Load and commit | 0.478 s |
| Exact row verification after reopen | 2.371 s |
| 1,000 random reads | 0.118 s |
| Single-row durable update | 5.886 ms |
| Incremental redo segment | 68 bytes |
| Existing checkpoint (unchanged by update) | 5,033,557 bytes |
| Published manifest | 24 bytes |

The redo size excludes filesystem overhead, the manifest and retained history.
No statement about performance superiority over SQLite/PostgreSQL is supported
by this workload. The prior fixed-schema benchmarks are separate.

Raw test output: [general JSON](../benchmarks/development/general/general.json),
[legacy regression](../benchmarks/development/general/legacy-regression.txt),
[gateway test](../benchmarks/development/general/gateway.txt).

The suite has not established broad SQL conformance, hardware power-loss
survival, serializable isolation, cross-platform compatibility, security,
high availability or production scale. GitHub Actions has been updated but
not run remotely for this branch. See [general documentation](GENERAL.md) for
the implementation scope and reproduction commands.
