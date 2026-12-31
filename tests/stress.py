#!/usr/bin/env python3
"""Differential, crash and concurrent-writer stress tests for the native BloodDB executable.

All writes use temporary databases. SQLite is an independent result oracle,
not the storage backend. Every individual result and full committed row set
is checked. A seed and workload parameters make failures reproducible.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import sqlite3
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from blooddb_client import BloodDBError, Connection
from migrate_csv import CREATE, export_csv, import_csv, import_sqlite


def checked(db, sql, expected):
    actual = db.execute(sql)
    assert actual == expected, (sql, actual, expected)


def full_check(db, oracle):
    expected = oracle.execute("SELECT * FROM events").fetchall()
    actual = []
    for offset in range(0, len(expected), 127):
        actual.extend(db.execute(f"SELECT * FROM events LIMIT 127 OFFSET {offset}"))
    assert sorted(map(tuple, actual)) == sorted(expected)
    checked(db, "SELECT COUNT(*) FROM events", [[len(expected)]])


def differential(executable, database, seed, transactions, operations):
    rng = random.Random(seed)
    oracle = sqlite3.connect(":memory:", isolation_level=None)
    oracle.execute(CREATE)
    db = Connection(executable, database)
    statements = 0
    duplicated = 0
    rolled_back = 0
    try:
        db.execute(CREATE)
        for transaction in range(transactions):
            db.execute("BEGIN")
            oracle.execute("BEGIN")
            for _ in range(operations):
                action = rng.randrange(6)
                key = rng.randrange(256)
                amount = rng.randrange(1_000_000)
                category = rng.randrange(100)
                if action == 0:
                    sql = f"INSERT INTO events VALUES ({key},{amount},{category})"
                elif action == 1:
                    sql = f"UPDATE events SET amount={amount},category={category} WHERE id={key}"
                elif action == 2:
                    sql = f"DELETE FROM events WHERE id={key}"
                elif action == 3:
                    sql = f"SELECT * FROM events WHERE id={key}"
                elif action == 4:
                    sql = f"SELECT SUM(amount) FROM events WHERE category >= {category}"
                else:
                    sql = "SELECT COUNT(*) FROM events"
                try:
                    expected = [list(row) for row in oracle.execute(sql).fetchall()]
                except sqlite3.IntegrityError:
                    try:
                        db.execute(sql)
                    except BloodDBError as exc:
                        assert "Duplicate primary key" in str(exc)
                        duplicated += 1
                    else:
                        raise AssertionError(f"duplicate accepted: {sql}")
                else:
                    checked(db, sql, expected)
                statements += 1
            # Check tentative rows before publication as well as committed rows after.
            full_check(db, oracle)
            boundary = "ROLLBACK" if rng.randrange(4) == 0 else "COMMIT"
            rolled_back += boundary == "ROLLBACK"
            db.execute(boundary)
            oracle.execute(boundary)
            full_check(db, oracle)
            if database != ":memory:" and transaction % 10 == 0:
                db.close()
                db = Connection(executable, database)
                full_check(db, oracle)
        return {"statements": statements, "transactions": transactions,
                "rollbacks": rolled_back, "duplicate_rejections": duplicated}
    finally:
        db.close()
        oracle.close()


def concurrent_writers(executable, path, workers, rounds):
    with Connection(executable, path) as db:
        db.execute(CREATE)
    verified = 0
    for round_no in range(rounds):
        barrier = threading.Barrier(workers)
        def writer(index):
            with Connection(executable, path) as db:
                checked(db, "SELECT COUNT(*) FROM events", [[round_no]])
                db.execute("BEGIN")
                key = round_no * workers + index
                db.execute(f"INSERT INTO events VALUES ({key},1,2)")
                barrier.wait(timeout=15)
                try:
                    db.execute("COMMIT")
                    return key
                except BloodDBError as exc:
                    assert "changed since it was opened" in str(exc), exc
                    db.execute("ROLLBACK")
                    return None
        with ThreadPoolExecutor(max_workers=workers) as pool:
            winners = [key for key in pool.map(writer, range(workers)) if key is not None]
        assert len(winners) == 1, winners
        with Connection(executable, path) as db:
            checked(db, "SELECT COUNT(*) FROM events", [[round_no + 1]])
            for index in range(workers):
                key = round_no * workers + index
                checked(db, f"SELECT * FROM events WHERE id={key}",
                        [[key, 1, 2]] if key == winners[0] else [])
        verified += workers
    return {"writers": verified, "races": rounds, "committed": rounds,
            "conflicts": verified - rounds}


def stale_destructive_writer(executable, path):
    with Connection(executable, path) as setup:
        setup.execute(CREATE)
        setup.execute("INSERT INTO events VALUES (1,10,2),(2,20,3)")
    with Connection(executable, path) as winner, Connection(executable, path) as stale:
        winner.execute("BEGIN")
        stale.execute("BEGIN")
        winner.execute("UPDATE events SET amount=99 WHERE id=1")
        stale.execute("DELETE FROM events WHERE id=1")
        stale.execute("UPDATE events SET category=7 WHERE id=2")
        winner.execute("COMMIT")
        try:
            stale.execute("COMMIT")
        except BloodDBError as exc:
            assert "changed since it was opened" in str(exc)
        else:
            raise AssertionError("stale destructive writer committed")
        stale.execute("ROLLBACK")
        checked(stale, "SELECT * FROM events WHERE id=1", [[1,10,2]])
        checked(stale, "SELECT * FROM events WHERE id=2", [[2,20,3]])
    with Connection(executable, path) as reopened:
        checked(reopened, "SELECT * FROM events WHERE id=1", [[1,99,2]])
        checked(reopened, "SELECT * FROM events WHERE id=2", [[2,20,3]])
    return {"conflict_rejected": True, "rollback_restored_session": True}


def crash_reopen(executable, path, rounds):
    with Connection(executable, path) as db:
        db.execute(CREATE)
    committed = set()
    for iteration in range(rounds):
        db = Connection(executable, path)
        db.execute("BEGIN")
        db.execute(f"INSERT INTO events VALUES ({iteration},17,2)")
        if iteration % 2 == 0:
            db.execute("COMMIT")
            committed.add(iteration)
        # Kill after confirmed COMMIT or while an uncommitted transaction exists.
        # This checks process-crash durability, not simulated machine power loss.
        db.abort()
        with Connection(executable, path) as reopened:
            checked(reopened, "SELECT COUNT(*) FROM events", [[len(committed)]])
            checked(reopened, f"SELECT * FROM events WHERE id={iteration}",
                    [[iteration, 17, 2]] if iteration in committed else [])
    return {"process_crashes": rounds, "acknowledged_commits": len(committed)}


def crash_during_commit(executable, path, rounds):
    with Connection(executable, path) as db:
        db.execute(CREATE)
        db.execute("BEGIN")
        for first in range(0, 100000, 1000):
            values = ",".join(f"({key},1,1)" for key in range(first, first + 1000))
            db.execute("INSERT INTO events VALUES " + values)
        db.execute("COMMIT")
    committed = 0
    old = 0
    for iteration in range(rounds):
        key = 100000 + iteration
        db = Connection(executable, path)
        db.execute("BEGIN")
        db.execute(f"INSERT INTO events VALUES ({key},2,2)")
        # Submit COMMIT without awaiting its result, then kill at varying delays.
        # Either a fully published snapshot or the preceding snapshot is valid.
        db.process.stdin.write("COMMIT\n")
        db.process.stdin.flush()
        time.sleep([0, 0.0005, 0.002, 0.01][iteration % 4])
        db.abort()
        with Connection(executable, path) as reopened:
            count = reopened.execute("SELECT COUNT(*) FROM events")[0][0]
            result = reopened.execute(f"SELECT * FROM events WHERE id={key}")
            if result:
                assert result == [[key, 2, 2]]
                committed += 1
            else:
                old += 1
            assert count == 100000 + committed
            checked(reopened, "SELECT SUM(amount) FROM events", [[100000 + 2 * committed]])
    return {"interrupted_commit_attempts": rounds, "old_snapshot": old, "new_snapshot": committed}


def migration(executable, directory):
    source, exported = directory / "source.csv", directory / "export.csv"
    source.write_text("id,amount,category\n0,0,0\n42,18446744073709551615,3\n", encoding="utf8")
    path = directory / "migration.bdb"
    assert import_csv(executable, path, source, batch=1) == 2
    assert export_csv(executable, path, exported, batch=1) == 2
    assert source.read_text() == exported.read_text()
    original = path.read_bytes()
    source.write_text("id,amount,category\n1,2,3\n42,3,4\n")
    try:
        import_csv(executable, path, source, batch=1)
    except BloodDBError:
        pass
    else:
        raise AssertionError("duplicate import succeeded")
    assert path.read_bytes() == original, "failed import changed the committed file"
    source.write_text("id,amount,category\n1,2,3\n2,-1,4\n")
    try:
        import_csv(executable, path, source, batch=1)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid integer import succeeded")
    assert path.read_bytes() == original
    sqlite_path = directory / "source.sqlite"
    with sqlite3.connect(sqlite_path) as conn:
        conn.execute(CREATE)
        conn.executemany("INSERT INTO events VALUES (?,?,?)", [(7, 30, 50), (11, 22, 4)])
    source_bytes = sqlite_path.read_bytes()
    sqlite_target = directory / "sqlite-import.bdb"
    assert import_sqlite(executable, sqlite_target, sqlite_path) == 2
    assert sqlite_path.read_bytes() == source_bytes
    with Connection(executable, sqlite_target) as db:
        checked(db, "SELECT * FROM events WHERE id=7", [[7, 30, 50]])
        checked(db, "SELECT * FROM events WHERE id=11", [[11, 22, 4]])
    return {"exported_rows": 2, "atomic_failed_imports": 2, "sqlite_imported_rows": 2}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("--seed", type=int, default=713)
    parser.add_argument("--transactions", type=int, default=200)
    parser.add_argument("--operations", type=int, default=30)
    parser.add_argument("--writers", type=int, default=4)
    parser.add_argument("--races", type=int, default=20)
    parser.add_argument("--crashes", type=int, default=30)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if not (1 <= args.transactions <= 10000 and 1 <= args.operations <= 1000
            and 2 <= args.writers <= 16 and 1 <= args.races <= 1000 and 1 <= args.crashes <= 1000):
        parser.error("workload outside bounded test limits")
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="blooddb-stress-") as tmp:
        root = Path(tmp)
        result = {
            "seed": args.seed,
            "memory": differential(args.executable, ":memory:", args.seed, args.transactions, args.operations),
            "persistent": differential(args.executable, root / "mixed.bdb", args.seed + 1, args.transactions, args.operations),
            "writer_races": concurrent_writers(args.executable, root / "race.bdb", args.writers, args.races),
            "stale_destructive_writer": stale_destructive_writer(args.executable, root / "stale-crud.bdb"),
            "process_crash_recovery": crash_reopen(args.executable, root / "crash.bdb", args.crashes),
            "in_flight_commit_recovery": crash_during_commit(args.executable, root / "in-flight.bdb", min(args.crashes, 40)),
            "csv_migration": migration(args.executable, root),
        }
    result["seconds"] = round(time.monotonic() - start, 3)
    result["status"] = "passed"
    output = json.dumps(result, indent=2)
    print(output)
    if args.json:
        args.json.write_text(output + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
