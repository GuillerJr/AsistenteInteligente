import DesktopCore
import Foundation
import XCTest
@testable import JarvisApp

private enum PortalFixture {
    static let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: true)
    static let other = SessionScope(sessionID: String(repeating: "b", count: 32), temporary: false)
    static let id = String(repeating: "c", count: 32)
    static let reviewID = String(repeating: "d", count: 32)
    static let digest = String(repeating: "e", count: 64)
    static let token = String(repeating: "f", count: 64)
    static let url = "http://127.0.0.1:43126/p/\(token)"
    static let now = Date(timeIntervalSince1970: 1_900_000_000)
    static let target = PortalTarget(label: "Vista de prueba", port: 8234, path: "/status", lifetimeSeconds: 300)!
    static let stream = PortalTarget(label: target.label, port: target.port, path: target.path,
                                     lifetimeSeconds: 300, websocket: true)!

    static func descriptor(_ scope: SessionScope, portalID: String = PortalFixture.id, websocket: Bool = false) -> RPCValue {
        var fields = scope.params
        fields["portal_id"] = .string(portalID)
        fields["label"] = .string(target.label)
        fields["target_port"] = .number(Double(target.port))
        fields["path"] = .string(target.path)
        fields["expires_ns"] = .number((now.timeIntervalSince1970 + 300) * 1_000_000_000)
        if websocket { fields["websocket"] = .bool(true) }
        return .object(fields)
    }
}

private actor PortalGate {
    private var entered = false
    private var released = false
    private var continuation: CheckedContinuation<Void, Never>?

    func hold() async {
        entered = true
        guard !released else { return }
        await withTaskCancellationHandler {
            await withCheckedContinuation { continuation = $0 }
        } onCancel: {
            Task { await self.release() }
        }
    }

    func waitUntilHeld() async throws {
        let deadline = ContinuousClock.now.advanced(by: .seconds(2))
        while !entered {
            try Task.checkCancellation()
            guard ContinuousClock.now < deadline else { throw RPCFailure.unavailable }
            await Task.yield()
        }
    }

    func release() {
        released = true
        continuation?.resume()
        continuation = nil
    }
}

private actor PortalTestWire {
    private(set) var calls: [(String, [String: RPCValue])] = []
    private var isOpen: Bool
    private var reviewAction: String?
    private let substituteTarget: Bool
    private let websocket: Bool
    private let linkGate: PortalGate?
    private let reviewGate: PortalGate?

    init(isOpen: Bool = false, substituteTarget: Bool = false, websocket: Bool = false,
         linkGate: PortalGate? = nil, reviewGate: PortalGate? = nil) {
        self.isOpen = isOpen
        self.substituteTarget = substituteTarget
        self.websocket = websocket
        self.linkGate = linkGate
        self.reviewGate = reviewGate
    }

    func request(_ method: String, _ params: [String: RPCValue]) async throws -> RPCValue {
        calls.append((method, params))
        guard let sessionID = params["session_id"]?.string, let temporary = params["temporary"]?.bool else {
            throw RPCFailure.invalidResponse
        }
        let scope = SessionScope(sessionID: sessionID, temporary: temporary)
        let row = PortalFixture.descriptor(scope, websocket: websocket)
        switch method {
        case "portal.list":
            return .object(["portals": .array(isOpen && scope == PortalFixture.scope ? [row] : [])])
        case "portal.review":
            if let reviewGate { await reviewGate.hold() }
            guard let action = params["action"]?.string, action == "open" || action == "close" else {
                throw RPCFailure.invalidResponse
            }
            reviewAction = action
            var review = scope.params
            review["review_id"] = .string(PortalFixture.reviewID)
            review["digest"] = .string(PortalFixture.digest)
            review["expires_ns"] = .number((PortalFixture.now.timeIntervalSince1970 + 120) * 1_000_000_000)
            review["action"] = .string(action)
            if action == "open" {
                var target = params.filter { ["label", "target_port", "path", "ttl_seconds"].contains($0.key) }
                if substituteTarget { target["target_port"] = .number(8235) }
                if websocket { target["websocket"] = .bool(true) }
                review["target"] = .object(target)
            } else {
                review["portal"] = row
            }
            return .object(["review": .object(review)])
        case "portal.decide":
            guard let action = reviewAction, params["review_id"] == .string(PortalFixture.reviewID),
                  params["digest"] == .string(PortalFixture.digest), let allow = params["allow"]?.bool else {
                throw RPCFailure.invalidResponse
            }
            reviewAction = nil
            if !allow { return .object(["denied": .bool(true)]) }
            isOpen = action == "open"
            return isOpen ? .object(["portal": row])
                : .object(["closed": .bool(true), "portal_id": .string(PortalFixture.id)])
        case "portal.link":
            guard isOpen, params["portal_id"] == .string(PortalFixture.id) else { throw RPCFailure.invalidResponse }
            if let linkGate { await linkGate.hold() }
            return .object(["portal": row, "url": .string(PortalFixture.url)])
        default:
            throw RPCFailure.invalidResponse
        }
    }
}

