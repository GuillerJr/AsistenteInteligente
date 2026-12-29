import DesktopCore
import XCTest
@testable import JarvisApp

final class SessionCatalogTests: XCTestCase {
    private func session(_ id: String, _ title: String, temporary: Bool = false,
                         archived: Bool = false) throws -> ChatSession {
        try XCTUnwrap(ChatSession(.object([
            "session_id": .string(String(repeating: id, count: 32)), "title": .string(title),
            "temporary": .bool(temporary), "archived": .bool(archived), "agent_id": .string("jarvis")
        ])))
    }

    private func catalog(_ chats: [ChatSession], query: String = "", showArchived: Bool = false) throws -> SessionCatalog {
        let bindings = try chats.map { chat in
            let binding = try ProductSessionBinding(.object([
                "session_id": .string(chat.id), "temporary": .bool(chat.temporary),
                "workspace_id": .string(String(repeating: "c", count: 32)),
                "owner_id": .string(String(repeating: "d", count: 64)),
                "group": .string("Ámbar"), "pinned": .bool(chat.id.hasPrefix("a")),
                "parent_session_id": .null, "depth": .number(0), "revision": .number(1),
                "members": .array([]), "permissions_inherited": .bool(false)
            ]))
            return (chat.scope, binding)
        }
        return SessionCatalog(sessions: chats, bindings: Dictionary(uniqueKeysWithValues: bindings),
                              query: query, showArchived: showArchived,
                              workspaceName: { _, temporary in temporary ? "Efímero" : "Equipo" },
                              hasGit: { _, temporary in !temporary })
    }

    func testRenameAndSearchReplacePreviousTitleAndKeepEachSessionInOneSection() throws {
        let pin = try session("a", "Fijada"), first = try session("b", "Síntesis")
        let second = try session("c", "Otra"), chats = [pin, first, second]
        let filtered = try catalog(chats, query: "  SINTESIS  ")
        XCTAssertEqual(filtered.location.keys.sorted { $0.sessionID < $1.sessionID }, [first.scope])
        let renamed = try session("b", "Informe")
        XCTAssertTrue(try catalog([pin, renamed, second], query: "Síntesis").location.isEmpty)
        let all = try catalog(chats, query: "ambar")
        XCTAssertEqual(all.pinned, [pin])
        XCTAssertEqual(all.groups.count, 1)
        let group = try XCTUnwrap(all.groups.first)
        XCTAssertEqual(all.rows[group], [first, second])
        XCTAssertEqual(all.location[pin.scope], group)
        XCTAssertEqual(group.title, "Equipo · Ámbar")
        XCTAssertTrue(group.registeredGit)
    }

    func testArchivedPinRequiresExplicitToggleAndTemporaryDoesNotInheritGitMetadata() throws {
        let archived = try session("a", "Reserva", archived: true)
        let durable = try session("b", "Activa"), temp = try session("c", "Temporal", temporary: true)
        let chats = [archived, durable, temp]
        XCTAssertTrue(try catalog(chats, query: "Reserva").location.isEmpty)
        let open = try catalog(chats, query: "equipo", showArchived: true)
        XCTAssertEqual(open.archived, [archived])
        XCTAssertTrue(open.pinned.isEmpty)
        XCTAssertNil(open.location[temp.scope])
        let all = try catalog(chats)
        XCTAssertEqual(all.groups.count, 2)
        XCTAssertEqual(all.location[temp.scope]?.registeredGit, false)
        XCTAssertEqual(all.location[temp.scope]?.workspace, "Efímero")
    }
}
