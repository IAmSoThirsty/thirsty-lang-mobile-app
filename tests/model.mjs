import { strict as assert } from "node:assert";
import { mkdtemp, readFile, rename, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import os from "node:os";
import { PocketNotes } from "../src/tl_pocket/assets/core.mjs";

const port = Number(process.env.TEST_PORT);
const tokens = {"editor-a":process.env.TEST_A,"editor-b":process.env.TEST_B,reader:process.env.TEST_READER};
const home = await mkdtemp(path.join(os.tmpdir(),"pocket-model-"));
let id=0;
function ids(){ return (++id).toString(16).padStart(32,"0"); }
function store(name){
  const file=path.join(home,name);
  return {
    async load(){ try {return await readFile(file,"utf8");} catch(e){if(e.code==="ENOENT")return null;throw e;} },
    async save(raw){await writeFile(file+".pending",raw,{mode:0o600});await rename(file+".pending",file);},
  };
}
const transport=actor=>async payload=>{
  const r=await fetch(`http://127.0.0.1:${port}/v1/sync`,{method:"POST",headers:{"Content-Type":"application/json",
    "X-Fixture-Identity":actor,Authorization:"Bearer "+tokens[actor]},body:JSON.stringify(payload)});
  return {status:r.status,...await r.json()};
};
try {
  let a=await PocketNotes.create(store("a"),ids);
  let b=await PocketNotes.create(store("b"),ids);
  await a.stage("A's first local draft");
  await b.stage("B's offline draft");
  b=await PocketNotes.create(store("b"),ids);
  assert.equal(b.snapshot().draft.body,"B's offline draft");
  assert.equal((await b.sync(async()=>{throw new Error("offline")})).status,"offline");
  assert.equal((await a.sync(transport("editor-a"))).status,"synced");
  assert.equal((await b.sync(transport("editor-b"))).status,"conflict");
  b=await PocketNotes.create(store("b"),ids);
  assert.equal(b.snapshot().conflict.body,"A's first local draft");
  assert.equal((await b.sync(transport("editor-b"))).status,"resolution_required");
  await b.resolve("mine");
  assert.equal(b.snapshot().draft.base_rev,1);
  assert.equal((await b.sync(transport("editor-b"))).status,"synced");
  assert.equal(b.snapshot().note.revision,2);
  await a.stage("Another draft from stale base");
  assert.equal((await a.sync(transport("editor-a"))).status,"conflict");
  await a.resolve("server");
  assert.equal(a.snapshot().draft,null);
  assert.equal(a.snapshot().note.body,"B's offline draft");
  await a.stage("A response loss test");
  const changed=transport("editor-a");
  assert.equal((await a.sync(async payload=>{await changed(payload);throw new Error("lost reply");})).status,"offline");
  assert.equal((await a.sync(changed)).reason,"duplicate");
  assert.equal(a.snapshot().note.revision,3);
  const r=await PocketNotes.create(store("reader"),ids);
  await r.stage("Read role cannot write");
  assert.equal((await r.sync(transport("reader"))).reason,"editor_required");
  assert.equal(r.snapshot().draft.body,"Read role cannot write");
  assert.equal((await r.fixturePermission("location",transport("reader"))).reason,"fixture_permission_denied");
  assert.equal((await r.fixturePermission("camera",async()=>{throw new Error("offline")})).reason,"offline_permission_denied");
  console.log(JSON.stringify({status:"PASS",offline_restart:true,resolved:["mine","server"],lost_reply:"duplicate",final_revision:3}));
} finally { await rm(home,{recursive:true,force:true}); }
