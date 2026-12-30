#!/usr/bin/env python3
"""Import/export the supported events schema, with exact uint64 validation.

Uses BloodDB itself for storage. CSV is a portable interchange format, not SQL
dialect or arbitrary-schema compatibility. Import is atomic and never overwrites
existing rows. Export writes a temporary file then publishes it atomically.
"""
import argparse
import csv
import os
import sqlite3
from pathlib import Path
import tempfile

from blooddb_client import BloodDBError, Connection

CREATE = "CREATE TABLE events (id BIGINT PRIMARY KEY, amount BIGINT NOT NULL, category BIGINT NOT NULL)"
FIELDS = ["id", "amount", "category"]
MAX = 2**64 - 1


def uint64(value):
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal() or len(value) > 20:
        raise ValueError("each CSV cell must be an unsigned decimal 64-bit integer")
    number = int(value)
    if number > MAX:
        raise ValueError("CSV cell exceeds uint64")
    return number


def import_rows(executable, database, rows, batch=1000):
    if not 1 <= batch <= 100000:
        raise ValueError("batch must be 1..100000")
    count = 0
    with Connection(executable, database) as db:
        db.execute("BEGIN")
        try:
            try:
                db.execute("SELECT COUNT(*) FROM events")
            except BloodDBError as exc:
                # Only the specific missing-table diagnostic permits creation.
                if str(exc) != "Table events does not exist.":
                    raise
                db.execute(CREATE)
            pending = []
            for line_no, row in enumerate(rows, 1):
                if len(row) != 3 or any(type(value) is not int or not 0 <= value <= MAX for value in row):
                    raise ValueError(f"row {line_no}: expected three unsigned 64-bit integers")
                pending.append("(" + ",".join(str(value) for value in row) + ")")
                if len(pending) == batch:
                    db.execute("INSERT INTO events VALUES " + ",".join(pending))
                    count += len(pending)
                    pending.clear()
            if pending:
                db.execute("INSERT INTO events VALUES " + ",".join(pending))
                count += len(pending)
            db.execute("COMMIT")
        except Exception:
            # Closing the session also rolls back any unpublished transaction.
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            raise
    return count


def import_csv(executable, database, source, batch=1000):
    with open(source, newline="", encoding="utf-8") as stream:
        reader = csv.reader(stream)
        if next(reader, None) != FIELDS:
            raise ValueError("expected CSV header id,amount,category")
        return import_rows(executable, database, ([uint64(v) for v in row] for row in reader), batch)


def import_sqlite(executable, database, source, batch=1000):
    """Copy precisely the supported events table from a read-only SQLite file."""
    from contextlib import closing
    source = Path(source).resolve(strict=True)
    if source == Path(database).resolve():
        raise ValueError("source and destination must be different files")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN")
        columns = conn.execute("PRAGMA table_info(events)").fetchall()
        if [column[1] for column in columns] != FIELDS or columns[0][5] != 1 or any(c[5] for c in columns[1:]):
            raise ValueError("SQLite events table must have exactly id,amount,category with id as sole primary key")
        return import_rows(executable, database, conn.execute("SELECT id,amount,category FROM events"), batch)


def export_csv(executable, database, destination, batch=10000):
    if not 1 <= batch <= 100000:
        raise ValueError("batch must be 1..100000")
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(destination)
    tmp = None
    count = 0
    try:
        with Connection(executable, database) as db, tempfile.NamedTemporaryFile(
            mode="w", newline="", encoding="utf-8", dir=destination.parent, delete=False
        ) as stream:
            tmp = Path(stream.name)
            expected = db.execute("SELECT COUNT(*) FROM events")[0][0]
            writer = csv.writer(stream)
            writer.writerow(FIELDS)
            while count < expected:
                rows = db.execute(f"SELECT * FROM events LIMIT {batch} OFFSET {count}")
                if not rows:
                    raise RuntimeError("incomplete export")
                writer.writerows(rows)
                count += len(rows)
            if count != expected:
                raise RuntimeError("export count mismatch")
            stream.flush()
            os.fsync(stream.fileno())
        # Hard-link publication refuses overwrites even if the path races.
        os.link(tmp, destination)
        return count
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["import", "import-sqlite", "export"])
    parser.add_argument("executable")
    parser.add_argument("database")
    parser.add_argument("csv")
    args = parser.parse_args()
    operation = {"import": import_csv, "import-sqlite": import_sqlite, "export": export_csv}[args.mode]
    print(f"{operation(args.executable, args.database, args.csv)} rows transferred")


if __name__ == "__main__":
    main()
