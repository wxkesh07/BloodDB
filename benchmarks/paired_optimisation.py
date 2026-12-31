#!/usr/bin/env python3
"""AB/BA alternating paired BloodDB binaries using identical seeded workloads."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import tempfile

from relational_benchmark import trial

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--before",type=lambda s:Path(s).resolve(),required=True)
    p.add_argument("--after",type=lambda s:Path(s).resolve(),required=True)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--repeat",type=int,default=3)
    a=p.parse_args()
    data={"rows":100000,"lookups":1000,"commits":25,"batch":500,"seed":713,
          "repeat":a.repeat,"sha256":{k:hashlib.sha256(v.read_bytes()).hexdigest() for k,v in (("before",a.before),("after",a.after))},
          "runs":{"before":[],"after":[]}}
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(a.repeat):
            names=["before","after"] if i%2==0 else ["after","before"]
            for name in names:
                r=trial("BloodDB",Path(tmp),getattr(a,name),100000,1000,25,713+i,500)
                data["runs"][name].append(r)
                print(name,i+1,r,flush=True)
    data["median_ms"]={name:{k:statistics.median(r[k] for r in rows) for k in rows[0] if k.endswith("_ms")} for name,rows in data["runs"].items()}
    data["speedup"]={k:data["median_ms"]["before"][k]/v for k,v in data["median_ms"]["after"].items()}
    a.output.write_text(json.dumps(data,indent=2)+"\n")

if __name__=="__main__":
    main()
