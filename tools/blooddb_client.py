"""Small synchronous client for BloodDB's native line-oriented SQL CLI.

This is not a DB-API 2.0 implementation or a PostgreSQL-compatible driver.
A connection owns one native process and is intentionally not thread-safe.
"""
from __future__ import annotations

import json
import queue
import subprocess
import threading
from pathlib import Path


class BloodDBError(RuntimeError):
    """The engine rejected a statement or its result could not be confirmed."""


class Connection:
    def __init__(self, executable, database=":memory:", timeout=30, mode="sql"):
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        if mode not in ("sql", "general"):
            raise ValueError("mode must be sql or general")
        self.timeout = timeout
        self.process = subprocess.Popen(
            [str(Path(executable).resolve()), mode, str(database)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None,
            text=True, encoding="utf-8", bufsize=1,
        )
        self._responses = queue.Queue()
        self._reader = threading.Thread(target=self._read_responses, daemon=True)
        self._reader.start()

    def _read_responses(self):
        try:
            for line in self.process.stdout:
                self._responses.put(line)
        finally:
            self._responses.put(None)

    def execute(self, sql):
        """Execute one statement; return row arrays, or raise BloodDBError."""
        return self.execute_response(sql)["rows"]

    def execute_response(self, sql):
        """Return the complete structured native reply."""
        if not isinstance(sql, str) or not sql.strip() or "\n" in sql or "\r" in sql:
            raise ValueError("a nonempty, single-line SQL statement is required")
        if self.process.poll() is not None or self.process.stdin.closed:
            raise BloodDBError("Connection is closed; reopen it before retrying")
        try:
            self.process.stdin.write(sql + "\n")
            self.process.stdin.flush()
            line = self._responses.get(timeout=self.timeout)
        except (OSError, queue.Empty) as exc:
            self.abort()
            raise BloodDBError("No confirmed response; reopen and inspect database before retrying") from exc
        if line is None:
            self.abort()
            raise BloodDBError("Engine exited without a confirmed response")
        try:
            response = json.loads(line)
            if (type(response["ok"]) is not bool or not isinstance(response["rows"], list)
                    or not isinstance(response["error"], str)):
                raise ValueError("invalid response shape")
        except (ValueError, KeyError, TypeError) as exc:
            self.abort()
            raise BloodDBError("Invalid engine response; reopen and inspect database before retrying") from exc
        if not response["ok"]:
            raise BloodDBError(response["error"])
        return response

    def abort(self):
        """Terminate the native process. An in-flight commit may have published."""
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=self.timeout)
        self._close_pipes()

    def _close_pipes(self):
        self.process.stdin.close()
        self._reader.join(timeout=self.timeout)
        if not self._reader.is_alive():
            self.process.stdout.close()

    def close(self):
        """End the session; uncommitted changes are discarded."""
        if not self.process.stdin.closed:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=self.timeout)
        except subprocess.TimeoutExpired:
            self.abort()
            raise BloodDBError("Engine did not exit gracefully")
        self._close_pipes()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
