# General relational engine (experimental)

The new native Blood engine is a separate mode from the older fixed-schema
engine. It is not a drop-in PostgreSQL, SQLite, MySQL or SQL Server replacement.

## Quick start

```sh
blood build --release -o build/blooddb
./build/blooddb general demo.bdg <<'SQL'
CREATE TABLE departments(id INT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE employees(id BIGINT PRIMARY KEY, name TEXT, department INT, salary BIGINT, active BOOLEAN);
BEGIN;
INSERT INTO departments VALUES (1,'Engineering'),(2,'Operations');
INSERT INTO employees VALUES (1,'Ada',1,75000,TRUE),(2,'Lin',2,NULL,FALSE);
COMMIT;
SELECT employees.name,departments.name FROM employees INNER JOIN departments ON employees.department=departments.id;
SELECT department,COUNT(*),SUM(salary) FROM employees GROUP BY department ORDER BY department;
CHECKPOINT;
SQL
```

Use `:memory:` instead of a path for an ephemeral session. Each line is one
SQL statement, optionally terminated by a semicolon. Replies contain
`ok`, `columns`, `types`, `rows`, `affected`, `tag`, and `error`.
Integer values are signed 64-bit, booleans are JSON booleans, and NULL is JSON null.
Native SQL and all file operations run in Blood, with no other database backend.

## Supported SQL

- Tables with up to 128 columns and 128 tables per database; unquoted identifiers.
- INT / INTEGER / BIGINT, TEXT / VARCHAR (without a length), BOOL / BOOLEAN.
- NULL, NOT NULL, one optional inline PRIMARY KEY per table.
- CREATE TABLE; INSERT with optional column list and multiple rows; UPDATE
  non-primary-key columns; DELETE.
- SELECT column names, qualified column names or *, comparison to literals
  (=, !=, <>, <, <=, >, >=), IS [NOT] NULL and AND.
- COUNT(*), COUNT(column), SUM(integer), MIN, MAX; one GROUP BY column.
- One INNER JOIN between distinct tables on equal typed columns.
- ORDER BY a projected column label, one direction, LIMIT and OFFSET.
- BEGIN, COMMIT, ROLLBACK, CHECKPOINT. Autocommit outside explicit transactions.

Not yet supported: ALTER/DROP, defaults, foreign keys, composite or secondary
indexes, decimal/date/time/binary types, quoted identifiers, expressions,
aliases, OR, outer/self/multiway joins, subqueries/CTEs, window functions,
views, stored procedures, SQL dialect migration. Do not assume SQL standard
conformance, exact PostgreSQL NULL ordering, or case/collation compatibility.

## Storage and recovery

For a path `demo.bdg`, the 24-byte manifest records the published revision and
CRC32C. Each write transaction stages a numbered immutable redo segment
`demo.bdg.wal.N`, containing checksummed, binary length-delimited SQL redo with the previous checksum. Version 1 JSON redo remains readable.
The engine takes an exclusive filesystem lock, durably stages the segment
(file and directory synchronization), and atomically publishes a durable
manifest. Unreferenced tail segments are ignored and may be replaced. Readers
take a shared lock to refresh. A commit with ambiguous durability is reported
as uncertain: reopen and inspect the database before retrying.

CHECKPOINT writes a version-2 typed binary snapshot in fixed 16 KiB pages with page sequence numbers and CRC32C, plus a checksummed header, under the same lock. Version 1 JSON checkpoints remain readable. On reopen the engine validates the checkpoint and its anchor
segment, rebuilds primary-key indexes, and replays later committed segments.
Without a checkpoint it replays from the start. Corrupt required segments,
manifest or checkpoint cause the engine to fail closed. Earlier retained
segments before a valid checkpoint are not independently revalidated on
every reopen. CRCs detect accidental corruption, not hostile modification.

Keep the manifest, checkpoint and every retained segment together. Stop all
writers before copying them for an offline backup. Use only local filesystems
with the required locking, atomic rename, and durable sync semantics.
Do not delete individual files or copy an active database. The legacy `sql`
format is incompatible; keep separate paths. The new general engine reads older general-mode databases, but older binaries cannot read newly written version-2 segments or checkpoints. Back up the complete closed database before upgrading. Older releases enforcing the 1M-row / 256 MiB caps cannot reopen larger stores; the frame layout has not changed. No online backup, compaction, WAL pruning, replication, disk-resident page allocator or bounded buffer pool exists yet. Binary pages are a checkpoint format, not a disk-resident table engine. Memory use still scales with live rows and concurrent session catalogs.
Implemented limits include 10M rows per in-memory table, 1M revisions, 4 MiB input line,
8 MiB pending redo SQL per transaction, 64 MiB redo frame, 512 MiB checkpoint,
100k result rows and 1M undo records per explicit transaction. These are limits, not capacity guarantees.

