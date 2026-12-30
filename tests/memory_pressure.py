#!/usr/bin/env python3
"""Linux-only check that a memory-limited writer cannot damage a committed snapshot."""

import argparse
import json
from pathlib import Path
import resource
import subprocess
import tempfile

from sql_cli import CREATE, run, rows


def limit_memory():
    cap = 64 * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))


def check(executable):
    with tempfile.TemporaryDirectory() as directory:
        database = Path(directory) / "pressure.bdb"
        result = run(executable, database, [CREATE, "INSERT INTO events VALUES (0, 17, 3);"])
        rows(result[-1], [])
        before = database.read_bytes()

        with subprocess.Popen(
            [str(executable), "sql", str(database)], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            preexec_fn=limit_memory,
        ) as process:
            process.stdin.write("BEGIN;\n")
            process.stdin.flush()
            assert json.loads(process.stdout.readline())["ok"] is True
            failed = False
            for start in range(1, 2_000_001, 5_000):
                values = ",".join(f"({i},{i % 1000},{i % 100})" for i in range(start, start + 5_000))
                try:
                    process.stdin.write(f"INSERT INTO events VALUES {values};\n")
                    process.stdin.flush()
                except BrokenPipeError:
                    failed = True
                    break
                line = process.stdout.readline()
                if not line or not json.loads(line)["ok"]:
                    failed = True
                    break
            try:
                process.stdin.close()
            except BrokenPipeError:
                pass
            process.wait(timeout=30)
            assert failed, "Memory pressure did not exhaust the limited writer."

        assert database.read_bytes() == before, "The committed snapshot changed after allocation failure."
        verified = run(executable, database, ["SELECT COUNT(*) FROM events;", "SELECT amount FROM events WHERE id=0;"])
        rows(verified[0], [[1]])
        rows(verified[1], [[17]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    args = parser.parse_args()
    check(args.executable.resolve())
    print("Memory-limited writer failed safely; the committed snapshot was unchanged.")
