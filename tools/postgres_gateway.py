#!/usr/bin/env python3
"""Bounded PostgreSQL v3 protocol gateway to the native BloodDB general engine.

Experimental: a single configured database and account, simple SQL and a
limited extended-query protocol. Remote listening requires TLS. No SQL engine
or fallback database exists in this gateway.
"""
from __future__ import annotations

import argparse
from concurrent.futures import Future
import queue
import time
import hmac
import ipaddress
import os
import re
import socket
import socketserver
import ssl
import struct
import threading
from dataclasses import dataclass
from pathlib import Path

from blooddb_client import BloodDBError, Connection

MAX_MESSAGE = 4 * 1024 * 1024
MAX_PENDING_SQL_BYTES = 32 * 1024 * 1024
POSITIONAL_PARAMETER = re.compile(r"\$([1-9][0-9]*)")
MAX_NAMES = 128
OID = {"integer": (20, 8), "text": (25, -1), "boolean": (16, 1)}


class ProtocolError(Exception):
    pass


def i16(value):
    return struct.pack("!h", value)


def i32(value):
    return struct.pack("!i", value)


def cstring(value):
    return value.encode("utf8") + b"\0"


class Reader:
    def __init__(self, data):
        self.data = data
        self.at = 0

    def take(self, count):
        if count < 0 or self.at + count > len(self.data):
            raise ProtocolError("invalid message bounds")
        part = self.data[self.at:self.at + count]
        self.at += count
        return part

    def short(self):
        return struct.unpack("!h", self.take(2))[0]

    def long(self):
        return struct.unpack("!i", self.take(4))[0]

    def string(self):
        end = self.data.find(b"\0", self.at)
        if end < 0:
            raise ProtocolError("unterminated string")
        value = self.take(end - self.at).decode("utf8")
        self.take(1)
        return value

    def done(self):
        if self.at != len(self.data):
            raise ProtocolError("trailing protocol data")


def read_exact(conn, count):
    data = bytearray()
    while len(data) < count:
        part = conn.recv(count - len(data))
        if not part:
            raise EOFError
        data.extend(part)
    return bytes(data)


def packet(conn, startup=False):
    tag = b"" if startup else read_exact(conn, 1)
    length = struct.unpack("!I", read_exact(conn, 4))[0]
    if not 4 <= length <= MAX_MESSAGE:
        raise ProtocolError("message too large or invalid")
    return tag, read_exact(conn, length - 4)


def send(conn, tag, data=b""):
    conn.sendall(tag + i32(len(data) + 4) + data)


def error(conn, message, code="XX000", fatal=False):
    severity = "FATAL" if fatal else "ERROR"
    send(conn, b"E", b"S" + cstring(severity) + b"C" + cstring(code) +
         b"M" + cstring(message[:500]) + b"\0")


def sql_literal(value, oid, fmt):
    if value is None:
        return "NULL"
    if oid in (20, 21, 23):
        if fmt:
            lengths = {20: 8, 21: 2, 23: 4}
            if len(value) != lengths[oid]:
                raise ProtocolError("invalid integer parameter")
            number = int.from_bytes(value, "big", signed=True)
        else:
            text = value.decode("ascii")
            if not re.fullmatch(r"-?[0-9]{1,19}", text):
                raise ProtocolError("invalid integer parameter")
            number = int(text)
        if not -(2**63) <= number < 2**63:
            raise ProtocolError("integer out of range")
        return str(number)
    if oid == 16:
        if fmt:
            if value not in (b"\0", b"\1"):
                raise ProtocolError("invalid boolean parameter")
            return "TRUE" if value == b"\1" else "FALSE"
        if value.lower() in (b"true", b"t", b"1"):
            return "TRUE"
        if value.lower() in (b"false", b"f", b"0"):
            return "FALSE"
        raise ProtocolError("invalid boolean parameter")
    if oid not in (0, 25, 1043):
        raise ProtocolError("unsupported parameter type")
    if oid == 0 and fmt:
        raise ProtocolError("untyped binary parameter")
    text = value.decode("utf8")
    if any(c in text for c in "\0\r\n"):
        raise ProtocolError("unsupported control character in text parameter")
    return "'" + text.replace("'", "''") + "'"


