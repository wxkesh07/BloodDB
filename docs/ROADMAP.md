# BloodDB roadmap

BloodDB aims to compete with established database engines. The first targets are embedded transactional applications and local analytical workloads. Each milestone must preserve query correctness and measure performance on equivalent operations.

The engine, SQL parser, execution operators, storage and transaction mechanisms will use Blood. External tools may compile the engine, exercise its interfaces and provide benchmark baselines. SQL compatibility and migration tools will make adoption possible for existing applications. PostgreSQL-compatible network access is a later milestone.

| Milestone | Core capabilities | Verification |
| --- | --- | --- |
| 0.1 | Integer column storage, primary-key index, native and WASM API | Reproducible memory-resident benchmarks |
| 0.2 | SQL parsing, persistent database files, transactions | SQL result checks, rollback, reopen, durable commit tests and benchmarks |
| 0.3 | Arbitrary tables, schemas, types, NULL, update and delete | Partial: native fixed-schema UPDATE, DELETE and paginated SELECT verified; general schemas/types/NULL pending |
| 0.4 | Page storage, write-ahead log, incremental commits, checksums | Crash-recovery and fault-injection tests |
| 0.5 | Query planner, joins, indexes, vectorized operators | Analytical and transactional benchmark suites |
| 0.6 | Multiple connections, concurrency control, database locking | Concurrent transaction consistency tests |
| 0.7 | Database tooling, migration support, stable language bindings, WASM persistence | Integration tests for native and browser applications |
| 0.8 | PostgreSQL-compatible connectivity, permissions, backups, observability | Driver compatibility and recovery tests |
| 1.0 | Stable file and API contracts, recovery tooling, release engineering | Published compatibility and reliability guarantees |

## Performance and correctness

- Publish workload definitions, measured timings, machine configuration, engine versions and source checksums.
- Compare equivalent query results, schema constraints, commit boundaries and durability settings.
- Measure read latency, throughput, commit cost, recovery time, memory consumption and storage size.
- Compare native SQL APIs without adapter overhead when BloodDB has a stable native SQL interface.
- Expand the test corpus as SQL features become available.
- Treat changed file formats as explicit version changes and provide migration tools before a stable release.

SQLite has broad embedded SQL support. DuckDB specializes in analytical execution. BloodDB will develop capabilities for both workloads and establish its performance through measured results.

## Development branch release gate

The CRUD/stress branch advances the fixed-schema engine and migration tooling but does not complete milestone 0.3 or subsequent milestones. Do not advertise compatibility with arbitrary databases until general schemas, typed expressions, conformance, transactions, file migration and driver compatibility are verified. Snapshot rewrites and lazy full-prefix rollback are explicitly temporary designs; page storage and WAL are prerequisites for competitive mutation cost.
