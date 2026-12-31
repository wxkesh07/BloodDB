#!/usr/bin/env python3
"""Capacity exercise of the general engine, with durable batches and full reopened row validation."""
from pathlib import Path
import sys,tempfile,time,json
try:
    import resource
except ImportError:
    resource=None
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from blooddb_client import Connection,BloodDBError
exe=Path(sys.argv[1]).resolve()
N=int(sys.argv[2]) if len(sys.argv)>2 else 1000000
assert 0 < N <= 10000000 and N%100000==0
def expect(db,sql,expected): assert db.execute(sql)==expected,sql
with tempfile.TemporaryDirectory() as temp:
    path=Path(temp)/"million"
    with Connection(exe,path,mode="general",timeout=120) as db:
        db.execute("CREATE TABLE t(id INT PRIMARY KEY, amount INT, category INT)")
        start=time.perf_counter()
        for batch in range(0,N,100000):
            db.execute("BEGIN")
            for offset in range(batch,batch+100000,500):
                db.execute("INSERT INTO t VALUES "+",".join(f"({i},{i*2},{i%11})" for i in range(offset,offset+500)))
            db.execute("COMMIT")
            print(f"committed {batch+100000}",file=sys.stderr,flush=True)
        load=time.perf_counter()-start
        # At the documented ceiling the next insertion must fail atomically.
        if N==10000000:
            try:
                db.execute(f"INSERT INTO t VALUES ({N},1,1)")
            except BloodDBError as exc:
                assert "limit" in str(exc).lower(), str(exc)
            else:
                raise AssertionError("row beyond capacity accepted")
        expect(db,"SELECT COUNT(*) FROM t",[[N]])
        if N>100000:
            try:
                db.execute("SELECT id FROM t")
            except BloodDBError as exc:
                assert "limit" in str(exc).lower(), str(exc)
            else:
                raise AssertionError("implicit 100k result cap ignored")
        start=time.perf_counter()
        db.execute("CHECKPOINT")
        checkpoint=time.perf_counter()-start
        expect(db,"SELECT COUNT(*) FROM t",[[N]])
        db.execute(f"UPDATE t SET amount=-123 WHERE id={N-1}")
        db.execute("BEGIN")
        db.execute("DELETE FROM t WHERE id=12345")
        db.execute("ROLLBACK")
        expect(db,"SELECT amount FROM t WHERE id=12345",[[24690]])
    start=time.perf_counter()
    with Connection(exe,path,mode="general",timeout=120) as db:
        expect(db,"SELECT COUNT(*) FROM t",[[N]])
        reopen=time.perf_counter()-start
        start=time.perf_counter()
        for offset in range(0,N,100000):
            expected=[[i,-123 if i==N-1 else 2*i,i%11] for i in range(offset,offset+100000)]
            expect(db,f"SELECT * FROM t LIMIT 100000 OFFSET {offset}",expected)
            if offset%100000==0:print(f"verified {offset+100000}",file=sys.stderr,flush=True)
        verification=time.perf_counter()-start
        expect(db,"SELECT SUM(amount) FROM t",[[N*(N-1)-2*(N-1)-123]])
    print(json.dumps(dict(rows_exact=N,load_seconds=load,checkpoint_seconds=checkpoint,reopen_count_seconds=reopen,full_verification_seconds=verification,checkpoint_bytes=Path(str(path)+'.checkpoint').stat().st_size,committed_batches=N//100000,cap_rejected=N==10000000,child_maxrss_platform_units=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss if resource else None),indent=2))
