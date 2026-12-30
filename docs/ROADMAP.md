# BloodDB roadmap

BloodDB aims to compete with established database engines. The first targets are embedded transactional applications and local analytical workloads. Each milestone must preserve query correctness and measure performance on equivalent operations.

The engine, SQL parser, execution operators, storage and transaction mechanisms will use Blood. External tools may compile the engine, exercise its interfaces and provide benchmark baselines. SQL compatibility and migration tools will make adoption possible for existing applications. Experimental PostgreSQL protocol access is now available, with full compatibility remaining a later milestone.

| Milestone | Core capabilities | Verification |
| --- | --- | --- |
| 0.1 | Integer column storage, primary-key index, native and WASM API | Reproducible memory-resident benchmarks |
| 0.2 | SQL parsing, persistent database files, transactions | SQL result checks, rollback, reopen, durable commit tests and benchmarks |
| 0.3 | Arbitrary tables, schemas, types, NULL, update and delete | Implemented basic general schemas, signed integers, text, booleans, NULL and CRUD; full SQL type/constraint coverage pending |
| 0.4 | Page storage, write-ahead log, incremental commits, checksums | Binary segmented redo, 16 KiB checksummed checkpoint pages and gateway DML group commit implemented; disk-resident pages, buffer pool, pruning and power-loss validation pending |
| 0.5 | Query planner, joins, indexes, vectorized operators | Basic equality hash join, grouping and PK lookup implemented; full planner, secondary indexes and vectorized general execution pending |
| 0.6 | Multiple connections, concurrency control, database locking | Optimistic snapshot isolation with row undo and touched-key stale rebase tested; serializable isolation and scalable disk-backed MVCC pending |
| 0.7 | Database tooling, migration support, stable language bindings, WASM persistence | Integration tests for native and browser applications |
| 0.8 | PostgreSQL-compatible connectivity, permissions, backups, observability | Limited psycopg gateway with TLS tested; enterprise permissions, backup, observability and broad compatibility pending |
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

See [general engine documentation](GENERAL.md). The new general-mode engine
advances milestones 0.3–0.8 but does not close every acceptance requirement.
Do not advertise compatibility with arbitrary databases, enterprise-grade
durability or a stable 1.0 file format. Full SQL conformance, page storage,
compaction, broader migration and driver support, audited authentication,
power-loss testing, online backup, replication and scalable concurrency remain
release gates.
