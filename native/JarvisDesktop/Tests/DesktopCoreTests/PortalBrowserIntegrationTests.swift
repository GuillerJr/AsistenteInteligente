import Foundation
import WebKit
import XCTest
@testable import DesktopCore

/// A real WebKit page, signed RPC and the production portal listener.
/// The account, reviews and HTTP destination all belong to this test.
@MainActor
final class PortalBrowserIntegrationTests: XCTestCase {
    func testWebKitShowsWebSocketMessagesAsInertTextOnlyAfterOpening() async throws {
        let transport = try await launchFixture()
        let portal = PortalClient(transport: transport)
        let info = try await transport.call("fixture.portal.info")
        let port = try XCTUnwrap(info["port"].integer)
        _ = try await transport.call("product.initialize", params: ["temporary": .bool(false)])
        let scope = try await makeChat("Emisión QA", transport: transport)
        let other = try await makeChat("Aislado QA", transport: transport)
        let target = try XCTUnwrap(PortalTarget(label: "Avisos QA", port: port, path: "/qa/events",
                                                lifetimeSeconds: 120, websocket: true))
        let denied = try await portal.review(scope: scope, action: .open(target))
        let decision = try await portal.decide(denied, allow: false)
        XCTAssertEqual(decision, .denied)
        let review = try await portal.review(scope: scope, action: .open(target))
        guard case .opened(let entry) = try await portal.decide(review, allow: true) else {
            return XCTFail("Falta el portal de texto en vivo.")
        }
        XCTAssertTrue(entry.websocket)
        let list = try await portal.list(scope: scope)
        XCTAssertEqual(list, [entry])
        var wrongChat = other.params
        wrongChat["portal_id"] = .string(entry.id)
        try await assertUnavailable(transport, method: "portal.link", params: wrongChat)
        let url = try await portal.link(for: entry)
        let initial = try await transport.call("fixture.portal.trace")
        XCTAssertEqual(initial["requests"], .array([]))
        let browser = PortalTestBrowser()
        let visible = try await browser.visit(url)
        XCTAssertEqual(visible, .document(200, "<b>JARVIS</b>\nSeñal 42"))
        let trace = try await transport.call("fixture.portal.trace")
        XCTAssertEqual(trace["requests"], .array([.object([
            "request": .string("GET /qa/events HTTP/1.1"), "exact_host": .bool(true),
            "credentials_forwarded": .bool(false),
        ])]))
        try await close(portal, scope: scope, entry: entry)
        let afterClose = try await browser.visit(url)
        XCTAssertEqual(afterClose, .failure(NSURLErrorDomain, NSURLErrorCannotConnectToHost))
    }

