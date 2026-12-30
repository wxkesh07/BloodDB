#!/usr/bin/env python3
"""Mixed format upgrade, cross-page strings, and fail-closed page checks."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from blooddb_client import Connection


def connect(exe,path):
    return Connection(exe,path,mode="general",timeout=120)


def check(exe,old,path):
    large="தமிழ்'O'Reilly" * 1500
    quoted=large.replace("'","''")
    with connect(old or exe,path) as db:
        db.execute("CREATE TABLE t(id BIGINT PRIMARY KEY, val TEXT, flag BOOL)")
        db.execute(f"INSERT INTO t VALUES (-9223372036854775808,'{quoted}',TRUE),(9223372036854775807,NULL,FALSE)")
        db.execute("CHECKPOINT")
        db.execute("INSERT INTO t VALUES (0,'tail',NULL)")
    expected=[[-9223372036854775808,large,True],[0,"tail",None],[9223372036854775807,None,False]]
    with connect(exe,path) as db:
        assert db.execute("SELECT * FROM t ORDER BY id")==expected
        db.execute("UPDATE t SET val='new' WHERE id=0")
        expected[1][1]="new"
    with connect(exe,path) as db:
        assert db.execute("SELECT * FROM t ORDER BY id")==expected
        db.execute("CHECKPOINT")
    ck=Path(str(path)+".checkpoint")
    data=ck.read_bytes()
    assert len(data)>40+16384 and (len(data)-40)%16384==0
    # Damage the interior of a non-final page. Reopen must fail closed.
    damaged=bytearray(data); damaged[40+16384+50]^=1
    ck.write_bytes(damaged)
    p=subprocess.run([str(exe),"general",str(path)],input="SELECT COUNT(*) FROM t\n",text=True,capture_output=True)
    assert p.stdout and not json.loads(p.stdout.splitlines()[0])["ok"]
    ck.write_bytes(data)
    with connect(exe,path) as db:
        assert db.execute("SELECT * FROM t ORDER BY id")==expected
    print(json.dumps({"legacy_upgrade":bool(old),"pages":(len(data)-40)//16384,"text_bytes":len(large.encode()),"corrupt_page_rejected":True,"rows_exact":3}))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("exe",type=lambda p:Path(p).resolve())
    p.add_argument("--old",type=lambda p:Path(p).resolve())
    args=p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        check(args.exe,args.old,Path(tmp)/"db")