def bind_sql(sql, literals):
    """Substitute positional parameters only outside SQL single-quoted literals."""
    output = []
    used = set()
    size = len(sql.encode("utf8"))
    if size > MAX_MESSAGE:
        raise ProtocolError("expanded SQL exceeds byte limit")
    at = 0
    quoted = False
    while at < len(sql):
        c = sql[at]
        if c == "'":
            output.append(c)
            if quoted and at + 1 < len(sql) and sql[at + 1] == "'":
                output.append("'")
                at += 2
                continue
            quoted = not quoted
        elif c == "$" and not quoted:
            match = POSITIONAL_PARAMETER.match(sql,at)
            if not match:
                raise ProtocolError("unsupported parameter syntax")
            index = int(match.group(1))
            if not 1 <= index <= len(literals):
                raise ProtocolError("parameter index out of bounds")
            literal = literals[index - 1]
            size += len(literal.encode("utf8")) - len(match.group())
            if size > MAX_MESSAGE:
                raise ProtocolError("expanded SQL exceeds byte limit")
            output.append(literal)
            used.add(index)
            at += len(match.group())
            continue
        else:
            output.append(c)
        at += 1
    if quoted or used != set(range(1, len(literals) + 1)):
        raise ProtocolError("unmatched string or unused parameter")
    return "".join(output)


def formats_for(formats, count):
    if len(formats) == 0:
        return [0] * count
    if len(formats) == 1:
        return formats * count
    if len(formats) != count:
        raise ProtocolError("invalid format count")
    return formats


def read_formats(reader):
    count = reader.short()
    if not 0 <= count <= 32767:
        raise ProtocolError("invalid format count")
    formats = [reader.short() for _ in range(count)]
    if any(x not in (0, 1) for x in formats):
        raise ProtocolError("unsupported format")
    return formats


@dataclass
class Portal:
    sql: str
    formats: list
    reply: dict | None = None
    executed: bool = False


class GroupCommit:
    """Optional bounded autocommit DML coordinator.

    A FIFO batch is one native strict transaction. Every successful statement
    is acknowledged only after the durable native COMMIT reply. External
    concurrent writes force the entire successful subset to conflict rather
    than permit stale net-write rebase. Statement errors remain independent.
    """
    def __init__(self, executable, database, delay_ms, max_clients=32):
        self.executable = executable
        self.database = database
        self.delay = delay_ms / 1000
        self.pending = queue.Queue(maxsize=max(64,max_clients))
        self.batch_limit = 64 if max_clients > 64 else 32
        self.pending_bytes = 0
        self.lock = threading.Lock()
        self.closed = False
        self.commits = 0
        self.statements = 0
        self.max_group = 0
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def execute(self, sql):
        future = Future()
        size = len(sql.encode("utf8"))
        if size > MAX_MESSAGE:
            raise BloodDBError("SQL exceeds byte limit")
        with self.lock:
            if self.closed:
                raise BloodDBError("group commit coordinator is closed")
            if self.pending_bytes + size > MAX_PENDING_SQL_BYTES:
                raise BloodDBError("group commit pending byte limit exceeded; retry")
            try:
                self.pending.put_nowait((sql, future))
            except queue.Full as exc:
                raise BloodDBError("group commit queue is full; retry") from exc
            self.pending_bytes += size
        try:
            return future.result()
        finally:
            with self.lock:
                self.pending_bytes -= size

    def run(self):
        carry = None
        stop = False
        db = None
        try:
            while not stop:
                first = carry if carry is not None else self.pending.get()
                carry = None
                if first is None:
                    break
                batch = [first]
                size = len(first[0].encode("utf8"))
                deadline = time.monotonic() + self.delay
                while len(batch) < self.batch_limit:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    try:
                        item = self.pending.get(timeout=remaining)
                    except queue.Empty:
                        break
                    if item is None:
                        stop = True
                        break
                    length = len(item[0].encode("utf8"))
                    if size + length > 4 * 1024 * 1024:
                        carry = item
                        break
                    size += length
                    batch.append(item)
                successful = []
                try:
                    # Reuse a dedicated session so each group doesn't reload
                    # the whole database. Abandon it on transport/commit error.
                    if db is None:
                        db = Connection(self.executable, self.database, mode="general")
                    db.execute("BEGIN STRICT")
                    for sql, future in batch:
                        try:
                            reply = db.execute_response(sql)
                        except BloodDBError as exc:
                            if db.process.poll() is not None or db.process.stdin.closed:
                                raise
                            # Finish all futures at the batch boundary; no
                            # client observes a result before publication.
                            successful.append((future, exc))
                        else:
                            successful.append((future, reply))
                    accepted = sum(not isinstance(reply, Exception) for _, reply in successful)
                    if accepted:
                        db.execute("COMMIT")
                        self.commits += 1
                        self.statements += accepted
                        self.max_group = max(self.max_group, accepted)
                    else:
                        db.execute("ROLLBACK")
                    for future, reply in successful:
                        if isinstance(reply, Exception):
                            future.set_exception(reply)
                        else:
                            future.set_result(reply)
                except Exception as exc:
                    if db is not None:
                        try:
                            db.abort()
                        except Exception:
                            pass
                        db = None
                    # An uncertain commit is never automatically retried.
                    for _, future in batch:
                        if not future.done():
                            future.set_exception(BloodDBError(str(exc)))
        finally:
            if db is not None:
                db.close()

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
        self.pending.put(None)
        self.thread.join()