    func testWebKitPortalHonorsReviewedDestinationChatClosureAndExpiry() async throws {
        let transport = try await launchFixture()
        let portal = PortalClient(transport: transport)
        let info = try await transport.call("fixture.portal.info")
        let port = try XCTUnwrap(info["port"].integer)
        _ = try await transport.call("product.initialize", params: ["temporary": .bool(false)])
        let chatA = try await makeChat("Portal QA A", transport: transport)
        let chatB = try await makeChat("Portal QA B", transport: transport)
        let browser = PortalTestBrowser()

        let first = try await open(portal, scope: chatA, port: port, path: "/qa/a", ttl: 120)
        let other = try await open(portal, scope: chatB, port: port, path: "/qa/b", ttl: 120)
        let linkA = try await portal.link(for: first)
        let linkB = try await portal.link(for: other)
        let listA = try await portal.list(scope: chatA)
        let listB = try await portal.list(scope: chatB)
        XCTAssertEqual(listA.map(\.id), [first.id])
        XCTAssertEqual(listB.map(\.id), [other.id])
        XCTAssertNotEqual(linkA.port, port)
        XCTAssertNotEqual(linkB.port, port)
        let initialTrace = try await transport.call("fixture.portal.trace")
        XCTAssertEqual(initialTrace["requests"], .array([]))

        var wrongChat = chatB.params
        wrongChat["portal_id"] = .string(first.id)
        try await assertUnavailable(transport, method: "portal.link", params: wrongChat)
        wrongChat["action"] = .string("close")
        try await assertUnavailable(transport, method: "portal.review", params: wrongChat)

        let visibleA = try await browser.visit(linkA)
        XCTAssertEqual(visibleA, .document(200, "PORTAL QA A"))
        let visibleB = try await browser.visit(linkB)
        XCTAssertEqual(visibleB, .document(200, "PORTAL QA B"))
        try await close(portal, scope: chatA, entry: first)
        let afterClose = try await browser.visit(linkA)
        XCTAssertEqual(afterClose, .failure(NSURLErrorDomain, NSURLErrorCannotConnectToHost))
        let remaining = try await portal.list(scope: chatA)
        XCTAssertTrue(remaining.isEmpty)
        let untouchedB = try await browser.visit(linkB)
        XCTAssertEqual(untouchedB, .document(200, "PORTAL QA B"))

        let short = try await open(portal, scope: chatA, port: port, path: "/qa/expira", ttl: 15)
        let afterDeadline = ContinuousClock.now.advanced(by: .seconds(15))
        let expiringLink = try await portal.link(for: short)
        let beforeExpiry = try await browser.visit(expiringLink)
        XCTAssertEqual(beforeExpiry, .document(200, "PORTAL QA VIGENTE"))
        // Do not ask the portal RPCs to look up the expired entry first. A
        // fresh browser navigation must fail after its real monotonic lease.
        try await ContinuousClock().sleep(until: afterDeadline)
        let afterExpiry = try await browser.visit(expiringLink)
        XCTAssertEqual(afterExpiry, .failure(NSURLErrorDomain, NSURLErrorCannotConnectToHost))
        let expiredList = try await portal.list(scope: chatA)
        XCTAssertTrue(expiredList.isEmpty)
        let stale = chatA.params.merging(["portal_id": .string(short.id)]) { _, selected in selected }
        try await assertUnavailable(transport, method: "portal.link", params: stale)
        let stillAvailable = try await browser.visit(linkB)
        XCTAssertEqual(stillAvailable, .document(200, "PORTAL QA B"))
        try await close(portal, scope: chatB, entry: other)

        let trace = try await transport.call("fixture.portal.trace")
        XCTAssertEqual(trace["requests"], .array(["/qa/a", "/qa/b", "/qa/b", "/qa/expira", "/qa/b"].map {
            .object(["request": .string("GET \($0) HTTP/1.1"), "exact_host": .bool(true),
                     "credentials_forwarded": .bool(false)])
        }))

        let assets = ["/qa/preview.css", "/qa/pixel.png", "/unused.jpg"]
        let preview = try await open(portal, scope: chatA, port: port, path: "/qa/view",
                                     ttl: 120, subresources: assets)
        let url = try await portal.link(for: preview)
        let rendered = try await browser.visit(url)
        XCTAssertEqual(rendered, .document(200, "PORTAL QA ASSETS|rgb(18, 52, 86)|1|1"))
        let final = try await transport.call("fixture.portal.trace")
        let extra = try XCTUnwrap(final["requests"].array).dropFirst(5)
        XCTAssertEqual(Array(extra), ["/qa/view", "/qa/preview.css", "/qa/pixel.png"].map {
            RPCValue.object(["request": .string("GET \($0) HTTP/1.1"), "exact_host": .bool(true),
                             "credentials_forwarded": .bool(false)])
        })
        try await close(portal, scope: chatA, entry: preview)

        let redirected = try await open(portal, scope: chatA, port: port, path: "/entrada",
                                        ttl: 120, subresources: assets, redirects: ["/inicio", "/qa/view"])
        let redirectedURL = try await portal.link(for: redirected)
        let visible = try await browser.visit(redirectedURL)
        XCTAssertEqual(visible, rendered)
        let redirectedTrace = try await transport.call("fixture.portal.trace")
        let hops = try XCTUnwrap(redirectedTrace["requests"].array).dropFirst(8)
        XCTAssertEqual(Array(hops), ["/entrada", "/inicio", "/qa/view", "/qa/preview.css", "/qa/pixel.png"].map {
            RPCValue.object(["request": .string("GET \($0) HTTP/1.1"), "exact_host": .bool(true),
                             "credentials_forwarded": .bool(false)])
        })
        try await close(portal, scope: chatA, entry: redirected)
    }

