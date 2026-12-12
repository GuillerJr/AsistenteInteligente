import Foundation
import Network
import XCTest
@testable import DesktopCore

@MainActor
final class BrowserExtensionRelayTests: XCTestCase {
    private let target = String(repeating: "a", count: 32)
    private let differentTarget = String(repeating: "b", count: 32)

    private func client(port: Int) async throws -> RelayFixtureSocket {
        let socket = try RelayFixtureSocket(port: port)
        do {
            guard try await socket.upgrade(origin: BrowserExtensionRelay.origin,
                                           subprotocol: BrowserExtensionRelay.subprotocol) else {
                throw RelayFixtureFailure.invalidHandshake
            }
            return socket
        } catch {
            socket.close()
            throw error
        }
    }

    private func hello(code: String, targetID: String) throws -> Data {
        try JSONSerialization.data(withJSONObject: [
            "type": "hello", "version": 1, "code": code, "target_id": targetID,
        ])
    }

    private func received(_ peer: BrowserExtensionRelayPeer) async throws -> Data {
        let deadline = RelayReceiveDeadline()
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak deadline, weak peer] in
            guard let deadline else { return }
            deadline.expired = true
            peer?.close()
        }
        do {
            return try await peer.receive()
        } catch {
            // A fixture deadline is a test failure, not a successful rejection
            // by the relay.
            if deadline.expired { throw RelayFixtureFailure.receiveTimeout }
            throw error
        }
    }

    private func waitUntil(_ condition: @MainActor () -> Bool) async throws {
        let deadline = ContinuousClock.now.advanced(by: .seconds(3))
        while !condition() {
            guard ContinuousClock.now < deadline else { throw BrowserAutomationError.unavailable }
            try await Task.sleep(for: .milliseconds(10))
        }
    }

    func testOnlyAuthenticatedTabCanBeClaimedAndRevocationReleasesWaitingReader() async throws {
        let relay = BrowserExtensionRelay()
        defer { relay.stop() }
        let invitation = try await relay.start()
        XCTAssertEqual(invitation.code.utf8.count, 64)
        let socket = try await client(port: invitation.port)
        defer { socket.close() }
        try await socket.send(hello(code: invitation.code, targetID: target))
        let ready = try await socket.receive()
        let decoded = try JSONSerialization.jsonObject(with: ready) as? [String: Any]
        XCTAssertEqual(decoded?["type"] as? String, "ready")
        XCTAssertEqual(decoded?["version"] as? Int, 1)
        XCTAssertEqual(decoded?["target_id"] as? String, target)

        try await waitUntil { relay.targetID == target }
        XCTAssertNil(relay.code)
        XCTAssertThrowsError(try relay.take(targetID: differentTarget))
        let worker = try relay.take(targetID: target)
        XCTAssertThrowsError(try relay.take(targetID: target))
        let request = Data(#"{"id":1,"method":"Page.enable","params":{}}"#.utf8)
        try await worker.send(request)
        let dispatched = try await socket.receive()
        XCTAssertEqual(dispatched, request)
        let response = Data(#"{"id":1,"result":{}}"#.utf8)
        try await socket.send(response)
        let observed = try await received(worker)
        XCTAssertEqual(observed, response)

        let waiting = Task { try await worker.receive() }
        await Task.yield()
        relay.stop()
        do { _ = try await waiting.value; XCTFail("revocation should close the reader") }
        catch { XCTAssertEqual(error as? BrowserAutomationError, .unavailable) }
        XCTAssertTrue(worker.closed)
        XCTAssertNil(relay.targetID)
        XCTAssertNil(relay.port)
        XCTAssertThrowsError(try relay.take(targetID: target))
    }

    func testWrongOriginSubprotocolAndCodeLeaveInvitationUnconsumed() async throws {
        let relay = BrowserExtensionRelay()
        defer { relay.stop() }
        let invitation = try await relay.start()
        let wrongCode = (invitation.code.first == "0" ? "1" : "0") + String(invitation.code.dropFirst())
        let badUpgrades = [
            ("https://example.com", BrowserExtensionRelay.subprotocol),
            (BrowserExtensionRelay.origin, "different-protocol"),
        ]
        for (origin, subprotocol) in badUpgrades {
            let socket = try RelayFixtureSocket(port: invitation.port)
            defer { socket.close() }
            let upgraded = try await socket.upgrade(origin: origin, subprotocol: subprotocol)
            XCTAssertFalse(upgraded)
            XCTAssertNil(relay.targetID)
            XCTAssertEqual(relay.code, invitation.code)
        }
        let invalid = try await client(port: invitation.port)
        defer { invalid.close() }
        try await invalid.send(hello(code: wrongCode, targetID: differentTarget))
        do {
            _ = try await invalid.receive()
            XCTFail("invalid code received ready")
        } catch RelayFixtureFailure.connectionClosed {}
        XCTAssertNil(relay.targetID)
        XCTAssertEqual(relay.code, invitation.code)

        let good = try await client(port: invitation.port)
        defer { good.close() }
        try await good.send(hello(code: invitation.code, targetID: target))
        _ = try await good.receive()
        try await waitUntil { relay.targetID == target }
        XCTAssertNil(relay.code)
        good.close()
        try await waitUntil { relay.targetID == nil }
        XCTAssertThrowsError(try relay.take(targetID: target))
    }

    func testUnusedInvitationExpiresAndCannotClaimAWorker() async throws {
        let relay = BrowserExtensionRelay(lifetime: .milliseconds(80))
        defer { relay.stop() }
        _ = try await relay.start()
        XCTAssertNotNil(relay.code)
        try await waitUntil { relay.code == nil && relay.port == nil }
        XCTAssertNil(relay.targetID)
        XCTAssertThrowsError(try relay.take(targetID: target))
    }

    func testExecutorSharesOnlyWithTheChatThatStartedPairing() async throws {
        let fixture = try BrowserAutomationFixture()
        let relay = BrowserExtensionRelay()
        let browser = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false, canvasOnly: false,
                                                extensionRelay: relay)
        do {
            try await exercisePairing(browser, relay: relay, fixture: fixture)
        } catch {
            await browser.reset()
            _ = await fixture.stop()
            throw error
        }
        await browser.reset()
        let stopped = await fixture.stop()
        XCTAssertEqual(stopped, .stopped)
    }

    private func exercisePairing(_ browser: BrowserAutomationExecutor, relay: BrowserExtensionRelay,
                                 fixture: BrowserAutomationFixture) async throws {
        defer { browser.endExtensionLink() }
        let owner = String(repeating: "1", count: 32)
        let other = String(repeating: "2", count: 32)
        let origin = fixture.origin
        var effectChecks = 0
        browser.beforeEffect = { _ in effectChecks += 1 }
        try await browser.beginExtensionLink(sessionID: owner)
        let port = try XCTUnwrap(relay.port)
        let code = try XCTUnwrap(relay.code)
        let socket = try await client(port: port)
        defer { socket.close() }
        try await socket.send(hello(code: code, targetID: target))
        _ = try await socket.receive()
        try await waitUntil { relay.targetID == target }

        func arguments(session: String, _ fields: [String: RPCValue]) -> [String: RPCValue] {
            var result = fields
            result["browser_session_id"] = .string(session)
            result["operation_id"] = .string(UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased())
            return result
        }
        let attach: [String: RPCValue] = ["target_id": .string(target), "expected_origin": .string(origin)]
        for rejected in [arguments(session: other, attach),
                         arguments(session: owner, ["target_id": .string(differentTarget),
                                                    "expected_origin": .string(origin)])] {
            do {
                _ = try await browser.execute("browser_attach_relay", arguments: rejected)
                XCTFail("the pairing is bound to its chat and target")
            } catch { XCTAssertEqual(error as? BrowserAutomationError, .unknownTab) }
        }
        XCTAssertEqual(effectChecks, 0)

        let allowed = arguments(session: owner, attach)
        async let fakeExtension: Void = answerAttachment(socket, origin: origin)
        let attached = try await browser.execute("browser_attach_relay", arguments: allowed)
        try await fakeExtension
        let tab = try XCTUnwrap(attached["tab_id"].string)
        XCTAssertEqual(attached["mode"].string, "extension_relay")
        XCTAssertEqual(attached["text"].string, "MARCADOR RELAY SINTÉTICO")
        let status = try await browser.execute("browser_status", arguments: [:])
        XCTAssertEqual(status["tabs"].array, [])
        var completedChecks = effectChecks
        let observation: [String: RPCValue] = ["tab_id": .string(tab), "expected_origin": .string(origin)]
        do {
            _ = try await browser.execute("browser_observe", arguments: arguments(session: other, observation))
            XCTFail("another chat cannot observe the attached tab")
        } catch { XCTAssertEqual(error as? BrowserAutomationError, .unknownTab) }
        do {
            _ = try await browser.execute("browser_observe", arguments: arguments(session: owner, [
                "tab_id": .string(tab), "expected_origin": .string("https://example.org"),
            ]))
            XCTFail("the approved origin cannot be widened")
        } catch { XCTAssertEqual(error as? BrowserAutomationError, .staleSnapshot) }
        let destination = observation.merging(["url": RPCValue.string(origin + "/next")]) { _, new in new }
        let outside = observation.merging(["url": RPCValue.string("https://example.org/elsewhere")]) { _, new in new }
        for command in ["browser_navigate", "browser_download"] {
            do {
                _ = try await browser.execute(command, arguments: arguments(session: other, destination))
                XCTFail("a different chat cannot navigate or download")
            } catch { XCTAssertEqual(error as? BrowserAutomationError, .unknownTab) }
            do {
                _ = try await browser.execute(command, arguments: arguments(session: owner, outside))
                XCTFail("another origin cannot be selected")
            } catch {
                XCTAssertEqual(error as? BrowserAutomationError, command == "browser_navigate" ? .forbiddenURL : .staleSnapshot)
            }
        }
        XCTAssertEqual(effectChecks, completedChecks)

        async let navigate: Void = answerAttachment(socket, origin: origin, navigate: true)
        let moved = try await browser.execute("browser_navigate", arguments: arguments(session: owner, destination))
        try await navigate
        XCTAssertEqual(moved["url"], destination["url"])
        XCTAssertEqual(moved["tab_id"].string, tab)
        XCTAssertEqual(moved["mode"].string, "extension_relay")
        XCTAssertNotEqual(moved["snapshot_id"], attached["snapshot_id"])
        XCTAssertEqual(effectChecks, completedChecks + 2)

        async let inspectTarget: Void = answerAttachment(socket, origin: origin, download: true)
        let download = try await browser.execute("browser_download", arguments: arguments(session: owner, [
            "tab_id": .string(tab), "expected_origin": .string(origin), "url": .string(origin + "/download"),
        ]))
        try await inspectTarget
        XCTAssertEqual(download["written_to_workspace"].bool, false)
        XCTAssertEqual(Data(base64Encoded: download["bytes_base64"].string ?? ""), Data("DESCARGA JARVIS SINTETICA 42".utf8))
        XCTAssertEqual(fixture.requests(), ["/download"])
        completedChecks = effectChecks
        browser.endExtensionLink()
        XCTAssertNil(relay.targetID)
        do {
            _ = try await browser.execute("browser_observe", arguments: arguments(session: owner, observation))
            XCTFail("revoked tab must stay inaccessible")
        } catch { XCTAssertEqual(error as? BrowserAutomationError, .unknownTab) }
        XCTAssertEqual(effectChecks, completedChecks)
    }

    private func answerAttachment(_ socket: RelayFixtureSocket, origin: String,
                                  navigate: Bool = false, download: Bool = false) async throws {
        var location = origin + (download ? "/next" : "/relay")
        let methods = download ? Array(repeating: "Target.getTargetInfo", count: 3) :
            ["Target.getTargetInfo", navigate ? "Jarvis.navigate" : "Page.enable", "Target.getTargetInfo",
             "Page.getFrameTree", "Page.createIsolatedWorld", "Runtime.evaluate"]
        for method in methods {
            let message = try await socket.receive()
            let request = try JSONDecoder().decode(RPCValue.self, from: message)
            XCTAssertEqual(request["method"].string, method)
            let response: RPCValue
            switch method {
            case "Target.getTargetInfo":
                XCTAssertEqual(request["params"]["targetId"].string, target)
                response = .object(["targetInfo": .object([
                    "targetId": .string(target), "type": .string("page"), "url": .string(location),
                ])])
            case "Jarvis.navigate":
                XCTAssertEqual(request["params"], .object([
                    "targetId": .string(target), "frameId": .string("test-frame"), "contextId": .number(11),
                    "from": .string(location), "url": .string(origin + "/next"),
                ]))
                location = origin + "/next"
                response = .object(["frameId": .string("test-frame"), "url": .string(location), "committed": .bool(true)])
            case "Page.getFrameTree":
                response = .object(["frameTree": .object(["frame": .object(["id": .string("test-frame")])])])
            case "Page.createIsolatedWorld":
                response = .object(["executionContextId": .number(11)])
            case "Runtime.evaluate":
                let expression = try XCTUnwrap(request["params"]["expression"].string)
                let boundary = try XCTUnwrap(expression.range(of: "\n})(", options: .backwards))
                let data = Data(expression[boundary.upperBound...].dropLast().utf8)
                let payload = try JSONDecoder().decode(RPCValue.self, from: data)
                let observation = try JSONEncoder().encode(RPCValue.object([
                    "snapshot_id": payload["snapshot"], "url": .string(location),
                    "elements": .array([]), "text": .string("MARCADOR RELAY SINTÉTICO"),
                    "external_unverified": .bool(true),
                ]))
                response = .object(["result": .object(["value": .string(String(decoding: observation, as: UTF8.self))])])
            default: response = .object([:])
            }
            let reply = try JSONEncoder().encode(RPCValue.object(["id": request["id"], "result": response]))
            try await socket.send(reply)
        }
    }
}