## Concurrent transactions

Explicit transactions freeze the session revision and retain before-images for modified rows, append boundaries for inserts, and schema-creation undo records. BEGIN does not clone the catalog. Primary-key equality UPDATE and DELETE use the existing index, with all other predicates still validated. DELETE uses swap removal, and rollback restores original row order and index entries.
At commit, if another writer has published a revision, BloodDB compares
changed primary-key rows against each intervening committed revision.
Disjoint writes to existing keyed tables are rebased and committed; overlapping
write sets conflict, including changed-then-restored values across separate
commits. Stale schema and keyless-table changes conflict conservatively.
Stale autocommit writes can conflict rather than automatically retry.
Rollback and retry the full transaction when a conflict is reported.
Read-only statements outside a transaction refresh to the latest committed revision.

This is optimistic snapshot isolation, **not serializable isolation**. Write
skew is possible, and the rebase is limited to 1,000 intervening revisions
and 100k changed rows. No row-version garbage collection or distributed MVCC.
Normal commits and rollback use only touched-row undo. Stale explicit transactions still reconstruct a private base catalog copy and replay intervening revisions; the rebase now checks only touched keys, not a whole-catalog row diff. Stale schema or keyless mutations are conservatively rejected. This is not yet page-based multi-version storage. A keyed transaction with no net row changes can be treated as read-only during rebase. `BEGIN STRICT` rejects any intervening published write revision at commit, even if disjoint.

## Experimental PostgreSQL driver gateway

A thin Python gateway exposes a limited PostgreSQL v3 protocol to the native
engine, with a native process lazily opened per client for non-batched statements. Use a temporary file path for
experimentation; this is not a secure multi-tenant production service.

```sh
export BLOODDB_PASSWORD='choose-a-strong-unique-password'
python tools/postgres_gateway.py build/blooddb demo.bdg --host 127.0.0.1 --port 55432
```

With psycopg 3 installed:

```python
import os
import psycopg
with psycopg.connect(host="127.0.0.1", port=55432, dbname="blooddb",
                     user="blooddb", password=os.environ["BLOODDB_PASSWORD"],
                     sslmode="disable", autocommit=True) as conn:
    print(conn.execute("SELECT * FROM employees WHERE id=%s", (1,)).fetchall())
```

For TLS, supply `--cert` and `--key` and configure the client with
`sslmode=verify-full` and the trusted CA/certificate. Remote listening
requires TLS; unencrypted authentication is permitted on loopback only.
Never expose this experimental gateway to the public internet.

Optional `--max-clients 256` raises the default 32-client connection ceiling (allowed range 1–256). The DML queue is bounded at the greater of 64 and the configured client limit, and at 32 MiB of outstanding UTF-8 SQL. Expanded prepared SQL and each grouped request are capped at 4 MiB; overload is explicitly rejected. Explicit transactions still require separate native catalogs; high connection counts are not a promise of bounded memory.

Optional `--group-commit-ms 5` batches eligible autocommit INSERT, UPDATE
and DELETE requests from different clients in one native strict transaction.
The FIFO coordinator waits at most the configured collection interval
(1–25 ms, zero disables), bounds groups at 32 requests (64 if configured for more than 64 clients), and acknowledges
successful statements only after the durable COMMIT reply. A statement-level
constraint failure does not poison other valid statements in the group.
An external concurrent commit causes the group to conflict rather than rebase;
the client must decide whether to retry. Ambiguous commit outcomes are never
retried automatically. Explicit user transactions retain their separate
native sessions and are not batched. This is a gateway-level experimental
coordinator, not native cross-process group commit for arbitrary transactions.
Simple queries, limited prepared queries, typed positional parameters,
binary/text row responses and transaction status are supported.
The reported server-version prefix is a protocol compatibility hint, not
a claim that PostgreSQL 15 features are present. Unsupported wire features
include cancellation, COPY, streaming cursors, multi-statement batches,
full statement metadata, SCRAM, roles, ACLs, multiple databases, pooling,
administrative tools and most PostgreSQL-specific SQL. The gateway has not
undergone security auditing or adversarial load testing.

## Verification

```sh
blood check
blood lint
blood test --release
python tests/general_cli.py build/blooddb --rows 100000
python tests/storage_v2.py build/blooddb
python -m pip install 'psycopg[binary]==3.3.11'
python tests/postgres_gateway.py build/blooddb
python tests/group_commit.py build/blooddb
```

The integration suite uses SQLite only as an independent oracle. All data files
are temporary; the native engine is the subject of the tests. Process-kill
tests are not hardware power-loss tests.