    private func makeChat(_ title: String, transport: LocalRPCClient) async throws -> SessionScope {
        let response = try await transport.call("sessions.create", params: [
            "title": .string(title), "temporary": .bool(false)])
        return SessionScope(sessionID: try XCTUnwrap(response["session"]["session_id"].string), temporary: false)
    }

    private func open(_ portal: PortalClient, scope: SessionScope, port: Int, path: String,
                      ttl: Int, subresources: [String] = [], redirects: [String] = []) async throws -> PortalDescriptor {
        let target = try XCTUnwrap(PortalTarget(label: "Vista QA", port: port, path: path, lifetimeSeconds: ttl,
                                                subresources: subresources, redirects: redirects))
        let review = try await portal.review(scope: scope, action: .open(target))
        guard case .opened(let entry) = try await portal.decide(review, allow: true) else {
            throw RPCFailure.invalidResponse
        }
        XCTAssertEqual(entry.scope, scope)
        XCTAssertEqual(entry.port, port)
        XCTAssertEqual(entry.path, path)
        XCTAssertEqual(entry.subresources, subresources)
        XCTAssertEqual(entry.redirects, redirects)
        return entry
    }

    private func close(_ portal: PortalClient, scope: SessionScope, entry: PortalDescriptor) async throws {
        let review = try await portal.review(scope: scope, action: .close(entry))
        let decision = try await portal.decide(review, allow: true)
        XCTAssertEqual(decision, .closed)
    }

    private func assertUnavailable(_ transport: LocalRPCClient, method: String, params: [String: RPCValue],
                                   file: StaticString = #filePath, line: UInt = #line) async throws {
        do {
            _ = try await transport.call(method, params: params)
            XCTFail("El servicio permitió acceder al portal fuera de su vigencia o chat.", file: file, line: line)
        } catch RPCFailure.remote(-32011, _) {
            // This must be a rejection from the server, not a local DTO error.
        }
    }

