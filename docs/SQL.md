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

The schema is fixed in this version. Additional tables, arbitrary projections, signed values, strings, joins, UPDATE and DELETE are future features.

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
