#!/usr/bin/env python3
"""Same SQL statements, persistent databases, full result validation.
All trial databases are disposable. Server DSNs must point to a dedicated local
benchmark instance; unique temporary schemas/databases are created and removed.
"""
import argparse
from contextlib import contextmanager
from decimal import Decimal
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
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from blooddb_client import Connection

SCHEMA = [
    "CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT NOT NULL)",
    "CREATE TABLE events (id INTEGER PRIMARY KEY, amount BIGINT NOT NULL, category INTEGER NOT NULL)",
]
ENGINES = ["BloodDB", "SQLite", "DuckDB", "PostgreSQL", "MariaDB"]


def normalize(value):
    if isinstance(value, Decimal):
        assert int(value) == value, value
        return int(value)
    return value


def mysql_connect(database=None):
    import pymysql
    return pymysql.connect(host="127.0.0.1", port=int(os.environ["BLOODDB_BENCH_MYSQL_PORT"]),
                           user=os.getenv("BLOODDB_BENCH_MYSQL_USER", "root"),
                           password=os.getenv("BLOODDB_BENCH_MYSQL_PASSWORD", ""),
                           database=database, autocommit=True)


def open_baseline(engine, target):
    if engine == "SQLite":
        c = sqlite3.connect(target, isolation_level=None)
        assert c.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() == "wal"
        c.execute("PRAGMA synchronous=FULL")
        assert c.execute("PRAGMA synchronous").fetchone()[0] == 2
    elif engine == "DuckDB":
        import duckdb
        c = duckdb.connect(target, config={"threads": 1})
    elif engine == "PostgreSQL":
        import psycopg
        c = psycopg.connect(os.environ["BLOODDB_BENCH_PG_DSN"], autocommit=True)
        c.execute("SET search_path TO " + target)
        c.execute("SET synchronous_commit TO on")
        assert c.execute("SHOW fsync").fetchone()[0] == "on"
        assert c.execute("SHOW full_page_writes").fetchone()[0] == "on"
    elif engine == "MariaDB":
        c = mysql_connect(target)
        with c.cursor() as cursor:
            cursor.execute("SELECT @@innodb_flush_log_at_trx_commit, @@default_storage_engine")
            flush, storage = cursor.fetchone()
            assert flush == 1 and storage.lower() == "innodb"
    else:
        raise ValueError(engine)
    return c


def worker(engine, target):
    c = open_baseline(engine, target)
    try:
        for line in sys.stdin:
            sql = line.strip()
            try:
                cur = c.cursor() if engine == "MariaDB" else c
                try:
                    result = cur.execute(sql)
                    rows = (cur if engine == "MariaDB" else result).fetchall() if sql.upper().startswith("SELECT") else []
                    response = {"ok": True, "rows": [[normalize(v) for v in row] for row in rows], "error": ""}
                finally:
                    if engine == "MariaDB":
                        cur.close()
            except Exception as error:
                response = {"ok": False, "rows": [], "error": str(error)}
            print(json.dumps(response, separators=(",", ":")), flush=True)
    finally:
        c.close()


