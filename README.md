# Thirsty-Lang Pocket Notes

A ground-up offline note editor with Android and iOS client projects and a
loopback sync fixture powered by native Thirsty-Lang 0.9.25 at the effect
boundary. **Linux browser and portable state tests are verified. Android and
iOS compilation, install, simulator and device testing are not verified.**

## Run the local reference

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install .
tl-pocket demo
```

The CLI starts a disposable loopback service, sends two competing drafts against
one revision, observes the conflict, resolves it explicitly and confirms a
fixture camera request is refused. To open the same editor in a browser, set
distinct local-only tokens (24–96 letters, digits, underscores or hyphens) in
`TL_POCKET_EDITOR_A`, `TL_POCKET_EDITOR_B` and `TL_POCKET_READER`, then run:

```sh
tl-pocket serve --db ./pocket.sqlite3 --port 8765
```

Open `http://127.0.0.1:8765/`. Select an identity and enter its matching
fixture token when syncing. Saving a draft does not require a network connection
or credential. A stale draft never overwrites a newer note automatically. Keep
your draft and sync again only after choosing it, or explicitly use the server
version. The reader may view the fixture note but may not commit a shared edit.

The browser needs the local service to fetch the app shell initially and on
reload; the Android and iOS projects bundle it. Browser storage is not evidence
for a mobile OS restart. The fixture stores no browser credentials on disk.

## Mobile source projects

- [Android Java shell](native/android): build with Android SDK API 35, compatible
  Gradle and JDK 17 or later using `gradle -p native/android assembleDebug`.
  Supply SDK configuration in your development environment. The shell uses
  app-private SharedPreferences and AndroidX WebView asset serving. To use the
  local sync fixture from an emulator, start it on the host and run
  `adb reverse tcp:8765 tcp:8765` in your own development environment.
- [iOS SwiftUI/WKWebView shell](native/ios): on a Mac with Xcode, the iOS Simulator
  and XcodeGen, run `python native/make-ios-assets.py` and then
  `(cd native/ios && xcodegen generate)`. Open `native/ios/Pocket.xcodeproj`.
  It uses an atomic file in the app's Application Support storage and a
  reply-capable WebKit bridge. Host sync is simulator loopback only in this design.
  The narrowly scoped IP exception follows the Apple
  [ATS exception domains documentation](https://developer.apple.com/documentation/bundleresources/information-property-list/nsapptransportsecurity/nsexceptiondomains).

Both bridges have a fixed loopback sync endpoint, no arbitrary URL input,
no permission-changing methods, and no write path outside app-private storage.
They host the shared WebView UI, not a separate native widget toolkit.
The permission choices are deliberately denial fixtures. No camera, maps,
location sensors or push notifications are accessed. Do not point this
plaintext fixture at a production service.

See the [protocol](contracts/sync.md), [feature ledger](feature-ledger.json)
and [evidence](evidence/). MIT; Thirsty-Lang is a separate pinned dependency.
