#!/usr/bin/env python3
"""Exercise actual independent PostgreSQL clients sharing durable commit groups."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import tempfile
import threading
import time
import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from postgres_gateway import Gateway
from blooddb_client import Connection


def run(exe, delay):
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"group"
        with Gateway(("127.0.0.1",0),exe,path,"blooddb","test-password123",group_commit_ms=delay) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            options=dict(host="127.0.0.1",port=server.server_address[1],dbname="blooddb",
                         user="blooddb",password="test-password123",sslmode="disable",autocommit=True)
            try:
                with psycopg.connect(**options) as c:
                    c.execute("CREATE TABLE t(id INT PRIMARY KEY,value INT)")
                barrier=threading.Barrier(8)
                retries=[0]*8
                def writer(key):
                    with psycopg.connect(**options) as c:
                        for trial in range(20):
                            ident=key*100+trial
                            barrier.wait(timeout=15)
                            # Plain mode can reject stale concurrent autocommit
                            # writes. Group mode should commit every distinct key.
                            while True:
                                try:
                                    c.execute("INSERT INTO t VALUES (%s,%s)",(ident,trial))
                                    break
                                except psycopg.errors.SerializationFailure:
                                    if delay: raise
                                    retries[key]+=1
                                    time.sleep(.001)
                            barrier.wait(timeout=15)
                start=time.perf_counter()
                with ThreadPoolExecutor(max_workers=8) as pool:
                    list(pool.map(writer,range(8)))
                seconds=time.perf_counter()-start
                with psycopg.connect(**options) as c:
                    assert c.execute("SELECT COUNT(*) FROM t").fetchone()==(160,)
                if delay:
                    g=server.group
                    assert g.statements==160 and g.commits<160 and g.max_group>1
                    stats={"groups":g.commits,"statements":g.statements,"largest_group":g.max_group}
                    # Invalid statement and legitimate same-window request.
                    pair=threading.Barrier(2)
                    def duplicate(valid):
                        with psycopg.connect(**options) as c:
                            pair.wait(timeout=15)
                            try:
                                c.execute(f"INSERT INTO t VALUES ({999 if valid else 0},99)")
                            except psycopg.Error:
                                assert not valid
                            else:
                                assert valid
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        list(pool.map(duplicate,[False,True]))
                else:
                    stats={"groups":160,"statements":160,"largest_group":1}
            finally:
                server.shutdown();thread.join()
        with Connection(exe,path,mode="general") as c:
            expected=[[i*100+j,j] for i in range(8) for j in range(20)]
            if delay: expected.append([999,99])
            assert c.execute("SELECT * FROM t ORDER BY id")==expected
        return {"delay_ms":delay,"seconds":seconds,"verified_rows":len(expected),"serialization_retries":sum(retries),**stats}


if __name__=="__main__":
    import json
    exe=Path(sys.argv[1]).resolve()
    print(json.dumps([run(exe,0),run(exe,5)],indent=2))
