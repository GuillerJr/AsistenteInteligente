import Foundation
import Network
import XCTest
@testable import DesktopCore

@MainActor
final class BrowserExtensionRelayTests: XCTestCase {
    private let target = String(repeating: "a", count: 32)
    private let differentTarget = String(repeating: "b", count: 32)

    private func client(port: Int, origin: String = BrowserExtensionRelay.origin,
                        protocols: [String] = [BrowserExtensionRelay.subprotocol]) throws -> BrowserExtensionRelayPeer {
        let parameters = NWParameters.tcp
        let options = NWProtocolWebSocket.Options()
        options.setAdditionalHeaders([("Origin", origin)])
        options.setSubprotocols(protocols)
        parameters.defaultProtocolStack.applicationProtocols.insert(options, at: 0)
        let endpoint = try XCTUnwrap(NWEndpoint.Port(rawValue: UInt16(port)))
        let peer = BrowserExtensionRelayPeer(NWConnection(host: "127.0.0.1", port: endpoint, using: parameters))
        peer.start()
        return peer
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
        let socket = try client(port: invitation.port)
        defer { socket.close() }
        try await socket.send(hello(code: invitation.code, targetID: target))
        let ready = try await received(socket)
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
        let dispatched = try await received(socket)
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
        let badInvitations = [
            ("https://example.com", [BrowserExtensionRelay.subprotocol], invitation.code),
            (BrowserExtensionRelay.origin, ["different-protocol"], invitation.code),
            (BrowserExtensionRelay.origin, [BrowserExtensionRelay.subprotocol], wrongCode),
        ]
        for (origin, protocols, code) in badInvitations {
            let socket = try client(port: invitation.port, origin: origin, protocols: protocols)
            defer { socket.close() }
            _ = try? await socket.send(hello(code: code, targetID: differentTarget))
            do {
                _ = try await received(socket)
                XCTFail("invalid connection received ready")
            } catch RelayFixtureFailure.receiveTimeout {
                XCTFail("invalid connection stalled instead of closing")
            } catch {
                XCTAssertTrue(socket.closed)
            }
            XCTAssertNil(relay.targetID)
            XCTAssertEqual(relay.code, invitation.code)
        }

        let good = try client(port: invitation.port)
        defer { good.close() }
        try await good.send(hello(code: invitation.code, targetID: target))
        _ = try await received(good)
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
        let relay = BrowserExtensionRelay()
        let browser = BrowserAutomationExecutor(testOrigins: [], showWindows: false, canvasOnly: false,
                                                extensionRelay: relay)
        defer { browser.endExtensionLink() }
        let owner = String(repeating: "1", count: 32)
        let other = String(repeating: "2", count: 32)
        let origin = "https://example.com"
        var effectChecks = 0
        browser.beforeEffect = { _ in effectChecks += 1 }
        try await browser.beginExtensionLink(sessionID: owner)
        let port = try XCTUnwrap(relay.port)
        let code = try XCTUnwrap(relay.code)
        let socket = try client(port: port)
        defer { socket.close() }
        try await socket.send(hello(code: code, targetID: target))
        _ = try await received(socket)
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
        let completedChecks = effectChecks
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
        XCTAssertEqual(effectChecks, completedChecks)

        browser.endExtensionLink()
        XCTAssertNil(relay.targetID)
        do {
            _ = try await browser.execute("browser_observe", arguments: arguments(session: owner, observation))
            XCTFail("revoked tab must stay inaccessible")
        } catch { XCTAssertEqual(error as? BrowserAutomationError, .unknownTab) }
        XCTAssertEqual(effectChecks, completedChecks)
    }

    private func answerAttachment(_ socket: BrowserExtensionRelayPeer, origin: String) async throws {
        let methods = ["Target.getTargetInfo", "Page.enable", "Target.getTargetInfo",
                       "Page.getFrameTree", "Page.createIsolatedWorld", "Runtime.evaluate"]
        for method in methods {
            let message = try await received(socket)
            let request = try JSONDecoder().decode(RPCValue.self, from: message)
            XCTAssertEqual(request["method"].string, method)
            let response: RPCValue
            switch method {
            case "Target.getTargetInfo":
                XCTAssertEqual(request["params"]["targetId"].string, target)
                response = .object(["targetInfo": .object([
                    "targetId": .string(target), "type": .string("page"), "url": .string(origin + "/relay"),
                ])])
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
                    "snapshot_id": payload["snapshot"], "url": .string(origin + "/relay"),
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
}
