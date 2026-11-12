import Foundation

struct BrowserCDPDialog: Sendable {
    let marker: String
    let contextID: Int
    let frameID: String
    let url: String
    let kind: String
    let message: String
    let accept: Bool
    let prompt: String?

    var binding: String { "__jarvisDialog_" + marker }
}

enum BrowserCDPDialogFailure: String, Error {
    case mismatch = "browser_dialog_mismatch"
    case authorityUnavailable = "browser_dialog_authority_unavailable"
}

/// One explicit page endpoint. No target discovery, browser-wide attachment,
/// cookie API, arbitrary expression argument or retry is exposed to the model.
@MainActor
final class BrowserAutomationCDP {
    let targetID: String
    private let socket: URLSessionWebSocketTask?
    private let session: URLSession?
    private let relay: BrowserExtensionRelayPeer?
    private var sequence = 0
    private var stopped = false
    var closed: Bool { stopped || relay?.closed == true }
    private(set) var navigationObserved = false

    init(endpoint: URL, targetID: String) throws {
        guard ["127.0.0.1", "[::1]", "::1"].contains(endpoint.host ?? ""),
              endpoint.user == nil, endpoint.password == nil, endpoint.query == nil,
              endpoint.fragment == nil, let port = endpoint.port, (1...65535).contains(port),
              targetID.range(of: "^[A-Za-z0-9_-]{1,128}$", options: .regularExpression) != nil
        else { throw BrowserAutomationError.invalidArguments }
        var components = URLComponents(url: endpoint, resolvingAgainstBaseURL: false)!
        if endpoint.scheme == "http", endpoint.path.isEmpty || endpoint.path == "/" {
            components.scheme = "ws"
            components.path = "/devtools/page/" + targetID
        } else {
            guard endpoint.scheme == "ws", endpoint.path == "/devtools/page/" + targetID else {
                throw BrowserAutomationError.invalidArguments
            }
        }
        guard let url = components.url else { throw BrowserAutomationError.invalidArguments }
        self.targetID = targetID
        let config = URLSessionConfiguration.ephemeral
        config.httpShouldSetCookies = false
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.timeoutIntervalForRequest = 6
        config.timeoutIntervalForResource = 10
        let session = URLSession(configuration: config, delegate: BrowserAutomationNoRedirect(), delegateQueue: nil)
        let socket = session.webSocketTask(with: url)
        self.session = session
        self.socket = socket
        relay = nil
        socket.maximumMessageSize = 262_144
        socket.resume()
    }

    init(relay: BrowserExtensionRelayPeer, targetID: String) {
        self.targetID = targetID
        self.relay = relay
        session = nil
        socket = nil
    }

    func close() {
        guard !stopped else { return }
        stopped = true
        relay?.close()
        socket?.cancel(with: .goingAway, reason: nil)
        session?.invalidateAndCancel()
    }

    func call(_ method: String, params: [String: RPCValue] = [:]) async throws -> RPCValue {
        try await bounded { [self] in
            let id = try await send(method, params: params)
            for _ in 0..<128 {
                let value = try await receive()
                if value["id"].integer != nil { return try response(value, id: id) }
            }
            throw BrowserAutomationError.unavailable
        }
    }

