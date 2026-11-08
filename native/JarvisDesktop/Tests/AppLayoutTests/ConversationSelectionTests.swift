import DesktopCore
import XCTest
@testable import JarvisApp

private actor SelectionWire {
    private var catalogProbe: (@MainActor @Sendable () -> Void)?
    private let foreignSessionID: String?
    private(set) var methods: [String] = []

    init(foreignSessionID: String? = nil) { self.foreignSessionID = foreignSessionID }

    func observeCatalog(_ probe: @escaping @MainActor @Sendable () -> Void) {
        catalogProbe = probe
    }

    func request(_ method: String, _ params: [String: RPCValue]) async throws -> RPCValue {
        methods.append(method)
        switch method {
        case "sessions.messages":
            let sessionID = try XCTUnwrap(params["session_id"]?.string)
            let row: RPCValue = .object(["message_id": .string(String(repeating: "c", count: 32)),
                "session_id": .string(foreignSessionID ?? sessionID), "sequence": .number(1),
                "role": .string("assistant"), "text": .string("Mensaje de B")])
            return .object(["messages": .array([row]), "has_more": .bool(false)])
        case "tools.list":
            let probe = catalogProbe
            catalogProbe = nil
            if let probe { await probe() }
            throw RPCFailure.unavailable
        default:
            throw RPCFailure.invalidResponse
        }
    }
}

final class ConversationSelectionTests: XCTestCase {
    private func session(_ digit: Character, title: String) throws -> ChatSession {
        try XCTUnwrap(ChatSession(.object([
            "session_id": .string(String(repeating: digit, count: 32)), "title": .string(title),
            "temporary": .bool(false), "agent_id": .string("jarvis"), "parent_session_id": .null,
        ])))
    }

    @MainActor private func configure(_ store: ChatStore, first: ChatSession, second: ChatSession) throws {
        store.sessions = [first, second]
        store.selectedID = second.id; store.draft = "Borrador de B"
        store.selectedID = first.id; store.draft = "Borrador de A"
        store.ready = true
        store.messages = [ChatMessage(id: "A", role: "assistant", text: "Mensaje de A")]
        store.receipts = [try ActionReceipt(.object(["operation_id": .string("receipt-A"),
            "tool_name": .string("fixture"), "succeeded": .bool(true), "verified": .bool(true),
            "effect_status": .string("known"), "output": .string("Recibo de A")]))]
        store.access.setContext(first.scope)
        store.access.workspacePath = "/synthetic/A"
        store.access.workspaceAvailable = true
        store.access.workspacePrivateDefault = true
        store.access.hasMoreDocuments = true
        store.mcp.context = first.scope
        store.productInteractions.setScope(first.scope)
        store.productCoordination.setScope(first.scope)
        store.productProjects.setScope(first.scope)
    }

    @MainActor func testSelectedConversationIsCoherentWhileCatalogRequestFails() async throws {
        let first = try session("a", title: "Prueba A"), second = try session("b", title: "Prueba B")
        let wire = SelectionWire()
        let store = ChatStore(request: { try await wire.request($0, $1) })
        try configure(store, first: first, second: second)
        await wire.observeCatalog { [weak store] in
            guard let store else { return XCTFail("El chat de prueba desapareció.") }
            XCTAssertTrue(store.busy)
            XCTAssertEqual(store.selected?.scope, second.scope)
            XCTAssertEqual(store.messages.map(\.text), ["Mensaje de B"])
            XCTAssertTrue(store.receipts.isEmpty)
            XCTAssertNil(store.access.workspacePath)
            XCTAssertFalse(store.access.workspaceAvailable)
            XCTAssertFalse(store.access.workspacePrivateDefault)
            XCTAssertFalse(store.access.hasMoreDocuments)
            XCTAssertEqual(store.productInteractions.scope, second.scope)
            XCTAssertEqual(store.productCoordination.scope, second.scope)
            XCTAssertEqual(store.productProjects.scope, second.scope)
            XCTAssertEqual(store.memoryIntelligence.scope, second.scope)
            XCTAssertEqual(store.draft, "Borrador de B")
        }

        await store.selectSession(second.id)

        XCTAssertFalse(store.busy)
        XCTAssertEqual(store.selected?.scope, second.scope)
        XCTAssertEqual(store.messages.map(\.text), ["Mensaje de B"])
        XCTAssertTrue(store.receipts.isEmpty)
        XCTAssertEqual(store.errorMessage, RPCFailure.unavailable.localizedDescription)
        XCTAssertEqual(store.durableDraftSnapshot.value(for: first.scope), "Borrador de A")
        XCTAssertEqual(store.durableDraftSnapshot.value(for: second.scope), "Borrador de B")
        let methods = await wire.methods
        XCTAssertEqual(methods, ["sessions.messages", "tools.list"])
    }

    @MainActor func testTranscriptFromAnotherScopeKeepsOriginalSelection() async throws {
        let first = try session("a", title: "Prueba A"), second = try session("b", title: "Prueba B")
        let wire = SelectionWire(foreignSessionID: first.id)
        let store = ChatStore(request: { try await wire.request($0, $1) })
        try configure(store, first: first, second: second)

        await store.selectSession(second.id)

        XCTAssertFalse(store.busy)
        XCTAssertEqual(store.selected?.scope, first.scope)
        XCTAssertEqual(store.messages.map(\.text), ["Mensaje de A"])
        XCTAssertEqual(store.receipts.map(\.id), ["receipt-A"])
        XCTAssertEqual(store.mcp.context, first.scope)
        XCTAssertEqual(store.productInteractions.scope, first.scope)
        XCTAssertEqual(store.draft, "Borrador de A")
        XCTAssertEqual(store.errorMessage, RPCFailure.invalidResponse.localizedDescription)
        let methods = await wire.methods
        XCTAssertEqual(methods, ["sessions.messages"])
    }
}