    private func launchFixture() async throws -> LocalRPCClient {
        let env = ProcessInfo.processInfo.environment
        guard let python = env["JARVIS_DESKTOP_PYTHON"], let source = env["JARVIS_DESKTOP_SOURCE"],
              env["JARVIS_RPC_BOOTSTRAP_PUBLIC_KEY"] != nil, env["JARVIS_RPC_CLIENT_KEY_FILE"] != nil else {
            throw XCTSkip("Usa script/test_desktop.sh para probar el portal con el IPC firmado.")
        }
        let root = "/private/tmp/jarvis-portal-" + UUID().uuidString.prefix(8)
        try FileManager.default.createDirectory(atPath: root, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        let process = Process()
        process.executableURL = URL(fileURLWithPath: python)
        process.arguments = ["-c", LoopbackHTTPFixture.script(Self.script), root]
        process.environment = ["PATH": "/usr/bin:/bin", "HOME": root, "TMPDIR": root,
            "PYTHONPATH": [source, env["JARVIS_DESKTOP_DEPENDENCIES"]].compactMap { $0 }.joined(separator: ":"),
            "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"]
        _ = try startFixtureProcess(process, directory: root)
        let state = root + "/profile"
        try await ServiceBootstrap.waitForHealth(stateDirectory: state, timeout: 8) { process.isRunning }
        let transport = LocalRPCClient(stateDirectory: state, timeout: 4)
        addTeardownBlock { await transport.close() }
        return transport
    }

    private static let script = #"""
import asyncio, base64, hashlib, http.server, pathlib, signal, sys, threading
from jarvis_core.service import JarvisService

root = pathlib.Path(sys.argv[1])
pages = {
    "/qa/a": "PORTAL QA A",
    "/qa/b": "PORTAL QA B",
    "/qa/expira": "PORTAL QA VIGENTE",
}
requests = []

class HTTP(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        requests.append({
            "request": self.requestline,
            "exact_host": self.headers["Host"] == f"127.0.0.1:{self.server.server_port}",
            "credentials_forwarded": any(
                name in self.headers for name in ("Cookie", "Authorization", "Referer")
            ),
        })
        if self.path == "/qa/events":
            assert self.headers["Upgrade"].lower() == "websocket"
            assert self.headers["Sec-WebSocket-Version"] == "13"
            key = self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
            challenge = base64.b64encode(hashlib.sha1(key.encode("ascii")).digest())
            self.protocol_version = "HTTP/1.1"
            self.send_response(101, "Switching Protocols")
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", challenge.decode("ascii"))
            self.end_headers()
            for message in (b"<b>JARVIS</b>", "Señal 42".encode("utf-8")):
                self.wfile.write(bytes((0x81, len(message))) + message)
            self.wfile.write(bytes((0x88, 2, 3, 232)))
            self.close_connection = True
            self.connection.settimeout(3)
            self.rfile.read(8)  # Masked Close with status 1000.
            return
        marker = pages.get(self.path)
        mime = "text/html; charset=utf-8"
        if self.path in ("/entrada", "/inicio"):
            self.send_response(302)
            self.send_header("Location", "/inicio" if self.path == "/entrada" else
                             f"http://127.0.0.1:{self.server.server_port}/qa/view")
            self.send_header("Set-Cookie", "synthetic=private")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/qa/view":
            body = (b'<link rel="stylesheet" href="preview.css"><h1 id="assets">PORTAL QA ASSETS</h1>'
                    b'<img src="/qa/pixel.png"><img src="/blocked.png">')
        elif self.path == "/qa/preview.css":
            mime, body = "text/css", b"#assets { color: #123456 }"
        elif self.path == "/qa/pixel.png":
            mime = "image/png"
            body = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        elif marker is None:
            self.send_error(404)
            return
        else:
            body = f"<!doctype html><html><body><h1>{marker}</h1></body></html>".encode()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass

class OfflinePeer:
    async def aclose(self):
        pass

async def main():
    service = JarvisService(root / "profile", OfflinePeer())
    with LoopbackHTTPServer(("127.0.0.1", 0), HTTP) as upstream:
        thread = threading.Thread(target=upstream.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()

        async def info(_):
            return {"port": upstream.server_port}

        async def trace(_):
            return {"requests": list(requests)}

        service.server._handlers.update({"fixture.portal.info": info, "fixture.portal.trace": trace})
        done = asyncio.Event()
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, done.set)
        try:
            await service.start()
            await done.wait()
        finally:
            try:
                await service.aclose()
            finally:
                upstream.shutdown()
                thread.join()

asyncio.run(main())
"""#
}

@MainActor
private final class PortalTestBrowser: NSObject, WKNavigationDelegate {
    enum Outcome: Equatable {
        case document(Int, String)
        case failure(String, Int)
    }

    private let view: WKWebView
    private var navigation: WKNavigation?
    private var status: Int?
    private var result: Result<Outcome, RPCFailure>?

    override init() {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        view = WKWebView(frame: .zero, configuration: configuration)
        super.init()
        view.navigationDelegate = self
    }

    func visit(_ url: URL) async throws -> Outcome {
        status = nil
        result = nil
        let request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 5)
        navigation = view.load(request)
        guard navigation != nil else { throw RPCFailure.unavailable }
        defer {
            navigation = nil
            view.stopLoading()
        }
        let deadline = ContinuousClock.now.advanced(by: .seconds(6))
        while result == nil, ContinuousClock.now < deadline {
            try await Task.sleep(for: .milliseconds(20))
        }
        guard let result else { throw RPCFailure.unavailable }
        return try result.get()
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if response.isForMainFrame, navigation != nil {
            status = (response.response as? HTTPURLResponse)?.statusCode
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard self.navigation === navigation, let status else { return }
        let inspection = """
            (() => {
                const marker = document.body.textContent.trim();
                const heading = document.getElementById("assets");
                if (!heading) return marker;
                return [marker, getComputedStyle(heading).color, document.images.length,
                        document.images[0]?.naturalWidth].join("|");
            })()
            """
        webView.evaluateJavaScript(inspection, in: nil, in: .defaultClient) { [weak self] value in
            guard let self, self.navigation === navigation else { return }
            guard case .success(let content) = value, let marker = content as? String else {
                self.result = .failure(.invalidResponse)
                return
            }
            self.result = .success(.document(status, marker))
        }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        finishFailure(navigation, error: error)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        finishFailure(navigation, error: error)
    }

    private func finishFailure(_ navigation: WKNavigation?, error: Error) {
        guard self.navigation === navigation else { return }
        let reason = error as NSError
        result = .success(.failure(reason.domain, reason.code))
    }
}
