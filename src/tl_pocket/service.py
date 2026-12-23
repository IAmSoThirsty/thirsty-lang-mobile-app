"""Bounded loopback host for the native 0.9.25 note policy."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import time
import uuid

HERE=Path(__file__).resolve().parent
POLICY=HERE/"sync.tarl"
PROGRAM=HERE/"sync.thirsty"
IDENTITIES=("editor-a","editor-b","reader")
OPS=("pull","push","permission")
TOKEN=re.compile(r"[A-Za-z0-9_-]{24,96}\Z")
DRAFT=re.compile(r"[0-9a-f]{32}\Z")
MAX_BODY=12288
DEADLINE=25
DB_MAGIC=0x544C504E
ASSETS={"/":("index.html","text/html; charset=utf-8"),"/app.mjs":("app.mjs","text/javascript; charset=utf-8"),
        "/core.mjs":("core.mjs","text/javascript; charset=utf-8"),"/app.css":("app.css","text/css; charset=utf-8")}
DENIALS={"identity_required":401,"editor_required":403,"fixture_permission_denied":403,
         "invalid_request":400,"unsupported_operation":400,"draft_id_conflict":409,"revision_conflict":409}


class Refused(Exception):
    """Stable, non-sensitive local-fixture rejection."""


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")


def unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:
            raise ValueError
        result[k]=v
    return result


def forbidden_constant(_):
    raise ValueError


def decode(raw):
    return json.loads(raw.decode("utf-8"),object_pairs_hook=unique,parse_constant=forbidden_constant)


def registration():
    return {"schema":"HAP-1","adapter_id":"tl-pocket-sync","adapter_version":"0.1.0","host_profile":"linux-loopback",
            "owner":"Thirsty's Projects LLC","adapter_sha256":sha(Path(__file__).read_bytes()),
            "declared_capabilities":[
                {"capability_id":op,"action":op,"resource_selector":"pocket:fixture/note",
                 "input_schema_ref":"contracts/sync.md#protocol","output_schema_ref":"contracts/host-adapter.schema.json#/$defs/receipt",
                 "max_bytes":MAX_BODY,"timeout_ms":DEADLINE*1000,"effect_class":"write" if op=="push" else "read"}
                for op in OPS]}


class Gate:
    def __init__(self):
        self.exe=shutil.which("thirsty")
        if self.exe is None:
            raise Refused("runtime_unavailable")
        result=self.run(["--version"])
        if result.returncode or result.stderr or result.stdout!=b"Thirsty-Lang 0.9.25\n":
            raise Refused("runtime_version_mismatch")

    def run(self,args,raw=b""):
        try:
            env={k:v for k,v in os.environ.items() if not k.startswith("TL_POCKET_")}
            return subprocess.run([self.exe,*args],input=raw,capture_output=True,check=False,timeout=DEADLINE,env=env)
        except (OSError,subprocess.TimeoutExpired) as exc:
            raise Refused("runtime_unavailable") from exc

    def decide(self,facts):
        try:
            wire=encode(facts)+b"\n"
            if len(wire)>14400:
                raise ValueError
            r=self.run(["run","--policy",str(POLICY),"--authority","local-pocket-sync",
                        "--max-stdin-bytes","14400","--max-stdout-bytes","1024","--max-steps","12000",str(PROGRAM)],wire)
            if r.returncode or r.stderr or len(r.stdout)>1024:
                raise ValueError
            obj=decode(r.stdout)
            if type(obj) is not dict or set(obj)!={"verdict","reason"}:
                raise ValueError
            verdict,why=obj["verdict"],obj["reason"]
            if type(why) is not str:
                raise ValueError
            if (verdict=="ALLOW" and why in ("push","pull") and why==facts["payload"]["op"]) or (
                    verdict=="DENY" and why in DENIALS):
                return verdict,why
        except (ValueError,UnicodeError,RecursionError,TypeError,KeyError) as exc:
            raise Refused("runtime_denial_or_failure") from exc
        raise Refused("runtime_denial_or_failure")


class App:
    def __init__(self,path,tokens):
        if (set(tokens)!=set(IDENTITIES) or any(type(v) is not str or TOKEN.fullmatch(v) is None for v in tokens.values())
                or len(set(tokens.values()))!=len(IDENTITIES)):
            raise Refused("invalid_fixture_credentials")
        self.tokens={k:sha(v.encode()) for k,v in tokens.items()}
        self.gate=Gate()
        path=Path(path)
        if path.is_symlink():
            raise Refused("invalid_database_path")
        self.db=sqlite3.connect(path,timeout=2,isolation_level=None)
        self.db.row_factory=sqlite3.Row
        try:
            self.db.execute("BEGIN IMMEDIATE")
            stamp=self.db.execute("PRAGMA application_id").fetchone()[0]
            tables=self.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            if stamp!=DB_MAGIC and (stamp!=0 or tables):
                raise Refused("unrelated_database")
            self.db.execute("CREATE TABLE IF NOT EXISTS note(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL, revision INTEGER NOT NULL)")
            self.db.execute("""CREATE TABLE IF NOT EXISTS applied(actor TEXT NOT NULL,draft_id TEXT NOT NULL,
                               digest TEXT NOT NULL, revision INTEGER NOT NULL,audit_id TEXT NOT NULL,
                               PRIMARY KEY(actor,draft_id))""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS audit(id TEXT PRIMARY KEY,actor TEXT NOT NULL,
                               payload_sha256 TEXT NOT NULL,policy_sha256 TEXT NOT NULL,created_utc TEXT NOT NULL)""")
            self.db.execute("INSERT OR IGNORE INTO note VALUES(1,'',0)")
            self.db.execute(f"PRAGMA application_id={DB_MAGIC}")
            self.db.commit()
        except BaseException:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def decide(self,actor,secret,payload):
        actor=actor if actor in IDENTITIES else "unknown"
        authenticated=actor in self.tokens and hmac.compare_digest(self.tokens[actor],sha(secret.encode()))
        get=payload.get if type(payload) is dict else (lambda *_:None)
        raw=encode(payload)
        op=get("op")
        op=op if type(op) is str and op in OPS else "unsupported"
        began=time.monotonic()
        request_id=str(uuid.uuid4())
        input_hash=sha(raw)
        policy_hash=sha(POLICY.read_bytes())

        def response(code,verdict,why,effect,note=None,audit=None):
            proof={"schema":"HAP-1","request_id":request_id,"adapter_id":"tl-pocket-sync","capability_id":op,
                   "action":op,"canonical_resource":"pocket:fixture/note","authority_ref":f"local:{actor}",
                   "adapter_sha256":registration()["adapter_sha256"],"input_sha256":input_hash,
                   "policy_sha256":policy_hash,"verdict":verdict,"reason_code":why,
                   "decided_at_utc":datetime.now(timezone.utc).isoformat(),"effect_state":effect,"audit_ref":audit}
            return code,{"note":note,"receipt":proof}

        applied=False
        try:
            self.db.execute("BEGIN IMMEDIATE")
            note=dict(self.db.execute("SELECT body,revision FROM note WHERE id=1").fetchone())
            draft=get("draft_id")
            body=get("body")
            valid_id=type(draft) is str and DRAFT.fullmatch(draft) is not None
            valid_body=type(body) is str and len(body.encode())<=8192 and all(c.isprintable() or c in "\n\t" for c in body)
            old=self.db.execute("SELECT digest,revision,audit_id FROM applied WHERE actor=? AND draft_id=?",(actor,draft)).fetchone() if valid_id else None
            match=old is not None and hmac.compare_digest(old["digest"],input_hash)
            verdict,why=self.gate.decide({"identity_ok":authenticated,"actor":actor,"payload":payload,
                                         "valid_id":valid_id,"valid_body":valid_body,"revision":note["revision"],
                                         "duplicate":match,"id_collision":old is not None and not match})
            if verdict!="ALLOW":
                self.db.rollback()
                return response(DENIALS[why],"DENY",why,"NOT_EXECUTED",note if why=="revision_conflict" else None)
            if time.monotonic()-began>=DEADLINE:
                self.db.rollback()
                return response(503,"DENY","deadline_elapsed","NOT_EXECUTED")
            if op=="pull":
                self.db.commit()
                return response(200,"ALLOW","pull","COMMITTED",note)
            if match:
                self.db.rollback()
                return response(200,"ALLOW","duplicate","NOT_EXECUTED",{"body":body,"revision":old["revision"]},old["audit_id"])
            if note["revision"]>=512:
                self.db.rollback()
                return response(503,"DENY","fixture_capacity","NOT_EXECUTED")
            applied=True
            revision=note["revision"]+1
            self.db.execute("INSERT INTO audit VALUES(?,?,?,?,?)",
                            (request_id,actor,input_hash,policy_hash,datetime.now(timezone.utc).isoformat()))
            self.db.execute("UPDATE note SET body=?,revision=? WHERE id=1",(body,revision))
            self.db.execute("INSERT INTO applied VALUES(?,?,?,?,?)",(actor,draft,input_hash,revision,request_id))
            self.db.commit()
            return response(200,"ALLOW","push","COMMITTED",{"body":body,"revision":revision},request_id)
        except Refused:
            self.db.rollback()
            return response(503,"DENY","runtime_unavailable","NOT_EXECUTED")
        except sqlite3.Error:
            self.db.rollback()
            return response(503,"ALLOW" if applied else "DENY","storage_rolled_back" if applied else "storage_unavailable",
                            "FAILED" if applied else "NOT_EXECUTED")


class Handler(BaseHTTPRequestHandler):
    server_version="TL-Pocket"
    sys_version=""
    protocol_version="HTTP/1.0"

    def log_message(self,*_):
        pass

    def setup(self):
        self.request.settimeout(3)
        super().setup()

    def header(self,name,default=None):
        values=self.headers.get_all(name)
        if values is None:
            return default
        if len(values)!=1:
            raise ValueError
        return values[0]

    def local(self):
        origin=self.header("Origin")
        host=f"127.0.0.1:{self.server.server_port}"
        return self.header("Host")==host and origin in (None,"http://"+host)

    def reply(self,code,data,kind="application/json"):
        if type(data) is not bytes:
            data=encode(data)
        self.send_response(code)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Connection","close")
        self.send_header("Content-Security-Policy","default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        try:
            self.wfile.write(data)
        except OSError:
            pass

    def do_GET(self):
        try:
            if self.path not in ASSETS:
                return self.reply(404,{"error":"unknown_route"})
            if not self.local():
                return self.reply(403,{"error":"loopback_required"})
        except ValueError:
            return self.reply(400,{"error":"invalid_headers"})
        name,kind=ASSETS[self.path]
        self.reply(200,(HERE/"assets"/name).read_bytes(),kind)

    def do_POST(self):
        try:
            if self.path!="/v1/sync":
                return self.reply(404,{"error":"unknown_route"})
            if not self.local():
                return self.reply(403,{"error":"loopback_required"})
            if (self.header("Content-Type")!="application/json" or self.headers.get("Transfer-Encoding") is not None
                    or self.headers.get("Expect") is not None):
                raise ValueError
            size=self.header("Content-Length","0")
            if re.fullmatch(r"[0-9]{1,5}",size) is None or int(size)<2:
                raise ValueError
            if int(size)>MAX_BODY:
                return self.reply(413,{"error":"payload_too_large"})
            raw=self.rfile.read(int(size))
            if len(raw)!=int(size):
                raise ValueError
            payload=decode(raw)
            # Reject lone surrogates and re-encoding expansions before the guest.
            if len(encode(payload))>MAX_BODY:
                raise ValueError
            actor=self.header("X-Fixture-Identity","")
            auth=self.header("Authorization","")
            secret=auth[7:] if auth.startswith("Bearer ") else ""
            if type(actor) is not str or len(actor)>32 or len(secret)>96:
                raise ValueError
        except (ValueError,UnicodeError,RecursionError,TimeoutError):
            return self.reply(400,{"error":"invalid_wire"})
        code,value=self.server.app.decide(actor,secret,payload)
        self.reply(code,value)


def server(port,app):
    http=HTTPServer(("127.0.0.1",port),Handler)
    http.app=app
    return http