final class PortalTests: XCTestCase {
    @MainActor func testReviewPrecedesCreateAndCloseAndOnlyExplicitOpenFetchesCapability() async throws {
        let wire = PortalTestWire()
        let client = PortalClient { try await wire.request($0, $1) }
        var confirmations: [String] = []
        var opened: [URL] = []
        let store = PortalStore(confirm: { _, _, detail, current in
            confirmations.append(detail)
            return current()
        }, now: { PortalFixture.now })
        _ = store.connect(client, scope: PortalFixture.scope, isCurrent: { true })
        await store.refresh()
        await store.change(.open(PortalFixture.target))
        let row = try XCTUnwrap(store.rows.first)
        let beforeOpen = await wire.calls
        XCTAssertEqual(beforeOpen.map(\.0), ["portal.list", "portal.review", "portal.decide"])
        XCTAssertEqual(beforeOpen.first(where: { $0.0 == "portal.review" })?.1["ttl_seconds"], .number(300))
        XCTAssertNil(beforeOpen.first(where: { $0.0 == "portal.review" })?.1["websocket"])
        XCTAssertTrue(opened.isEmpty)
        let detail = try XCTUnwrap(confirmations.first)
        XCTAssertTrue(detail.contains("GET http://127.0.0.1:8234/status"))
        XCTAssertTrue(detail.contains("300 segundos"))
        XCTAssertFalse(detail.contains(PortalFixture.token))

        await store.openLink(row, open: { opened.append($0); return true })
        XCTAssertEqual(opened.map(\.absoluteString), [PortalFixture.url])
        await store.change(.close(row))
        XCTAssertTrue(store.rows.isEmpty)
        XCTAssertEqual(confirmations.count, 2)
        let calls = await wire.calls
        XCTAssertEqual(calls.map(\.0), ["portal.list", "portal.review", "portal.decide", "portal.link",
                                       "portal.review", "portal.decide"])
        XCTAssertEqual(calls.last(where: { $0.0 == "portal.review" })?.1["portal_id"], .string(PortalFixture.id))
        XCTAssertTrue(calls.allSatisfy { $0.1["temporary"] == .bool(true) })
    }

    @MainActor func testSubstitutedReviewNeverReachesConfirmationAndDenialNeverOpens() async {
        let changedWire = PortalTestWire(substituteTarget: true)
        let correctWire = PortalTestWire()
        var confirmations = 0
        let store = PortalStore(confirm: { _, _, _, _ in
            confirmations += 1
            return false
        }, now: { PortalFixture.now })
        let altered = PortalClient { try await changedWire.request($0, $1) }
        _ = store.connect(altered, scope: PortalFixture.scope, isCurrent: { true })
        await store.change(.open(PortalFixture.target))
        let changedCalls = await changedWire.calls
        XCTAssertEqual(changedCalls.map(\.0), ["portal.review"])
        XCTAssertEqual(confirmations, 0)
        XCTAssertNotNil(store.errorMessage)

        let correct = PortalClient { try await correctWire.request($0, $1) }
        _ = store.connect(correct, scope: PortalFixture.scope, isCurrent: { true })
        await store.change(.open(PortalFixture.target))
        let correctCalls = await correctWire.calls
        XCTAssertEqual(correctCalls.map(\.0), ["portal.review", "portal.decide"])
        XCTAssertEqual(correctCalls.last?.1["allow"], .bool(false))
        XCTAssertEqual(confirmations, 1)
        XCTAssertTrue(store.rows.isEmpty)
    }

