# BloodDB performance upgrade Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Improve write and analytic paths without sacrificing correctness.

**Architecture:** Preserve the existing redo/manifest and row-store contracts;
reduce allocation/serialization first, then stream aggregations and add a
bounded typed batch fast path. Evaluate independently.

**Tech Stack:** Blood 0.0.28, Clang/LLD, Python 3, psycopg, SQLite oracle.

**Spec:** docs/superpowers/specs/2026-12-31-performance-upgrade-design.md

## Global Constraints

- Keep stable atomic publication, checksum/manifest invariants, existing file
  compatibility and error behavior. Never acknowledge unconfirmed durability.
- Preserve NULL, checked arithmetic, predicate, join, sorting and result limits.
- No new production dependency or whole-store rewrite. Benchmark before/after
  with identical release configuration and data; keep raw observations.
- Preserve pre-existing uncommitted grouping change, benchmarks and workflows.
- Do not claim unsupported SIMD or 10M general rows as tested; distinguish explicit 64-client configuration from default.

## Review Focus

- Maximum redo payload: reject oversize before allocation without partial publication.
- Empty and all-NULL groups: COUNT=0, other aggregates NULL.
- Signed SUM overflow: error, never wrap; retain per-row overflow ordering.
- Nonunique join key and NULL join key: preserve multiplicity and NULL exclusion.
- Saturated concurrent clients: bounded waits, explicit errors, no acknowledged
  lost updates; verify committed data after reopening.

### Task 1 — WAL encoding and publication review

**Files:** journal.blood, tests/storage_v2.py, benchmarks/paired_write_latency.py.
**Interface:** existing g_segment_bytes(head: GHead, statements: [str]) -> Bytes fails GeneralError; no change to g_write_commit.

- [x] Add a focused native test for exact binary frame bytes (magic, revision,
  previous checksum, length-prefixed statement bytes and computed CRC), and
  oversized payload rejection. Add an allocation or measured encoding target
  that fails on the redundant intermediate buffer.
- [x] Run the test with the existing release compiler; record failure.
- [x] Precompute bounded payload length using checked arithmetic, reserve final
  frame once, write lengths/text directly and append CRC. Keep prior decoder
  and manifest publication unchanged. Do not implement log pruning here.
- [x] Run native release tests, storage_v2 against the saved old executable,
  general_cli, group_commit and paired_write_latency. Record commit p50/p99,
  allocation target and AA control. Accept only a proven improvement or revert.
- [x] Record and commit this task independently.

### Task 2 — Streaming aggregates

**Files:** general.blood, tests/general_cli.py.
**Interface:** g_select(cat: GCatalog, mut p: GParser) -> GReply;
private aggregate state holds count, checked sum and selected cell per projected
aggregate, plus group key/projection. Existing replies unchanged.

- [x] Add SQLite differential aggregate fixtures: empty input and all NULL,
  signed-64 overflow, 100 groups, duplicate join keys, NULL join keys,
  multiple projections, WHERE, ORDER BY, LIMIT/OFFSET. Assert exact rows
  and overflow rejection. Measure target pre-change allocation/latency.
- [x] Implement per-group accumulator updates while scanning/filtering; start
  with non-join ungrouped aggregates, then grouped and joined aggregates.
  Preserve the existing 1,000,000 matched join-row guard and original order of
  additions in each group, and avoid cloning entire matched rows.
- [x] Repeat differential/native tests and 100k paired query benchmark;
  check min/max TEXT/BOOLEAN behavior and aggregate memory use.
- [x] Record and commit independently.

### Task 3 — Bounded typed scan batches

**Files:** general.blood, tests/general_cli.py, benchmarks/paired_optimisation.py.
**Interface:** private integer-scan fast path selected only for supported
  integer predicates/aggregates; unsupported types/shapes use scalar path.

- [x] Extend differential tests using lengths 0,1,63,64,65,1023,1024,1025,
  nullable integer and signed extremes; assert results match scalar/SQLite.
  Establish failing measurable throughput/allocations target.
- [x] Evaluate 64- or 1024-row bounded batches and contiguous values against
  scalar streaming. Use verified std.simd only where profitable and safe;
  never use unchecked/wrapping SUM or reorder overflow-sensitive operations.
- [x] Run Blood check, native release tests, WASM smoke and paired benchmarks.
  Keep only a measured winning fast path, otherwise document rejected spike.
- [x] Record and commit independently.

### Task 4 — Concurrent and capacity regression gates

**Files:** tests/group_commit.py or separate tests/concurrent_scale.py,
  benchmarks/development/optimisation results.
**Interface:** CLI accepts executable path, client counts 8/16/32/64, rows,
  per-client operations, seed and output JSON. Explicit test-only gateway
  max_clients=64; no default cap change.

- [x] Test 8,16,32,64 clients each writing distinct keys; check response
  count, group sizes, conflicts, latency p50/p95/p99/max, throughput and exact
  reopened rows. Test duplicate/overlap rejection, mixed read and rollback,
  bounded failure on overload. Do not retry uncertain outcomes.
- [x] Run general-mode 1M exact reopened rows, with checkpoint and rollback;
  attempt 10M only after measuring memory and disk headroom; test in a
  disposable directory with bounded resources, not production.
- [x] Run typecheck, lint, release native suite, general_cli, storage_v2,
  gateway, group_commit, legacy SQL, memory_pressure, WASM smoke, and
  available five-engine relational comparison.
- [x] Save raw results, compare to known base/candidate hashes, report refused/
  failed/unverified gates and review code changes before any push.

## Review

Sequential local execution is recommended to minimize context and isolate real
effects. Native implementation review once at the end; require a fresh
independent review when the available workflow supports it. Do not claim EGM
review unless its integration preflight and fresh-context review actually run.

## Execution record

See `docs/PERFORMANCE-UPGRADE.md` for measured results and review. Hardware SIMD was not implemented; ordered checked integer reduction retained. General 10M cannot run under the explicit 1M limit; legacy 10M passed instead. Final five-engine comparison used three repetitions, rather than repeating every engine after every phase.
