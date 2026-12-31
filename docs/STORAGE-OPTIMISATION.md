# Storage and transaction optimisation review

Status: tested experimental development, not enterprise-ready. This work addresses the first four optimisation phases without changing the durable publication protocol or using another database as the engine.

## Phase review

| Phase | Completed | Remaining |
|---|---|---|
| 1 Indexed mutations | Primary-key equality UPDATE/DELETE with predicate checks, constant-time swap removal, reversible index repair | Secondary indexes, range-query planner and broad-mutation optimisation |
| 2 Transaction handling | Row-specific undo, append boundaries, no catalog clone at BEGIN or normal COMMIT, stale touched-key checks | Each session still holds an in-memory catalog, stale rebase reconstructs one private base copy, true version-chain storage, serializable isolation |
| 3 Paged storage | Typed binary checkpoints, 16 KiB individually CRC-checked pages, validated header, backwards-reading of prior general-mode files | Fully disk-resident mutable pages, bounded buffer pool/cache, page allocator, page-local incremental writes, online compaction and eviction |
| 4 WAL and group commit | Binary length-framed redo, prior JSON WAL readable, durable segment + manifest publication retained, optional gateway batching of independently submitted autocommit DML | Typed physical redo records, native group commit for arbitrary explicit transactions, log pruning, hardware fault tests |

## Paired benchmark: final native executable

Three alternating before/after trials, 100,000 rows, same deterministic seeds, SQL and durability protocol on the same Linux host. Results are medians in milliseconds. The exact binary hashes are in the raw report. All six trials checked every remaining row (599,400 exact reopened row checks total). The earlier five-engine run is also retained, but used an intermediate optimised build before the final touched-key stale-rebase improvement. It is not used for the final claimed speedups.

| Operation | Before (ms) | After (ms) | Speedup |
|---|---:|---:|---:|
| Load and commit 100K | 571.373 | 511.613 | 1.12× |
| 1K indexed reads | 422.640 | 327.490 | 1.29× |
| Filtered SUM | 15.326 | 13.561 | 1.13× |
| JOIN + GROUP BY | 110.939 | 73.032 | 1.52× |
| Single UPDATE median | 5.185 | 0.328 | 15.81× |
| Single UPDATE max (median across trials) | 10.608 | 1.743 | 6.09× |
| 100 UPDATEs + DELETE + COMMIT | 639.635 | 22.373 | 28.59× |
| ROLLBACK | 11.294 | 0.082 | 136.98× |
| Reconnect + count | 550.025 | 89.105 | 6.17× |
| Exact full verification | 751.472 | 1024.685 | 0.73× |

Exact verification got slower in the paired run. Other read timings varied between trials. Do not treat these results as production throughput guarantees; no I/O isolation or CPU pinning was available. The large write/rollback improvements align with the removal of full-table updates and whole-catalog BEGIN cloning. Reconnect timings benefit from the faster binary redo and indexed mutation replay, not a disk-resident page cache.

### Memory and storage

- Process RSS at BEGIN on 100,000 rows: before +9,732 KiB; after +0 KiB measured (one Linux RSS snapshot experiment; not a general memory guarantee).
- Checkpoint for 100,000 two-integer rows: 5,033,557 bytes before vs 1,802,280 bytes after (64.2% smaller).
- One UPDATE redo: 68 bytes before vs 72 bytes after. Binary framing adds 4 bytes on this tiny statement. Bulk redo benefits from avoiding JSON escaping; this does not mean every segment is smaller.
- Group commit: eight clients, 160 distinct inserts; ungrouped 160 durable publications, 45 serialization retries, 2.038 s; grouped 27 publications, no retries, 1.449 s; maximum group eight. Excludes schema creation and a separate mixed duplicate+valid request test. Results are one observed run, not a general throughput guarantee.

## Correctness and regression review

- 32/32 native tests; type check and zero lint findings.
- 2,000 SQLite-oracle operations, 80 concurrent disjoint commits, 100,000 exact persisted rows, mixed swap/insert rebase, overlapping and ABA rejection, stale keyless/schema rejection.
- Six interrupted commits, one old state and five new states. Four corrupt or missing file cases rejected. Separate interior-page corruption rejected.
- Upgraded an actual database produced by the earlier executable (legacy JSON checkpoint and redo), checked mixed old/new redo on reopen, wrote new checkpoint, validated signed 64-bit boundaries, 36,000 UTF-8 bytes spanning pages and NULL/boolean values. Downgrade of newly written data is unsupported.
- PostgreSQL gateway tested TLS verification, authentication rejection, prepared/binary queries, rollback, optimistic concurrency and grouped autocommit DML; mixed duplicate/valid group persisted only the valid row.
- Legacy SQL CLI, constrained-memory recovery, 6,000 legacy differential statements, competing writers, 12 process exits, 12 interrupted submissions, migration and 1M-row exact bulk checks passed.
- WASM build and existing Node smoke test passed. No physical power-loss test, security audit, native Windows test or remotely executed CI.

## Remaining engineering risks

1. **P0 disk-resident page store:** checkpoint framing alone does not allow a database larger than RAM. Design persistent page IDs and a bounded page cache with eviction, dirty tracking, pinning, allocator and transactional page recovery.
2. **P0 durability validation:** process interruption tests are not hardware failure tests. Test real storage sync semantics and fail points, checkpoint atomicity and safe retention/backup.
3. **P0 isolation and memory:** snapshot isolation allows write skew; per-client catalogs and stale replay still scale with database size. The undo record limit bounds count, not bytes of text before-images.
4. **P1 coordinator:** grouped DML adds a collection delay, only applies via this gateway, and may fail as a group on any external conflicting commit. No automatic retry of uncertain outcomes. The gateway is experimental, not an audited multi-tenant service.
5. **P1 performance:** add streaming/vectorised aggregations and range/secondary indexes; verify exact scan regression under controlled machine conditions.

## Reproduce

```sh
blood check && blood lint && blood test --release
blood build --release -o build/blooddb
python tests/general_cli.py build/blooddb --rows 100000
python tests/storage_v2.py build/blooddb --old /path/to/prior-binary
python tests/postgres_gateway.py build/blooddb
python tests/group_commit.py build/blooddb
python benchmarks/paired_optimisation.py --before /path/to/prior-binary --after build/blooddb --output paired.json
python benchmarks/transaction_memory.py --before /path/to/prior-binary --after build/blooddb
```

All raw outputs are in [benchmarks/development/optimisation](../benchmarks/development/optimisation/).
