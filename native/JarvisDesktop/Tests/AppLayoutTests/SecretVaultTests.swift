import DesktopCore
import XCTest
@testable import JarvisApp

private enum SecretFixture {
    static let now = Date(timeIntervalSince1970: 2_000_000_000)
    static let passphrase = "Synthetic fixture phrase only"
    static let token = "synthetic-credential-for-tests"
    static let rotated = "rotated-synthetic-credential"
    static let tavilyKey = "tvly-fixture_123"
    static let tavilyAddress = "https://api.tavily.com/search"
    static let secretID = String(repeating: "a", count: 32)
    static let reviewID = String(repeating: "b", count: 32)
    static let digest = String(repeating: "c", count: 64)
    static let address = "https://api.github.com/repos/Jarvis/fixture"

    static func reference(revision: Int, adapter: SecretAdapter = .github) -> RPCValue {
        .object(["secret_id": .string(secretID), "revision": .number(Double(revision)),
                 "label": .string("Repositorio sintético"), "adapter": .string(adapter.rawValue),
                 "destination": .string(adapter == .tavily ? tavilyAddress : address)])
    }

    static func status(_ state: String, revision: Int, rows: [RPCValue]) -> RPCValue {
        .object(["state": .string(state), "revision": .number(Double(revision)), "secrets": .array(rows)])
    }

    static func target() throws -> SecretTarget {
        let destination = try XCTUnwrap(SecretDestination(githubOwner: "Jarvis", repository: "fixture"))
        return try XCTUnwrap(SecretTarget(label: "Repositorio sintético", destination: destination))
    }
}

private actor SecretVaultTestWire {
    private(set) var calls: [(String, [String: RPCValue])] = []
    private var state: String
    private var revision: Int
    private var row: RPCValue?
    private var review: [String: RPCValue]?
    private var cleanupPending = false
    private let substituteDestination: Bool
    private let substituteAgent: Bool
    private let failDecide: Bool
    private let retainCleanup: Bool
    private let useStatus: String

    init(state: String = "unlocked", revision: Int = 1, row: RPCValue? = nil,
         substituteDestination: Bool = false, failDecide: Bool = false, retainCleanup: Bool = false,
         useStatus: String = "connected", substituteAgent: Bool = false) {
        self.state = state
        self.revision = revision
        self.row = row
        self.substituteDestination = substituteDestination
        self.substituteAgent = substituteAgent
        self.failDecide = failDecide
        self.retainCleanup = retainCleanup
        self.useStatus = useStatus
    }

    private func snapshot() -> RPCValue {
        SecretFixture.status(state, revision: revision, rows: state == "unlocked" ? [row].compactMap { $0 } : [])
    }

    private func status() -> RPCValue {
        var result = ["vault": snapshot()]
        if cleanupPending { result["cleanup_pending"] = .bool(true) }
        return .object(result)
    }

    func request(_ method: String, _ params: [String: RPCValue]) async throws -> RPCValue {
        calls.append((method, params))
        switch method {
        case "secrets.status":
            return status()
        case "secrets.open":
            guard params["passphrase"]?.string == SecretFixture.passphrase else { throw RPCFailure.invalidResponse }
            if params["action"]?.string == "create", state == "unconfigured" {
                revision = 1
            } else if params["action"]?.string != "unlock" || state != "locked" {
                throw RPCFailure.invalidResponse
            }
            state = "unlocked"
            return status()
        case "secrets.lock":
            state = "locked"
            cleanupPending = false
            return status()
        case "secrets.review":
            guard state == "unlocked", let action = params["action"]?.string,
                  params["expected_revision"]?.integer == revision else { throw RPCFailure.invalidResponse }
            var fields = params
            if action != "put", let row = row?.object {
                fields.merge(row) { _, replacement in replacement }
            }
            if substituteDestination { fields["destination"] = .string("https://api.github.com/repos/Jarvis/different") }
            if substituteAgent { fields["agent_id"] = .string("agente_b") }
            fields["review_id"] = .string(SecretFixture.reviewID)
            fields["digest"] = .string(SecretFixture.digest)
            fields["expires_ns"] = .number((SecretFixture.now.timeIntervalSince1970 + 120) * 1_000_000_000)
            review = fields
            return .object(["review": .object(fields)])
        case "secrets.decide":
            guard let review, let action = review["action"]?.string, let allow = params["allow"]?.bool,
                  params["digest"]?.string == SecretFixture.digest, params["review_id"]?.string == SecretFixture.reviewID
            else { throw RPCFailure.invalidResponse }
            self.review = nil
            if !allow { return .object(["denied": .bool(true)]) }
            if failDecide { throw RPCFailure.remote(-32011, SecretFixture.token) }
            switch action {
            case "use":
                guard let row, let adapter = row["adapter"].string,
                      let destination = row["destination"].string else { throw RPCFailure.invalidResponse }
                return .object(["vault": snapshot(), "connection": .object([
                    "adapter": .string(adapter), "destination": .string(destination), "status": .string(useStatus),
                ])])
            case "put", "rotate":
                guard let rawAdapter = review["adapter"]?.string, let adapter = SecretAdapter(rawValue: rawAdapter)
                else { throw RPCFailure.invalidResponse }
                let value = action == "rotate" ? SecretFixture.rotated : SecretFixture.token
                guard params["value"]?.string == value else { throw RPCFailure.invalidResponse }
                revision += 1
                var record = SecretFixture.reference(revision: revision, adapter: adapter).object ?? [:]
                record["agent_id"] = review["agent_id"]
                let new = RPCValue.object(record)
                row = new
                return .object(["vault": snapshot(), "secret": new])
            case "revoke":
                guard let previous = row else { throw RPCFailure.invalidResponse }
                row = nil
                revision += 1
                cleanupPending = retainCleanup
                var result = ["vault": snapshot(), "secret": previous]
                if cleanupPending { result["cleanup_pending"] = .bool(true) }
                return .object(result)
            default:
                throw RPCFailure.invalidResponse
            }
        default:
            throw RPCFailure.invalidResponse
        }
    }
}