    @MainActor func testSelectionChangeAndExpirySuppressLateBrowserOpens() async throws {
        for changesSelection in [true, false] {
            let gate = PortalGate()
            let wire = PortalTestWire(isOpen: true, linkGate: gate)
            let client = PortalClient { try await wire.request($0, $1) }
            var clock = PortalFixture.now
            var opened = false
            let store = PortalStore(now: { clock })
            let original = store.connect(client, scope: PortalFixture.scope, isCurrent: { true })
            await store.refresh()
            let row = try XCTUnwrap(store.rows.first)
            let pending = Task { await store.openLink(row, open: { _ in opened = true; return true }) }
            do { try await gate.waitUntilHeld() }
            catch { pending.cancel(); await gate.release(); throw error }
            if changesSelection {
                _ = store.connect(client, scope: PortalFixture.other, isCurrent: { true })
                await store.refresh()
                store.disconnect(original)
            } else {
                clock = row.expiresAt
            }
            await gate.release()
            await pending.value
            XCTAssertFalse(opened)
            if changesSelection {
                XCTAssertEqual(store.scope, PortalFixture.other)
                XCTAssertTrue(store.rows.isEmpty)
            }
            XCTAssertFalse(store.isBusy)
        }
    }

    func testRejectsCrossSessionRowsAndNoncanonicalCapabilityURLs() async throws {
        let wrongScope = PortalClient { _, _ in
            .object(["portals": .array([PortalFixture.descriptor(PortalFixture.other)])])
        }
        do {
            _ = try await wrongScope.list(scope: PortalFixture.scope)
            XCTFail("Cross-chat descriptor accepted")
        } catch { XCTAssertEqual(error as? RPCFailure, .invalidResponse) }

        for invalid in [
            "https://example.com/p/\(PortalFixture.token)",
            "http://127.0.0.2:43126/p/\(PortalFixture.token)",
            "http://127.0.0.1:8234/p/\(PortalFixture.token)",
            "http://127.0.0.1:04312/p/\(PortalFixture.token)",
            "http://127.0.0.1:43126/p/\(PortalFixture.token)?secret=1",
        ] {
            let client = PortalClient { method, _ in
                let row = PortalFixture.descriptor(PortalFixture.scope)
                if method == "portal.list" { return .object(["portals": .array([row])]) }
                return .object(["portal": row, "url": .string(invalid)])
            }
            let rows = try await client.list(scope: PortalFixture.scope)
            let row = try XCTUnwrap(rows.first)
            do {
                _ = try await client.link(for: row)
                XCTFail("Unreviewed URL accepted")
            } catch { XCTAssertEqual(error as? RPCFailure, .invalidResponse) }
        }
    }

    func testTargetRequiresAnExactLocalRouteAndBoundedLifetime() {
        XCTAssertNotNil(PortalTarget(label: "Vista", port: 1024, path: "/", lifetimeSeconds: 15))
        XCTAssertNotNil(PortalTarget(label: "Vista", port: 65535, path: "/app-v1/status/", lifetimeSeconds: 900))
        for invalid in ["https://example.com/", "//status", "/a/../b", "/a/./b", "/a//b", "/a%2fb", "/a?q=1", "/a\n"] {
            XCTAssertNil(PortalTarget(label: "Vista", port: 8234, path: invalid, lifetimeSeconds: 300))
        }
        XCTAssertNil(PortalTarget(label: "Vista\n", port: 8234, path: "/", lifetimeSeconds: 300))
        XCTAssertNil(PortalTarget(label: "Vista", port: 1023, path: "/", lifetimeSeconds: 300))
        XCTAssertNil(PortalTarget(label: "Vista", port: 8234, path: "/", lifetimeSeconds: 901))
    }

    @MainActor func testModelPortalApprovalAlwaysUsesAnExactOneTimeReview() {
        let target = #"{"action":"open","label":"Vista de prueba","target_port":8234,"path":"/status","ttl_seconds":300}"#
        XCTAssertEqual(PortalToolReview(argumentsJSON: target), .open(PortalFixture.target))
        XCTAssertNil(PortalToolReview(argumentsJSON: target.replacingOccurrences(of: "/status", with: "/../status")))
        XCTAssertNil(PortalToolReview(argumentsJSON: target.replacingOccurrences(of: "300", with: "901")))
        XCTAssertTrue(AccessStore.requiresFreshApproval(PortalToolReview.toolName))
    }