@MainActor
private final class RelayReceiveDeadline {
    var expired = false
}

private enum RelayFixtureFailure: Error {
    case receiveTimeout
    case connectionClosed
    case invalidHandshake
    case invalidFrame
}

/// A client for the owned loopback fixture. Writing the upgrade explicitly
/// keeps Network.framework's client header normalization out of the test.
@MainActor
private final class RelayFixtureSocket {
    private let connection: NWConnection
    private let port: Int
    private var buffer = Data()
    private let headerEnd = Data("\r\n\r\n".utf8)
    private let frameLimit = 256 * 1024

    init(port: Int) throws {
        self.port = port
        let endpoint = try XCTUnwrap(NWEndpoint.Port(rawValue: UInt16(port)))
        connection = NWConnection(host: "127.0.0.1", port: endpoint, using: .tcp)
        connection.start(queue: .main)
    }

    func close() { connection.cancel() }

    func upgrade(origin: String, subprotocol: String) async throws -> Bool {
        try await bounded {
            // Fixed RFC example nonce and its matching accept value. The
            // invitation in the first WebSocket frame is still generated anew.
            let request = [
                "GET /jarvis-browser-relay HTTP/1.1", "Host: 127.0.0.1:\(port)",
                "Upgrade: websocket", "Connection: Upgrade", "Sec-WebSocket-Version: 13",
                "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==",
                "Origin: \(origin)", "Sec-WebSocket-Protocol: \(subprotocol)", "", "",
            ].joined(separator: "\r\n")
            let response: Data
            do {
                try await write(Data(request.utf8))
                while buffer.range(of: headerEnd) == nil {
                    guard buffer.count < 8192 else { throw RelayFixtureFailure.invalidHandshake }
                    try await fill()
                }
                guard let end = buffer.range(of: headerEnd), end.upperBound - buffer.startIndex <= 8192 else {
                    throw RelayFixtureFailure.invalidHandshake
                }
                response = Data(buffer[..<end.lowerBound])
                buffer.removeFirst(end.upperBound - buffer.startIndex)
            } catch RelayFixtureFailure.connectionClosed {
                return false
            }
            let lines = String(decoding: response, as: UTF8.self).components(separatedBy: "\r\n")
            let status = lines.first?.split(separator: " ") ?? []
            guard status.count >= 2, status[0] == "HTTP/1.1", let code = Int(status[1]) else {
                throw RelayFixtureFailure.invalidHandshake
            }
            guard code == 101 else { return false }
            func header(_ name: String) -> [String] {
                lines.dropFirst().compactMap { line in
                    let parts = line.split(separator: ":", maxSplits: 1, omittingEmptySubsequences: false)
                    guard parts.count == 2, parts[0].lowercased() == name else { return nil }
                    return parts[1].trimmingCharacters(in: .whitespaces)
                }
            }
            guard header("sec-websocket-accept") == ["s3pPLMBiTxaQ9kYGzzhZRbK+xOo="],
                  header("sec-websocket-protocol") == [subprotocol] else {
                throw RelayFixtureFailure.invalidHandshake
            }
            return true
        }
    }