class Baseline:
    def __init__(self, engine, target):
        self.process = subprocess.Popen(
            [sys.executable, __file__, "--worker", engine, target],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, encoding="utf-8", bufsize=1,
        )
    def execute(self, sql):
        self.process.stdin.write(sql + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("benchmark worker exited")
        reply = json.loads(line)
        if not reply["ok"]:
            raise RuntimeError(f"{sql[:120]}: {reply['error']}")
        return reply["rows"]
    def close(self):
        self.process.stdin.close()
        try:
            assert self.process.wait(timeout=60) == 0
        finally:
            self.process.stdout.close()


@contextmanager
def target_for(engine, directory):
    name = "bloodbench_" + uuid.uuid4().hex
    if engine == "PostgreSQL":
        import psycopg
        with psycopg.connect(os.environ["BLOODDB_BENCH_PG_DSN"], autocommit=True) as c:
            # UUID-generated identifier, never user supplied.
            c.execute(f"CREATE SCHEMA {name}")
            try:
                yield name
            finally:
                c.execute(f"DROP SCHEMA {name} CASCADE")
    elif engine == "MariaDB":
        c = mysql_connect()
        try:
            with c.cursor() as cursor:
                cursor.execute(f"CREATE DATABASE {name}")
                try:
                    yield name
                finally:
                    cursor.execute(f"DROP DATABASE {name}")
        finally:
            c.close()
    else:
        yield str(directory / name)


def session(engine, target, blood):
    if engine == "BloodDB":
        return Connection(blood, target, mode="general", timeout=120)
    return Baseline(engine, target)


def elapsed(fn):
    start = time.perf_counter_ns()
    fn()
    return (time.perf_counter_ns() - start) / 1_000_000


def expect(c, sql, expected):
    actual = c.execute(sql)
    if actual != expected:
        raise AssertionError(f"{sql[:120]}: actual={str(actual)[:200]}, expected={str(expected)[:200]}")


def trial(engine, directory, blood, n, lookups, commits, seed, batch):
    rng = random.Random(seed)
    data = {i: [rng.randrange(1, 1_000_000), i % 100] for i in range(n)}
    order = list(data)
    rng.shuffle(order)
    point_keys = rng.sample(order, min(lookups, n))
    with target_for(engine, directory) as target:
        c = session(engine, target, blood)
        try:
            for sql in SCHEMA:
                c.execute(sql)
            c.execute("INSERT INTO categories VALUES " + ",".join(f"({i},'category{i}')" for i in range(100)))
            def load():
                c.execute("BEGIN")
                for start in range(0, n, batch):
                    values = ",".join(f"({i},{data[i][0]},{data[i][1]})" for i in order[start:start+batch])
                    c.execute("INSERT INTO events VALUES " + values)
                c.execute("COMMIT")
            result = {"bulk_load_ms": elapsed(load)}
            expect(c, "SELECT COUNT(*) FROM events", [[n]])

            def points():
                for i in point_keys:
                    expect(c, f"SELECT id,amount,category FROM events WHERE id={i}", [[i,*data[i]]])
            result["point_reads_ms"] = elapsed(points)
            total = sum(v[0] for v in data.values() if v[1]>=50)
            result["filtered_sum_ms"] = elapsed(lambda: expect(c, "SELECT SUM(amount) FROM events WHERE category>=50", [[total]]))
            totals = [[cat,sum(v[0] for v in data.values() if v[1]==cat)] for cat in range(100)]
            result["join_group_ms"] = elapsed(lambda: expect(c, "SELECT events.category,SUM(events.amount) FROM events INNER JOIN categories ON events.category=categories.id GROUP BY events.category ORDER BY category", totals))
            keys = rng.sample(order, min(commits,n))
            latencies = []
            for i in keys:
                latencies.append(elapsed(lambda: c.execute(f"UPDATE events SET amount=42 WHERE id={i}")))
                data[i][0] = 42
            result["single_update_commit_p50_ms"] = statistics.median(latencies)
            result["single_update_commit_max_ms"] = max(latencies)
            def mutate():
                c.execute("BEGIN")
                for i in range(100):
                    c.execute(f"UPDATE events SET amount=55 WHERE id={i}")
                    data[i][0] = 55
                c.execute(f"DELETE FROM events WHERE id>={n-100}")
                c.execute("COMMIT")
            result["batch_mutation_ms"] = elapsed(mutate)
            for i in range(n-100,n):
                del data[i]
            c.execute("BEGIN")
            c.execute("UPDATE events SET amount=-1 WHERE id=0")
            result["rollback_ms"] = elapsed(lambda: c.execute("ROLLBACK"))
            expect(c,"SELECT amount FROM events WHERE id=0",[[data[0][0]]])
            # Reopen a client connection, not a cold server restart.
            c.close()
            c = None
            start = time.perf_counter_ns()
            c = session(engine, target, blood)
            expect(c,"SELECT COUNT(*) FROM events",[[len(data)]])
            result["reconnect_count_ms"] = (time.perf_counter_ns()-start)/1_000_000
            def verify():
                for start in range(0,n-100,1000):
                    end = min(start+1000,n-100)
                    expect(c, f"SELECT * FROM events WHERE id>={start} AND id<{end} ORDER BY id",
                           [[i,*data[i]] for i in range(start,end)])
            result["exact_verification_ms"] = elapsed(verify)
            result["verified_rows"] = len(data)
            return result
        finally:
            if c is not None:
                c.close()


def main():
    if len(sys.argv)==4 and sys.argv[1]=="--worker":
        worker(sys.argv[2],sys.argv[3])
        return
    p=argparse.ArgumentParser()
    p.add_argument("--blooddb",type=lambda s:Path(s).resolve(),default=ROOT/"build/blooddb")
    p.add_argument("--engines",nargs="+",choices=ENGINES,default=ENGINES[:3])
    p.add_argument("--rows",type=int,default=100000)
    p.add_argument("--lookups",type=int,default=1000)
    p.add_argument("--commits",type=int,default=25)
    p.add_argument("--batch",type=int,default=500)
    p.add_argument("--repeat",type=int,default=3)
    p.add_argument("--seed",type=int,default=713)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    assert 200<=a.rows<=100000 and min(a.lookups,a.commits,a.batch,a.repeat)>0
    versions={}
    for engine in a.engines:
        if engine=="BloodDB":
            versions[engine]=subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip()
        elif engine=="SQLite":
            versions[engine]=sqlite3.sqlite_version
        elif engine=="DuckDB":
            import duckdb
            versions[engine]=duckdb.__version__
        elif engine=="PostgreSQL":
            import psycopg
            with psycopg.connect(os.environ["BLOODDB_BENCH_PG_DSN"],autocommit=True) as c:
                versions[engine]=c.execute("SHOW server_version").fetchone()[0]
        elif engine=="MariaDB":
            c=mysql_connect()
            try:
                with c.cursor() as cursor:
                    cursor.execute("SELECT VERSION()")
                    versions[engine]=cursor.fetchone()[0]
            finally:
                c.close()
    metadata={"rows":a.rows,"lookups":a.lookups,"commits":a.commits,"batch":a.batch,"repeat":a.repeat,"seed":a.seed,
              "host":platform.platform(),"versions":versions,"transport":"one subprocess per client; line JSON; server drivers local TCP",
              "durability":{"BloodDB":"stable redo and manifest","SQLite":"WAL/FULL","DuckDB":"default persistent, one thread","PostgreSQL":"fsync, synchronous_commit and full_page_writes on","MariaDB":"InnoDB, flush at transaction commit=1"},
              "runs":{e:[] for e in a.engines},"median_ms":{}}
    with tempfile.TemporaryDirectory(prefix="bloodbench-") as temp:
        for rep in range(a.repeat):
            engines=a.engines[rep%len(a.engines):]+a.engines[:rep%len(a.engines)]
            for e in engines:
                r=trial(e,Path(temp),a.blooddb,a.rows,a.lookups,a.commits,a.seed+rep,a.batch)
                metadata["runs"][e].append(r)
                print(f"{e} trial {rep+1}: {r}",flush=True)
    for e,runs in metadata["runs"].items():
        metadata["median_ms"][e]={k:statistics.median(r[k] for r in runs) for k in runs[0] if k.endswith("_ms")}
    a.output.write_text(json.dumps(metadata,indent=2)+"\n")
    print("All exact result checks passed.",flush=True)


if __name__=="__main__":
    main()
