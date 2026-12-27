import Foundation
import XCTest
@testable import DesktopCore

private enum ExchangeFixture {
    static let run = String(repeating: "4", count: 32)
    static let sourceRun = String(repeating: "5", count: 32)
    static let question = String(repeating: "6", count: 32)
    static let local = card("jarvis1.bG9jYWw", CoordinationFixture.session)
    static let remote = card("jarvis1.cGVlcg", CoordinationFixture.other)
    static let incoming = RPCValue.object([
        "id": .string(question), "run_id": .string(sourceRun),
        "direction": .string("incoming"), "text": .string("¿Estado?\u{202E}"), "reply": .null,
        "status": .string("pending"), "remaining_seconds": .number(30)
    ])

    static func card(_ code: String, _ session: String) -> RPCValue {
        .object(["code": .string(code), "fingerprint": .string(ManagementValidation.digest(code)),
                 "agent_id": .string("jarvis"), "session_id": .string(session)])
    }

    static func status(paired: Bool = true) -> RPCValue {
        .object(["local": local, "peer": paired ? remote : .null, "run_id": .string(run),
                 "items": .array(paired ? [incoming] : [])])
    }

    static func review(_ params: [String: RPCValue]) -> RPCValue {
        .object(["review_id": .string(UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()),
                 "review_digest": .string(String(repeating: "1", count: 64)),
                 "action": params["action"] ?? .null, "local": local, "peer": remote,
                 "parent_id": params["parent_id"] ?? .null, "text": params["text"] ?? .null,
                 "run_id": params["parent_id"] == nil ? (params["run_id"] ?? .null) : .string(sourceRun),
                 "timeout_seconds": params["timeout_seconds"] ?? .null, "expires_in_seconds": .number(120)])
    }
}

private actor ExchangeWire {
    var paired = false
    var reads = 0
    var loseReceipt = false
    var latest: RPCValue = .null
    var reviews: [[String: RPCValue]] = []
    var decisions: [[String: RPCValue]] = []

    func disconnectOnNextDecision() { loseReceipt = true }

    func call(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        XCTAssertEqual(params["session_id"], .string(CoordinationFixture.session))
        XCTAssertEqual(params["temporary"], .bool(false))
        switch method {
        case "product.snapshot":
            return CoordinationFixture.snapshot()
        case "a2a.status":
            reads += 1
            XCTAssertEqual(params, CoordinationFixture.scope.params)
            return ExchangeFixture.status(paired: paired)
        case "a2a.review":
            XCTAssertEqual(params["local_fingerprint"], ExchangeFixture.local["fingerprint"])
            XCTAssertEqual(params["peer_fingerprint"], paired ? ExchangeFixture.remote["fingerprint"] : .null)
            reviews.append(params)
            latest = ExchangeFixture.review(params)
            return latest
        case "a2a.decide":
            decisions.append(params)
            XCTAssertEqual(Set(params.keys), ["session_id", "temporary", "review_id", "review_digest", "allow"])
            XCTAssertEqual(params["review_id"], latest["review_id"])
            XCTAssertEqual(params["review_digest"], latest["review_digest"])
            if loseReceipt { throw RPCFailure.disconnected }
            var result = "denied"
            var messageID: RPCValue = .null
            if params["allow"] == .bool(true) {
                switch latest["action"].string {
                case "pair": paired = true; result = "paired"
                case "ask": result = "sent"; messageID = latest["review_id"]
                case "reply": result = "sent"; messageID = latest["parent_id"]
                case "revoke": paired = false; result = "revoked"
                default: throw RPCFailure.invalidResponse
                }
            }
            return .object(["operation_id": latest["review_id"], "status": .string(result), "message_id": messageID])
        default: throw RPCFailure.invalidResponse
        }
    }
}

final class ServiceExchangeTests: XCTestCase {
    @MainActor private func connected(_ wire: ExchangeWire) async -> ProductCoordinationStore {
        let store = ProductCoordinationStore()
        store.configure(request: { try await wire.call($0, $1) })
        store.setScope(CoordinationFixture.scope)
        await store.refresh()
        let previousReads = await wire.reads
        XCTAssertEqual(previousReads, 0)
        XCTAssertNil(store.serviceExchange.status)
        await store.serviceExchange.refresh()
        return store
    }