    func testWebSocketReviewRequiresAnExplicitTrueAndForbidsAdditionalRoutes() {
        let raw = #"{"action":"open","label":"Vista de prueba","target_port":8234,"path":"/status","ttl_seconds":300,"websocket":true}"#
        XCTAssertEqual(PortalToolReview(argumentsJSON: raw), .open(PortalFixture.stream))
        for invalid in ["false", "1", "null", #""true""#, #"true,"redirects":["/next"]"#,
                        #"true,"subresources":["/a.css"]"#, #"true,"redirects":[]"#, #"true,"unknown":true"#] {
            XCTAssertNil(PortalToolReview(argumentsJSON: raw.replacingOccurrences(of: "true", with: invalid)))
        }
        XCTAssertNil(PortalTarget(label: "QA", port: 8234, path: "/", lifetimeSeconds: 30,
                                  subresources: ["/a.css"], websocket: true))
        XCTAssertNil(PortalTarget(label: "QA", port: 8234, path: "/", lifetimeSeconds: 30,
                                  redirects: ["/next"], websocket: true))
        let detail = PortalFixture.stream.reviewDetail
        for text in ["WebSocket de solo lectura", "ws://127.0.0.1:8234/status", "UTF-8", "60 segundos",
                     "256 mensajes", "1 MiB", "300 segundos"] {
            XCTAssertTrue(detail.contains(text))
        }
        XCTAssertFalse(detail.contains("GET http:"))
    }

    @MainActor func testStreamConfirmationAndExplicitBrowserOpenPreserveModeAndPrivateURL() async throws {
        let wire = PortalTestWire(websocket: true)
        let client = PortalClient { try await wire.request($0, $1) }
        var details: [String] = []
        let store = PortalStore(confirm: { _, _, detail, current in
            details.append(detail)
            return current()
        }, now: { PortalFixture.now })
        _ = store.connect(client, scope: PortalFixture.scope, isCurrent: { true })
        await store.change(.open(PortalFixture.stream))
        let row = try XCTUnwrap(store.rows.first)
        XCTAssertTrue(row.websocket)
        XCTAssertEqual(details, [PortalFixture.stream.reviewDetail])
        await store.refresh()
        XCTAssertEqual(store.rows, [row])
        let calls = await wire.calls
        XCTAssertEqual(calls.map(\.0), ["portal.review", "portal.decide", "portal.list"])
        XCTAssertEqual(calls.first?.1["websocket"], .bool(true))
        var opened: URL?
        await store.openLink(row) { opened = $0; return true }
        XCTAssertEqual(opened?.absoluteString, PortalFixture.url)
        await store.change(.close(row))
        XCTAssertTrue(store.rows.isEmpty)
        XCTAssertEqual(details.count, 2)
        XCTAssertTrue(details.allSatisfy { $0.contains("ws://127.0.0.1:8234/status") && !$0.contains(PortalFixture.token) })
    }

    func testModeSubstitutionFailsAtReviewDecisionAndLinkInBothDirections() async throws {
        let scope = PortalFixture.scope
        for target in [PortalFixture.target, PortalFixture.stream] {
            let wire = PortalTestWire(websocket: target.websocket)
            let otherWire = PortalTestWire(websocket: !target.websocket)
            let client = PortalClient { try await wire.request($0, $1) }
            let wrong = PortalClient { try await otherWire.request($0, $1) }
            do {
                _ = try await wrong.review(scope: scope, action: .open(target))
                XCTFail("Se aceptó un cambio de protocolo en la revisión")
            } catch { XCTAssertEqual(error as? RPCFailure, .invalidResponse) }
            let review = try await client.review(scope: scope, action: .open(target))
            let swapped = PortalFixture.descriptor(scope, websocket: !target.websocket)
            let changed = PortalClient { method, _ in
                if method == "portal.decide" { return .object(["portal": swapped]) }
                return .object(["portal": swapped, "url": .string(PortalFixture.url)])
            }
            do {
                _ = try await changed.decide(review, allow: true)
                XCTFail("Se aceptó un cambio de protocolo tras la aprobación")
            } catch { XCTAssertEqual(error as? RPCFailure, .invalidResponse) }
            guard case .opened(let row) = try await client.decide(review, allow: true) else {
                return XCTFail("Falta el portal revisado")
            }
            do {
                _ = try await changed.link(for: row)
                XCTFail("Se aceptó un enlace para otro protocolo")
            } catch { XCTAssertEqual(error as? RPCFailure, .invalidResponse) }
        }
    }