    /// A modal blocks the original evaluate response. Keep a single socket
    /// reader and account for every in-flight request by its own ID.
    func clickHandlingDialog(_ dialog: BrowserCDPDialog, params: [String: RPCValue],
                             authorize: @escaping @MainActor @Sendable () async throws -> Void)
        async throws -> (evaluation: RPCValue, resolved: Bool) {
        try await bounded { [self] in
            let clickID = try await send("Runtime.evaluate", params: params)
            var barrierID: Int?, handleID: Int?
            var signalStarted = false, signalEnded = false
            var modalOpened = false, modalClosed = false, handled = false
            var evaluation: RPCValue?
            for _ in 0..<128 {
                let value = try await receive()
                let event = value["method"].string
                let fields = value["params"]
                if navigationObserved || event == "Inspector.detached" {
                    throw BrowserCDPDialogFailure.mismatch
                }
                if let id = value["id"].integer {
                    if id == clickID {
                        guard evaluation == nil else { throw BrowserAutomationError.unavailable }
                        evaluation = try response(value, id: clickID)
                        if !modalOpened, let evaluation { return (evaluation, false) }
                    } else if let barrierID, id == barrierID {
                        let info = try response(value, id: barrierID)["targetInfo"]
                        guard handleID == nil, !signalEnded, evaluation == nil,
                              info["targetId"].string == targetID, info["type"].string == "page",
                              info["url"].string?.utf8.elementsEqual(dialog.url.utf8) == true else {
                            throw BrowserCDPDialogFailure.mismatch
                        }
                        var answer: [String: RPCValue] = ["accept": .bool(dialog.accept)]
                        if let prompt = dialog.prompt { answer["promptText"] = .string(prompt) }
                        do { try await authorize() }
                        catch { throw BrowserCDPDialogFailure.authorityUnavailable }
                        handleID = try await send("Page.handleJavaScriptDialog", params: answer)
                    } else if let handleID, id == handleID, !handled {
                        _ = try response(value, id: handleID)
                        handled = true
                    } else { throw BrowserAutomationError.unavailable }
                } else if event == "Runtime.bindingCalled", fields["name"].string == dialog.binding {
                    guard fields["executionContextId"].integer == dialog.contextID else {
                        throw BrowserCDPDialogFailure.mismatch
                    }
                    switch fields["payload"].string {
                    case "begin" where !signalStarted: signalStarted = true
                    case "end" where signalStarted && !signalEnded: signalEnded = true
                    default: throw BrowserCDPDialogFailure.mismatch
                    }
                } else if event == "Page.javascriptDialogOpening" {
                    guard !signalEnded, !modalOpened, evaluation == nil,
                          fields["frameId"].string == dialog.frameID,
                          fields["url"].string?.utf8.elementsEqual(dialog.url.utf8) == true,
                          fields["type"].string == dialog.kind,
                          fields["message"].string?.utf8.elementsEqual(dialog.message.utf8) == true else {
                        throw BrowserCDPDialogFailure.mismatch
                    }
                    modalOpened = true
                } else if event == "Page.javascriptDialogClosed" {
                    guard handleID != nil, !modalClosed, fields["frameId"].string == dialog.frameID,
                          fields["result"].bool == dialog.accept else {
                        throw BrowserCDPDialogFailure.mismatch
                    }
                    if let prompt = dialog.prompt,
                       fields["userInput"].string?.utf8.elementsEqual(prompt.utf8) != true {
                        throw BrowserCDPDialogFailure.mismatch
                    }
                    modalClosed = true
                }
                if modalOpened, signalStarted, barrierID == nil {
                    guard !signalEnded, evaluation == nil else { throw BrowserCDPDialogFailure.mismatch }
                    do { try await authorize() }
                    catch { throw BrowserCDPDialogFailure.authorityUnavailable }
                    // Renderer binding and browser modal signals can arrive in
                    // either order. This browser-side reply drains any close,
                    // replacement or navigation already queued during review.
                    barrierID = try await send("Target.getTargetInfo", params: ["targetId": .string(targetID)])
                }
                if let evaluation, handled, modalClosed, signalEnded { return (evaluation, true) }
            }
            throw BrowserAutomationError.unavailable
        }
    }

    private func send(_ method: String, params: [String: RPCValue]) async throws -> Int {
        try Task.checkCancellation()
        guard !closed, sequence < 1_000_000 else { throw BrowserAutomationError.unavailable }
        sequence += 1
        let id = sequence
        let request = RPCValue.object(["id": .number(Double(id)), "method": .string(method),
                                       "params": .object(params)])
        let data = try JSONEncoder().encode(request)
        guard data.count <= 65_536, let text = String(data: data, encoding: .utf8) else {
            throw BrowserAutomationError.oversized
        }
        if let relay { try await relay.send(data) }
        else if let socket { try await socket.send(.string(text)) }
        else { throw BrowserAutomationError.unavailable }
        return id
    }

    private func receive() async throws -> RPCValue {
        let bytes: Data
        if let relay { bytes = try await relay.receive() }
        else if let socket {
            switch try await socket.receive() {
            case .data(let value): bytes = value
            case .string(let value): bytes = Data(value.utf8)
            @unknown default: throw BrowserAutomationError.unavailable
            }
        } else {
            throw BrowserAutomationError.unavailable
        }
        guard bytes.count <= 262_144 else { throw BrowserAutomationError.oversized }
        let value = try JSONDecoder().decode(RPCValue.self, from: bytes)
        switch value["method"].string {
        case "Page.frameNavigated", "Page.navigatedWithinDocument", "Page.frameDetached",
             "Page.frameStartedNavigating", "Runtime.executionContextsCleared",
             "Runtime.executionContextDestroyed":
            navigationObserved = true
        default: break
        }
        return value
    }

    private func response(_ value: RPCValue, id: Int) throws -> RPCValue {
        guard value["id"].integer == id, value["error"] == .null, value["result"].object != nil else {
            throw BrowserAutomationError.unavailable
        }
        return value["result"]
    }

    private func bounded<T: Sendable>(_ work: @escaping @MainActor @Sendable () async throws -> T) async throws -> T {
        do {
            return try await withTaskCancellationHandler {
                try await withThrowingTaskGroup(of: T.self) { group in
                    group.addTask { try await work() }
                    group.addTask { [self] in
                        try await Task.sleep(for: .seconds(6))
                        await self.close()
                        throw BrowserAutomationError.unavailable
                    }
                    defer { group.cancelAll() }
                    guard let result = try await group.next() else { throw BrowserAutomationError.unavailable }
                    return result
                }
            } onCancel: { [socket, weak self] in
                socket?.cancel(with: .goingAway, reason: nil)
                Task { @MainActor in self?.close() }
            }
        } catch {
            // Cancelling the socket releases a receive that ignored task cancellation.
            close()
            throw error
        }
    }

    func clearNavigationObservation() { navigationObserved = false }
}

final class BrowserAutomationNoRedirect: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask,
        willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
        completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
}