final class SecretVaultTests: XCTestCase {
    @MainActor func testGitHubAgentSurvivesReviewAndCannotBeSubstituted() async throws {
        let base = try SecretFixture.target()
        let target = try XCTUnwrap(SecretTarget(label: base.label, destination: base.destination, agentID: "agente_a"))
        XCTAssertNotEqual(base, target)
        XCTAssertNil(SecretTarget(label: base.label, destination: base.destination, agentID: "../agente"))
        let bot = try XCTUnwrap(SecretDestination(telegramBotID: "1234567"))
        XCTAssertNil(SecretTarget(label: base.label, destination: bot, agentID: "agente_a"))
        for substitute in [false, true] {
            let wire = SecretVaultTestWire(substituteAgent: substitute)
            let client = SecretVaultClient { try await wire.request($0, $1) }
            var confirmations: [String] = []
            let store = SecretVaultStore(confirm: { _, _, detail, current in
                confirmations.append(detail)
                return current()
            }, now: { SecretFixture.now })
            _ = store.connect(client, isCurrent: { true })
            await store.refresh()
            let saved = await store.change(.put(target), value: SecretFixture.token, canChange: { true })
            XCTAssertEqual(saved, !substitute)
            if substitute {
                XCTAssertTrue(confirmations.isEmpty)
                let calls = await wire.calls
                XCTAssertFalse(calls.contains { $0.1["value"] != nil })
            } else {
                let row = try XCTUnwrap(store.status?.references.first)
                XCTAssertEqual(row.target, target)
                let connected = await store.change(.use(row), canChange: { true })
                XCTAssertTrue(connected)
                XCTAssertEqual(confirmations.count, 2)
                XCTAssertTrue(confirmations.allSatisfy { $0.contains(target.agentID) && !$0.contains(SecretFixture.token) })
            }
        }
    }