class Session:
    def __init__(self, conn, db, group=None):
        self.group = group
        self.conn = conn
        self.db = db
        self.status = b"I"
        self.statements = {}
        self.portals = {}
        self.failed_extended = False

    def ready(self):
        send(self.conn, b"Z", self.status)

    def execute(self, sql):
        # Line framing is native; joining lines would alter quoted string values.
        sql = sql.strip()
        if "\n" in sql or "\r" in sql or "\0" in sql:
            raise ProtocolError("only single-line SQL statements are supported")
        normalized = sql.rstrip(";").strip().lower()
        if self.status == b"E":
            if normalized not in ("rollback", "rollback transaction", "commit", "commit transaction"):
                raise ProtocolError("current transaction is aborted; rollback required")
            sql = "ROLLBACK"
        if normalized == "deallocate all" and self.status != b"E":
            self.statements.clear()
            return {"columns": [], "types": [], "rows": [], "tag": "DEALLOCATE", "affected": 0}
        if self.group is not None and self.status == b"I" and re.match(r"^(insert|update|delete)\b", normalized):
            return self.group.execute(sql)
        response = self.db.execute_response(sql)
        if response["tag"] == "BEGIN":
            self.status = b"T"
        elif response["tag"] in ("COMMIT", "ROLLBACK"):
            self.status = b"I"
        return response

    def describe(self, response, formats):
        columns = response["columns"]
        types = response["types"]
        actual = formats_for(formats, len(columns))
        if not columns:
            send(self.conn, b"n")
            return
        data = bytearray(i16(len(columns)))
        for name, kind, fmt in zip(columns, types, actual):
            code, size = OID[kind]
            data.extend(cstring(name) + i32(0) + i16(0) + i32(code) + i16(size) + i32(-1) + i16(fmt))
        send(self.conn, b"T", data)

    def results(self, response, formats, describe=False):
        columns, types = response["columns"], response["types"]
        actual = formats_for(formats, len(columns))
        if describe and columns:
            self.describe(response, formats)
        for row in response["rows"]:
            data = bytearray(i16(len(row)))
            for cell, kind, fmt in zip(row, types, actual):
                if cell is None:
                    data.extend(i32(-1))
                    continue
                if fmt and kind == "integer":
                    raw = struct.pack("!q", cell)
                elif fmt and kind == "boolean":
                    raw = b"\1" if cell else b"\0"
                elif kind == "boolean":
                    raw = b"t" if cell else b"f"
                else:
                    raw = str(cell).encode("utf8")
                data.extend(i32(len(raw)) + raw)
            send(self.conn, b"D", data)
        tag = response["tag"]
        if tag == "INSERT":
            tag = f"INSERT 0 {response['affected']}"
        elif tag in ("SELECT", "UPDATE", "DELETE"):
            tag = f"{tag} {response['affected']}"
        send(self.conn, b"C", cstring(tag))

    def run(self):
        while True:
            tag, payload = packet(self.conn)
            if tag == b"X":
                return
            if tag == b"S":
                self.failed_extended = False
                self.ready()
                continue
            if self.failed_extended:
                continue
            reader = Reader(payload)
            try:
                if tag == b"Q":
                    sql = reader.string()
                    reader.done()
                    if not sql.strip().rstrip(";").strip():
                        send(self.conn, b"I")
                    else:
                        response = self.execute(sql)
                        self.results(response, [], describe=True)
                    self.ready()
                elif tag == b"P":
                    name, sql = reader.string(), reader.string()
                    count = reader.short()
                    if not 0 <= count <= 32767 or (name and name in self.statements):
                        raise ProtocolError("invalid or duplicate statement")
                    if len(self.statements) >= MAX_NAMES and name not in self.statements:
                        raise ProtocolError("prepared statement limit")
                    oids = [reader.long() for _ in range(count)]
                    reader.done()
                    self.statements[name] = (sql, oids)
                    send(self.conn, b"1")
                elif tag == b"B":
                    portal, statement = reader.string(), reader.string()
                    sql, oids = self.statements[statement]
                    formats = read_formats(reader)
                    count = reader.short()
                    if count != len(oids):
                        raise ProtocolError("parameter count mismatch")
                    actual = formats_for(formats, count)
                    values = []
                    for index in range(count):
                        length = reader.long()
                        value = None if length == -1 else reader.take(length)
                        values.append(sql_literal(value, oids[index], actual[index]))
                    result_formats = read_formats(reader)
                    reader.done()
                    if portal and portal in self.portals:
                        raise ProtocolError("duplicate portal")
                    if len(self.portals) >= MAX_NAMES and portal not in self.portals:
                        raise ProtocolError("portal limit")
                    self.portals[portal] = Portal(bind_sql(sql, values), result_formats)
                    send(self.conn, b"2")
                elif tag == b"D":
                    kind, name = reader.take(1), reader.string()
                    reader.done()
                    if kind == b"S":
                        _, oids = self.statements[name]
                        send(self.conn, b"t", i16(len(oids)) + b"".join(i32(x) for x in oids))
                        # This subset describes actual SELECT columns on the bound portal.
                        send(self.conn, b"n")
                    elif kind == b"P":
                        portal = self.portals[name]
                        if re.match(r"^\s*select\b", portal.sql, re.I):
                            if portal.reply is None:
                                portal.reply = self.execute(portal.sql)
                            self.describe(portal.reply, portal.formats)
                        else:
                            send(self.conn, b"n")
                    else:
                        raise ProtocolError("invalid Describe")
                elif tag == b"E":
                    name, max_rows = reader.string(), reader.long()
                    reader.done()
                    portal = self.portals[name]
                    if max_rows != 0 or portal.executed:
                        raise ProtocolError("partial or repeated portal execution unsupported")
                    response = portal.reply if portal.reply is not None else self.execute(portal.sql)
                    portal.executed = True
                    portal.reply = None
                    self.results(response, portal.formats)
                elif tag == b"C":
                    kind, name = reader.take(1), reader.string()
                    reader.done()
                    if kind == b"S":
                        self.statements.pop(name, None)
                    elif kind == b"P":
                        self.portals.pop(name, None)
                    else:
                        raise ProtocolError("invalid Close")
                    send(self.conn, b"3")
                elif tag == b"H":
                    reader.done()
                else:
                    raise ProtocolError("unsupported PostgreSQL message")
            except (ProtocolError, BloodDBError, KeyError, ValueError, UnicodeError, struct.error) as exc:
                if self.status == b"T":
                    self.status = b"E"
                code = "40001" if "serialization conflict" in str(exc) else "42601"
                if "constraint violation" in str(exc):
                    code = "23000"
                error(self.conn, str(exc), code)
                if tag == b"Q":
                    self.ready()
                else:
                    self.failed_extended = True


