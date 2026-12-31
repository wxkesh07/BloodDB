#!/usr/bin/env python3
"""Compare durable write paths in alternating pairs, with an identical-binary control."""
import argparse
import hashlib
import json
import math
import platform
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from blooddb_client import Connection


def ms(action):
    start = time.perf_counter_ns()
    result = action()
    return (time.perf_counter_ns() - start) / 1e6, result


def stats(values):
    ordered = sorted(values)
    return {
        "p50": statistics.median(ordered),
        "p95": ordered[math.ceil(len(ordered) * .95) - 1],
        "p99": ordered[math.ceil(len(ordered) * .99) - 1],
        "max": ordered[-1],
    }


def trial(exe, path, rows, commits, seed, batch):
    rng = random.Random(seed)
    order = list(range(rows))
    rng.shuffle(order)
    keys = rng.sample(order, commits)
    with Connection(exe, path, mode="general", timeout=120) as c:
        c.execute("CREATE TABLE events(id INT PRIMARY KEY, amount INT, category INT)")
        c.execute("BEGIN")
        start = time.perf_counter_ns()
        for i in range(0, rows, batch):
            c.execute("INSERT INTO events VALUES " + ",".join(
                f"({k},{k % 1000},{k % 100})" for k in order[i:i+batch]))
        insert_ms = (time.perf_counter_ns() - start) / 1e6
        commit_ms, _ = ms(lambda: c.execute("COMMIT"))
        samples = [ms(lambda k=k: c.execute(
            f"UPDATE events SET amount=-1 WHERE id={k}"))[0] for k in keys]
    expected = sum(k % 1000 for k in range(rows)) - sum(k % 1000 + 1 for k in keys)
    with Connection(exe, path, mode="general", timeout=120) as c:
        assert c.execute("SELECT COUNT(*),SUM(amount) FROM events") == [[rows, expected]]
        for k in keys:
            assert c.execute(f"SELECT amount FROM events WHERE id={k}") == [[-1]]
    return {"load_ms": insert_ms + commit_ms, "insert_ms": insert_ms,
            "load_commit_ms": commit_ms, "update_ms": samples, "update_stats_ms": stats(samples),
            "verified_updated_keys": commits, "verified_row_count": rows}


def summarize(pairs):
    result = {}
    for label in ("a", "b"):
        records = [p[label] for p in pairs]
        result[label] = {k: statistics.median(r[k] for r in records)
                         for k in ("load_ms", "insert_ms", "load_commit_ms")}
        result[label]["update_pooled_ms"] = stats([v for r in records for v in r["update_ms"]])
        result[label]["median_trial_max_ms"] = statistics.median(
            r["update_stats_ms"]["max"] for r in records)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before", type=Path, required=True)
    p.add_argument("--after", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--pairs", type=int, default=8)
    p.add_argument("--controls", type=int, default=4)
    p.add_argument("--rows", type=int, default=100000)
    p.add_argument("--commits", type=int, default=300)
    p.add_argument("--batch", type=int, default=500)
    p.add_argument("--seed", type=int, default=1701)
    a = p.parse_args()
    if min(a.pairs, a.controls, a.rows, a.commits, a.batch) <= 0 or a.commits > a.rows:
        p.error("positive counts required; commits must not exceed rows")
    before, after = a.before.resolve(), a.after.resolve()
    a.output.parent.mkdir(parents=True, exist_ok=True)
    report = {"host": platform.platform(), "rows": a.rows, "commits_per_trial": a.commits,
              "batch": a.batch, "seed": a.seed,
              "sha256": {k: hashlib.sha256(v.read_bytes()).hexdigest() for k,v in
                         (("before",before),("after",after))}, "comparison": [], "control": []}
    # Interleave control pairs among comparison pairs. Each pair uses identical data.
    schedule = []
    for i in range(max(a.pairs, a.controls)):
        if i < a.pairs: schedule.append(("comparison", i))
        if i < a.controls: schedule.append(("control", i))
    for kind, i in schedule:
        exes = {"a": before, "b": after if kind == "comparison" else before}
        seed = a.seed + i + (10000 if kind == "control" else 0)
        pair = {"seed": seed}
        order = ("a","b") if i % 2 == 0 else ("b","a")
        for label in order:
            with tempfile.TemporaryDirectory(dir=a.output.parent.resolve()) as tmp:
                pair[label] = trial(exes[label], Path(tmp)/"db.bdb", a.rows, a.commits, seed,a.batch)
        report[kind].append(pair)
        print(kind, i+1, "load", *(round(pair[x]["load_ms"],2) for x in ("a","b")),
              "p99", *(round(pair[x]["update_stats_ms"]["p99"],3) for x in ("a","b")), flush=True)
    report["summary"] = {k: summarize(report[k]) for k in ("comparison","control")}
    a.output.write_text(json.dumps(report, indent=2)+"\n")


if __name__ == "__main__":
    main()
