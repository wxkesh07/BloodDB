# BloodDB performance upgrade design

Intent: improve write latency and query throughput without weakening durability,
transaction isolation, file compatibility, or SQL correctness.

## Approaches

1. Incremental changes to existing Blood engine, protected by independent
   correctness tests and paired benchmark gates (recommended; user approved the
   four-phase upgrade). Retain compatible redo and checkpoint readers.
2. Rewrite the page store and vectorized engine together: potentially larger
   gains but hard to isolate regressions, complex migration, and unsafe scope.
3. Relax durable publication: faster numbers but violates the durability goal.
   Rejected.

## Scope and non-goals

- WAL: remove redundant serialization buffers; measure encoding vs durable
  publication. Preserve the segment+manifest stable atomic commit protocol,
  revision/checksum rules, old-reader compatibility, and uncertain-commit handling.
  Existing gateway group commit stays opt-in. Safe pruning/online compaction and
  disk-resident pages need a separate retention design for existing readers;
  do not delete redo blindly.
- Streaming: use per-group accumulators for supported COUNT/SUM/MIN/MAX and
  group projections. Preserve NULL semantics, checked overflow, matched-row
  limits, filters, duplicate join matches, output sorting, limit/offset and
  empty ungrouped aggregate results.
- Vectorization: use bounded batches of contiguous typed values for eligible
  integer scans. Preserve scalar fallback, result equality, overflow semantics,
  portability and current row store layout. SIMD is not assumed faster.
- Scale: separate capacity (1 million rows first, 10 million only if memory
  headroom permits) from concurrent workloads (8,16,32,64 clients, disjoint
  writes, conflicts, read/rollback and reopen validation). Gateway default is
  32 clients; 64 requires explicit configuration in testing.
- Validate 100k paired workloads against old/candidate on the same host;
  compare available SQLite, DuckDB, PostgreSQL and MariaDB with equivalent SQL,
  persistence and workload. No claims of production certification or
  physical power-loss validation without relevant tests.
