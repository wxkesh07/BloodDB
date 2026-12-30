#!/usr/bin/env python3
"""Exercise the public SQL process protocol and persistent database files."""

import argparse
import json
from pathlib import Path
import subprocess
import tempfile


CREATE = "CREATE TABLE events (id BIGINT PRIMARY KEY, amount BIGINT NOT NULL, category BIGINT NOT NULL);"


def run(executable, database, statements, expected_exit=0):
    result = subprocess.run(
        [str(executable), "sql", str(database)],
        input="\n".join(statements) + "\n",
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == expected_exit, (result.returncode, result.stderr, result.stdout)
    responses = [json.loads(line) for line in result.stdout.splitlines()]
    assert len(responses) == (len(statements) if expected_exit == 0 else 1), responses
    return responses


def rows(response, expected):
    assert response["ok"] is True, response
    assert response["rows"] == expected, response


def execute(process, statement):
    process.stdin.write(statement + "\n")
    process.stdin.flush()
    return json.loads(process.stdout.readline())


def stale_writer(executable, database):
    command = [str(executable), "sql", str(database)]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as first:
        rows(execute(first, "SELECT COUNT(*) FROM events;"), [[2]])
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as second:
            rows(execute(second, "SELECT COUNT(*) FROM events;"), [[2]])
            rows(execute(first, "INSERT INTO events VALUES (3, 70, 4);"), [])
            rejected = execute(second, "INSERT INTO events VALUES (4, 80, 5);")
            assert rejected["ok"] is False and "changed" in rejected["error"].lower(), rejected
            rows(execute(second, "SELECT COUNT(*) FROM events;"), [[2]])
            second.stdin.close()
            assert second.wait(timeout=15) == 0
        first.stdin.close()
        assert first.wait(timeout=15) == 0
    verified = run(executable, database, ["SELECT COUNT(*) FROM events;", "SELECT amount FROM events WHERE id = 4;"])
    rows(verified[0], [[3]])
    rows(verified[1], [])


def exercise(executable):
    with tempfile.TemporaryDirectory() as tmp:
        database = Path(tmp) / "events.bdb"
        responses = run(executable, database, [
            CREATE,
            "BEGIN;",
            "INSERT INTO events VALUES (1, 40, 2), (2, 60, 8);",
            "SELECT COUNT(*) FROM events;",
            "ROLLBACK;",
            "SELECT COUNT(*) FROM events;",
            "BEGIN;",
            "INSERT INTO events VALUES (1, 40, 2), (2, 60, 8);",
            "INSERT INTO events VALUES (3, 15, 4), (1, 91, 9);",
            "SELECT COUNT(*) FROM events;",
            "COMMIT;",
            "SELECT SUM(amount) FROM events WHERE category >= 5;",
        ])
        rows(responses[0], [])
        rows(responses[3], [[2]])
        rows(responses[5], [[0]])
        assert responses[8]["ok"] is False, responses[8]
        rows(responses[9], [[2]])
        rows(responses[10], [])
        rows(responses[11], [[60]])

        reopened = run(executable, database, [
            "SELECT * FROM events WHERE id = 2;",
            "SELECT amount FROM events WHERE id = 3;",
            "BEGIN;",
            "INSERT INTO events VALUES (3, 15, 4);",
        ])
        rows(reopened[0], [[2, 60, 8]])
        rows(reopened[1], [])
        rows(reopened[3], [])

        after_exit = run(executable, database, ["SELECT COUNT(*) FROM events;"])
        rows(after_exit[0], [[2]])
        stale_writer(executable, database)

        invalid = Path(tmp) / "invalid.bdb"
        invalid.write_bytes(b"invalid database file")
        corrupt = run(executable, invalid, ["SELECT COUNT(*) FROM events;"], expected_exit=1)
        assert corrupt[0]["ok"] is False, corrupt

        broken = Path(tmp) / "broken.bdb"
        snapshot = bytearray(database.read_bytes())
        snapshot[-8] ^= 1
        broken.write_bytes(snapshot)
        corrupted = run(executable, broken, ["SELECT COUNT(*) FROM events;"], expected_exit=1)
        assert corrupted[0]["ok"] is False, corrupted

    memory = run(executable, ":memory:", [
        CREATE,
        "INSERT INTO events VALUES (9, 100, 10);",
        "SELECT amount FROM events WHERE id = 9;",
    ])
    rows(memory[2], [[100]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    args = parser.parse_args()
    exercise(args.executable.resolve())
    print("SQL CLI and persistence integration checks passed.")


if __name__ == "__main__":
    main()