    @MainActor func testCreateLockAndUnlockRequireExplicitActionsAndNeverShowPassphrase() async {
        let wire = SecretVaultTestWire(state: "unconfigured", revision: 0)
        let client = SecretVaultClient { try await wire.request($0, $1) }
        var confirmations: [String] = []
        let store = SecretVaultStore(confirm: { _, _, detail, current in
            confirmations.append(detail)
            return current()
        }, now: { SecretFixture.now })
        _ = store.connect(client, isCurrent: { true })
        await store.refresh()
        XCTAssertEqual(store.status?.state, .unconfigured)
        await store.open(create: true, passphrase: SecretFixture.passphrase, canChange: { true })
        XCTAssertEqual(store.status?.state, .unlocked)
        let locked = await store.lock()
        XCTAssertTrue(locked)
        XCTAssertEqual(store.status?.state, .locked)
        await store.open(create: false, passphrase: SecretFixture.passphrase, canChange: { true })
        XCTAssertEqual(store.status?.state, .unlocked)
        XCTAssertEqual(confirmations.count, 2)
        XCTAssertFalse(confirmations.contains { $0.contains(SecretFixture.passphrase) })
        let calls = await wire.calls
        XCTAssertEqual(calls.map(\.0), ["secrets.status", "secrets.open", "secrets.lock", "secrets.open"])
        XCTAssertTrue(calls.filter { $0.1["passphrase"] != nil }.allSatisfy { $0.0 == "secrets.open" })
        XCTAssertEqual(calls.filter { $0.1["passphrase"] != nil }.count, 2)
    }

    @MainActor func testStoreUseRotateAndRevokeTransmitOnlyReviewedMetadataOrRequiredValue() async throws {
        let wire = SecretVaultTestWire()
        let client = SecretVaultClient { try await wire.request($0, $1) }
        var confirmations: [String] = []
        let store = SecretVaultStore(confirm: { _, _, detail, current in
            confirmations.append(detail)
            return current()
        }, now: { SecretFixture.now })
        _ = store.connect(client, isCurrent: { true })
        await store.refresh()
        let target = try SecretFixture.target()
        let saved = await store.change(.put(target), value: SecretFixture.token, canChange: { true })
        XCTAssertTrue(saved)
        let original = try XCTUnwrap(store.status?.references.first)
        let used = await store.change(.use(original), canChange: { true })
        XCTAssertTrue(used)
        let rotated = await store.change(.rotate(original), value: SecretFixture.rotated, canChange: { true })
        XCTAssertTrue(rotated)
        let latest = try XCTUnwrap(store.status?.references.first)
        XCTAssertEqual(latest.revision, original.revision + 1)
        let stale = await store.change(.use(original), canChange: { true })
        XCTAssertFalse(stale)
        let revoked = await store.change(.revoke(latest), canChange: { true })
        XCTAssertTrue(revoked)
        XCTAssertTrue(store.status?.references.isEmpty == true)
        XCTAssertEqual(confirmations.count, 4)
        XCTAssertTrue(confirmations.allSatisfy {
            $0.contains(SecretFixture.address) && !$0.contains(SecretFixture.token) && !$0.contains(SecretFixture.rotated)
        })
        let calls = await wire.calls
        XCTAssertEqual(calls.map(\.0), ["secrets.status"] + Array(repeating: ["secrets.review", "secrets.decide"], count: 4).flatMap { $0 })
        XCTAssertEqual(calls.filter { $0.1["value"] != nil }.count, 2)
        XCTAssertTrue(calls.filter { $0.1["value"] != nil }.allSatisfy { $0.0 == "secrets.decide" && $0.1["allow"] == .bool(true) })
        let reviews = calls.filter { $0.0 == "secrets.review" }
        XCTAssertEqual(reviews.compactMap { $0.1["expected_revision"]?.integer }, [1, 2, 2, 3])
        XCTAssertEqual(reviews.compactMap { $0.1["revision"]?.integer }, [2, 2, 3])
    }

    @MainActor func testSubstitutedReviewAndDenialNeverSendValue() async throws {
        let target = try SecretFixture.target()
        for substituted in [true, false] {
            let wire = SecretVaultTestWire(substituteDestination: substituted)
            let client = SecretVaultClient { try await wire.request($0, $1) }
            var confirmations = 0
            let store = SecretVaultStore(confirm: { _, _, _, _ in
                confirmations += 1
                return false
            }, now: { SecretFixture.now })
            _ = store.connect(client, isCurrent: { true })
            await store.refresh()
            let result = await store.change(.put(target), value: SecretFixture.token, canChange: { true })
            XCTAssertFalse(result)
            XCTAssertEqual(confirmations, substituted ? 0 : 1)
            let calls = await wire.calls
            XCTAssertTrue(calls.allSatisfy { $0.1["value"] == nil })
            XCTAssertEqual(calls.last?.0, substituted ? "secrets.review" : "secrets.decide")
            XCTAssertTrue(store.status?.references.isEmpty == true)
        }
    }

