import Foundation
import SwiftUI
import WebKit

@main struct PocketApp: App {
    var body: some Scene {
        WindowGroup { PocketView() }
    }
}

struct PocketView: UIViewRepresentable {
    func makeCoordinator() -> PocketBridge { PocketBridge() }

    func makeUIView(context: Context) -> WKWebView {
        let cfg = WKWebViewConfiguration()
        cfg.websiteDataStore = .nonPersistent()
        cfg.userContentController.addScriptMessageHandler(context.coordinator, contentWorld: .page, name: "pocket")
        let web = WKWebView(frame: .zero, configuration: cfg)
        web.navigationDelegate = context.coordinator
        if let root = Bundle.main.resourceURL?.appendingPathComponent("Resources", isDirectory: true) {
            context.coordinator.home = root.appendingPathComponent("index.html")
            web.loadFileURL(root.appendingPathComponent("index.html"), allowingReadAccessTo: root)
        }
        return web
    }

    func updateUIView(_ view: WKWebView, context: Context) {}

    static func dismantleUIView(_ view: WKWebView, coordinator: PocketBridge) {
        view.stopLoading()
        coordinator.stop()
        view.configuration.userContentController.removeScriptMessageHandler(forName: "pocket", contentWorld: .page)
    }
}

final class PocketBridge: NSObject, WKScriptMessageHandlerWithReply, WKNavigationDelegate, URLSessionTaskDelegate {
    var home: URL?
    private enum BridgeFailure: Error { case invalid }
    private lazy var http: URLSession = {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.connectionProxyDictionary = [:]
        cfg.timeoutIntervalForRequest = 30
        return URLSession(configuration: cfg, delegate: self, delegateQueue: nil)
    }()

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let ok = action.targetFrame?.isMainFrame == true && action.request.url?.standardizedFileURL == home?.standardizedFileURL
        decisionHandler(ok ? .allow : .cancel)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func stop() { http.invalidateAndCancel() }

    private func localState() throws -> URL {
        let dir = try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask,
                                              appropriateFor: nil, create: true)
        return dir.appendingPathComponent("pocket-state.json")
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        guard message.frameInfo.isMainFrame,
              message.frameInfo.request.url?.standardizedFileURL == home?.standardizedFileURL,
              let body = message.body as? [String:Any], let op = body["op"] as? String else {
            replyHandler(["ok":false],nil)
            return
        }
        do {
            switch op {
            case "load":
                let url = try localState()
                if FileManager.default.fileExists(atPath:url.path) {
                    let size = try url.resourceValues(forKeys:[.fileSizeKey]).fileSize ?? 0
                    guard size <= 32768 else { throw BridgeFailure.invalid }
                    let stored = try String(contentsOf:url,encoding:.utf8)
                    replyHandler(["ok":true,"value":stored],nil)
                } else {
                    replyHandler(["ok":true,"value":NSNull()],nil)
                }
            case "save":
                guard let raw = body["value"] as? String, raw.utf8.count <= 32768 else { throw BridgeFailure.invalid }
                try Data(raw.utf8).write(to:localState(),options:.atomic)
                replyHandler(["ok":true,"value":NSNull()],nil)
            case "sync":
                guard let args = body["value"] as? [String:Any],
                      let actor = args["identity"] as? String, ["editor-a","editor-b","reader"].contains(actor),
                      let token = args["token"] as? String,
                      token.range(of:"^[A-Za-z0-9_-]{0,96}$",options:.regularExpression) != nil,
                      let payload = args["payload"] as? [String:Any] else { throw BridgeFailure.invalid }
                let data = try JSONSerialization.data(withJSONObject:payload,options:[])
                guard data.count <= 12288 else { throw BridgeFailure.invalid }
                guard let origin = URL(string:"http://127.0.0.1:8765/v1/sync") else { throw BridgeFailure.invalid }
                var request = URLRequest(url:origin)
                request.httpMethod = "POST"
                request.httpBody = data
                request.setValue("application/json",forHTTPHeaderField:"Content-Type")
                request.setValue(actor,forHTTPHeaderField:"X-Fixture-Identity")
                request.setValue("Bearer "+token,forHTTPHeaderField:"Authorization")
                http.dataTask(with:request) { data,response,error in
                    DispatchQueue.main.async {
                        guard error == nil, let data = data, data.count <= 16384,
                              let response = response as? HTTPURLResponse, response.statusCode < 300 || response.statusCode >= 400,
                              var obj = (try? JSONSerialization.jsonObject(with:data)) as? [String:Any] else {
                            replyHandler(["ok":false],nil)
                            return
                        }
                        obj["status"] = response.statusCode
                        replyHandler(["ok":true,"value":obj],nil)
                    }
                }.resume()
            default:
                replyHandler(["ok":false],nil)
            }
        } catch {
            replyHandler(["ok":false],nil)
        }
    }
}
