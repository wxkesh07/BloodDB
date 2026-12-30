#!/usr/bin/env python3
"""Compare SQL and file-backed transactions through a common line protocol."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time

from benchmark import ROOT, compiler_pin, git_info, processor_name, source_digest


SCHEMA = "CREATE TABLE events (id INTEGER PRIMARY KEY, amount BIGINT NOT NULL, category BIGINT NOT NULL)"
METRICS = (
    ("load_transaction_ns", "Load transaction"),
    ("insert_ns", "Insert SQL"),
    ("commit_ns", "Load COMMIT"),
    ("lookup_ns", "Point SQL"),
    ("scan_ns", "Filtered SUM"),
    ("small_commit_ns", "Single-row COMMIT"),
    ("rollback_ns", "ROLLBACK"),
    ("reopen_ns", "Reopen + count"),
)


def run_worker(engine, path):
    """Expose the same request boundary for the SQL baselines."""
    if engine == "SQLite":
        connection = sqlite3.connect(path, isolation_level=None)
        mode = connection.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
        connection.execute("PRAGMA synchronous=EXTRA")
        synchronous = connection.execute("PRAGMA synchronous").fetchone()[0]
        if mode.lower() != "delete" or synchronous != 3:
            connection.close()
            raise RuntimeError("SQLite durability settings did not take effect")
    elif engine == "DuckDB":
        import duckdb

        connection = duckdb.connect(path, config={"threads": 1})
    else:
        raise ValueError(f"Unknown engine: {engine}")

    try:
        for line in sys.stdin:
            try:
                query = connection.execute(line.strip())
                rows = query.fetchall() if line.lstrip().upper().startswith("SELECT") else []
                response = {"ok": True, "rows": rows, "error": ""}
            except Exception as error:
                response = {"ok": False, "rows": [], "error": str(error)}
            print(json.dumps(response, separators=(",", ":")), flush=True)
    finally:
        connection.close()


class SqlClient:
    """Launch a persistent SQL session with one request and response per line."""

    def __init__(self, engine, path, blooddb):
        self.engine = engine
        self.path = path
        if engine == "BloodDB":
            command = [str(blooddb), "sql", str(path)]
        else:
            command = [sys.executable, str(Path(__file__).resolve()), "--worker", engine, str(path)]
        self.stderr = tempfile.TemporaryFile(mode="w+t", encoding="utf-8")
        try:
            self.process = subprocess.Popen(
                command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=self.stderr, text=True, encoding="utf-8", bufsize=1,
            )
        except BaseException:
            self.stderr.close()
            raise

    def execute(self, statement):
        assert "\n" not in statement and "\r" not in statement
        try:
            self.process.stdin.write(statement + "\n")
            self.process.stdin.flush()
            line = self.process.stdout.readline()
        except BrokenPipeError as error:
            raise RuntimeError(f"{self.engine} process stopped: {self.diagnostics()}") from error
        if not line:
            raise RuntimeError(f"{self.engine} closed its output: {self.diagnostics()}")
        try:
            response = json.loads(line)
        except json.JSONDecodeError as error:
            raise RuntimeError(f"Unexpected {self.engine} response: {line!r}") from error
        if response.get("ok") is not True:
            raise RuntimeError(f"{self.engine} rejected {statement[:100]!r}: {response.get('error')}")
        rows = response.get("rows")
        if not isinstance(rows, list):
            raise RuntimeError(f"Invalid {self.engine} SQL result: {response!r}")
        return rows

    def scalar(self, statement):
        rows = self.execute(statement)
        if len(rows) != 1 or len(rows[0]) != 1 or type(rows[0][0]) is not int:
            raise RuntimeError(f"Expected an integer result from {self.engine}: {rows!r}")
        return rows[0][0]

    def diagnostics(self):
        self.stderr.seek(0)
        return self.stderr.read().strip()

    def close(self):
        if self.stderr.closed:
            return
        try:
            try:
                self.process.stdin.close()
            except BrokenPipeError:
                pass
            try:
                exit_code = self.process.wait(timeout=30)
            except subprocess.TimeoutExpired as error:
                self.process.kill()
                self.process.wait()
                raise RuntimeError(f"{self.engine} did not exit after EOF") from error
            if exit_code != 0:
                raise RuntimeError(f"{self.engine} exited with {exit_code}: {self.diagnostics()}")
        finally:
            self.process.stdout.close()
            self.stderr.close()

    def abort(self):
        """Interrupt the child without allowing an end-of-session cleanup."""
        if self.process.poll() is not None:
            raise RuntimeError(f"{self.engine} exited before the interruption test")
        try:
            self.process.kill()
            self.process.wait(timeout=30)
        finally:
            try:
                self.process.stdin.close()
            except BrokenPipeError:
                pass
            self.process.stdout.close()
            self.stderr.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            self.close()
        except Exception:
            if exc_type is None:
                raise


def prepare_input(rows, batch_size, order):
    ids = list(range(rows)) if order == "shuffled" else range(rows)
    if order == "shuffled":
        random.Random(42).shuffle(ids)
    statements = []
    for start in range(0, rows, batch_size):
        values = ",".join(f"({i},{i * 37 % 100000},{i % 100})" for i in ids[start:start + batch_size])
        statements.append("INSERT INTO events VALUES " + values)
    return statements


def peak_resident_kib(pid):
    # Linux reports the lifetime high-water resident set for the worker process.
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1])
    except (OSError, ValueError):
        pass
    return None


def expect(actual, expected, context):
    if actual != expected:
        raise RuntimeError(f"{context}: expected {expected!r}, received {actual!r}")


def elapsed(function):
    start = time.perf_counter_ns()
    result = function()
    return time.perf_counter_ns() - start, result


def check_process_interruption(engine, directory, blooddb):
    path = directory / "interruption.db"
    with SqlClient(engine, path, blooddb) as client:
        client.execute(SCHEMA)
        client.execute("BEGIN")
        client.execute("INSERT INTO events VALUES (1,123,50)")
        client.execute("COMMIT")
        client.execute("BEGIN")
        client.execute("INSERT INTO events VALUES (2,456,75)")
        expect(client.scalar("SELECT COUNT(*) FROM events"), 2, "Interrupted transaction count")
        client.abort()
    with SqlClient(engine, path, blooddb) as recovered:
        expect(recovered.scalar("SELECT COUNT(*) FROM events"), 1, "Recovered database count")
        expect(recovered.scalar("SELECT amount FROM events WHERE id = 1"), 123, "Previously committed row")
        expect(recovered.execute("SELECT amount FROM events WHERE id = 2"), [], "Interrupted transaction row")
    return True


def sample(engine, directory, args, statements, keys, expected):
    path = directory / "events.db"
    count_sql = "SELECT COUNT(*) FROM events"
    filtered_sql = f"SELECT COALESCE(SUM(amount),0) FROM events WHERE category >= {args.threshold}"
    measurements = {}
    with SqlClient(engine, path, args.blooddb) as client:
        client.execute(SCHEMA)
        expect(client.scalar(count_sql), 0, "Initial row count")

        start = time.perf_counter_ns()
        client.execute("BEGIN")
        insert_start = time.perf_counter_ns()
        for statement in statements:
            client.execute(statement)
        measurements["insert_ns"] = time.perf_counter_ns() - insert_start
        measurements["commit_ns"], _ = elapsed(lambda: client.execute("COMMIT"))
        measurements["load_transaction_ns"] = time.perf_counter_ns() - start
        expect(client.scalar(count_sql), args.rows, "Committed row count")

        def point_reads():
            total = 0
            for key in keys:
                amount = client.scalar(f"SELECT amount FROM events WHERE id = {key}")
                expect(amount, key * 37 % 100000, f"Point lookup for key {key}")
                total += amount
            return total

        measurements["lookup_ns"], lookup_checksum = elapsed(point_reads)
        expect(lookup_checksum, expected["lookup_checksum"], "Point lookup checksum")
        measurements["scan_ns"], scan_checksum = elapsed(lambda: client.scalar(filtered_sql))
        expect(scan_checksum, expected["scan_checksum"], "Filtered SUM")

        client.execute("BEGIN")
        client.execute(f"INSERT INTO events VALUES ({args.rows},77,99)")
        measurements["small_commit_ns"], _ = elapsed(lambda: client.execute("COMMIT"))
        expect(client.scalar(count_sql), args.rows + 1, "Single-row COMMIT count")

        client.execute("BEGIN")
        client.execute(f"INSERT INTO events VALUES ({args.rows + 1},88,99)")
        expect(client.scalar(count_sql), args.rows + 2, "Uncommitted row count")
        measurements["rollback_ns"], _ = elapsed(lambda: client.execute("ROLLBACK"))
        expect(client.scalar(count_sql), args.rows + 1, "Rollback count")
        expect(client.execute(f"SELECT amount FROM events WHERE id = {args.rows + 1}"), [], "Rolled back row")

        measurements["worker_peak_resident_kib"] = peak_resident_kib(client.process.pid)
        measurements["close_ns"], _ = elapsed(client.close)

    reopen_start = time.perf_counter_ns()
    with SqlClient(engine, path, args.blooddb) as reopened:
        reopened_count = reopened.scalar(count_sql)
        measurements["reopen_ns"] = time.perf_counter_ns() - reopen_start
        expect(reopened_count, args.rows + 1, "Reopened row count")
        expect(reopened.scalar(f"SELECT amount FROM events WHERE id = {args.rows}"), 77, "Reopened committed row")
        expect(reopened.execute(f"SELECT amount FROM events WHERE id = {args.rows + 1}"), [], "Reopened rolled back row")
        reopened_checksum = reopened.scalar(filtered_sql)
        extra_amount = 77 if args.threshold <= 99 else 0
        expect(reopened_checksum, expected["scan_checksum"] + extra_amount, "Reopened filtered SUM")

    measurements.update({
        "rows": args.rows,
        "lookup_checksum": lookup_checksum,
        "scan_checksum": scan_checksum,
        "reopened_rows": reopened_count,
        "reopened_scan_checksum": reopened_checksum,
        "rollback_verified": True,
        "closed_database_bytes": sum(file.stat().st_size for file in directory.iterdir() if file.is_file()),
    })
    return measurements


def markdown(report, raw_filename):
    config = report["config"]
    environment = report["environment"]
    labels = [label for _, label in METRICS]
    lines = [
        "# SQL and persistent storage benchmark",
        "",
        f"{config['rows']:,} rows, {config['lookups']:,} point reads, {config['batch_size']:,} rows per INSERT, category threshold {config['threshold']}, and {config['order']} key insertion order.",
        f"The harness uses {config['repeat']} recorded trials and {config['warmup']} warmup trial(s) per engine.",
        "All recorded trials passed the result, transaction, rollback and reopen checks.",
        "Every engine also passed a separate forced-process-interruption check.",
        "",
        "All times are median milliseconds.",
        "",
        "| Engine | " + " | ".join(labels) + " |",
        "|---|" + "---:|" * len(labels),
    ]
    for engine, data in report["engines"].items():
        cells = [f"{data['median_ns'][metric] / 1_000_000:,.3f}" for metric, _ in METRICS]
        lines.append(f"| {engine} | {' | '.join(cells)} |")
    if "BloodDB" in report["engines"]:
        lines += [
            "",
            "## Relative performance",
            "",
            "Values above 1.00 indicate a lower BloodDB median time. Values below 1.00 indicate a higher BloodDB median time.",
            "",
            "| Operation | SQLite time / BloodDB time | DuckDB time / BloodDB time |",
            "|---|---:|---:|",
        ]
        blood_times = report["engines"]["BloodDB"]["median_ns"]
        for metric, label in METRICS:
            cells = [f"{report['engines'][name]['median_ns'][metric] / blood_times[metric]:.2f}×" for name in ("SQLite", "DuckDB")]
            lines.append(f"| {label} | {' | '.join(cells)} |")
    lines += ["", "| Engine | Close (ms) | Files after close (KiB) | Peak worker RSS (MiB) |", "|---|---:|---:|---:|"]
    for engine, data in report["engines"].items():
        resident = data["median_worker_peak_resident_kib"]
        resident_text = f"{resident / 1024:,.1f}" if resident is not None else "—"
        lines.append(f"| {engine} | {data['median_ns']['close_ns'] / 1_000_000:,.3f} | {data['median_closed_database_bytes'] / 1024:,.1f} | {resident_text} |")
    lines += [
        "",
        "## Conditions",
        "",
        "- All engines execute identical SQL statements against fresh file databases on the same host filesystem. The input rows and statement strings are deterministic.",
        "- BloodDB writes a full checksummed snapshot on each write commit. It flushes the staged file, atomically replaces the database file and flushes the parent directory.",
        "- SQLite uses the DELETE rollback journal and synchronous EXTRA. DuckDB uses its default file-backed commit behavior and one execution thread.",
        "- The client uses one persistent child process per open database. BloodDB responds directly to SQL over standard input and output. The SQLite and DuckDB worker adapters call their Python APIs and return the same JSON response structure.",
        "- Timed SQL operations include text parsing, execution, inter-process communication and response parsing. Input construction and initial schema creation are outside the load timing.",
        "- A load transaction consists of BEGIN, all INSERT statements, and COMMIT. The report also gives the initial load COMMIT time and a COMMIT that adds one row to an existing database.",
        "- Point reads use one SELECT per key. The filtered sum uses one SELECT. The harness verifies independent expected checksums.",
        "- The rollback check inserts a row inside a transaction and confirms its absence before and after reopen. The harness also verifies the single-row commit after reopen.",
        "- The interruption check commits one row, starts another transaction, and abruptly terminates the database process. After reopen, it verifies the first row and the absence of the uncommitted row. This check is outside the timed trials.",
        "- Reopen timing includes a new process launch, database open and the first COUNT query. The report gives close time separately because engines can perform additional I/O at close.",
        "- File size includes all regular files left in each database directory after clean close. The operating system page cache stays enabled.",
        "- Peak worker RSS is the Linux VmHWM value before the first close. It includes the engine, runtime and worker adapter. This metric excludes the parent harness and reports no value on hosts that lack /proc.",
        "- These results cover the implemented fixed-schema SQL subset and clean reopen behavior. They establish neither crash recovery under power loss nor feature parity with either SQL baseline.",
        "",
        "## Environment",
        "",
        f"- Platform: {environment['platform']}",
        f"- CPU: {environment['processor']} ({environment['logical_cpu_count']} logical CPUs)",
        f"- Python: {environment['python']}",
        f"- Blood compiler: {environment['blood_toolchain_pin']}",
        f"- SQLite: {environment['sqlite']}",
        f"- DuckDB: {environment['duckdb']}",
        f"- Temporary database directory: `{environment['temp_directory']}`",
        f"- Measured at (UTC): {environment['timestamp_utc']}",
        f"- BloodDB binary SHA-256: `{environment['blooddb_sha256']}`",
        f"- Blood source SHA-256: `{environment['blood_source_sha256']}`",
        f"- Git commit at run time: `{environment['git_commit']}`",
        f"- Uncommitted engine or harness changes at run time: {'yes' if environment['git_status'] else 'no recorded changes'}",
        "",
    ]
    if raw_filename:
        lines.extend([f"See `{raw_filename}` for all recorded trials and correctness checks.", ""])
    if "regression_check" in report:
        check = report["regression_check"]
        if check["failed_metrics"]:
            status = "Failed: " + ", ".join(check["failed_metrics"])
        else:
            status = "Passed"
        lines.extend([
            "## Regression threshold", "",
            f"Baseline: `{check['baseline_report']}`. Limit: {check['limit_percent']:g}% above the matching BloodDB median.",
            f"Result: {status}.", "",
        ])
    return "\n".join(lines)


def regression_check(report, baseline_path, maximum_percent):
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    for key in ("rows", "lookups", "batch_size", "threshold", "order"):
        if baseline["config"].get(key, "sequential" if key == "order" else None) != report["config"][key]:
            raise RuntimeError(f"Regression baseline has a different workload: {key}")
    for key in ("platform", "processor", "blood_toolchain_pin"):
        if baseline["environment"][key] != report["environment"][key]:
            raise RuntimeError(f"Regression baseline has a different environment: {key}")
    previous = baseline["engines"]["BloodDB"]["median_ns"]
    current = report["engines"]["BloodDB"]["median_ns"]
    limit = 1 + maximum_percent / 100
    return {
        "baseline_report": baseline_path.name,
        "limit_percent": maximum_percent,
        "failed_metrics": [name for name, _ in METRICS if current[name] > previous[name] * limit],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blooddb", type=Path, help="Path to a BloodDB executable with SQL mode")
    parser.add_argument("--baseline-only", action="store_true", help="Run the SQLite and DuckDB workers only")
    parser.add_argument("--rows", type=int, default=10_000)
    parser.add_argument("--lookups", type=int, default=1_000)
    parser.add_argument("--batch-size", type=int, default=1_000)
    parser.add_argument("--threshold", type=int, default=50)
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--order", choices=("sequential", "shuffled"), default="sequential")
    parser.add_argument("--baseline-report", type=Path, help="Compare BloodDB timing medians with a matching JSON report")
    parser.add_argument("--max-regression-percent", type=float, default=20.0)
    parser.add_argument("--temp-directory", type=Path, help="Parent directory for fresh file-backed databases")
    parser.add_argument("--json-output", type=Path)
    parser.add_argument("--markdown-output", type=Path)
    args = parser.parse_args()
    if not 1 <= args.rows <= 10_000_000 or not 1 <= args.lookups <= 10_000_000 or not 1 <= args.batch_size <= 10_000:
        parser.error("Rows and lookups must be positive and at most 10000000. Batch size must be between 1 and 10000.")
    if not 0 <= args.threshold <= 100 or args.repeat < 1 or args.warmup < 0:
        parser.error("Threshold must be between 0 and 100. Repeat must be positive. Warmup must be nonnegative.")
    if args.max_regression_percent < 0 or (args.baseline_report and args.baseline_only):
        parser.error("A regression limit must be nonnegative and requires a BloodDB run.")
    if not args.baseline_only and (args.blooddb is None or not args.blooddb.resolve().is_file()):
        parser.error("Specify an existing BloodDB executable or explicitly select --baseline-only.")
    if args.blooddb:
        args.blooddb = args.blooddb.resolve()

    try:
        import duckdb
    except ImportError:
        parser.error("Install DuckDB using python -m pip install -r benchmarks/requirements.txt")

    statements = prepare_input(args.rows, args.batch_size, args.order)
    keys = [(i * 7919) % args.rows for i in range(args.lookups)]
    expected = {
        "lookup_checksum": sum(key * 37 % 100000 for key in keys),
        "scan_checksum": sum(i * 37 % 100000 for i in range(args.rows) if i % 100 >= args.threshold),
        "rows": args.rows,
    }
    engines = ["SQLite", "DuckDB"] if args.baseline_only else ["BloodDB", "SQLite", "DuckDB"]
    results = {engine: [] for engine in engines}
    temp_directory = args.temp_directory.resolve() if args.temp_directory else Path(tempfile.gettempdir()).resolve()
    interruption_checks = {}
    for engine in engines:
        with tempfile.TemporaryDirectory(prefix="blooddb-sql-interruption-", dir=temp_directory) as directory:
            interruption_checks[engine] = check_process_interruption(engine, Path(directory), args.blooddb)
        print(f"Process interruption: {engine} verified", file=sys.stderr)
    for trial in range(args.warmup + args.repeat):
        order = engines[trial % len(engines):] + engines[:trial % len(engines)]
        for engine in order:
            with tempfile.TemporaryDirectory(prefix="blooddb-sql-benchmark-", dir=temp_directory) as directory:
                measurements = sample(engine, Path(directory), args, statements, keys, expected)
            if trial >= args.warmup:
                results[engine].append(measurements)
            label = f"Warmup {trial + 1}" if trial < args.warmup else f"Trial {trial - args.warmup + 1}"
            print(f"{label}: {engine} verified", file=sys.stderr)

    binary_digest = None
    if args.blooddb:
        with args.blooddb.open("rb") as file:
            binary_digest = hashlib.file_digest(file, "sha256").hexdigest()
    report = {
        "config": {key: getattr(args, key) for key in ("rows", "lookups", "batch_size", "threshold", "order", "repeat", "warmup")},
        "expected": expected,
        "process_interruption_verified": interruption_checks,
        "environment": {
            "platform": platform.platform(),
            "processor": processor_name(),
            "logical_cpu_count": os.cpu_count(),
            "python": platform.python_version(),
            "blood_toolchain_pin": compiler_pin(),
            "sqlite": sqlite3.sqlite_version,
            "duckdb": duckdb.__version__,
            "temp_directory": str(temp_directory),
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "blooddb_sha256": binary_digest,
            "blood_source_sha256": source_digest(),
            "git_commit": git_info("rev-parse", "HEAD"),
            "git_status": git_info("status", "--porcelain", "--", "*.blood", "benchmarks/sql_benchmark.py", "benchmarks/benchmark.py", "benchmarks/requirements.txt"),
        },
        "engines": {
            engine: {
                "median_ns": {metric: statistics.median(sample[metric] for sample in samples) for metric in [*dict(METRICS), "close_ns"]},
                "median_closed_database_bytes": statistics.median(sample["closed_database_bytes"] for sample in samples),
                "median_worker_peak_resident_kib": statistics.median(
                    [sample["worker_peak_resident_kib"] for sample in samples if sample["worker_peak_resident_kib"] is not None]
                ) if any(sample["worker_peak_resident_kib"] is not None for sample in samples) else None,
                "samples": samples,
            }
            for engine, samples in results.items()
        },
    }
    if args.baseline_report:
        report["regression_check"] = regression_check(report, args.baseline_report, args.max_regression_percent)
    if args.json_output:
        args.json_output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    output = markdown(report, args.json_output.name if args.json_output else None)
    if args.markdown_output:
        args.markdown_output.write_text(output, encoding="utf-8")
    print(output)
    regressions = report.get("regression_check", {}).get("failed_metrics", [])
    if regressions:
        raise RuntimeError(f"BloodDB timing regression exceeded {args.max_regression_percent:g}%: {', '.join(regressions)}")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--worker":
        run_worker(sys.argv[2], sys.argv[3])
    else:
        main()
