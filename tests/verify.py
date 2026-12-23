"""Verified cloud fixture, real browser/Node state and native project asset checks."""
from __future__ import annotations

from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import plistlib
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import jsonschema
from tl_pocket import cli,service

ROOT=Path(__file__).resolve().parents[1]
APP=[str(Path(sys.executable).parent/"tl-pocket")] if os.environ.get("POCKET_INSTALLED") else [sys.executable,"-m","tl_pocket.cli"]
SCHEMA=json.loads((ROOT/"contracts/host-adapter.schema.json").read_text())


def check(which,value):
    jsonschema.Draft202012Validator({**SCHEMA,"$ref":"#/$defs/"+which}).validate(value)


def query(path,sql):
    with sqlite3.connect(path) as db:
        return db.execute(sql).fetchall()


class Verify(unittest.TestCase):
    @contextmanager
    def fixture(self):
        with TemporaryDirectory() as tmp:
            db=Path(tmp,"notes.sqlite3")
            tokens=cli.fixture_tokens()
            with cli.fixture_server(db,tokens) as port:
                yield db, tokens, port

    def entry(self,*args):
        run=subprocess.run([*APP,*args],input=b"",capture_output=True,check=False,timeout=150)
        self.assertEqual(run.returncode,0,run.stderr + run.stdout)
        return json.loads(run.stdout)

    def call(self,port,tokens,actor,body,status=200,raw=None):
        code,value=cli.post(port,actor,tokens[actor],body,raw=raw)
        self.assertEqual(code,status,value)
        if "receipt" in value:
            check("receipt",value["receipt"])
        return value

    def js(self,script,tokens,port):
        env={**os.environ,"TEST_PORT":str(port),"TEST_A":tokens["editor-a"],"TEST_B":tokens["editor-b"],
             "TEST_READER":tokens["reader"]}
        got=subprocess.run(["node",str(ROOT/"tests"/script)],capture_output=True,env=env,check=False,timeout=180)
        self.assertEqual(got.returncode,0,got.stderr + got.stdout)
        return json.loads(got.stdout)

    def test_01_cli_demo(self):
        out=self.entry("demo")
        self.assertEqual(out["status"],"PASS")
        self.assertEqual(out["conflict"],"revision_conflict")
        self.assertEqual(out["permission"],"fixture_permission_denied")
        self.assertEqual(out["resolved"]["revision"],2)

    def test_02_portable_restart_conflict(self):
        with self.fixture() as (db,tokens,port):
            out=self.js("model.mjs",tokens,port)
            self.assertEqual(out["status"],"PASS")
            self.assertTrue(out["offline_restart"])
            self.assertEqual(out["resolved"],["mine","server"])
            self.assertEqual(out["lost_reply"],"duplicate")
            self.assertEqual(query(db,"SELECT body,revision FROM note"),[("A response loss test",3)])
            self.assertEqual(query(db,"SELECT count(*) FROM audit"),[(3,)])

    def test_03_chromium_mobile_viewport(self):
        with self.fixture() as (db,tokens,port):
            out=self.js("browser.cjs",tokens,port)
            self.assertEqual(out["status"],"PASS")
            self.assertTrue(out["offline_browser_restart"])
            self.assertEqual(out["mobile_viewport"],390)
            self.assertEqual(query(db,"SELECT body,revision FROM note"),[("A browser draft, saved offline.",1)])

    def test_04_identity_and_read_only(self):
        with self.fixture() as (db,tokens,port):
            code,refusal=cli.post(port,"editor-a",tokens["reader"],{"op":"pull"})
            self.assertEqual(code,401)
            self.assertEqual(refusal["receipt"]["reason_code"],"identity_required")
            self.assertIsNone(refusal["note"])
            self.call(port,tokens,"reader",{"op":"pull"})
            denial=self.call(port,tokens,"reader",{"op":"push","base_rev":0,"draft_id":"4"*32,"body":"refused"},403)
            self.assertEqual(denial["receipt"]["reason_code"],"editor_required")
            self.assertEqual(query(db,"SELECT count(*) FROM audit"),[(0,)])

    def test_05_permissions(self):
        with self.fixture() as (db,tokens,port):
            for feature in ("camera","location","notifications"):
                out=self.call(port,tokens,"editor-a",{"op":"permission","feature":feature},403)
                self.assertEqual(out["receipt"]["reason_code"],"fixture_permission_denied")
                self.assertEqual(out["receipt"]["effect_state"],"NOT_EXECUTED")
            self.assertEqual(query(db,"SELECT body,revision FROM note"),[("",0)])

    def test_06_wire_and_draft_collision(self):
        with self.fixture() as (db,tokens,port):
            self.call(port,tokens,"editor-a",None,400,raw=b'{"op":"pull","op":"push"}')
            self.call(port,tokens,"editor-a",None,413,raw=b" "*(service.MAX_BODY+1))
            original={"op":"push","base_rev":0,"draft_id":"7"*32,"body":"first"}
            self.call(port,tokens,"editor-a",{**original,"base_rev":True},400)
            self.call(port,tokens,"editor-a",original)
            dup=self.call(port,tokens,"editor-a",original)
            self.assertEqual(dup["receipt"]["reason_code"],"duplicate")
            self.assertEqual(dup["receipt"]["effect_state"],"NOT_EXECUTED")
            collision=self.call(port,tokens,"editor-a",{**original,"body":"other"},409)
            self.assertEqual(collision["receipt"]["reason_code"],"draft_id_conflict")
            self.assertEqual(query(db,"SELECT body,revision FROM note"),[("first",1)])

    def test_07_audit_rolls_back(self):
        with self.fixture() as (db,tokens,port):
            with sqlite3.connect(db) as sql:
                sql.execute("CREATE TRIGGER refused BEFORE UPDATE ON note BEGIN SELECT RAISE(ABORT,'fixture'); END")
            out=self.call(port,tokens,"editor-a",{"op":"push","base_rev":0,"draft_id":"8"*32,"body":"must not commit"},503)
            self.assertEqual(out["receipt"]["reason_code"],"storage_rolled_back")
            self.assertEqual(query(db,"SELECT count(*) FROM applied"),[(0,)])
            self.assertEqual(query(db,"SELECT count(*) FROM audit"),[(0,)])
            self.assertEqual(query(db,"SELECT body,revision FROM note"),[("",0)])

    def test_08_runtime_denial_and_registration(self):
        check("register",self.entry("registration"))
        tokens=cli.fixture_tokens()
        with TemporaryDirectory() as tmp:
            data=Path(tmp,"storage.sqlite3")
            policy=Path(tmp,"deny.tarl")
            policy.write_text('when action == "import" and target == "thirst::json" => ALLOW\n'
                              'when action == "import" and target == "thirst::collections" => ALLOW\n'
                              'when action == "read" and target == "stdin" => ALLOW\nwhen true => DENY\n')
            app=service.App(data,tokens)
            try:
                with patch.object(service,"POLICY",policy):
                    code,value=app.decide("editor-a",tokens["editor-a"],
                                          {"op":"push","base_rev":0,"draft_id":"9"*32,"body":"denied"})
                    self.assertEqual(code,503)
                    self.assertEqual(value["receipt"]["effect_state"],"NOT_EXECUTED")
                self.assertEqual(query(data,"SELECT body,revision FROM note"),[("",0)])
            finally:
                app.close()

    def test_09_platform_config_scope(self):
        android=ROOT/"native/android/app/src/main"
        manifest=ET.parse(android/"AndroidManifest.xml").getroot()
        key="{http://schemas.android.com/apk/res/android}name"
        self.assertEqual([p.attrib[key] for p in manifest.findall("uses-permission")],["android.permission.INTERNET"])
        net=ET.parse(android/"res/xml/network_security_config.xml").getroot()
        self.assertEqual([d.text for d in net.findall(".//domain")],["127.0.0.1"])
        cfg=plistlib.loads((ROOT/"native/ios/Pocket/Info.plist").read_bytes())
        ats=cfg["NSAppTransportSecurity"]
        self.assertNotIn("NSAllowsArbitraryLoads",ats)
        self.assertEqual(list(ats["NSExceptionDomains"]),["127.0.0.1"])
        self.assertTrue(all(not key.endswith("UsageDescription") for key in cfg))
        with TemporaryDirectory() as tmp:
            subprocess.run([sys.executable,str(ROOT/"native/make-ios-assets.py"),tmp],check=True,timeout=15)
            subprocess.run(["node","--check",str(Path(tmp,"native.js"))],check=True,timeout=15)
            self.assertIn('src="./native.js"',Path(tmp,"index.html").read_text())

    def test_10_asset_host(self):
        with self.fixture() as (db,tokens,port):
            conn=HTTPConnection("127.0.0.1",port,timeout=5)
            try:
                conn.request("GET","/")
                res=conn.getresponse()
                self.assertEqual(res.status,200)
                self.assertIn("default-src 'self'",res.getheader("Content-Security-Policy"))
                self.assertIn(b"Pocket Notes",res.read())
            finally:
                conn.close()
            conn=HTTPConnection("127.0.0.1",port,timeout=5)
            try:
                conn.request("GET","/",headers={"Host":"not-loopback"})
                self.assertEqual(conn.getresponse().status,403)
            finally:
                conn.close()


if __name__=="__main__":
    unittest.main(verbosity=2)
