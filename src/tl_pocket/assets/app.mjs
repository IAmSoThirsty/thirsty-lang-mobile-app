import { PocketNotes } from "./core.mjs";

const $ = id => document.getElementById(id);
const key = "tl-pocket-state-1";
const android = window.ThirstyBridge;
const ios = window.webkit?.messageHandlers?.pocket;
let notes;
const say = text => { $("status").textContent = text; };

function parseNative(raw) {
  const result = typeof raw === "string" ? JSON.parse(raw) : raw;
  if (!result?.ok) throw new Error("native_bridge_failed");
  return result.value;
}
async function native(op, value) {
  if (android) return parseNative(android.perform(JSON.stringify({op,value})));
  if (ios) return parseNative(await ios.postMessage({op,value}));
  throw new Error("bridge_unavailable");
}
const local = {
  load: () => android || ios ? native("load", null) : localStorage.getItem(key),
  save: async raw => {
    if (android || ios) return native("save", raw);
    localStorage.setItem(key, raw);
  },
};
async function transport(payload) {
  const identity = $("identity").value;
  const token = $("pass").value;
  if (android || ios) return native("sync",{identity, token, payload});
  const signal = AbortSignal.timeout(30000);
  const r = await fetch("/v1/sync", {method: "POST", headers: {"Content-Type":"application/json",
                         "X-Fixture-Identity":identity, "Authorization":"Bearer "+token}, body:JSON.stringify(payload),signal});
  return {status:r.status,...await r.json()};
}
function paint() {
  const snap = notes.snapshot();
  $("body").value = snap.draft?.body ?? snap.note.body;
  $("conflict").hidden = !snap.conflict;
  $("remote-body").textContent = snap.conflict?.body ?? "";
}
const run = fn => async () => {
  if (!notes) return;
  try { await fn(); } catch { say("Could not complete the action. Your saved draft was not discarded."); }
};
$("save").addEventListener("click",run(async () => {
  await notes.stage($("body").value);
  say("Draft saved on this device.");
}));
$("sync").addEventListener("click",run(async () => {
  const before=notes.snapshot();
  if ($("body").value !== (before.draft?.body ?? before.note.body)) {
    say("Save your edits as a draft before syncing.");
    return;
  }
  const r=await notes.sync(transport);
  paint();
  const messages={offline:"Offline. Draft kept on this device.", synced:"Synced with the local fixture.",
                  refused:"Sync refused. Draft kept on this device.", conflict:"Conflict: choose which version to keep.",
                  resolution_required:"Resolve the conflict before syncing."};
  say(messages[r.status]);
}));
$("keep").addEventListener("click",run(async () => {
  await notes.resolve("mine"); paint(); say("Draft kept. Sync to submit it using the new revision.");
}));
$("server-copy").addEventListener("click",run(async () => {
  await notes.resolve("server"); paint(); say("Using the server version.");
}));
for (const button of document.querySelectorAll("[data-feature]")) {
  button.addEventListener("click",run(async () => {
    await notes.fixturePermission(button.dataset.feature,transport);
    say("Permission refused. No device API was invoked.");
  }));
}
try {
  notes=await PocketNotes.create(local); paint();
  for (const id of ["body","save","sync"]) $(id).disabled=false;
  say(notes.snapshot().draft ? "Saved draft is available offline." : "Local note ready.");
} catch { say("Local state could not be opened. It has not been overwritten."); }
