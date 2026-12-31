#!/usr/bin/env python3
"""Paired query-plan microbenchmarks on identical native memory fixtures."""
import argparse,json,statistics,sys,time,hashlib
from pathlib import Path
from contextlib import ExitStack
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from blooddb_client import Connection

p=argparse.ArgumentParser(description=__doc__)
p.add_argument("before",type=Path); p.add_argument("after",type=Path)
p.add_argument("--output",type=Path,required=True);p.add_argument("--repeat",type=int,default=15)
a=p.parse_args(); assert a.repeat>0
n=100000
queries={
    "count_all":("SELECT COUNT(*) FROM r",[[n]]),
    "limit_offset":("SELECT id FROM r WHERE id>=10 LIMIT 10 OFFSET 20",[[x] for x in range(30,40)]),
    "indexed_join":("SELECT SUM(r.val) FROM l JOIN r ON l.k=r.id",[[sum(range(0,10000,10))]]),
}
raw={k:{"before":[],"after":[]} for k in queries}
with ExitStack() as stack:
    dbs={k:stack.enter_context(Connection(v,mode="general",timeout=120)) for k,v in (("before",a.before),("after",a.after))}
    for db in dbs.values():
        db.execute("CREATE TABLE r(id INT PRIMARY KEY,val INT)");db.execute("CREATE TABLE l(id INT PRIMARY KEY,k INT)")
        for start in range(0,n,500): db.execute("INSERT INTO r VALUES "+",".join(f"({i},{i})" for i in range(start,start+500)))
        for start in range(0,1000,500): db.execute("INSERT INTO l VALUES "+",".join(f"({i},{i*10})" for i in range(start,start+500)))
    for name,(query,expected) in queries.items():
        for db in dbs.values():
            if db.execute(query)!=expected: raise AssertionError(name)
        for i in range(a.repeat):
            for key in (("before","after") if i%2==0 else ("after","before")):
                start=time.perf_counter_ns(); actual=dbs[key].execute(query); elapsed=(time.perf_counter_ns()-start)/1e6
                if actual!=expected: raise AssertionError((name,key))
                raw[name][key].append(elapsed)
med={name:{k:statistics.median(v) for k,v in values.items()} for name,values in raw.items()}
result={"rows":n,"repeat":a.repeat,"sha256":{k:hashlib.sha256(v.read_bytes()).hexdigest() for k,v in (("before",a.before),("after",a.after))},"median_ms":med,"raw_ms":raw}
a.output.write_text(json.dumps(result,indent=2)+"\n");print(json.dumps(med,indent=2))
