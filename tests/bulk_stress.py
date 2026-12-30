#!/usr/bin/env python3
"""Load and reopen a large persistent BloodDB, then verify every row exactly."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from blooddb_client import Connection
from migrate_csv import CREATE


def row(index):
    return [index * 17, (index * 37) % 100000, index % 100]


def run(executable, rows, batch, lookups, seed):
    rng = random.Random(seed)
    with tempfile.TemporaryDirectory(prefix="blooddb-bulk-") as tmp:
        database = Path(tmp) / "bulk.bdb"
        start = time.perf_counter()
        with Connection(executable, database, timeout=120) as db:
            db.execute(CREATE)
            db.execute("BEGIN")
            # Shuffle insertion order within batches and use sparse primary keys.
            for first in range(0, rows, batch):
                indices = list(range(first, min(rows, first + batch)))
                rng.shuffle(indices)
                values = ",".join(f"({id_},{amount},{category})" for id_, amount, category in map(row, indices))
                db.execute("INSERT INTO events VALUES " + values)
            assert db.execute("SELECT COUNT(*) FROM events") == [[rows]]
            db.execute("COMMIT")
        load = time.perf_counter() - start
        size = database.stat().st_size
        with database.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        start = time.perf_counter()
        with Connection(executable, database, timeout=120) as db:
            assert db.execute("SELECT COUNT(*) FROM events") == [[rows]]
            reopen = time.perf_counter() - start
            start = time.perf_counter()
            for _ in range(lookups):
                index = rng.randrange(rows)
                assert db.execute(f"SELECT * FROM events WHERE id={index * 17}") == [row(index)]
            assert db.execute("SELECT * FROM events WHERE id=1") == []
            point = time.perf_counter() - start
            start = time.perf_counter()
            expected_sum = sum((index * 37) % 100000 for index in range(rows) if index % 100 >= 50)
            assert db.execute("SELECT COALESCE(SUM(amount),0) FROM events WHERE category >= 50") == [[expected_sum]]
            aggregation = time.perf_counter() - start
            start = time.perf_counter()
            seen = bytearray(rows)
            verified = 0
            for offset in range(0, rows, batch):
                page = db.execute(f"SELECT * FROM events LIMIT {batch} OFFSET {offset}")
                assert len(page) == min(batch, rows - offset)
                for actual in page:
                    id_ = actual[0]
                    index, remainder = divmod(id_, 17)
                    assert not remainder and 0 <= index < rows
                    assert actual == row(index), (actual, row(index))
                    assert not seen[index], ("duplicate row", id_)
                    seen[index] = 1
                    verified += 1
            assert verified == rows and all(seen)
            full = time.perf_counter() - start
        return {"status": "passed", "rows": rows, "point_lookups": lookups,
                "full_rows_verified": verified, "seed": seed, "batch": batch,
                "snapshot_bytes": size, "snapshot_sha256": digest,
                "seconds": {"load_and_commit": round(load, 3), "reopen_count": round(reopen, 3),
                            "point_lookups": round(point, 3), "aggregate_including_oracle": round(aggregation, 3),
                            "full_scan_and_verification": round(full, 3)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("--rows", type=int, default=1_000_000)
    parser.add_argument("--batch", type=int, default=10000)
    parser.add_argument("--lookups", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=713)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    if not 1 <= args.rows <= 10_000_000 or not 1 <= args.batch <= 100000 or not 1 <= args.lookups <= 100000:
        parser.error("invalid workload bounds")
    result = run(args.executable, args.rows, args.batch, args.lookups, args.seed)
    output = json.dumps(result, indent=2)
    print(output)
    if args.json:
        args.json.write_text(output + "\n")


if __name__ == "__main__":
    main()