class DeferredConnection:
    """Autocommit clients routed to GroupCommit do not need their own engine.

    Open the private native session only for statements actually routed to it;
    explicit transactions stay pinned to that session until disconnect.
    """
    def __init__(self, executable, database):
        self.executable = executable
        self.database = database
        self.db = None

    def execute_response(self, sql):
        if self.db is None:
            self.db = Connection(self.executable, self.database, mode="general")
        return self.db.execute_response(sql)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.db is not None:
            self.db.close()


class Gateway(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 256

    def __init__(self, address, executable, database, user, password, tls_context=None, max_clients=32, group_commit_ms=0):
        self.executable = executable
        self.database = database
        self.user = user
        self.password = password
        self.tls_context = tls_context
        if not 1 <= max_clients <= 256:
            raise ValueError("max_clients must be 1–256")
        self.slots = threading.BoundedSemaphore(max_clients)
        if not 0 <= group_commit_ms <= 25:
            raise ValueError("group commit delay must be 0–25 ms")
        if group_commit_ms and str(database) == ":memory:":
            raise ValueError("group commit requires a persistent database")
        self.group = None
        super().__init__(address, Handler)
        if group_commit_ms:
            self.group = GroupCommit(executable, database, group_commit_ms, max_clients)

    def server_close(self):
        super().server_close()
        if self.group is not None:
            self.group.close()


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        if not self.server.slots.acquire(blocking=False):
            return
        conn = self.request
        conn.settimeout(30)
        tls = False
        try:
            while True:
                _, payload = packet(conn, startup=True)
                reader = Reader(payload)
                version = reader.long()
                if version in (80877103, 80877104):  # SSLRequest, GSSENCRequest
                    reader.done()
                    if version == 80877103 and self.server.tls_context is not None and not tls:
                        conn.sendall(b"S")
                        conn = self.server.tls_context.wrap_socket(conn, server_side=True)
                        tls = True
                    else:
                        conn.sendall(b"N")
                    continue
                if version != 196608:
                    raise ProtocolError("unsupported startup protocol")
                break
            if not tls and not ipaddress.ip_address(self.client_address[0]).is_loopback:
                error(conn, "TLS required for remote clients", "28000", True)
                return
            parameters = {}
            while True:
                name = reader.string()
                if not name:
                    break
                parameters[name] = reader.string()
            reader.done()
            send(conn, b"R", i32(3))  # cleartext password over loopback or TLS only
            tag, payload = packet(conn)
            password = Reader(payload)
            supplied = password.string()
            password.done()
            if (tag != b"p" or parameters.get("user") != self.server.user
                    or parameters.get("database", "blooddb") != "blooddb"
                    or not hmac.compare_digest(supplied.encode(), self.server.password.encode())):
                error(conn, "authentication failed", "28P01", True)
                return
            with DeferredConnection(self.server.executable, self.server.database) as db:
                send(conn, b"R", i32(0))
                for name, value in {
                    "server_version": "15.0 (BloodDB experimental)", "server_encoding": "UTF8", "client_encoding": "UTF8",
                    "DateStyle": "ISO, MDY", "integer_datetimes": "on", "standard_conforming_strings": "on",
                    "TimeZone": "UTC", "application_name": parameters.get("application_name", ""),
                }.items():
                    send(conn, b"S", cstring(name) + cstring(value))
                session = Session(conn, db, self.server.group)
                session.ready()
                session.run()
        except (EOFError, OSError, ProtocolError, UnicodeError, BloodDBError):
            pass
        finally:
            if tls:
                conn.close()
            self.server.slots.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("database", type=Path)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=55432)
    parser.add_argument("--user", default="blooddb")
    parser.add_argument("--max-clients",type=int,default=32,help="bounded active connection limit (1–256)")
    parser.add_argument("--group-commit-ms",type=int,default=0,help="optional bounded autocommit DML batching (0 disables, 1–25 ms)")
    parser.add_argument("--cert")
    parser.add_argument("--key")
    args = parser.parse_args()
    password = os.environ.get("BLOODDB_PASSWORD")
    if not password or len(password) < 12:
        parser.error("set BLOODDB_PASSWORD to a strong password of at least 12 characters")
    if not 1 <= args.max_clients <= 256:
        parser.error("--max-clients must be 1–256")
    if not 0 <= args.group_commit_ms <= 25:
        parser.error("--group-commit-ms must be 0–25")
    if bool(args.cert) != bool(args.key):
        parser.error("--cert and --key must be supplied together")
    tls = None
    if args.cert:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(args.cert, args.key)
    if not ipaddress.ip_address(args.host).is_loopback and tls is None:
        parser.error("remote listening requires TLS")
    with Gateway((args.host, args.port), args.executable, args.database, args.user, password, tls, max_clients=args.max_clients, group_commit_ms=args.group_commit_ms) as server:
        print(f"BloodDB experimental PostgreSQL gateway on {args.host}:{server.server_address[1]}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
