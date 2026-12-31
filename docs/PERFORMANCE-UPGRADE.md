# Performance upgrade — 2026-12-31

Scope: staged changes on `work/blooddb-storage-optimisation`, starting at
`e9737b1`; local build SHA-256 `8d02e6b00b313fcdbcdde84dfc6f135e34b2680a5ee0625a39b1124687a449b3`.
All timing observations are from a shared Linux x86-64 environment, not a
production SLA. Raw data is under `benchmarks/development/optimisation/`.

## Engine changes and paired evidence

| Change | Before | After | Median latency reduction |
|---|---:|---:|---:|
| WAL single-buffer, 100k load, five pairs | 289.543 ms | 223.320 ms | 22.9% |
| Streaming filtered SUM, 100k, three pairs | 13.434 ms | 5.923 ms | 55.9% |
| Streaming join/group, 100k, three pairs | 66.959 ms | 19.701 ms | 70.6% |
| Typed SUM batch, 31 paired samples | 4.385 ms | 3.921 ms | 10.6% |
| Typed SUM batch, 51-sample retest | 4.575 ms | 3.241 ms | 29.2% |

Each comparison is to the immediately preceding phase, not a common baseline.
WAL encoding allocation regression test: four allocations before, at most one
after. Frame/decoder/manifest publication rules unchanged, no fsync relaxation.
Streaming aggregation maintains per-group state rather than materialized matched
rows; allocation test previously 553 allocations, now below 128. SUM retains
ordered checked addition including NULL and signed overflow handling. The
64-value typed path uses scalar reduction; hardware SIMD is not implemented.
A/A controls and the raw A/B trials are in `wal-single-buffer-write.json`,
`streaming-aggregate-paired.json`, and `integer-batch-{control,paired,retest}.json`.
Single-update WAL median p99 53.700 -> 40.307 ms, pooled maximum 91.928 ->
143.483 ms: tail improvement is **not** established at the maximum.

## Capacity, correctness, and concurrency

- Native release tests: 35/35. General CLI, SQLite aggregate fixtures, old
  executable storage upgrade, gateway, grouped commits, memory pressure,
  legacy regression, WASM build/smoke and typecheck passed. Final lint clean.
- Stress: 6,000 differential statements each in memory and persistent mode;
  12 writer races, 12 process interruptions and 12 in-flight commit attempts;
  explicit stale-transaction and atomic CSV checks passed.
- General SQL: 1,000,000 exact reopened rows, 3.173 s load, 0.283 s checkpoint,
  2.728 s exact verification. Insertion of row 1,000,001 correctly rejected.
  At the time of this baseline, the general-mode table cap was 1M and checkpoint cap 256 MiB. This baseline did not attempt a limit increase; see the later production foundation report for updated limits.
- Legacy engine: 10,000,000 exact verified rows, 27.195 s load/commit,
  11.702 s full verification and 10,000 point lookups. This is **not** a claim
  of 10M general relational SQL rows.

| Clients (explicit test setting) | Writes/s incl. connect | p99 commit ms | Exact reopened rows |
|---:|---:|---:|---:|
| 8 | 105 | 226.4 | 161 |
| 16 | 183 | 234.5 | 321 |
| 32 | 246 | 323.9 | 641 |
| 64 | 156 | 945.8 | 1281 |

Across trials, 2,400 distinct-key writes and four race winners reopened
exactly; 116 conflicting attempts rejected, mixed read/rollback verified for
120 clients, excess client rejected in each trial. Default gateway cap remains
32. At 64 clients, tail latency and throughput degradation remain a bottleneck.
See `final-upgrade-{concurrency,stress,general-million,legacy-10m}.json`.

## Independent source review

Fresh reviewer assessed the changes through `ff01d58`; no blocking engine
correctness defect identified. Three medium verification gaps were resolved:
benchmark execution under Python optimization and NULL results on small tables;
exact non-NULL batch boundaries and grouped SUM overflow; bounded overload
rejection and timeouts. Final tests cover these concerns. EGM integration
preflight was unavailable, so this was a Superpowers-driven independent code
review, not a completed EGM review. No claim of independent production audit.
The planned five-engine comparison is a final-stage run, not a fresh five-engine
run after each intermediate phase; the paired tests isolate phase effects.
Physical power-loss, sustained production soak and broader SQL compatibility
remain unverified. Safety invariants and existing caps were retained deliberately.

## Final five-engine comparison

100,000 input rows, 1,000 point reads, 25 single-update commits, three trials
per engine; all exact result checks passed (99,900 retained rows per trial).
Smaller 1,000-row smoke run passed too. Median milliseconds, lower is better.

| Engine | Bulk load | Point reads | Filtered SUM | Join/group | Commit p50 | Batch mutation | Exact full verification |
|---|---:|---:|---:|---:|---:|---:|---:|
| BloodDB | 367.169 | 156.371 | 3.124 | 14.570 | 0.197 | 30.361 | 747.782 |
| SQLite | 602.696 | 167.526 | 7.509 | 69.496 | 0.097 | 16.465 | 311.711 |
| DuckDB | 3988.728 | 1044.285 | 2.908 | 13.485 | 1.395 | 169.325 | 656.189 |
| PostgreSQL | 1629.653 | 385.232 | 8.976 | 30.977 | 2.269 | 108.913 | 648.433 |
| MariaDB | 1196.489 | 335.790 | 15.788 | 113.593 | 2.743 | 138.634 | 920.281 |

BloodDB leads bulk load and point reads in this workload; DuckDB leads SUM and
join/group; SQLite leads commit, batch mutation and full verification.
BloodDB CLI uses line JSON subprocess transport, SQLite and DuckDB are
embedded, PostgreSQL and MariaDB use local TCP drivers. Differences reflect
client interfaces and implementations, not just engine execution. SQLite
WAL/FULL, PostgreSQL fsync/synchronous_commit/full_page_writes and MariaDB
InnoDB flush-at-commit were enabled; DuckDB used default persistence and a
single thread. Exact result timings include client-side verification. Raw
observations: `final-upgrade-comparison-100k.json` and
`final-upgrade-comparison-smoke.json`. The benchmark reports HEAD `ff01d58`
while the final named-overflow catch correction was uncommitted; verified
release executable was byte-identical to phase 3.
