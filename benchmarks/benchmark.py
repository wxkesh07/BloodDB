#!/usr/bin/env python3
"""Run repeatable in-memory database benchmarks with verified results."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import sqlite3
import statistics
import subprocess
import sys
import time


ROOT = Path(__file__).resolve().parents[1]
METRICS = ("insert_ns", "lookup_ns", "scan_ns")


def elapsed(function):
    start = time.perf_counter_ns()
    result = function()
    return time.perf_counter_ns() - start, result


def expected_results(rows, lookups, threshold):
    return {
        "rows": rows,
        "lookup_checksum": sum(((i * 7919) % rows) * 37 % 100000 for i in range(lookups)),
        "scan_checksum": sum(i * 37 % 100000 for i in range(rows) if i % 100 >= threshold),
    }


def create_input(connection, engine, rows):
    if engine == "SQLite":
        connection.execute("""
            CREATE TEMP TABLE staged AS
            WITH RECURSIVE numbers(i) AS (
                SELECT 0 UNION ALL SELECT i + 1 FROM numbers WHERE i + 1 < ?
            )
            SELECT i AS id, (i * 37) % 100000 AS amount, i % 100 AS category FROM numbers
            """, (rows,))
    else:
        connection.execute("""
            CREATE TEMP TABLE staged AS
            SELECT i AS id, (i * 37) % 100000 AS amount, i % 100 AS category
            FROM range(?) AS t(i)
            """, [rows])


def sql_sample(connection, engine, args, keys):
    if engine == "DuckDB":
        connection.execute("SET threads=1")
    create_input(connection, engine, args.rows)
    id_type = "INTEGER" if engine == "SQLite" else "BIGINT"
    connection.execute(f"""
        CREATE TABLE events (
            id {id_type} PRIMARY KEY,
            amount BIGINT NOT NULL,
            category BIGINT NOT NULL
        )
        """)

    def insert_rows():
        connection.execute("BEGIN TRANSACTION")
        connection.execute("INSERT INTO events SELECT id, amount, category FROM staged")
        connection.execute("COMMIT")

    insert_ns, _ = elapsed(insert_rows)
    connection.execute("DROP TABLE staged")

    def point_lookups():
        total = 0
        for key in keys:
            total += connection.execute("SELECT amount FROM events WHERE id = ?", (key,)).fetchone()[0]
        return total

    lookup_ns, lookup_checksum = elapsed(point_lookups)

    def filtered_scan():
        return connection.execute(
            "SELECT COALESCE(SUM(amount), 0) FROM events WHERE category >= ?",
            (args.threshold,),
        ).fetchone()[0]

    scan_ns, scan_checksum = elapsed(filtered_scan)

    # A set-oriented SQL lookup avoids one client API call per key.
    connection.execute("CREATE TEMP TABLE lookup_keys (id BIGINT NOT NULL)")
    connection.executemany("INSERT INTO lookup_keys VALUES (?)", [(key,) for key in keys])

    def batched_lookups():
        return connection.execute("""
            SELECT COALESCE(SUM(events.amount), 0)
            FROM lookup_keys JOIN events ON lookup_keys.id = events.id
            """).fetchone()[0]

    batch_lookup_ns, batch_lookup_checksum = elapsed(batched_lookups)
    return {
        "rows": connection.execute("SELECT COUNT(*) FROM events").fetchone()[0],
        "insert_ns": insert_ns,
        "lookup_ns": lookup_ns,
        "scan_ns": scan_ns,
        "lookup_checksum": lookup_checksum,
        "scan_checksum": scan_checksum,
        "batch_lookup_ns": batch_lookup_ns,
        "batch_lookup_checksum": batch_lookup_checksum,
    }


def blood_sample(args):
    command = [*args.launcher_arg, str(args.blooddb), "benchmark", str(args.rows),
               str(args.lookups), str(args.threshold)]
    completed = subprocess.run(command, cwd=ROOT, check=True, text=True, capture_output=True)
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"Invalid BloodDB benchmark output: {completed.stdout!r}") from error


def validate(engine, sample, expected):
    for key, value in expected.items():
        if sample.get(key) != value:
            raise RuntimeError(f"{engine} {key}: expected {value}, received {sample.get(key)}")
    if "batch_lookup_checksum" in sample and sample["batch_lookup_checksum"] != expected["lookup_checksum"]:
        raise RuntimeError(f"{engine} batched lookup checksum did not match")
    for metric in METRICS + ("batch_lookup_ns",):
        if metric in sample or metric in METRICS:
            value = sample.get(metric)
            if type(value) is not int or value < 0:
                raise RuntimeError(f"{engine} {metric}: invalid elapsed time {value!r}")


def source_digest():
    digest = hashlib.sha256()
    for path in sorted(ROOT.rglob("*.blood")):
        if any(part.startswith(".") for part in path.relative_to(ROOT).parts):
            continue
        digest.update(path.relative_to(ROOT).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def git_info(*arguments):
    try:
        return subprocess.check_output(["git", *arguments], cwd=ROOT, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def processor_name():
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        for line in cpuinfo.read_text().splitlines():
            if line.startswith("model name"):
                return line.partition(":")[2].strip()
    return platform.processor() or os.environ.get("PROCESSOR_IDENTIFIER")


def compiler_pin():
    manifest = (ROOT / "package.blood").read_text(encoding="utf-8")
    match = re.search(r'toolchain:\s*"([^"]+)"', manifest)
    return match.group(1) if match else None


def medians(samples):
    return {
        metric: statistics.median(sample[metric] for sample in samples)
        for metric in METRICS + ("batch_lookup_ns",)
        if metric in samples[0]
    }


def markdown(report, raw_filename=None):
    config, machine = report["config"], report["environment"]
    rows, lookups = config["rows"], config["lookups"]
    lines = [
        "# Benchmark results",
        "",
        f"{rows:,} rows, {lookups:,} point lookups, category threshold {config['threshold']}, "
        f"{config['repeat']} recorded trials, and {config['warmup']} warmup trial(s) per engine.",
        "",
        "All times are median milliseconds. Every recorded result matched the expected row count and checksums.",
        "",
        "| Engine | Insert (ms) | Point lookups (ms) | Batched lookup (ms) | Filtered sum (ms) |",
        "|---|---:|---:|---:|---:|",
    ]
    for name, measurements in report["engines"].items():
        values = measurements["median_ns"]
        cells = [f"{values[key] / 1_000_000:,.3f}" if key in values else "—"
                 for key in ("insert_ns", "lookup_ns", "batch_lookup_ns", "scan_ns")]
        lines.append(f"| {name} | {' | '.join(cells)} |")
    lines.extend([
        "",
        "## Conditions",
        "",
        "- In-memory, fixed-schema workload. The SQL engines use a primary-key index and explicit insert transactions.",
        "- Input generation and process startup are outside the timers. The SQL engines insert from a staged relation.",
        "- BloodDB uses its native engine API. The SQL engines use the Python SQL APIs. Their point lookup times include one API call and SQL execution per key.",
        "- The batched lookup column for the SQL engines uses one set-oriented query and preloaded keys. It provides an additional comparison with lower client overhead.",
        "- The filtered sum is a single query. The reported times do not include result formatting.",
        "- The prototype has no durable transactions, so these figures measure memory-resident operations only. They do not establish overall database performance or ACID equivalence.",
        "- DuckDB uses one execution thread. Trials use fresh databases and rotate engine order.",
        "",
        "## Environment",
        "",
        f"- Platform: {machine['platform']}",
        f"- CPU: {machine['processor'] or 'not reported'} ({machine['logical_cpu_count']} logical CPUs)",
        f"- Python: {machine['python']}",
        f"- Blood compiler pin: {machine['blood_toolchain_pin'] or 'not available'}",
        f"- SQLite: {machine['sqlite']}",
        f"- DuckDB: {machine['duckdb']}",
        f"- Measured at: {machine['timestamp_utc']}",
        f"- BloodDB binary SHA-256: `{machine['blooddb_sha256'] or 'not recorded'}`",
        f"- Blood source SHA-256: `{machine['blood_source_sha256']}`",
        f"- Git commit at run time: `{machine['git_commit'] or 'not available'}`",
        f"- Uncommitted engine or harness changes at run time: {'yes' if machine['git_status'] else 'no recorded changes'}",
        "",
    ])
    if raw_filename:
        lines.extend([f"See `{raw_filename}` for individual trials, configuration, and result checksums.", ""])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blooddb", type=Path, help="Path to the compiled BloodDB executable")
    parser.add_argument("--launcher-arg", action="append", default=[], help="Prepend one argument to the BloodDB command")
    parser.add_argument("--baseline-only", action="store_true", help="Run only SQLite and DuckDB")
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--lookups", type=int, default=1_000)
    parser.add_argument("--threshold", type=int, default=50)
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--json-output", type=Path)
    parser.add_argument("--markdown-output", type=Path)
    args = parser.parse_args()
    if not 1 <= args.rows <= 10_000_000 or not 1 <= args.lookups <= 10_000_000 or args.repeat < 1 or args.warmup < 0 or not 0 <= args.threshold <= 100:
        parser.error("Rows and lookups must be between 1 and 10000000. Repeat must be positive. Warmup must be nonnegative. Threshold must be between 0 and 100.")
    if not args.baseline_only and args.blooddb is None:
        parser.error("Specify --blooddb or explicitly select --baseline-only")
    if args.blooddb is not None:
        args.blooddb = args.blooddb.resolve()
        if not args.blooddb.is_file() and not args.launcher_arg:
            parser.error(f"BloodDB executable does not exist: {args.blooddb}")

    try:
        import duckdb
    except ImportError:
        parser.error("Install DuckDB using: python -m pip install -r benchmarks/requirements.txt")

    keys = [(i * 7919) % args.rows for i in range(args.lookups)]
    expected = expected_results(args.rows, args.lookups, args.threshold)
    engines = ["SQLite", "DuckDB"]
    if not args.baseline_only:
        engines.insert(0, "BloodDB")
    recorded = {name: [] for name in engines}

    for trial in range(args.warmup + args.repeat):
        ordered = engines[trial % len(engines):] + engines[:trial % len(engines)]
        for engine in ordered:
            if engine == "BloodDB":
                sample = blood_sample(args)
            else:
                connection = (sqlite3.connect(":memory:", isolation_level=None) if engine == "SQLite"
                              else duckdb.connect(":memory:"))
                try:
                    sample = sql_sample(connection, engine, args, keys)
                finally:
                    connection.close()
            validate(engine, sample, expected)
            if trial >= args.warmup:
                recorded[engine].append(sample)
            label = f"Warmup {trial + 1}" if trial < args.warmup else f"Trial {trial - args.warmup + 1}"
            print(f"{label}: {engine} verified", file=sys.stderr)

    binary_digest = None
    if args.blooddb is not None and args.blooddb.is_file():
        with args.blooddb.open("rb") as file:
            binary_digest = hashlib.file_digest(file, "sha256").hexdigest()
    report = {
        "config": {name: getattr(args, name) for name in ("rows", "lookups", "threshold", "repeat", "warmup")},
        "expected": expected,
        "environment": {
            "platform": platform.platform(),
            "processor": processor_name(),
            "logical_cpu_count": os.cpu_count(),
            "python": platform.python_version(),
            "blood_toolchain_pin": compiler_pin(),
            "sqlite": sqlite3.sqlite_version,
            "duckdb": duckdb.__version__,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "blooddb_sha256": binary_digest,
            "blood_source_sha256": source_digest(),
            "git_commit": git_info("rev-parse", "HEAD"),
            "git_status": git_info("status", "--porcelain", "--", "*.blood", "benchmarks/benchmark.py", "benchmarks/requirements.txt"),
        },
        "engines": {name: {"median_ns": medians(samples), "samples": samples}
                    for name, samples in recorded.items()},
    }
    if args.json_output:
        args.json_output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    output = markdown(report, args.json_output.name if args.json_output else None)
    if args.markdown_output:
        args.markdown_output.write_text(output, encoding="utf-8")
    print(output)


if __name__ == "__main__":
    main()
