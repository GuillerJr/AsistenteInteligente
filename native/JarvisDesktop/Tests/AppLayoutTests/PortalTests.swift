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

    static func descriptor(_ scope: SessionScope) -> RPCValue {
        var fields = scope.params
        fields["portal_id"] = .string(id)
        fields["label"] = .string(target.label)
        fields["target_port"] = .number(Double(target.port))
        fields["path"] = .string(target.path)
        fields["expires_ns"] = .number((now.timeIntervalSince1970 + 300) * 1_000_000_000)
        return .object(fields)
    }
}

private actor PortalLinkGate {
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
    private let linkGate: PortalLinkGate?

    init(isOpen: Bool = false, substituteTarget: Bool = false, linkGate: PortalLinkGate? = nil) {
        self.isOpen = isOpen
        self.substituteTarget = substituteTarget
        self.linkGate = linkGate
    }

    func request(_ method: String, _ params: [String: RPCValue]) async throws -> RPCValue {
        calls.append((method, params))
        guard let sessionID = params["session_id"]?.string, let temporary = params["temporary"]?.bool else {
            throw RPCFailure.invalidResponse
        }
        let scope = SessionScope(sessionID: sessionID, temporary: temporary)
        let row = PortalFixture.descriptor(scope)
        switch method {
        case "portal.list":
            return .object(["portals": .array(isOpen && scope == PortalFixture.scope ? [row] : [])])
        case "portal.review":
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
            let gate = PortalLinkGate()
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