    @MainActor func testRetiredSearchReferenceCanOnlyBeRevoked() async throws {
        let row = SecretFixture.reference(revision: 1, adapter: .tavily)
        let wire = SecretVaultTestWire(row: row)
        let client = SecretVaultClient { try await wire.request($0, $1) }
        var confirmations: [String] = []
        let store = SecretVaultStore(confirm: { _, _, detail, current in
            confirmations.append(detail)
            return current()
        }, now: { SecretFixture.now })
        _ = store.connect(client, isCurrent: { true })
        await store.refresh()
        let reference = try XCTUnwrap(store.status?.references.first)
        XCTAssertEqual(reference.target.destination, .tavilySearch)
        for action in [SecretVaultAction.put(reference.target), .rotate(reference), .use(reference)] {
            let changed = await store.change(action, value: action.requiresValue ? SecretFixture.tavilyKey : nil,
                                             canChange: { true })
            XCTAssertFalse(changed)
            do {
                _ = try await client.review(action, revision: 1)
                XCTFail("Un adaptador retirado sólo permite revocar la referencia.")
            } catch {
                XCTAssertEqual(error as? RPCFailure, .invalidResponse)
            }
        }
        let revoked = await store.change(.revoke(reference), canChange: { true })
        XCTAssertTrue(revoked)
        XCTAssertEqual(store.status?.references, [])
        XCTAssertEqual(confirmations.count, 1)
        XCTAssertTrue(confirmations.first?.contains(SecretFixture.tavilyAddress) == true)
        XCTAssertFalse(confirmations.first?.contains(SecretFixture.tavilyKey) == true)
        let calls = await wire.calls
        XCTAssertEqual(calls.map(\.0), ["secrets.status", "secrets.review", "secrets.decide"])
        XCTAssertTrue(calls.allSatisfy { $0.1["value"] == nil })
        let review = try XCTUnwrap(calls.first { $0.0 == "secrets.review" }?.1)
        XCTAssertEqual(review["secret_id"], .string(reference.id))
        XCTAssertEqual(review["action"], .string("revoke"))
    }

    @MainActor func testUseRejectsAReplacedDestinationOrUnconfirmedConnection() async throws {
        for substituted in [true, false] {
            let row = SecretFixture.reference(revision: 1)
            let wire = SecretVaultTestWire(row: row, substituteDestination: substituted, useStatus: "configured")
            let client = SecretVaultClient { try await wire.request($0, $1) }
            var confirmations = 0
            let store = SecretVaultStore(confirm: { _, _, _, current in
                confirmations += 1
                return current()
            }, now: { SecretFixture.now })
            _ = store.connect(client, isCurrent: { true })
            await store.refresh()
            let reference = try XCTUnwrap(store.status?.references.first)
            let configured = await store.change(.use(reference), canChange: { true })
            XCTAssertFalse(configured)
            XCTAssertEqual(confirmations, substituted ? 0 : 1)
            XCTAssertNil(store.notice)
            let calls = await wire.calls
            XCTAssertEqual(calls.last?.0, substituted ? "secrets.review" : "secrets.decide")
            XCTAssertTrue(calls.allSatisfy { $0.1["value"] == nil })
        }
    }

    @MainActor func testReviewRetiredWithWindowChangeOrExpiryNeverDecides() async throws {
        let target = try SecretFixture.target()
        for expire in [true, false] {
            let wire = SecretVaultTestWire()
            let client = SecretVaultClient { try await wire.request($0, $1) }
            var current = true
            var now = SecretFixture.now
            let store = SecretVaultStore(confirm: { _, _, _, _ in
                if expire { now = now.addingTimeInterval(121) }
                else { current = false }
                return true
            }, now: { now })
            _ = store.connect(client, isCurrent: { current })
            await store.refresh()
            let changed = await store.change(.put(target), value: SecretFixture.token, canChange: { true })
            XCTAssertFalse(changed)
            let methods = await wire.calls.map(\.0)
            XCTAssertEqual(methods, ["secrets.status", "secrets.review"])
        }
    }

