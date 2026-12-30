#!/usr/bin/env python3
"""Linux RSS snapshots around BEGIN, 100 indexed UPDATEs, ROLLBACK."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from blooddb_client import Connection


def rss(process):
    status=Path(f"/proc/{process.pid}/status").read_text().splitlines()
    return int(next(line.split()[1] for line in status if line.startswith("VmRSS:")))


def run(binary, root):
    with Connection(binary,root,mode="general",timeout=120) as c:
        c.execute("CREATE TABLE t(id INT PRIMARY KEY,val INT)")
        c.execute("BEGIN")
        for offset in range(0,100000,500):
            c.execute("INSERT INTO t VALUES "+",".join(f"({i},{i})" for i in range(offset,offset+500)))
        c.execute("COMMIT")
        before=rss(c.process)
        c.execute("BEGIN")
        begun=rss(c.process)
        for i in range(100):
            c.execute(f"UPDATE t SET val=-1 WHERE id={i}")
        updated=rss(c.process)
        c.execute("ROLLBACK")
        rolled=rss(c.process)
        assert c.execute("SELECT val FROM t WHERE id=99")==[[99]]
        return {"before_begin_kib":before,"after_begin_kib":begun,
                "after_100_updates_kib":updated,"after_rollback_kib":rolled,
                "begin_rss_delta_kib":begun-before}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--before",type=lambda s:Path(s).resolve(),required=True)
    p.add_argument("--after",type=lambda s:Path(s).resolve(),required=True)
    a=p.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        print(json.dumps({k:run(b,Path(temp)/k) for k,b in (("before",a.before),("after",a.after))},indent=2))