    func send(_ payload: Data) async throws {
        guard (1...65_535).contains(payload.count) else { throw RelayFixtureFailure.invalidFrame }
        var frame = Data([0x81])
        if payload.count < 126 { frame.append(0x80 | UInt8(payload.count)) }
        else {
            frame.append(contentsOf: [0xfe, UInt8(payload.count >> 8), UInt8(payload.count & 0xff)])
        }
        let mask = (0..<4).map { _ in UInt8.random(in: .min ... .max) }
        frame.append(contentsOf: mask)
        frame.append(contentsOf: payload.enumerated().map { $0.element ^ mask[$0.offset % 4] })
        try await bounded { try await write(frame) }
    }

    func receive() async throws -> Data {
        try await bounded {
            let header = Array(try await read(2))
            if header[0] == 0x88 { throw RelayFixtureFailure.connectionClosed }
            guard header[0] == 0x81, header[1] & 0x80 == 0 else {
                throw RelayFixtureFailure.invalidFrame
            }
            let length: UInt64
            switch header[1] {
            case 126:
                length = try await read(2).reduce(0) { ($0 << 8) | UInt64($1) }
            case 127:
                length = try await read(8).reduce(0) { ($0 << 8) | UInt64($1) }
            default: length = UInt64(header[1])
            }
            guard (1...UInt64(frameLimit)).contains(length) else { throw RelayFixtureFailure.invalidFrame }
            return try await read(Int(length))
        }
    }

