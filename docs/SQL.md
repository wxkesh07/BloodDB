# SQL and database files

BloodDB 0.2.0 executes a fixed-schema SQL subset against its columnar engine. The `events` table contains three unsigned 64-bit integers. The `id` column is unique. All columns require values.

## Run a database session

```sh
blood build --release -o build/blooddb
./build/blooddb sql events.bdb
```

The session reads one SQL statement per line. It returns one JSON response for each statement. A successful query returns rows. A successful mutation returns an empty row array. An error returns `ok: false` and a diagnostic string. The session exits at end of input. An active transaction does not commit at exit.

Use `:memory:` as the database path to keep the contents in memory for the lifetime of the session.

## Supported SQL

```sql
CREATE TABLE events (
  id INTEGER PRIMARY KEY,
  amount BIGINT NOT NULL,
  category BIGINT NOT NULL
);
INSERT INTO events VALUES (1, 40, 2), (2, 60, 8);
SELECT * FROM events WHERE id = 2;
SELECT amount FROM events WHERE id = 2;
SELECT COUNT(*) FROM events;
SELECT SUM(amount) FROM events WHERE category >= 5;
SELECT COALESCE(SUM(amount), 0) FROM events WHERE category >= 5;
BEGIN;
INSERT INTO events VALUES (3, 75, 4);
COMMIT;
BEGIN;
INSERT INTO events VALUES (4, 80, 9);
ROLLBACK;
```

Enter each statement on a single line when using the command-line protocol. SQL keywords are case insensitive. An optional semicolon ends a statement. The engine rejects unsupported syntax and invalid integer values. A duplicate key rejects the complete INSERT statement.

`SUM` returns `NULL` when no rows satisfy the query. `COALESCE(SUM(amount), 0)` returns zero in this case. Aggregate overflow produces an error response.

### Development branch additions

The following native SQL statements are supported in the CRUD/stress development branch:

```sql
UPDATE events SET amount=125, category=8 WHERE id=2;
DELETE FROM events WHERE id=2;
SELECT * FROM events LIMIT 1000 OFFSET 0;
SELECT amount FROM events WHERE category >= 5 LIMIT 1000 OFFSET 0;
```

Updates may change amount and/or category, not the primary key. Update and delete require an exact ID predicate; missing IDs are successful no-ops. The statements participate in explicit transactions and automatic commits. A transaction lazily retains its original row set before the first destructive mutation, allowing rollback even after insert/update/delete combinations. This copy costs O(n) time and memory; it is an intermediate design, not MVCC.

A scan returns rows in internal storage order, not a guaranteed SQL ordering. Deletions may change that order. A scan without LIMIT fails rather than silently truncating if more than 100,000 rows match. LIMIT is bounded to 100,000 and optional OFFSET counts qualifying rows. Use one unchanged session to page consistently.

The schema remains fixed: additional tables, arbitrary projections, signed values, strings, joins, GROUP BY, general predicates, and ORDER BY remain future features.

### Portable migration and Python integration

Build the native engine, then run:

```sh
python tools/migrate_csv.py import build/blooddb events.bdb events.csv
python tools/migrate_csv.py import-sqlite build/blooddb copied.bdb source.sqlite
python tools/migrate_csv.py export build/blooddb events.bdb exported.csv
```

CSV must have exactly the header `id,amount,category` and three unsigned decimal 64-bit integers per row. Any invalid row or duplicate key rolls back the import. The SQLite importer opens its source read-only; it accepts only an existing `events` table with the specified columns and primary key, and rejects incompatible row values. Exports refuse to overwrite existing destinations. To transfer data from other databases, export compatible columns to CSV first. This is not arbitrary-schema migration, a full SQL driver or a drop-in replacement for SQLite/PostgreSQL.

The synchronous Python client in `tools/blooddb_client.py` manages a native CLI session:

```python
from tools.blooddb_client import Connection

with Connection("build/blooddb", "events.bdb") as db:
    rows = db.execute("SELECT * FROM events LIMIT 10")
    print(rows)
```

Use one connection per caller; the wrapper is not thread-safe or DB-API 2.0 compliant. If a connection loses its response after a write, reopen the database and inspect state before retrying.

## Transactions and persistence

- Statements that change data commit automatically outside an explicit transaction.
- `BEGIN` starts a transaction. The session sees its own subsequent writes.
- `COMMIT` publishes a new persistent snapshot. `ROLLBACK` discards the transaction's changes.
- An independent session reads the committed snapshot present at its open time. A stale writer receives a conflict error if another writer commits a newer state. Reopen the database before retrying.
- Committing a database file uses an exclusive writer lock, a staged snapshot, stable file synchronization, atomic rename and synchronization of the parent directory.
- BloodDB reports a commit with uncertain durability if the rename succeeds but the directory synchronization fails. Reopen the database to check the committed state.

The writer lock is advisory and applies to cooperating BloodDB sessions. The lock file remains on disk. Keep it while sessions are active. Network filesystems have not passed durability validation.

## File format

The version-one snapshot stores a header, the database revision, the schema flag, the row count and the integer row triples in little-endian order. A CRC32C checksum protects the snapshot against accidental corruption. The loader rejects incompatible, malformed, duplicate-key and truncated snapshots.

The maximum supported database size in this release is ten million rows (240,000,036 snapshot bytes). Each commit rewrites the complete snapshot. Incremental page storage, a write-ahead log and automatic recovery tooling are future milestones.