    @MainActor func testAmbiguousDecisionNeverShowsRemoteErrorOrReplays() async throws {
        let wire = SecretVaultTestWire(failDecide: true)
        let client = SecretVaultClient { try await wire.request($0, $1) }
        let store = SecretVaultStore(confirm: { _, _, _, current in current() }, now: { SecretFixture.now })
        _ = store.connect(client, isCurrent: { true })
        await store.refresh()
        let changed = await store.change(.put(try SecretFixture.target()), value: SecretFixture.token, canChange: { true })
        XCTAssertFalse(changed)
        XCTAssertNil(store.status)
        let error = try XCTUnwrap(store.errorMessage)
        XCTAssertFalse(error.contains(SecretFixture.token))
        let methods = await wire.calls.map(\.0)
        XCTAssertEqual(methods, ["secrets.status", "secrets.review", "secrets.decide"])
    }

    @MainActor func testCleanupPendingKeepsRevokeEffectiveAndOnlyRetriesLock() async throws {
        let wire = SecretVaultTestWire(revision: 2, row: SecretFixture.reference(revision: 2), retainCleanup: true)
        let client = SecretVaultClient { try await wire.request($0, $1) }
        let store = SecretVaultStore(confirm: { _, _, _, current in current() }, now: { SecretFixture.now })
        _ = store.connect(client, isCurrent: { true })
        await store.refresh()
        let row = try XCTUnwrap(store.status?.references.first)
        let changed = await store.change(.revoke(row), canChange: { true })
        XCTAssertTrue(changed)
        XCTAssertTrue(store.status?.cleanupPending == true)
        XCTAssertTrue(store.status?.references.isEmpty == true)
        await store.refresh()
        XCTAssertTrue(store.status?.cleanupPending == true)
        let locked = await store.lock()
        XCTAssertTrue(locked)
        XCTAssertEqual(store.status?.state, .locked)
        XCTAssertTrue(store.status?.cleanupPending == false)
        let methods = await wire.calls.map(\.0)
        XCTAssertEqual(methods, ["secrets.status", "secrets.review", "secrets.decide", "secrets.status", "secrets.lock"])
    }

    func testDestinationsAndPassphrasesHaveStrictShapes() throws {
        XCTAssertNil(SecretDestination(githubOwner: "jarvis/another", repository: "fixture"))
        XCTAssertNil(SecretDestination(githubOwner: "jarvis", repository: "fixture?token=value"))
        XCTAssertNil(SecretDestination(telegramBotID: "123456:synthetic"))
        XCTAssertNil(SecretDestination(telegramBotID: " 123456"))
        XCTAssertNil(SecretDestination(telegramBotID: "0123456"))
        let telegram = try XCTUnwrap(SecretDestination(telegramBotID: "123456"))
        XCTAssertEqual(telegram.address, "https://api.telegram.org/bot/123456")
        XCTAssertTrue(telegram.accepts("123456:synthetic_telegram_value"))
        XCTAssertFalse(telegram.accepts("234567:synthetic_telegram_value"))
        let tavily = SecretDestination.tavilySearch
        XCTAssertEqual(tavily.address, SecretFixture.tavilyAddress)
        XCTAssertTrue(tavily.adapter.isRetired)
        XCTAssertFalse(tavily.accepts(SecretFixture.tavilyKey))
        XCTAssertFalse(SecretVaultClient.acceptsPassphrase("demasiado\nvisible"))
        XCTAssertFalse(SecretVaultClient.acceptsPassphrase(String(repeating: "ó", count: 513)))
        XCTAssertTrue(SecretVaultClient.acceptsPassphrase(SecretFixture.passphrase))
    }

    func testStatusRejectsRepliesContainingCredentialMaterial() async {
        let client = SecretVaultClient { _, _ in .object([
            "vault": SecretFixture.status("locked", revision: 1, rows: []),
            "value": .string(SecretFixture.token),
        ]) }
        do {
            _ = try await client.status()
            XCTFail("La respuesta contenía un campo inesperado.")
        } catch {
            XCTAssertEqual(error as? RPCFailure, .invalidResponse)
        }
    }
}
