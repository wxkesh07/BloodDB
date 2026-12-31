#!/usr/bin/env python3
"""Actual psycopg/libpq client, TLS verification and transaction integration."""
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import threading

import psycopg

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from postgres_gateway import Gateway, ProtocolError, bind_sql, MAX_MESSAGE
from blooddb_client import BloodDBError


def verify_admission(exe,root):
    # One Bind parameter is legal on the wire; repeated expansion must not
    # construct a SQL command exceeding the native line limit.
    literal="'" + "é"*(MAX_MESSAGE//4) + "'"
    try:
        bind_sql("SELECT $1,$1,$1",[literal])
    except ProtocolError as error:
        assert "limit" in str(error).lower()
    else:
        raise AssertionError("oversized expansion accepted")
    with Gateway(("127.0.0.1",0),exe,root/"admission","blooddb","test-password123",group_commit_ms=5) as server:
        try:
            server.group.execute("INSERT " + "x"*MAX_MESSAGE)
        except BloodDBError as error:
            assert "limit" in str(error).lower(), str(error)
        else:
            raise AssertionError("oversized group SQL accepted")


def run(exe,root):
    verify_admission(exe,root)
    cert=root/"cert.pem"
    key=root/"key.pem"
    subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1",
                    "-keyout",str(key),"-out",str(cert),"-subj","/CN=localhost",
                    "-addext","subjectAltName=DNS:localhost,IP:127.0.0.1"],
                   check=True,capture_output=True)
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version=ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(cert,key)
    with Gateway(("127.0.0.1",0),exe,root/"db","blooddb","test-password123",tls) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        options=dict(host="127.0.0.1",port=server.server_address[1],dbname="blooddb",
                     user="blooddb",password="test-password123",autocommit=True,
                     sslmode="verify-full",sslrootcert=str(cert),connect_timeout=5)
        try:
            try:
                psycopg.connect(**{**options,"password":"wrong"})
            except psycopg.OperationalError:
                pass
            else:
                raise AssertionError("wrong password accepted")
            with psycopg.connect(**options) as a, psycopg.connect(**options) as b:
                assert a.pgconn.ssl_in_use
                a.execute("CREATE TABLE t(id INT PRIMARY KEY, name TEXT, active BOOLEAN)")
                a.execute("INSERT INTO t VALUES (%s,%s,%s)",(1,"O'Reilly",True))
                a.execute("INSERT INTO t VALUES (%s,%s,%s)",(2,"தமிழ்",False))
                for _ in range(8):
                    assert a.execute("SELECT * FROM t WHERE id = %s",(1,),prepare=True,binary=True).fetchall()==[(1,"O'Reilly",True)]
                a.execute("BEGIN"); b.execute("BEGIN")
                a.execute("UPDATE t SET name=%s WHERE id=%s",("new A",1))
                b.execute("UPDATE t SET name=%s WHERE id=%s",("new B",2))
                a.execute("COMMIT")
                assert b.execute("SELECT name FROM t WHERE id=1").fetchone()==("O'Reilly",)
                b.execute("COMMIT")
                assert a.execute("SELECT * FROM t ORDER BY id").fetchall()==[(1,"new A",True),(2,"new B",False)]
                a.execute("BEGIN")
                try:
                    a.execute("INSERT INTO t VALUES (1,'duplicate',true)")
                except psycopg.Error:
                    pass
                else:
                    raise AssertionError("duplicate accepted")
                a.execute("ROLLBACK")
                a.execute("INSERT INTO t VALUES (%s,%s,%s)",(3,None,None))
                assert b.execute("SELECT * FROM t WHERE id=3",binary=True).fetchall()==[(3,None,None)]
            print("PASS: TLS verify-full, authentication rejection, binary/text parameters and prepared queries, concurrent commits, rollback, NULL")
        finally:
            server.shutdown()
            thread.join()


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as d:
        run(Path(sys.argv[1]).resolve(),Path(d))
