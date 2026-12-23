"""Local Pocket sync host and real fixture demo."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from http.client import HTTPConnection,HTTPException
import os
from pathlib import Path
import secrets
import select
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from . import service

ENV={k:"TL_POCKET_"+k.replace("-","_").upper() for k in service.IDENTITIES}


def fixture_tokens():
    return {k:secrets.token_urlsafe(24) for k in ENV}


def post(port,actor,token,obj,raw=None):
    conn=HTTPConnection("127.0.0.1",port,timeout=30)
    try:
        conn.request("POST","/v1/sync",service.encode(obj) if raw is None else raw,
                     {"Content-Type":"application/json","X-Fixture-Identity":actor,"Authorization":"Bearer "+token})
        r=conn.getresponse()
        data=r.read(16385)
        if len(data)>16384:
            raise service.Refused("local_response_limit")
        return r.status,service.decode(data)
    except (ValueError,OSError,HTTPException) as exc:
        raise service.Refused("local_transport_unavailable") from exc
    finally:
        conn.close()


@contextmanager
def fixture_server(path,tokens):
    env={**os.environ,**{ENV[k]:v for k,v in tokens.items()}}
    with subprocess.Popen([sys.executable,"-m","tl_pocket.cli","serve","--port","0","--db",str(path)],
                          env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
        try:
            if p.stdout is None or not select.select([p.stdout],[],[],40)[0]:
                raise service.Refused("fixture_unavailable")
            start=service.decode(p.stdout.readline(1024))
            if start.get("host")!="127.0.0.1" or not 1<=start.get("port",0)<=65535:
                raise service.Refused("invalid_fixture_host")
            yield start["port"]
        except (ValueError,AttributeError) as exc:
            raise service.Refused("fixture_unavailable") from exc
        finally:
            if p.poll() is None:
                p.terminate()
            try:
                p.communicate(timeout=6)
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate()


def demo():
    tokens=fixture_tokens()
    with TemporaryDirectory(prefix="tl-pocket-") as tmp:
        with fixture_server(Path(tmp,"fixture.sqlite3"),tokens) as port:
            a,first=post(port,"editor-a",tokens["editor-a"],{"op":"push","draft_id":"1"*32,"body":"First draft","base_rev":0})
            b,conflict=post(port,"editor-b",tokens["editor-b"],{"op":"push","draft_id":"2"*32,"body":"Offline draft","base_rev":0})
            c,retry=post(port,"editor-b",tokens["editor-b"],{"op":"push","draft_id":"3"*32,"body":"Offline draft","base_rev":conflict["note"]["revision"]})
            d,deny=post(port,"reader",tokens["reader"],{"op":"permission","feature":"camera"})
            if (a,b,c,d)!=(200,409,200,403) or retry["note"]["revision"]!=2:
                raise service.Refused("fixture_unverified")
            return {"status":"PASS","first":first["note"],"conflict":conflict["receipt"]["reason_code"],
                    "resolved":retry["note"],"permission":deny["receipt"]["reason_code"]}


def port_number(value):
    n=int(value)
    if not 0<=n<=65535:
        raise argparse.ArgumentTypeError("expected port 0 through 65535")
    return n


def main(argv=None):
    p=argparse.ArgumentParser(description="Pocket Notes Thirsty-Lang loopback fixture")
    sub=p.add_subparsers(dest="cmd",required=True)
    serve=sub.add_parser("serve",help="Serve the local note sync and browser fixture.")
    serve.add_argument("--db",type=Path,required=True)
    serve.add_argument("--port",type=port_number,default=8765)
    sub.add_parser("demo",help="Exercise conflict and permission refusal on a disposable local fixture.")
    sub.add_parser("registration",help="Print the local adapter registration.")
    options=p.parse_args(argv)
    try:
        if options.cmd=="serve":
            app=service.App(options.db,{k:os.environ.get(v,"") for k,v in ENV.items()})
            try:
                with service.server(options.port,app) as server:
                    print(service.encode({"host":"127.0.0.1","port":server.server_port}).decode(),flush=True)
                    server.serve_forever(poll_interval=.15)
            finally:
                app.close()
            return 0
        value=demo() if options.cmd=="demo" else service.registration()
        print(service.encode(value).decode())
        return 0
    except (service.Refused,OSError,sqlite3.Error) as exc:
        reason=str(exc) if isinstance(exc,service.Refused) else "local_resource_unavailable"
        print(service.encode({"error":reason}).decode(),file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__=="__main__":
    raise SystemExit(main())
