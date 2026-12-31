import sys, json, time, math, tempfile, threading, statistics
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import psycopg
from postgres_gateway import Gateway
from blooddb_client import Connection
exe=Path(sys.argv[1]).resolve()
def pct(v,p): return sorted(v)[math.ceil(len(v)*p)-1]
def run(n, ops):
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"scale.bdb"
        with Gateway(("127.0.0.1",0),exe,path,"blooddb","test-password123",max_clients=n,group_commit_ms=5) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            options=dict(host="127.0.0.1",port=server.server_address[1],dbname="blooddb",user="blooddb",password="test-password123",sslmode="disable",autocommit=True,connect_timeout=30)
            barrier=threading.Barrier(n+1,timeout=60)
            release=threading.Event()
            try:
                with psycopg.connect(**options) as c: c.execute("CREATE TABLE t(id INT PRIMARY KEY,value INT)")
                def writer(i):
                    result=[]
                    with psycopg.connect(**options) as c:
                        barrier.wait()
                        if not release.wait(30): raise TimeoutError("start gate")
                        for j in range(ops):
                            start=time.perf_counter_ns()
                            c.execute("INSERT INTO t VALUES (%s,%s)", (i*ops+j,j))
                            result.append((time.perf_counter_ns()-start)/1e6)
                        key=i*ops
                        c.execute("BEGIN")
                        c.execute("UPDATE t SET value=-999 WHERE id=%s",(key,))
                        assert c.execute("SELECT value FROM t WHERE id=%s",(key,)).fetchone()==(-999,)
                        c.execute("ROLLBACK")
                        assert c.execute("SELECT value FROM t WHERE id=%s",(key,)).fetchone()==(0,)
                    return result
                start=time.perf_counter()
                with ThreadPoolExecutor(max_workers=n) as pool:
                    futures=[pool.submit(writer,i) for i in range(n)]
                    barrier.wait()
                    overload_start=time.perf_counter()
                    try:
                        with psycopg.connect(**{**options,"connect_timeout":5}):
                            raise AssertionError("extra client exceeded configured cap")
                    except psycopg.OperationalError:
                        overload_seconds=time.perf_counter()-overload_start
                        assert overload_seconds<7, overload_seconds
                    finally:
                        release.set()
                    times=[v for future in futures for v in future.result(timeout=90)]
                seconds=time.perf_counter()-start
                g=server.group
                assert g.statements==n*ops and g.commits<=n*ops
                with psycopg.connect(**options) as c:
                    assert c.execute("SELECT COUNT(*) FROM t").fetchone()==(n*ops,)
                groups,largest=g.commits,g.max_group
                overlap=threading.Barrier(n,timeout=60)
                def collide(_):
                    with psycopg.connect(**options) as c:
                        overlap.wait()
                        try:
                            c.execute("INSERT INTO t VALUES (%s,%s)",(n*ops,777))
                        except psycopg.Error as error:
                            if "constraint" not in str(error).lower(): raise
                            return False
                        return True
                with ThreadPoolExecutor(max_workers=n) as pool:
                    outcomes=list(pool.map(collide,range(n)))
                assert outcomes.count(True)==1 and outcomes.count(False)==n-1
                out={"overload_rejected":True,"overload_seconds":overload_seconds,"mixed_read_rollback":n,"overlap_accepted":1,"overlap_rejected":n-1,"clients":n,"ops_per_client":ops,"acks":len(times),"seconds_including_connect":seconds,"throughput_including_connect":len(times)/seconds,"p50_ms":statistics.median(times),"p95_ms":pct(times,.95),"p99_ms":pct(times,.99),"max_ms":max(times),"groups":groups,"largest_group":largest}
            finally:
                server.shutdown();thread.join()
        with Connection(exe,path,mode="general",timeout=120) as c:
            rows=c.execute("SELECT * FROM t ORDER BY id")
            assert rows==[[i*ops+j,j] for i in range(n) for j in range(ops)]+[[n*ops,777]]
        out["exact_reopened_rows"]=len(rows)
        return out
results=[]
for n in (tuple(map(int,sys.argv[3].split(","))) if len(sys.argv)>3 else (8,16,32,64)):
    try:
        r=run(n,int(sys.argv[4]) if len(sys.argv)>4 else 20)
    except Exception as e:
        r={"clients":n,"error":repr(e)}
    results.append(r)
    print(json.dumps(r),flush=True)
Path(sys.argv[2]).write_text(json.dumps(results,indent=2)+"\n")
if any("error" in r for r in results): sys.exit(1)
