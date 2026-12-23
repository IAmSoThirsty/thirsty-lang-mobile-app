// Shared offline state machine used by the bundled mobile UI and portable fixture.
const VERSION = 1;
const encoder = new TextEncoder();
const distinct = /^[0-9a-f]{32}$/;

function noteShape(note) {
  return note && typeof note.body === "string" && Number.isSafeInteger(note.revision) && note.revision >= 0;
}
function verified(s) {
  return s && s.version === VERSION && noteShape(s.note) &&
    (s.draft === null || (typeof s.draft?.body === "string" && Number.isSafeInteger(s.draft.base_rev)
      && s.draft.base_rev >= 0 && distinct.test(s.draft.draft_id))) &&
    (s.conflict === null || (noteShape(s.conflict) && s.draft !== null));
}
function checkBody(raw) {
  if (typeof raw !== "string" || [...raw].length > 2048 || encoder.encode(raw).length > 8192) {
    throw new Error("note_limit");
  }
  if (typeof raw.isWellFormed === "function" && !raw.isWellFormed()) {
    throw new Error("invalid_note");
  }
  for (const char of raw) {
    if (char !== "\n" && char !== "\t" && /[\p{C}\p{Zl}\p{Zp}]/u.test(char)) throw new Error("invalid_note");
  }
}
function newID() {
  return Array.from(globalThis.crypto.getRandomValues(new Uint8Array(16)), x => x.toString(16).padStart(2, "0")).join("");
}
function copy(s) { return JSON.parse(JSON.stringify(s)); }

export class PocketNotes {
  #store;
  #state;
  #newID;
  #tail = Promise.resolve();

  static async create(store, newId = newID) {
    const data = await store.load();
    const state = data === null ? {version: VERSION, note: {body: "", revision: 0}, draft: null, conflict: null} : JSON.parse(data);
    if (!verified(state)) throw new Error("invalid_saved_note");
    return new PocketNotes(store, state, newId);
  }

  constructor(store, state, newId) { this.#store = store; this.#state = state; this.#newID = newId; }
  snapshot() { return copy(this.#state); }
  #ordered(fn) {
    const job = this.#tail.then(fn);
    this.#tail = job.catch(() => {});
    return job;
  }
  async #commit(state) {
    await this.#store.save(JSON.stringify(state));
    this.#state = state;
    return this.snapshot();
  }
  stage(body) {
    return this.#ordered(() => {
      checkBody(body);
      const draftId = this.#newID();
      if (!distinct.test(draftId)) throw new Error("invalid_draft_id");
      const baseRev = this.#state.draft?.base_rev ?? this.#state.note.revision;
      return this.#commit({...this.#state, draft: {body, base_rev: baseRev, draft_id: draftId}});
    });
  }
  sync(transport) {
    return this.#ordered(async () => {
      if (this.#state.conflict) return {status: "resolution_required"};
      const draft = this.#state.draft;
      let reply;
      try { reply = await transport(draft ? {op:"push", ...draft} : {op:"pull"}); }
      catch { return {status: "offline"}; }
      if (reply?.status === 200 && noteShape(reply.note) && reply.receipt?.verdict === "ALLOW"
          && (reply.receipt.effect_state === "COMMITTED" || reply.receipt.reason_code === "duplicate")) {
        await this.#commit({version: VERSION, note: reply.note, draft: null, conflict: null});
        return {status: "synced", reason: reply.receipt.reason_code};
      }
      if (draft && reply?.status === 409 && reply.receipt?.reason_code === "revision_conflict" && noteShape(reply.note)) {
        await this.#commit({...this.#state, conflict: reply.note});
        return {status: "conflict"};
      }
      return {status: "refused", reason: reply?.receipt?.reason_code ?? "sync_unavailable"};
    });
  }
  resolve(choice) {
    return this.#ordered(() => {
      const {conflict,draft} = this.#state;
      if (!conflict || !draft) throw new Error("no_conflict");
      if (choice === "server") return this.#commit({version: VERSION, note: conflict, draft: null, conflict: null});
      if (choice === "mine") {
        const draftId = this.#newID();
        if (!distinct.test(draftId)) throw new Error("invalid_draft_id");
        return this.#commit({version: VERSION, note: conflict, conflict: null,
                             draft: {...draft, base_rev: conflict.revision, draft_id: draftId}});
      }
      throw new Error("unsupported_resolution");
    });
  }
  async fixturePermission(feature, transport) {
    if (!["camera","location","notifications"].includes(feature)) throw new Error("unknown_feature");
    try {
      const reply = await transport({op:"permission",feature});
      return {status:"refused",reason: reply?.receipt?.reason_code ?? "fixture_permission_denied"};
    } catch { return {status:"refused",reason:"offline_permission_denied"}; }
  }
}
