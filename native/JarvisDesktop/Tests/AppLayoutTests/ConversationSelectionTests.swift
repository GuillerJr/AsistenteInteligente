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

@MainActor private final class CatalogWire {
    var responses: [Result<RPCValue, RPCFailure>] = []
    var methods: [String] = []
    var offsets: [Int] = []
    var workspaceRequests: [[String: RPCValue]] = []
    var beforeSecondPage: (@MainActor @Sendable () async -> Void)?

    func request(_ method: String, _ params: [String: RPCValue]) async throws -> RPCValue {
        methods.append(method)
        let reply = try XCTUnwrap(responses.first)
        responses.removeFirst()
        if method == "workspace.get" { workspaceRequests.append(params) }
        if method == "sessions.list" {
            XCTAssertEqual(params["include_archived"]?.bool, true)
            XCTAssertNil(params["temporary"], "El catálogo incluye ambos tipos de chat.")
            let offset = try XCTUnwrap(params["offset"]?.integer)
            offsets.append(offset)
            if offset == 100 { await beforeSecondPage?() }
        }
        return try reply.get()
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

    private func row(_ chat: ChatSession, title: String? = nil, archived: Bool = false,
                     temporary: Bool = false) -> RPCValue {
        .object(["session_id": .string(chat.id), "title": .string(title ?? chat.title),
            "temporary": .bool(temporary), "archived": .bool(archived), "agent_id": .string(chat.agentID),
            "parent_session_id": .null])
    }

    private func page(_ rows: [RPCValue], more: Bool = false) -> RPCValue {
        .object(["sessions": .array(rows), "has_more": .bool(more), "next_offset": .number(100)])
    }

    @MainActor func testMembershipLossRetiresViewerBeforeReadingRevokedWorkspace() async throws {
        let first = try session("a", title: "Compartida"), second = try session("b", title: "Propia")
        let wire = CatalogWire()
        let store = ChatStore(request: { try await wire.request($0, $1) })
        try configure(store, first: first, second: second)
        let run = String(repeating: "c", count: 32)
        store.connected = true
        store.activeRunID = run
        store.runPhase = "waiting_approval"
        store.streamingText = "Contenido compartido"
        store.runTracker.select(first.scope)
        store.runTracker.record(scope: first.scope, runID: run, phase: store.runPhase)
        try store.runTracker.append(scope: first.scope, runID: run, sequence: 1, delta: store.streamingText)
        store.access.approvals = [try ApprovalOperation(.object([
            "approval_id": .string(String(repeating: "e", count: 32)),
            "session_id": .string(first.id), "run_id": .string(run),
            "requester_client_id": .string(String(repeating: "a", count: 64)),
            "tool_name": .string("workspace_write"), "arguments_json": .string("{}"),
            "digest": .string(String(repeating: "d", count: 64)),
            "expires_at": .number(Date().timeIntervalSince1970 + 60)
        ]), expectedScope: first.scope, expectedRunID: run)]
        store.sessionCore.setScope(first.scope)
        store.delegation.setScope(first.scope)
        await store.attachments.setScope(first.scope)
        XCTAssertFalse(store.canChangeSession)
        wire.responses = [
            .success(page([row(second)])), .success(.object(["tools": .array([])])),
            .success(.object(["workspace": .object(["path": .null, "available": .bool(false),
                                                    "private_default": .bool(false)])]))
        ]
        try await store.refreshSessionAccess()
        XCTAssertEqual(wire.methods, ["sessions.list", "tools.list", "workspace.get"])
        XCTAssertEqual(wire.workspaceRequests, [[:]])
        XCTAssertEqual(store.sessions, [second])
        XCTAssertNil(store.selectedID)
        XCTAssertTrue(store.messages.isEmpty && store.receipts.isEmpty && store.streamingText.isEmpty)
        XCTAssertEqual(store.durableDraftSnapshot.value(for: first.scope), "")
        XCTAssertEqual(store.durableDraftSnapshot.value(for: second.scope), "Borrador de B")
        XCTAssertTrue(store.access.approvals.isEmpty)
        XCTAssertNil(store.activeRunID)
        XCTAssertFalse(store.canSend || store.canSupplyRunInput || store.canExportConversation)
        XCTAssertTrue(store.ready && store.connected)
        XCTAssertNil(store.attachments.scope)
        XCTAssertNil(store.mcp.context)
        XCTAssertNil(store.productCoordination.scope)
        XCTAssertNil(store.productInteractions.scope)
        XCTAssertNil(store.productProjects.scope)
        XCTAssertNil(store.sessionCore.scope)
        XCTAssertNil(store.delegation.scope)
        XCTAssertNil(store.runTracker.selectedScope)
        let parked = try XCTUnwrap(store.runTracker.observations[first.scope])
        XCTAssertEqual(parked.runID, run)
        XCTAssertEqual(parked.phase, "disconnected")
        XCTAssertEqual(parked.streamingText, "")
        XCTAssertEqual(parked.lastSequence, 0)
        XCTAssertTrue(store.errorMessage?.contains("ya no está disponible") == true)
    }

    @MainActor func testRevokedOnlyConversationCannotBeReopenedFromPreviousSelection() async throws {
        let chat = try session("a", title: "Única compartida")
        let wire = CatalogWire()
        let store = ChatStore(request: { try await wire.request($0, $1) })
        store.sessions = [chat]; store.ready = true; store.connected = true
        store.selectedID = chat.id; store.draft = "Privado"
        store.messages = [ChatMessage(id: "A", role: "assistant", text: "Compartido")]
        store.access.setContext(chat.scope)
        wire.responses = [.success(page([])), .success(page([row(chat)]))]
        try await store.refreshSessions()
        XCTAssertTrue(store.sessions.isEmpty)
        XCTAssertNil(store.selected)
        XCTAssertTrue(store.messages.isEmpty)
        await store.selectSession(chat.id)
        XCTAssertEqual(wire.methods, ["sessions.list"])
        // A later invitation must not replay the previous draft or selection.
        try await store.refreshSessions()
        XCTAssertEqual(store.sessions, [chat])
        XCTAssertNil(store.selected)
        XCTAssertEqual(store.durableDraftSnapshot.value(for: chat.scope), "")
        XCTAssertEqual(wire.methods, ["sessions.list", "sessions.list"])
    }

    @MainActor func testCatalogWriteFailuresKeepSelectionAndRecoverFromAuthoritativePages() async throws {
        let first = try session("a", title: "Prueba A"), second = try session("b", title: "Prueba B")
        let wire = CatalogWire()
        let store = ChatStore(request: { try await wire.request($0, $1) })
        try configure(store, first: first, second: second)
        wire.responses = [.failure(.unavailable), .failure(.unavailable), .failure(.disconnected)]
        let renamed = await store.renameSession(first, title: "Sin confirmar")
        XCTAssertFalse(renamed)
        XCTAssertEqual(store.errorMessage, RPCFailure.unavailable.localizedDescription)
        store.errorMessage = nil
        await store.setArchived(first, archived: true)
        XCTAssertEqual(store.errorMessage, RPCFailure.unavailable.localizedDescription)
        await store.deleteSession(first)
        XCTAssertEqual(store.errorMessage, RPCFailure.disconnected.localizedDescription)
        XCTAssertEqual(store.sessions, [first, second])
        XCTAssertEqual(store.selected, first)
        XCTAssertEqual(store.draft, "Borrador de A")
        XCTAssertEqual(store.messages.map(\.text), ["Mensaje de A"])
        XCTAssertEqual(store.receipts.map(\.id), ["receipt-A"])
        XCTAssertEqual(store.mcp.context, first.scope)
        XCTAssertFalse(store.busy)

        let updated = row(second, title: "Guardado", archived: true)
        let temporary = row(try session("c", title: "Temporal"), temporary: true)
        wire.responses = [.success(page([updated], more: true)), .success(page([temporary]))]
        try await store.refreshSessions()
        let expected = try [updated, temporary].map { try XCTUnwrap(ChatSession($0)) }
        XCTAssertEqual(store.sessions, expected)
        XCTAssertNil(store.selectedID)
        XCTAssertNil(store.access.workspacePath)
        XCTAssertNil(store.mcp.context)
        XCTAssertNil(store.productCoordination.scope)
        XCTAssertTrue(store.messages.isEmpty)
        XCTAssertTrue(store.receipts.isEmpty)
        XCTAssertEqual(store.durableDraftSnapshot.value(for: first.scope), "")
        XCTAssertEqual(store.durableDraftSnapshot.value(for: second.scope), "Borrador de B")

        wire.responses = [.success(page([updated]))]
        try await store.refreshSessions()
        XCTAssertEqual(store.sessions.map(\.id), [second.id])
        XCTAssertEqual(wire.offsets, [0, 100, 0])
        XCTAssertEqual(wire.methods, ["sessions.update", "sessions.update", "sessions.delete",
                                      "sessions.list", "sessions.list", "sessions.list"])
    }

    @MainActor func testCatalogRetryClearsOnlyItsOwnError() async throws {
        let first = try session("a", title: "Prueba A"), second = try session("b", title: "Prueba B")
        let wire = CatalogWire()
        let store = ChatStore(request: { try await wire.request($0, $1) })
        try configure(store, first: first, second: second)
        wire.responses = [
            .failure(.unavailable),
            .success(.object(["session": row(second, title: "Otro")])),
            .success(.object(["session": row(first, title: "Guardado")])),
            .failure(.unavailable),
            .success(.object(["session": row(first, title: "Final")]))
        ]
        let refused = await store.renameSession(first, title: "Error")
        XCTAssertFalse(refused)
        XCTAssertNotNil(store.renameError(for: first))
        XCTAssertNil(store.renameError(for: second))
        let other = await store.renameSession(second, title: "Otro")
        XCTAssertTrue(other)
        XCTAssertNotNil(store.renameError(for: first))
        let retry = await store.renameSession(first, title: "Guardado")
        XCTAssertTrue(retry)
        XCTAssertNil(store.errorMessage)
        _ = await store.renameSession(first, title: "Error")
        // A separate failure can have an identical localized description.
        store.errorMessage = RPCFailure.unavailable.localizedDescription
        let saved = await store.renameSession(first, title: "Final")
        XCTAssertTrue(saved)
        XCTAssertNil(store.renameError(for: first))
        XCTAssertEqual(store.errorMessage, RPCFailure.unavailable.localizedDescription)
    }

    @MainActor func testCatalogRejectsWrongWriteAcknowledgements() async throws {
        let first = try session("a", title: "Prueba A"), second = try session("b", title: "Prueba B")
        let wire = CatalogWire()
        let store = ChatStore(request: { try await wire.request($0, $1) })
        try configure(store, first: first, second: second)
        for invalid in [row(second, title: "Otro"), row(first, title: "Otro", temporary: true), row(first)] {
            wire.responses = [.success(.object(["session": invalid]))]
            let renamed = await store.renameSession(first, title: "Otro")
            XCTAssertFalse(renamed)
            XCTAssertEqual(store.errorMessage, RPCFailure.invalidResponse.localizedDescription)
            XCTAssertEqual(store.sessions, [first, second])
        }
        store.errorMessage = nil
        wire.responses = [.success(.object(["session": row(first)]))]
        await store.setArchived(first, archived: true)
        XCTAssertEqual(store.errorMessage, RPCFailure.invalidResponse.localizedDescription)
        XCTAssertEqual(store.sessions, [first, second])
    }

    @MainActor func testCatalogNeverPublishesPartialOrSupersededPages() async throws {
        let first = try session("a", title: "Prueba A"), second = try session("b", title: "Prueba B")
        let wire = CatalogWire()
        let store = ChatStore(request: { try await wire.request($0, $1) })
        try configure(store, first: first, second: second)
        let firstPage = page([row(first, title: "Antiguo")], more: true)
        let badPages: [Result<RPCValue, RPCFailure>] = [
            .failure(.disconnected), .success(page([row(first)])), .success(.object(["sessions": .array([])]))
        ]
        for badPage in badPages {
            wire.responses = [.success(firstPage), badPage]
            do {
                try await store.refreshSessions()
                XCTFail("Se aceptó una segunda página inválida.")
            } catch let error as RPCFailure {
                XCTAssertTrue(error == .disconnected || error == .invalidResponse)
            }
            XCTAssertEqual(store.sessions, [first, second])
        }
        wire.responses = [.success(firstPage), .success(page([row(second)])), .success(.object(["deleted": .bool(true)]))]
        wire.beforeSecondPage = { [weak store] in
            guard let store else { return }
            await store.deleteSession(second)
        }
        try await store.refreshSessions()
        XCTAssertEqual(store.sessions, [first])
        XCTAssertEqual(store.draft, "Borrador de A")
        XCTAssertEqual(store.durableDraftSnapshot.value(for: second.scope), "")
        XCTAssertEqual(wire.methods.last, "sessions.delete")
    }

    @MainActor func testSidebarDropsRevokedRolesWithoutMixingTemporaryWorkspace() async throws {
        let first = try session("a", title: "Prueba A"), second = try session("b", title: "Prueba B")
        let temporary = try XCTUnwrap(ChatSession(row(try session("f", title: "Temporal"), temporary: true)))
        let workspace = String(repeating: "c", count: 32), owner = String(repeating: "d", count: 64)
        let client = String(repeating: "e", count: 64)
        func binding(_ chat: ChatSession) -> RPCValue {
            .object(["session_id": .string(chat.id), "temporary": .bool(chat.temporary),
                "workspace_id": .string(workspace), "owner_id": .string(owner), "group": .null,
                "pinned": .bool(true), "parent_session_id": .null, "depth": .number(0),
                "revision": .number(1), "permissions_inherited": .bool(false),
                "members": .array([.object(["client_id": .string(client), "role": .string("read")])])])
        }
        func snapshot(_ chat: ChatSession, name: String, visible: [ChatSession]) -> RPCValue {
            let folder: RPCValue = .object(["workspace_id": .string(workspace), "name": .string(name),
                "path": .string("/synthetic/project"), "identity": .array([.number(1), .number(2)]),
                "revision": .number(1), "temporary": .bool(chat.temporary)])
            let scope: RPCValue = .object(["session_id": .string(chat.id), "temporary": .bool(chat.temporary),
                "run_id": .string("host"), "agent_id": .string(chat.agentID), "workspace_id": .string(workspace),
                "generation": .number(1)])
            return .object(["scope": scope, "client_id": .string(client), "binding": binding(chat),
                "workspaces": .array([folder]), "sessions": .array(visible.map(binding)),
                "inbox": .object(["messages": .array([]), "has_more": .bool(false),
                    "acknowledgement_inferred": .bool(false)]), "budget": .null])
        }
        let store = ChatStore(request: { method, _ in
            if method == "tools.list" { return .object(["tools": .array([])]) }
            return .object(["workspace": .object(["path": .null, "available": .bool(false),
                "private_default": .bool(false)])])
        })
        store.sessions = [first, second, temporary]
        let wire = CatalogWire()
        wire.responses = [.success(snapshot(first, name: "Principal", visible: [first, second])),
                          .success(snapshot(temporary, name: "Temporal", visible: [temporary])),
                          .success(snapshot(first, name: "Principal", visible: [first])),
                          .failure(.unavailable)]
        store.productCoordination.configure(request: { try await wire.request($0, $1) })
        @MainActor func refresh(_ chat: ChatSession) async {
            store.selectedID = chat.id
            store.productCoordination.setScope(chat.scope)
            await store.productCoordination.refresh()
            await store.refreshProductWorkspace()
        }
        await refresh(first)
        XCTAssertEqual(store.sidebarBindings[second.scope]?.members.first?.role, "read")
        await refresh(temporary)
        XCTAssertEqual(store.sidebarWorkspaceName(workspace, temporary: false), "Principal")
        XCTAssertEqual(store.sidebarWorkspaceName(workspace, temporary: true), "Temporal")
        await refresh(first)
        XCTAssertNil(store.sidebarBindings[second.scope])
        XCTAssertNotNil(store.sidebarBindings[first.scope])
        XCTAssertNotNil(store.sidebarBindings[temporary.scope])
        await refresh(first)
        XCTAssertNil(store.sidebarWorkspaceName(workspace, temporary: false))
        XCTAssertNil(store.sidebarBindings[first.scope])
        XCTAssertNotNil(store.sidebarBindings[temporary.scope])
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