    @MainActor func testExchangeReviewsEachActionAndBindsReplyToOriginalRun() async throws {
        let wire = ExchangeWire()
        let store = await connected(wire)
        let exchange = store.serviceExchange
        let pair = ServiceExchangeAction.pair(code: try XCTUnwrap(ExchangeFixture.remote["code"].string))
        await exchange.prepare(pair, from: try XCTUnwrap(exchange.status))
        let denied = try XCTUnwrap(exchange.review)
        let previousDecisions = await wire.decisions
        XCTAssertTrue(previousDecisions.isEmpty)
        await exchange.decide(denied, allow: false)
        XCTAssertNil(exchange.status?.peer)
        await exchange.prepare(pair, from: try XCTUnwrap(exchange.status))
        await exchange.decide(try XCTUnwrap(exchange.review), allow: true)
        let status = try XCTUnwrap(exchange.status)
        XCTAssertEqual(status.peer?.sessionID, CoordinationFixture.other)
        XCTAssertEqual(status.items.first?.question, #"¿Estado?\u{202e}"#)
        await exchange.prepare(.ask(text: "¿Listo?", timeoutSeconds: 180), from: status)
        let ask = try XCTUnwrap(exchange.review)
        XCTAssertEqual(ask.runID, ExchangeFixture.run)
        await exchange.decide(ask, allow: true)
        XCTAssertEqual(exchange.notice, "Pregunta enviada.")
        await exchange.prepare(.reply(text: "Listo", parentID: ExchangeFixture.question), from: status)
        let reply = try XCTUnwrap(exchange.review)
        XCTAssertEqual(reply.parent?.id, ExchangeFixture.question)
        XCTAssertEqual(reply.runID, ExchangeFixture.sourceRun)
        XCTAssertLessThanOrEqual(reply.expires, status.observedAt.addingTimeInterval(30))
        XCTAssertThrowsError(try reply.receipt(.object([
            "operation_id": .string(reply.id), "message_id": .string(reply.id), "status": .string("sent")
        ]), allow: true))
        await exchange.decide(reply, allow: true)
        XCTAssertEqual(exchange.notice, "Respuesta enviada.")
        await exchange.prepare(.revoke, from: try XCTUnwrap(exchange.status))
        await exchange.decide(try XCTUnwrap(exchange.review), allow: true)
        XCTAssertNil(exchange.status?.peer)
        let reviews = await wire.reviews, decisions = await wire.decisions
        XCTAssertEqual(reviews.compactMap { $0["action"]?.string }, ["pair", "pair", "ask", "reply", "revoke"])
        XCTAssertEqual(reviews.first?["code"], ExchangeFixture.remote["code"])
        XCTAssertEqual(reviews.first(where: { $0["action"] == .string("ask") })?["timeout_seconds"], .number(180))
        XCTAssertEqual(decisions.compactMap { $0["allow"]?.bool }, [false, true, true, true, true])
    }

    @MainActor func testExpiredLostAndStaleDecisionsCannotBeRepeated() async throws {
        let wire = ExchangeWire()
        let store = await connected(wire)
        let exchange = store.serviceExchange
        let pair = ServiceExchangeAction.pair(code: try XCTUnwrap(ExchangeFixture.remote["code"].string))
        let status = try XCTUnwrap(exchange.status)
        await exchange.prepare(pair, from: status)
        let expired = try XCTUnwrap(exchange.review)
        await exchange.decide(expired, allow: true, now: expired.expires)
        XCTAssertNil(exchange.review)
        await exchange.prepare(pair, from: status)
        let lost = try XCTUnwrap(exchange.review)
        await wire.disconnectOnNextDecision()
        await exchange.decide(lost, allow: true)
        XCTAssertTrue(exchange.notice?.contains("sin confirmar") == true)
        await exchange.decide(lost, allow: true)
        await exchange.prepare(pair, from: status)
        let stale = try XCTUnwrap(exchange.review)
        store.setScope(SessionScope(sessionID: CoordinationFixture.other, temporary: false))
        await exchange.decide(stale, allow: true)
        XCTAssertNil(exchange.review)
        XCTAssertNil(exchange.status)
        let count = await wire.decisions.count
        XCTAssertEqual(count, 1)
    }

    @MainActor func testOwnerAndPersistentSessionRequired() async throws {
        let wire = ExchangeWire()
        let store = await connected(wire)
        let base = CoordinationFixture.snapshot()
        let member = RPCValue.object(["client_id": .string(CoordinationFixture.peer), "role": .string("collaborate")])
        let shared = CoordinationFixture.binding(members: [member])
        let memberValue = CoordinationFixture.replacing(base, [
            "client_id": .string(CoordinationFixture.peer), "binding": shared, "sessions": .array([shared])])
        let memberSnapshot = try ProductCoordinationSnapshot(memberValue, expectedScope: CoordinationFixture.scope)
        let temporary = ["temporary": RPCValue.bool(true)]
        let binding = CoordinationFixture.replacing(base["binding"], temporary)
        let ephemeral = CoordinationFixture.replacing(base, [
            "scope": CoordinationFixture.replacing(base["scope"], temporary), "binding": binding,
            "sessions": .array([binding]),
            "workspaces": .array([CoordinationFixture.replacing(CoordinationFixture.workspaceValue(), temporary)])])
        let scope = SessionScope(sessionID: CoordinationFixture.session, temporary: true)
        let ephemeralSnapshot = try ProductCoordinationSnapshot(ephemeral, expectedScope: scope)
        for snapshot in [memberSnapshot, ephemeralSnapshot] {
            store.serviceExchange.bind(snapshot, request: { _, _ in
                XCTFail("No se debe consultar el intercambio")
                throw RPCFailure.configuration
            })
            await store.serviceExchange.refresh()
            XCTAssertNil(store.serviceExchange.status)
        }
    }

    func testRefreshCannotExtendOrSubstituteDisplayedQuestion() throws {
        let context = try ProductCoordinationSnapshot(CoordinationFixture.snapshot(),
                                                      expectedScope: CoordinationFixture.scope).context
        let start = Date(timeIntervalSince1970: 1000)
        let raw = ExchangeFixture.status()
        let displayed = try ServiceExchangeStatus(raw, context: context, observedAt: start)
        let id = ExchangeFixture.question
        let reply = ServiceExchangeAction.reply(text: "Listo", parentID: id)
        let ticket = ExchangeFixture.review(try reply.parameters(for: displayed))
        func afterPoll(_ changes: [String: RPCValue]) throws -> ServiceExchangeReview {
            let item = CoordinationFixture.replacing(ExchangeFixture.incoming, changes)
            let latest = try ServiceExchangeStatus(CoordinationFixture.replacing(raw, ["items": .array([item])]),
                                                   context: context, observedAt: start.addingTimeInterval(0.5))
            return try ServiceExchangeReview(ticket, action: reply, status: latest,
                                             started: start.addingTimeInterval(1), displayed: displayed)
        }
        XCTAssertEqual(try afterPoll([:]).expires, start.addingTimeInterval(30))
        XCTAssertEqual(try afterPoll(["remaining_seconds": .number(20)]).expires, start.addingTimeInterval(20.5))
        XCTAssertThrowsError(try afterPoll(["text": .string("Otra pregunta")]))
        XCTAssertThrowsError(try afterPoll(["run_id": .string(ExchangeFixture.run)]))
    }

    func testApprovalsRejectChangedContentWrongCardAndStaleReply() throws {
        let snapshot = try ProductCoordinationSnapshot(CoordinationFixture.snapshot(), expectedScope: CoordinationFixture.scope)
        let raw = ExchangeFixture.status()
        let status = try ServiceExchangeStatus(raw, context: snapshot.context)
        XCTAssertThrowsError(try ServiceExchangeStatus(CoordinationFixture.replacing(raw, [
            "local": CoordinationFixture.replacing(ExchangeFixture.local, ["code": .string("jarvis1.b3Rybw")])]),
            context: snapshot.context))
        let reply = ServiceExchangeAction.reply(text: "café", parentID: ExchangeFixture.question)
        let review = ExchangeFixture.review(try reply.parameters(for: status))
        for change: [String: RPCValue] in [
            ["text": .string("cafe\u{301}")], ["run_id": .string(ExchangeFixture.run)],
            ["parent_id": .null], ["peer": ExchangeFixture.local], ["timeout_seconds": .number(180)]
        ] {
            XCTAssertThrowsError(try ServiceExchangeReview(CoordinationFixture.replacing(review, change),
                action: reply, status: status, started: Date()))
        }
        let expired = CoordinationFixture.replacing(ExchangeFixture.incoming, [
            "remaining_seconds": .number(0), "status": .string("expired")])
        let stale = try ServiceExchangeStatus(CoordinationFixture.replacing(raw, [
            "items": .array([expired]), "run_id": .null]), context: snapshot.context)
        XCTAssertThrowsError(try reply.parameters(for: stale))
        XCTAssertThrowsError(try ServiceExchangeAction.ask(text: "Hola", timeoutSeconds: 30).parameters(for: stale))
        for text in ["", " /run", "a\u{1}b", String(repeating: "á", count: 2001)] {
            XCTAssertFalse(ServiceExchangeAction.accepts(text))
        }
        XCTAssertTrue(ServiceExchangeAction.accepts(String(repeating: "á", count: 2000)))
    }
}