    @MainActor func testPortalFocusOrdersOnlyTheExactActiveDescriptorWithoutOpening() async throws {
        let scope = PortalFixture.scope
        let first = PortalFixture.descriptor(scope, portalID: String(repeating: "1", count: 32))
        let client = PortalClient { method, _ in
            guard method == "portal.list" else { throw RPCFailure.invalidResponse }
            return .object(["portals": .array([first, PortalFixture.descriptor(scope, websocket: true)])])
        }
        let store = PortalStore(now: { PortalFixture.now })
        _ = store.connect(client, scope: scope, isCurrent: { true })
        await store.refresh()
        let selected = try XCTUnwrap(store.rows.last)
        XCTAssertTrue(selected.websocket)
        let original = store.rows
        XCTAssertEqual(store.activeRows(prioritizing: selected, at: PortalFixture.now), Array(original.reversed()))
        XCTAssertEqual(store.rows, original)
        XCTAssertTrue(store.activeRows(prioritizing: selected, at: selected.expiresAt).isEmpty)
        for candidate in [scope, PortalFixture.other] {
            let other = PortalClient { _, _ in
                .object(["portals": .array([PortalFixture.descriptor(candidate, websocket: candidate != scope)])])
            }
            let others = try await other.list(scope: candidate)
            let mismatched = try XCTUnwrap(others.first)
            XCTAssertEqual(mismatched.id, selected.id)
            XCTAssertEqual(store.activeRows(prioritizing: mismatched, at: PortalFixture.now), original)
        }
    }

    @MainActor func testChangingChatDuringReviewCancelsConfirmationAndDoesNotDecideForNewChat() async throws {
        let gate = PortalGate()
        let wire = PortalTestWire(websocket: true, reviewGate: gate)
        let client = PortalClient { try await wire.request($0, $1) }
        let store = PortalStore(confirm: { _, _, _, _ in
            XCTFail("La revisión anterior llegó a otro chat")
            return false
        }, now: { PortalFixture.now })
        let identity = store.connect(client, scope: PortalFixture.scope, isCurrent: { true })
        let pending = Task { await store.change(.open(PortalFixture.stream)) }
        do { try await gate.waitUntilHeld() }
        catch { pending.cancel(); await gate.release(); throw error }
        _ = store.connect(client, scope: PortalFixture.other, isCurrent: { true })
        await store.refresh()
        await gate.release()
        await pending.value
        store.disconnect(identity)
        let calls = await wire.calls
        XCTAssertEqual(calls.map(\.0), ["portal.review", "portal.list"])
        XCTAssertEqual(store.scope, PortalFixture.other)
        XCTAssertTrue(store.rows.isEmpty)
        XCTAssertTrue(store.hasLoaded)
        XCTAssertNil(store.errorMessage)
    }

    @MainActor func testPendingPortalIsPreviewOnlyAndDisappearsWhenRefreshDisagrees() async throws {
        let scope = PortalFixture.scope
        let screen = PortalClient { _, _ in
            .object(["portals": .array([PortalFixture.descriptor(scope, websocket: true)])])
        }
        let signed = try await screen.list(scope: scope)
        let target = try XCTUnwrap(signed.first)
        let gate = PortalGate()
        let panel = PortalClient { method, _ in
            guard method == "portal.list" else {
                XCTFail("La vista previa no puede obtener ni cerrar enlaces")
                throw RPCFailure.invalidResponse
            }
            await gate.hold()
            return .object(["portals": .array([])])
        }
        let store = PortalStore(now: { PortalFixture.now })
        _ = store.connect(panel, scope: scope, isCurrent: { true })
        let pending = Task { await store.refresh() }
        do { try await gate.waitUntilHeld() }
        catch { pending.cancel(); await gate.release(); throw error }
        XCTAssertTrue(store.isBusy)
        XCTAssertTrue(store.rows.isEmpty)
        XCTAssertEqual(store.activeRows(prioritizing: target, at: PortalFixture.now), [target])
        XCTAssertTrue(store.activeRows(prioritizing: target, at: target.expiresAt).isEmpty)
        await store.openLink(target) { _ in XCTFail("Se abrió la vista previa"); return false }
        await store.change(.close(target))
        await gate.release()
        _ = await pending.value
        XCTAssertTrue(store.hasLoaded)
        XCTAssertFalse(store.isBusy)
        XCTAssertTrue(store.activeRows(prioritizing: target, at: PortalFixture.now).isEmpty)
    }

