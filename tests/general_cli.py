#!/usr/bin/env python3
"""Native general SQL, independent SQLite oracle, MVCC and recovery checks."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from blooddb_client import Connection, BloodDBError


def connect(exe, path):
    return Connection(exe, path, mode="general", timeout=120)


def reject(db, sql):
    try:
        db.execute(sql)
    except BloodDBError:
        return
    raise AssertionError("Unexpected acceptance: " + sql)


def expect(db, sql, rows):
    actual = db.execute(sql)
    assert actual == rows, (sql, actual, rows)


def verify_sql(exe, path):
    oracle = sqlite3.connect(":memory:", isolation_level=None)
    rng = random.Random(1701)
    with connect(exe, path) as db:
        def check(sql):
            expected = [list(row) for row in oracle.execute(sql).fetchall()]
            expect(db, sql, expected)
        for sql in [
            "CREATE TABLE accounts(id INT PRIMARY KEY, name TEXT NOT NULL, amount INT, team INT)",
            "CREATE TABLE teams(id INT PRIMARY KEY, label TEXT)",
            "INSERT INTO teams VALUES (1,'A'),(2,'B')",
            "INSERT INTO accounts(id,name,amount,team) VALUES (1,'O''Reilly',-10,1),(2,'தமிழ்',NULL,2)",
            "SELECT * FROM accounts ORDER BY id",
            "SELECT COUNT(*),SUM(amount),MIN(amount),MAX(amount) FROM accounts",
            "SELECT id,name FROM accounts WHERE amount IS NULL",
            "SELECT accounts.name,teams.label FROM accounts INNER JOIN teams ON accounts.team=teams.id ORDER BY name",
            "SELECT team,SUM(amount) FROM accounts GROUP BY team ORDER BY team",
        ]:
            check(sql)
        reject(db, "INSERT INTO accounts VALUES (3,'valid',10,1),(1,'duplicate',10,1)")
        reject(db, "INSERT INTO accounts VALUES (3,NULL,10,1)")
        reject(db, "INSERT INTO accounts VALUES (3,'invalid','not-int',1)")
        check("SELECT * FROM accounts ORDER BY id")
        for txn in range(100):
            check("BEGIN")
            for _ in range(20):
                key = rng.randrange(3, 100)
                amount = rng.randrange(-10000,10000)
                action = rng.randrange(5)
                sql = [
                    f"INSERT INTO accounts VALUES ({key},'name{key}',{amount},{1+key%2})",
                    f"UPDATE accounts SET amount={amount} WHERE id={key}",
                    f"DELETE FROM accounts WHERE id={key}",
                    f"SELECT * FROM accounts WHERE id={key}",
                    f"SELECT COUNT(*),SUM(amount) FROM accounts WHERE amount >= {amount}",
                ][action]
                try:
                    check(sql)
                except sqlite3.IntegrityError:
                    reject(db, sql)
            check("ROLLBACK" if txn % 7 == 0 else "COMMIT")
            check("SELECT * FROM accounts ORDER BY id")
        final = [list(row) for row in oracle.execute("SELECT * FROM accounts ORDER BY id")]
        db.execute("CHECKPOINT")
    with connect(exe,path) as db:
        expect(db,"SELECT * FROM accounts ORDER BY id",final)
    oracle.close()
    return 2000


def verify_mvcc(exe, path):
    with connect(exe,path) as a, connect(exe,path) as b:
        a.execute("CREATE TABLE t(id INT PRIMARY KEY, value INT)")
        a.execute("INSERT INTO t VALUES (1,10),(2,20),(3,30),(4,40)")
        a.execute("BEGIN"); b.execute("BEGIN")
        a.execute("UPDATE t SET value=11 WHERE id=1")
        b.execute("UPDATE t SET value=21 WHERE id=2")
        a.execute("COMMIT")
        expect(b,"SELECT value FROM t WHERE id=1",[[10]])
        b.execute("COMMIT")
        expect(a,"SELECT * FROM t ORDER BY id",[[1,11],[2,21],[3,30],[4,40]])
        a.execute("BEGIN"); b.execute("BEGIN")
        a.execute("UPDATE t SET value=12 WHERE id=1")
        b.execute("UPDATE t SET value=13 WHERE id=1")
        a.execute("COMMIT")
        reject(b,"COMMIT")
        b.execute("ROLLBACK")
        expect(b,"SELECT value FROM t WHERE id=1",[[12]])
        a.execute("BEGIN"); b.execute("BEGIN")
        a.execute("UPDATE t SET value=15 WHERE id=1")
        b.execute("UPDATE t SET value=14 WHERE id=1"); b.execute("COMMIT")
        b.execute("UPDATE t SET value=12 WHERE id=1")
        reject(a,"COMMIT"); a.execute("ROLLBACK")
        a.execute("BEGIN"); b.execute("BEGIN")
        a.execute("INSERT INTO t VALUES (5,50)")
        b.execute("INSERT INTO t VALUES (6,60)")
        a.execute("COMMIT"); b.execute("COMMIT")
        expect(a,"SELECT COUNT(*) FROM t",[[6]])
        # Reverse undo must discover inserted keys even when subsequent swaps
        # moved their row positions. Rebase writes only the touched key set.
        a.execute("BEGIN"); b.execute("BEGIN")
        a.execute("DELETE FROM t WHERE id=5")
        a.execute("INSERT INTO t VALUES (7,70),(8,80)")
        a.execute("DELETE FROM t WHERE id=7")
        a.execute("UPDATE t SET value=81 WHERE id=8")
        b.execute("UPDATE t SET value=61 WHERE id=6"); b.execute("COMMIT")
        a.execute("COMMIT")
        expect(b,"SELECT * FROM t WHERE id >= 5 ORDER BY id",[[6,61],[8,81]])
        a.execute("CREATE TABLE keyless(value INT)")
        a.execute("BEGIN"); b.execute("BEGIN")
        a.execute("INSERT INTO keyless VALUES (1)")
        b.execute("UPDATE t SET value=63 WHERE id=6"); b.execute("COMMIT")
        reject(a,"COMMIT"); a.execute("ROLLBACK")
        expect(b,"SELECT COUNT(*) FROM keyless",[[0]])
        a.execute("BEGIN"); b.execute("BEGIN")
        a.execute("CREATE TABLE stale_schema(id INT)")
        b.execute("UPDATE t SET value=62 WHERE id=6"); b.execute("COMMIT")
        reject(a,"COMMIT"); a.execute("ROLLBACK")
        reject(b,"SELECT * FROM stale_schema")
    barrier = threading.Barrier(4)
    def worker(key):
        with connect(exe,path) as db:
            for n in range(20):
                db.execute("BEGIN")
                db.execute(f"UPDATE t SET value={100+n} WHERE id={key}")
                barrier.wait(timeout=30)
                db.execute("COMMIT")
                barrier.wait(timeout=30)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(worker, range(1,5)))
    with connect(exe,path) as db:
        expect(db,"SELECT value FROM t WHERE id <= 4 ORDER BY value",[[119]]*4)
    return 80


def verify_wal(exe,path,count):
    with connect(exe,path) as db:
        db.execute("CREATE TABLE t(id INT PRIMARY KEY, value INT)")
        db.execute("BEGIN")
        start=time.perf_counter()
        for i in range(0,count,500):
            values=",".join(f"({k},{k*2})" for k in range(i,min(i+500,count)))
            db.execute("INSERT INTO t VALUES "+values)
        db.execute("COMMIT")
        load=time.perf_counter()-start
        db.execute("CHECKPOINT")
        checkpoint=Path(str(path)+".checkpoint")
        before=checkpoint.read_bytes()
        start=time.perf_counter()
        db.execute("UPDATE t SET value=-1 WHERE id=1")
        commit=time.perf_counter()-start
        assert checkpoint.read_bytes()==before
        assert path.stat().st_size == 24
        segment=Path(str(path)+".wal.3")
        assert segment.stat().st_size < 1024
    orphan=Path(str(path)+".wal.4")
    orphan.write_bytes(b"interrupted unpublished commit")
    with connect(exe,path) as db:
        expect(db,"SELECT value FROM t WHERE id=1",[[-1]])
        db.execute("UPDATE t SET value=-2 WHERE id=2")
    assert orphan.read_bytes()!=b"interrupted unpublished commit"
    with connect(exe,path) as db:
        start=time.perf_counter()
        for offset in range(0,count,1000):
            expected=[[k, -1 if k==1 else -2 if k==2 else k*2] for k in range(offset,min(count,offset+1000))]
            expect(db,f"SELECT * FROM t ORDER BY id LIMIT 1000 OFFSET {offset}",expected)
        verify=time.perf_counter()-start
        start=time.perf_counter()
        for k in random.Random(17).sample(range(count),min(1000,count)):
            expect(db,f"SELECT value FROM t WHERE id={k}",[[-1 if k==1 else -2 if k==2 else k*2]])
        lookup=time.perf_counter()-start
    pristine=orphan.read_bytes()
    for mode in ("corrupt","missing"):
        if mode=="corrupt":
            orphan.write_bytes(pristine[:-1]+bytes([pristine[-1]^1]))
        else:
            orphan.unlink()
        result=subprocess.run([str(exe),"general",str(path)],input="SELECT * FROM t LIMIT 1\n",text=True,capture_output=True,timeout=30)
        assert result.stdout and not json.loads(result.stdout.splitlines()[0])["ok"], result
        orphan.write_bytes(pristine)
    for artifact in (path, checkpoint):
        pristine_artifact=artifact.read_bytes()
        artifact.write_bytes(pristine_artifact[:-1]+bytes([pristine_artifact[-1]^1]))
        result=subprocess.run([str(exe),"general",str(path)],input="SELECT * FROM t LIMIT 1\n",text=True,capture_output=True,timeout=30)
        assert result.stdout and not json.loads(result.stdout.splitlines()[0])["ok"], result
        artifact.write_bytes(pristine_artifact)
    old=new=0
    for delay in (0,0.0005,0.002,0.01,0.03,0.1):
        with connect(exe,path) as db:
            db.execute("BEGIN")
            prior=db.execute("SELECT value FROM t WHERE id >= 3 AND id <= 4 ORDER BY value")
            target=prior if prior==[[888],[999]] else [[888],[999]]
            if prior==target: target=[[6],[8]]
            db.execute(f"UPDATE t SET value={target[0][0]} WHERE id=3")
            db.execute(f"UPDATE t SET value={target[1][0]} WHERE id=4")
            db.process.stdin.write("COMMIT\n"); db.process.stdin.flush()
            time.sleep(delay); db.abort()
        with connect(exe,path) as db:
            actual=db.execute("SELECT value FROM t WHERE id >= 3 AND id <= 4 ORDER BY value")
            assert actual in (prior,target),actual
            if actual==prior: old+=1
            else: new+=1
    return {"rows_exact":count,"load_seconds":load,"verification_seconds":verify,
            "lookup_1000_seconds":lookup,"incremental_commit_seconds":commit,
            "incremental_wal_bytes":segment.stat().st_size,"checkpoint_bytes":len(before),
            "crash_attempts":6,"crash_old":old,"crash_new":new,"corruption_cases":4}


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("executable",type=lambda x:Path(x).resolve())
    p.add_argument("--rows",type=int,default=10000)
    args=p.parse_args()
    assert args.rows>=10
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        print(json.dumps({"differential_statements":verify_sql(args.executable,root/"sql"),
                          "concurrent_commits":verify_mvcc(args.executable,root/"mvcc"),
                          **verify_wal(args.executable,root/"wal",args.rows)},indent=2))
