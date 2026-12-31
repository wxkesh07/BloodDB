#!/usr/bin/env python3
"""Paired filtered-SUM scan benchmark; process-local memory, no storage I/O."""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from blooddb_client import Connection

def setup(executable, rows):
    c=Connection(executable, mode="general", timeout=120)
    c.execute("CREATE TABLE t(id INT PRIMARY KEY,amount INT,category INT)")
    c.execute("BEGIN")
    for start in range(0,rows,500):
        c.execute("INSERT INTO t VALUES "+",".join(
            f"({i},{i%1000},{i%100})" for i in range(start,min(rows,start+500))))
    c.execute("COMMIT")
    return c

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before",type=Path,required=True)
    p.add_argument("--after",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--rows",type=int,default=100000)
    p.add_argument("--repeat",type=int,default=31)
    p.add_argument("--minimum-gain",type=float,default=.10)
    a=p.parse_args()
    if min(a.rows,a.repeat)<=0: p.error("positive rows and repeat required")
    query="SELECT SUM(amount) FROM t WHERE category>=50"
    expected=[[sum(i%1000 for i in range(a.rows) if i%100>=50) if a.rows>50 else None]]
    timings=[[],[]]
    with setup(a.before,a.rows) as before, setup(a.after,a.rows) as after:
        for c in (before,after):
            if c.execute(query)!=expected: raise AssertionError("warmup result mismatch")
        for i in range(a.repeat):
            for j,c in ([(0,before),(1,after)] if i%2==0 else [(1,after),(0,before)]):
                start=time.perf_counter_ns()
                actual=c.execute(query)
                timings[j].append((time.perf_counter_ns()-start)/1e6)
                if actual!=expected: raise AssertionError((query,actual,expected))
    med=list(map(statistics.median,timings))
    result={"rows":a.rows,"repeat":a.repeat,"expected":expected,"median_ms":{"before":med[0],"after":med[1]},
            "latencies_ms":{"before":timings[0],"after":timings[1]},"relative_reduction":1-med[1]/med[0]}
    a.output.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps({k:v for k,v in result.items() if k!="latencies_ms"}))
    if med[1]>med[0]*(1-a.minimum_gain): sys.exit("target gain not met")

if __name__=="__main__": main()
