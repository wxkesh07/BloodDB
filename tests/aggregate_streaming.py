#!/usr/bin/env python3
"""Independent SQLite oracle for streaming aggregate semantics and batch boundaries."""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from blooddb_client import Connection, BloodDBError

def run(exe):
    oracle = sqlite3.connect(":memory:", isolation_level=None)
    with Connection(exe, mode="general", timeout=120) as db:
        def check(sql, unordered=False):
            actual = db.execute(sql)
            expected = [list(row) for row in oracle.execute(sql)]
            if unordered:
                actual, expected = sorted(actual, key=repr), sorted(expected, key=repr)
            assert actual == expected, (sql, actual, expected)
        def execute(sql):
            db.execute(sql)
            oracle.execute(sql)
        for sql in [
            "CREATE TABLE t(id INT PRIMARY KEY,v INT,k INT,label TEXT,flag BOOLEAN)",
            "CREATE TABLE r(id INT PRIMARY KEY,rk INT,label TEXT)",
            "INSERT INTO r VALUES (1,1,'a'),(2,1,'b'),(3,2,'c'),(4,NULL,'d')",
        ]: execute(sql)
        check("SELECT COUNT(*),COUNT(v),SUM(v),MIN(v),MAX(v) FROM t")
        check("SELECT SUM(v) FROM t")
        check("SELECT k,COUNT(*),SUM(v) FROM t GROUP BY k", True)
        execute("INSERT INTO t VALUES (0,NULL,1,'x',TRUE),(1,NULL,NULL,'y',FALSE)")
        check("SELECT COUNT(*),COUNT(v),SUM(v),MIN(v),MAX(v) FROM t")
        check("SELECT SUM(v) FROM t")
        check("SELECT MIN(label),MAX(label),MIN(flag),MAX(flag) FROM t")
        for n in (0,1,63,64,65,1023,1024,1025):
            execute("DELETE FROM t WHERE id>=2")
            for start in range(0,n,200):
                values = ",".join(f"({i+2},{'NULL' if i%11==0 else i-500},{i%100},'m',TRUE)" for i in range(start,min(n,start+200)))
                execute("INSERT INTO t VALUES "+values)
            check("SELECT COUNT(*),COUNT(v),SUM(v),MIN(v),MAX(v) FROM t WHERE id>=2")
            check("SELECT SUM(v) FROM t WHERE id>=2")
            check("SELECT SUM(v) FROM t WHERE k>=50")
            check("SELECT k,COUNT(*),COUNT(v),SUM(v),MIN(v),MAX(v) FROM t GROUP BY k", True)
            check("SELECT t.k,COUNT(*),SUM(t.v),MIN(r.label),MAX(r.label) FROM t INNER JOIN r ON t.k=r.rk WHERE r.id>=1 GROUP BY t.k ORDER BY k LIMIT 2 OFFSET 0")
            check("SELECT t.k,COUNT(*),COUNT(t.v),SUM(t.v) FROM t INNER JOIN r ON t.k=r.rk WHERE t.v IS NOT NULL GROUP BY t.k ORDER BY k LIMIT 1 OFFSET 1")
            check("SELECT SUM(v),COUNT(*) FROM t WHERE id=0")
        execute("CREATE TABLE boundary(id INT PRIMARY KEY,v INT)")
        for n in (63,64,65,1023,1024,1025):
            execute("DELETE FROM boundary WHERE id>=0")
            for start in range(0,n,200):
                execute("INSERT INTO boundary VALUES "+",".join(f"({i},{i-50})" for i in range(start,min(n,start+200))))
            check("SELECT SUM(v) FROM boundary")
        execute("CREATE TABLE extremes(id INT PRIMARY KEY,v INT,k INT)")
        execute("INSERT INTO extremes VALUES (1,9223372036854775807,1),(2,1,1),(3,-1,1)")
        execute("CREATE TABLE boundary_overflow(id INT PRIMARY KEY,v INT)")
        execute("INSERT INTO boundary_overflow VALUES "+",".join(
            f"({i},{9223372036854775807 if i==0 else 1 if i==64 else 0})" for i in range(65)))
        for query in ("SELECT SUM(v) FROM extremes","SELECT k,SUM(v) FROM extremes GROUP BY k",
                      "SELECT SUM(v) FROM boundary_overflow"):
            for engine in (db,oracle):
                try: engine.execute(query)
                except (BloodDBError, sqlite3.OperationalError) as error:
                    assert "overflow" in str(error).lower(), str(error)
                else: raise AssertionError("signed overflow accepted: "+query)
        check("SELECT COUNT(*),MIN(v),MAX(v) FROM extremes")
        # A fresh table preserves insertion order for the unordered-window
        # oracle, avoiding unrelated differences in swap-delete behavior.
        execute("CREATE TABLE w(id INT PRIMARY KEY,v INT)")
        execute("INSERT INTO w VALUES (1,9),(2,NULL),(3,7),(4,9),(5,1)")
        for query in (
            "SELECT id FROM w LIMIT 0 OFFSET 2",
            "SELECT id FROM w LIMIT 2 OFFSET 1",
            "SELECT id FROM w LIMIT 2 OFFSET 99",
            "SELECT id FROM w WHERE v>=7 LIMIT 2 OFFSET 1",
            "SELECT id FROM w WHERE id=3 LIMIT 1 OFFSET 1",
            "SELECT id FROM w ORDER BY id DESC LIMIT 2 OFFSET 1",
            "SELECT COUNT(*) FROM w",
            "SELECT COUNT(*) FROM w LIMIT 0",
            "SELECT COUNT(*) FROM w LIMIT 1 OFFSET 1",
            "SELECT COUNT(v) FROM w",
            "SELECT SUM(r.id) FROM t JOIN r ON t.k=r.id",
            "SELECT t.k,COUNT(*) FROM t JOIN r ON r.id=t.k WHERE r.id>=2 GROUP BY t.k ORDER BY k",
        ): check(query)

    oracle.close()
    print("Streaming aggregate oracle: NULLs, duplicate joins, overflow, bounds, 8 batch lengths passed.")

if __name__=="__main__":
    run(Path(sys.argv[1]).resolve())
