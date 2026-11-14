import Foundation
import XCTest
@testable import DesktopCore
@testable import JarvisApp

private enum SearchApprovalFixture {
    static let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: false)
    static let run = String(repeating: "b", count: 32)
    static let requester = String(repeating: "c", count: 64)
    static let id = String(repeating: "d", count: 32)
    static let query = "¿Qué significa precisión en lingüística?"

    static func operation(_ arguments: [String: RPCValue], scope: SessionScope = SearchApprovalFixture.scope,
                          signed: Bool = true) -> RPCValue {
        let json = ManagementValidation.json(.object(arguments))
        return .object([
            "approval_id": .string(id), "session_id": .string(scope.sessionID),
            "temporary": .bool(scope.temporary), "run_id": .string(run),
            "tool_name": .string("web_search"), "arguments_json": .string(json),
            "digest": .string(ManagementValidation.digest(json)),
            "expires_at": .number(Date().addingTimeInterval(90).timeIntervalSince1970),
            "requester_client_id": signed ? .string(requester) : .null,
        ])
    }

    static func result(_ rank: Int, url: String = "https://www.example.com/notas?q=jarvis") -> RPCValue {
        .object(["rank": .number(Double(rank)), "title": .string("Referencia sintética"),
                 "url": .string(url), "snippet": .string("Descripción pública.")])
    }

    static func receipt(_ results: [RPCValue], provider: String = "parallel-free",
                        truncated: Bool = false, replay: Bool = false) throws -> ActionReceipt {
        let output = ManagementValidation.json(.object([
            "provider": .string(provider), "results": .array(results),
            "source_status": .string("external_unverified"), "permits_replay": .bool(replay),
        ]))
        return try ActionReceipt(.object([
            "operation_id": .string(id), "tool_name": .string("web_search"),
            "succeeded": .bool(true), "verified": .bool(false),
            "effect_status": .string("known"), "output": .string(output),
            "output_truncated": .bool(truncated),
        ]))
    }
}

private actor SearchApprovalWire {
    let card: RPCValue
    private(set) var decisions: [[String: RPCValue]] = []
    private var available = true

    init(card: RPCValue) { self.card = card }
    func withdraw() { available = false }

    func request(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        switch method {
        case "approvals.list":
            let visible = available && params["session_id"] == card["session_id"]
            return .object(["approvals": .array(visible ? [card] : [])])
        case "approvals.decide":
            decisions.append(params)
            available = false
            return .object(["accepted": .bool(true)])
        default: throw RPCFailure.invalidResponse
        }
    }
}

final class WebSearchApprovalTests: XCTestCase {
    @MainActor private func fixture(_ card: RPCValue, scope: SessionScope = SearchApprovalFixture.scope)
        async throws -> (AccessStore, SearchApprovalWire, ApprovalOperation) {
        let wire = SearchApprovalWire(card: card)
        let store = AccessStore(request: { try await wire.request($0, $1) })
        store.setContext(scope)
        store.refreshCapabilities(.object(["tools": .bool(true)]))
        try await store.refreshApprovals(runID: SearchApprovalFixture.run)
        return (store, wire, try XCTUnwrap(store.approvals.first))
    }

    @MainActor func testSearchShowsExactArgumentsAndRejectsRememberedPermissions() async throws {
        let card = SearchApprovalFixture.operation(["query": .string(SearchApprovalFixture.query)])
        let (store, wire, operation) = try await fixture(card)
        let review = try XCTUnwrap(operation.webSearchReview)
        XCTAssertEqual(review.query, SearchApprovalFixture.query)
        XCTAssertEqual(review.limit, 5)
        XCTAssertEqual(review.provider, .parallel)
        XCTAssertEqual(review.destination, "https://mcp.parallel.ai/mcp")
        XCTAssertTrue(store.mayApprove(operation))
        XCTAssertTrue(store.requiresFreshApproval(operation))
        await store.decide(operation, allow: true, remember: "session")
        await store.decide(operation, allow: true, remember: "always")
        let remembered = await wire.decisions
        XCTAssertTrue(remembered.isEmpty)
        await store.decide(operation, allow: true)
        let decisions = await wire.decisions
        XCTAssertEqual(decisions, [operation.decision(allow: true)])
        XCTAssertNil(decisions.first?["remember"])
    }

    @MainActor func testSwitchingChatsAndWithdrawingTheCardPreventApproval() async throws {
        let card = SearchApprovalFixture.operation(["query": .string(SearchApprovalFixture.query), "limit": .number(8)])
        let (store, wire, operation) = try await fixture(card)
        XCTAssertEqual(operation.webSearchReview?.limit, 8)
        store.setContext(SessionScope(sessionID: String(repeating: "e", count: 32), temporary: false))
        await store.decide(operation, allow: true)
        store.setContext(SearchApprovalFixture.scope)
        await wire.withdraw()
        try await store.refreshApprovals(runID: SearchApprovalFixture.run)
        await store.decide(operation, allow: true)
        let decisions = await wire.decisions
        XCTAssertTrue(decisions.isEmpty)
    }