    func testRedirectReviewRequiresEveryHopInOrderAndRejectsOmittedChain() async throws {
        let chain = ["/paso", "/final"]
        let target = try XCTUnwrap(PortalTarget(label: "QA", port: 8234, path: "/inicio",
                                                lifetimeSeconds: 30, subresources: ["/a.css"], redirects: chain))
        XCTAssertTrue(target.reviewDetail.contains("1. GET http://127.0.0.1:8234/paso\n2. GET http://127.0.0.1:8234/final"))
        let raw = #"{"action":"open","label":"QA","target_port":8234,"path":"/inicio","ttl_seconds":30,"redirects":["/paso","/final"],"subresources":["/a.css"]}"#
        XCTAssertEqual(PortalToolReview(argumentsJSON: raw), .open(target))
        for invalid in ["/inicio", "/paso", "/a.css", "//host", "/../fin", "/fin?x", "/fin#id"] {
            XCTAssertNil(PortalToolReview(argumentsJSON: raw.replacingOccurrences(of: "/final", with: invalid)))
        }
        XCTAssertNil(PortalToolReview(argumentsJSON: raw.replacingOccurrences(of: #"["/paso","/final"]"#, with: "[]")))
        XCTAssertFalse(PortalTarget.validRedirects(["/1", "/2", "/3", "/4", "/5"], path: "/", resources: []))
        let wire = PortalTestWire()
        let client = PortalClient { try await wire.request($0, $1) }
        do {
            _ = try await client.review(scope: PortalFixture.scope, action: .open(target))
            XCTFail("Se aceptó una revisión sin la cadena de destinos")
        } catch { XCTAssertEqual(error as? RPCFailure, .invalidResponse) }
        let calls = await wire.calls
        XCTAssertEqual(calls.first?.1["redirects"], .array(chain.map(RPCValue.string)))
    }

    func testStaticPortalReviewListsEveryExactResourceAndRejectsSubstitution() async throws {
        let paths = ["/qa/theme.css", "/qa/photo.jpeg"]
        let target = try XCTUnwrap(PortalTarget(label: "QA", port: 8234, path: "/qa/",
                                                lifetimeSeconds: 30, subresources: paths))
        for item in [target.path] + paths {
            XCTAssertTrue(target.reviewDetail.contains("GET http://127.0.0.1:8234" + item))
        }
        let raw = #"{"action":"open","label":"QA","target_port":8234,"path":"/qa/","ttl_seconds":30,"subresources":["/qa/theme.css","/qa/photo.jpeg"]}"#
        XCTAssertEqual(PortalToolReview(argumentsJSON: raw), .open(target))
        for invalid in ["//q/a.css", "/qa/photo.jpeg", "../a.css", "/a.css?x", "/a.js", "/a.svg"] {
            XCTAssertNil(PortalToolReview(argumentsJSON: raw.replacingOccurrences(of: paths[0], with: invalid)))
        }
        let wire = PortalTestWire() // The legacy fixture omits the two approved resources.
        let client = PortalClient { try await wire.request($0, $1) }
        do {
            _ = try await client.review(scope: PortalFixture.scope, action: .open(target))
            XCTFail("The response changed the approved resource set")
        } catch { XCTAssertEqual(error as? RPCFailure, .invalidResponse) }
        let calls = await wire.calls
        XCTAssertEqual(calls.first?.1["subresources"], .array(paths.map(RPCValue.string)))
    }
}