    private func bounded<T>(_ work: () async throws -> T) async throws -> T {
        let deadline = RelayReceiveDeadline()
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak self, weak deadline] in
            guard let deadline else { return }
            deadline.expired = true
            self?.close()
        }
        do { return try await work() }
        catch {
            if deadline.expired { throw RelayFixtureFailure.receiveTimeout }
            throw error
        }
    }

    private func read(_ count: Int) async throws -> Data {
        while buffer.count < count { try await fill() }
        let result = Data(buffer.prefix(count))
        buffer.removeFirst(count)
        return result
    }

    private func fill() async throws {
        let data: Data = try await withCheckedThrowingContinuation { continuation in
            connection.receive(minimumIncompleteLength: 1, maximumLength: 8192) { data, _, complete, error in
                if let data, !data.isEmpty { continuation.resume(returning: data) }
                else if let error { continuation.resume(throwing: Self.failure(error)) }
                else if complete { continuation.resume(throwing: RelayFixtureFailure.connectionClosed) }
                else { continuation.resume(throwing: RelayFixtureFailure.invalidFrame) }
            }
        }
        guard buffer.count + data.count <= frameLimit + 8192 else { throw RelayFixtureFailure.invalidFrame }
        buffer.append(data)
    }

    private func write(_ data: Data) async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            connection.send(content: data, completion: .contentProcessed { error in
                if let error { continuation.resume(throwing: Self.failure(error)) }
                else { continuation.resume() }
            })
        }
    }

    nonisolated private static func failure(_ error: NWError) -> Error {
        switch error {
        case .posix(.ECONNRESET), .posix(.ECONNABORTED), .posix(.EPIPE):
            return RelayFixtureFailure.connectionClosed
        default: return error
        }
    }
}