    @MainActor func testInvalidUnsignedOrTemporarySearchCanOnlyBeRejected() async throws {
        let scope = SearchApprovalFixture.scope
        let temporary = SessionScope(sessionID: scope.sessionID, temporary: true)
        let invalidQueries = ["", " ", " consulta", "consulta\noculta", "texto\u{202e}oculto",
                              "texto\u{2028}oculto", String(repeating: "á", count: 201)]
        let valid = ["query": RPCValue.string(SearchApprovalFixture.query)]
        let invalidLimits: [RPCValue] = [.bool(true), .number(0), .number(9), .number(1.5), .null]
        var invalidArguments: [[String: RPCValue]] = invalidQueries.map { ["query": .string($0)] }
        invalidArguments += invalidLimits.map { ["query": .string(SearchApprovalFixture.query), "limit": $0] }
        invalidArguments.append(["query": .string(SearchApprovalFixture.query), "history": .string("unexpected")])
        invalidArguments.append(["query": .string(SearchApprovalFixture.query), "provider": .string("tavily")])
        let cards = invalidArguments.map { (SearchApprovalFixture.operation($0), scope) }
            + [(SearchApprovalFixture.operation(valid, signed: false), scope),
               (SearchApprovalFixture.operation(valid, scope: temporary), temporary)]
        for (card, selected) in cards {
            let (store, wire, operation) = try await fixture(card, scope: selected)
            XCTAssertNil(operation.webSearchReview)
            XCTAssertFalse(store.mayApprove(operation))
            await store.decide(operation, allow: true)
            let approvals = await wire.decisions
            XCTAssertTrue(approvals.isEmpty)
            await store.decide(operation, allow: false)
            let denials = await wire.decisions
            XCTAssertEqual(denials, [operation.decision(allow: false)])
        }
    }

    func testStructuredSourcesSupportPublicHTTPSWithQueryAndEmptyResults() throws {
        let empty = try SearchApprovalFixture.receipt([])
        XCTAssertEqual(WebSearchReceipt(empty)?.sources, [])
        let first = SearchApprovalFixture.result(1)
        let third = SearchApprovalFixture.result(3, url: "https://sources.example.org/notas")
        let fourth = SearchApprovalFixture.result(4, url: "https://8.8.8.8/notas")
        let receipt = try SearchApprovalFixture.receipt([first, third, fourth])
        let search = try XCTUnwrap(WebSearchReceipt(receipt))
        let sources = search.sources
        XCTAssertEqual(search.provider, .parallel)
        XCTAssertEqual(sources.map(\.rank), [1, 3, 4])
        XCTAssertEqual(sources.first?.domain, "www.example.com")
        XCTAssertEqual(sources.first?.url.absoluteString, "https://www.example.com/notas?q=jarvis")
        XCTAssertEqual(sources.first?.title, "Referencia sintética")
        XCTAssertEqual(sources.first?.snippet, "Descripción pública.")
    }

    func testHistoricalTavilySourcesKeepTheirProviderAndExactURL() throws {
        let url = "https://history.example.org/source?entry=jarvis"
        let result = SearchApprovalFixture.result(1, url: url)
        let receipt = try SearchApprovalFixture.receipt([result], provider: "tavily")
        let search = try XCTUnwrap(WebSearchReceipt(receipt))
        XCTAssertEqual(search.provider, .tavily)
        XCTAssertEqual(search.sources.first?.url.absoluteString, url)
        XCTAssertNil(WebSearchReceipt(try SearchApprovalFixture.receipt([result], provider: "unknown")))
    }

    func testMalformedOrUntrustedSourcesStayPlainReceiptText() throws {
        let urls = ["file:///tmp/test.txt", "http://www.example.com/notas", "https://127.0.0.1/notas",
                    "https://bad@www.example.com/notas", "https://www.example.com:8443/notas",
                    "https://www.example.com/notas#fragment", "https://0x7f.0.0.1/notas",
                    "https://127.0.0.0x1/notas", "https://example.0x/notas"]
        for url in urls {
            let receipt = try SearchApprovalFixture.receipt([SearchApprovalFixture.result(1, url: url)])
            XCTAssertNil(WebSearchReceipt(receipt))
        }
        let first = SearchApprovalFixture.result(1)
        XCTAssertNil(WebSearchReceipt(try SearchApprovalFixture.receipt([first], truncated: true)))
        XCTAssertNil(WebSearchReceipt(try SearchApprovalFixture.receipt([first], replay: true)))
        XCTAssertNil(WebSearchReceipt(try SearchApprovalFixture.receipt([first, SearchApprovalFixture.result(2)])))
    }
}
