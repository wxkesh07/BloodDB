# Production engineering: phases 5–7 foundation

Baseline: `b8ac4b4`. This is an incremental compatibility-preserving slice,
not the completion of the disk-resident storage, native MVCC or cost-based
optimizer projects. The alternative of a wholesale storage rewrite is deferred
until a page/transaction design and recovery protocol can be independently
validated. Raising a limit alone is not a storage architecture.

## Scope and gates

- Capacity: centralized 10M table-row ceiling and a 512 MiB checkpoint-byte
  ceiling. Compute exact packed payload size before allocation, reserve both
  buffers, and move deserialized rows into the live catalog rather than clone.
  The v2 page codec and atomic manifest, WAL and publication contract are
  preserved. New large stores cannot be read by old binaries enforcing lower
  limits; back up a closed database before upgrading.
- Gateway: opt-in `--max-clients` from 1 to 256, default 32. Queue size is the
  greater of 64 and the connection cap, batch 64 for configurations above 64
  clients, otherwise 32. Defer private native sessions until direct SQL/read/
  explicit transaction use. Grouped writes still acknowledge after durable
  COMMIT and never automatically retry ambiguous outcomes.
- Query rules: cardinality for simple unfiltered COUNT(*), bounded streaming
  projection for unordered nonjoin LIMIT/OFFSET, existing right PK index for
  eligible equality joins. Preserve NULL, multiplicity, aggregate overflow,
  projected ORDER BY validation, 100k output and 1M join-match limits. No claim
  of cost estimation, SIMD or arbitrary join reordering.

## Required next architectural milestones

1. Versioned disk-resident heap/page directory and on-disk PK B+tree; explicit
   bounded buffer pool, eviction and dirty-page tracking. Preserve old v2 data
   through an offline migration; test torn pages, interrupted migration,
   rollback, checkpoints and mixed read/write beyond RAM capacity.
2. Shared process-level catalog and transaction engine, row-version chains,
   snapshot visibility/GC and lock/conflict rules. Bound memory per connection;
   stress *large* tables with 256 concurrent transactions, not just small tables.
3. Statistics, cardinality/cost estimates, range indexes, top-k/ORDER BY and
   spillable operators, validated against differential SQL and resource limits.
   Use SIMD only when compiler support and signed overflow semantics are proven.
4. Sustained soak, power-loss and cross-platform verification; independent
   security/reliability review before a production claim.

## Verified results

Release binary SHA256 `145e50b8024f9ccd32e2d1cbcd8cbbcf9a14f5b048f9f1a963108aa30c92052c`.
Native 39/39, typecheck, lint (0 findings), prior executable storage upgrade,
page-corruption rejection, SQLite differential, general CLI, legacy, memory
pressure, gateway TLS/prepared transactions, grouped commits, stress (6,000
statements per storage mode, 12 writer races and 12 interruption tests per
recovery command), WASM release build/smoke passed. Browser integration not run.

10,000,000 general relational rows: 35.787 s load, 1.133 s checkpoint,
8.520 s reopen, 15.180 s exact verification; 270,204,968 checkpoint bytes;
peak child RSS 2,307,668 KiB on Linux (~2.2 GiB). Row 10,000,001 rejected;
checkpoint plus committed tail update and rolled-back delete verified. Full
reopened data validated against known physical insertion order using paginated
unordered SELECT (this ordering is not a portable SQL guarantee). A prior
run of the intermediate binary independently verified all 10M rows.
The 10M test does not demonstrate general 10M wide rows, 100M rows, bounded
RAM, exact 512 MiB file boundary or simultaneous giant catalogs.

Paired query microbenchmark (100k right rows, 1k left rows; 15 interleaved
runs, identical fixture, median ms, exact results):

| Query | Baseline | Candidate | Latency reduction |
|---|---:|---:|---:|
| COUNT(*) | 1.150 | 0.344 | 70.1% |
| Filtered LIMIT/OFFSET | 34.266 | 0.346 | 99.0% |
| Sparse left to indexed right JOIN | 21.633 | 1.209 | 94.4% |

Native allocation tests failed on baseline at 545 for LIMIT, 11 for checkpoint
encoding, 306 for indexed join; pass with thresholds <100, <=2, <100 respectively.
These intentionally targeted workloads exercise the new paths, not a universal
speedup; timings include local CLI overhead. Raw data in
`benchmarks/development/optimisation/production-query-paired.json`.

Gateway baseline at 128 clients failed with queue-full; corrected 64, 128,
256-client workloads completed five inserts each plus rollback/read and one
contended key per trial. 2,240 distinct acknowledged inserts and three race
winners verified after reopen; 445 competing duplicate writes rejected; all
three excess clients rejected. Final p99 511, 2684 and 7328 ms respectively:
**latency at high concurrency remains unacceptable for many production uses**.
Throughput including session startup/rollback is 129, 99 and 87 writes/s;
not a claim of improved sustained TPS. The 256 setting is opt-in.

Independent source reviewer found no blocking correctness/durability regression
in the initial diff, but flagged admission memory and documentation issues.
Corrected expanded SQL limit and 32 MiB pending SQL budget, added result-cap
and SQL oracle tests, corrected docs, and reran gateway/group/concurrency tests.
Remaining risk: ordered/grouped and non-PK join queries may materialize large
intermediates, explicit sessions still maintain complete private catalogs, and
the byte budget is not a bound on total gateway process memory. Exact 512 MiB
boundary and 32 MiB queue saturation are not separately stress-tested. No EGM
completion claimed; integration preflight previously unavailable.

Reproduction (release build, isolated temporary databases):

```sh
python tests/general_capacity.py build/blooddb 10000000
python tests/concurrent_scale_review.py build/blooddb scale.json 64,128,256 5
python benchmarks/production_slice.py /path/to/baseline build/blooddb --output paired.json
```

## Final relational comparison

100k input rows, 1,000 point reads, 25 commits, three trials per engine; all exact-result checks passed. 1k smoke also passed. Median ms; transports and durability settings recorded in raw data.

| Engine | Load | Point reads | SUM | Join/group | Commit p50 | Exact verification |
|---|---:|---:|---:|---:|---:|---:|
| BloodDB | 296.696 | 170.492 | 3.406 | 18.029 | 0.185 | 667.265 |
| SQLite | 698.390 | 175.563 | 8.677 | 36.485 | 0.076 | 346.400 |
| DuckDB | 4227.629 | 1166.492 | 6.705 | 9.156 | 0.905 | 647.088 |
| PostgreSQL | 1489.083 | 813.876 | 11.322 | 29.762 | 1.358 | 688.442 |
| MariaDB | 1380.161 | 607.422 | 15.430 | 83.516 | 1.165 | 908.353 |

These independent host runs are not paired with the previous release. Differences include client transport and scheduling variation; do not treat every observed delta as an engine improvement. The JSON version label reflects baseline HEAD while working-tree candidate was built; release hash is recorded above. Raw: `production-five-engine-100k.json` and `production-five-engine-smoke.json`.
