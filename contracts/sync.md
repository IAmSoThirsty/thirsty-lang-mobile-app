# Pocket sync and mobile boundaries

## Protocol

The local service binds to 127.0.0.1 and serves UI assets from a static
allowlist. Send bounded JSON to POST /v1/sync with a fixture identity in
X-Fixture-Identity and the matching Authorization bearer. Fixture tokens
are not inputs to native code, receipts or draft storage.

- `{"op":"pull"}` returns the shared fixture note and current revision.
- `{"op":"push","base_rev":0,"body":"Draft","draft_id":"<32 hex>"}`
  succeeds only for a matching editor and revision. The body may use
  printable text, line feeds and tabs, up to 2048 code points and 8192
  UTF-8 bytes. A duplicate of the **same editor, draft ID and body/base**
  returns the already committed revision without another effect. The same
  identifier with different input is refused.
- `{"op":"permission","feature":"camera"}`, or location or notifications,
  returns fixture permission refusal. No native permission caller exists
  on this path.

A stale draft returns 409 with the current copy only after the role is
accepted; the durable local state machine retains both versions across
restart. Choosing the local draft rebases it against the shown copy using
a new ID; the user still initiates the next sync. Choosing the server
copy clears the pending draft without a shared write.

A HAP-1 receipt includes the bounded input hash, current policy/hash,
actor reference, decision and effect state. A committed update references
its persisted audit row. Wire errors can occur before receipt formation.
A receipt is not a signature, and a local draft is not a committed shared
note. The fixture caps successful updates at 512; use a new local database
for another demonstration instead of overwriting history automatically.

## Boundaries and evidence

The native Thirsty-Lang gate evaluates identity facts, role, payload/revision,
duplicate handling and permission refusal **inside** the SQLite transaction.
The host rejects malformed envelopes, checks token identity with
library-backed comparison and fails closed if the guest cannot decide.
The guest's scope is just its standard imports, stdin and stdout. The host
writes the audit row, note update and duplicate guard as one commit.

The browser test uses a mobile viewport and real Chromium local storage,
reloading the app shell online while preserving a draft saved with network
disabled. The portable Node test reloads durable file-backed state without
a live UI and exercises actual loopback sync against the native gate.
Bundled mobile shells use corresponding app-private storage adapters.
Neither the Chromium nor Node evidence establishes Android/iOS build,
WebView behavior, OS permission flow, or physical-device interoperability.
