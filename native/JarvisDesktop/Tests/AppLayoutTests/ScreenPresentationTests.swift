import DesktopCore
import Foundation
import XCTest
@testable import JarvisApp

@MainActor
final class ScreenPresentationTests: XCTestCase {
    private let first = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: false)
    private let second = SessionScope(sessionID: String(repeating: "b", count: 32), temporary: true)

    private func reference(_ scope: SessionScope) -> ScreenReference {
        ScreenReference(scope: scope, title: "Referencia sintética",
            messages: [ChatMessage(id: "secondary", role: "assistant", text: "Texto reservado al panel")],
            truncated: false)
    }

    private func request(_ action: String, _ screen: ScreenPresentation,
                         _ fields: [String: RPCValue] = [:]) throws -> ScreenLayoutRequest {
        var parameters = fields
        parameters["action"] = .string(action)
        if action != "status" {
            parameters["view_id"] = .string(try XCTUnwrap(screen.viewID))
            parameters["expected_revision"] = .number(Double(screen.revision))
        }
        return try ScreenLayoutRequest(.object(parameters))
    }

    private func invoke(_ action: String, screen: ScreenPresentation,
                        fields: [String: RPCValue] = [:]) async throws -> RPCValue {
        try await screen.execute(request(action, screen, fields), source: first, authorize: {},
            read: { self.reference($0) }, navigate: { _, _ in XCTFail("Navegación principal inesperada.") })
    }

    func testSplitFocusSurfacesAndCloseAcknowledgeOnlyLayout() async throws {
        let screen = ScreenPresentation(), inspector = InspectorPresentation()
        _ = screen.attach(inspector: inspector, primary: first)
        let status = try await invoke("status", screen: screen)
        XCTAssertEqual(status["screen"]["revision"].integer, 1)
        XCTAssertEqual(status["screen"]["secondary"], .null)
        let opened = try await invoke("split_right", screen: screen, fields: [
            "target_session_id": .string(second.sessionID), "target_temporary": .bool(true),
        ])
        XCTAssertEqual(opened["screen"]["split"].string, "right")
        XCTAssertEqual(opened["screen"]["secondary"], .object(second.params))
        XCTAssertEqual(opened["screen"]["focused_pane"].string, "secondary")
        XCTAssertEqual(opened["screen"]["revision"].integer, 2)
        XCTAssertEqual(screen.secondary?.messages.map(\.text), ["Texto reservado al panel"])
        let wire = String(decoding: try JSONEncoder().encode(opened), as: UTF8.self)
        XCTAssertFalse(wire.contains("Texto reservado al panel"))
        XCTAssertFalse(wire.contains("Referencia sintética"))

        let down = try await invoke("split_down", screen: screen)
        XCTAssertEqual(down["screen"]["split"].string, "down")
        XCTAssertEqual(down["screen"]["secondary"], .object(first.params))
        let focused = try await invoke("focus", screen: screen, fields: ["pane": .string("primary")])
        XCTAssertEqual(focused["screen"]["focused_pane"].string, "primary")
        let shown = try await invoke("show_surface", screen: screen, fields: ["surface": .string("portal")])
        XCTAssertEqual(shown["screen"]["surface"].string, "portal")
        XCTAssertTrue(inspector.isPresented)
        XCTAssertEqual(inspector.selection, "portals")
        let hidden = try await invoke("hide_surface", screen: screen, fields: ["surface": .string("portal")])
        XCTAssertEqual(hidden["screen"]["surface"], .null)
        XCTAssertFalse(inspector.isPresented)
        let sidebar = try await invoke("hide_surface", screen: screen, fields: ["surface": .string("sidebar")])
        XCTAssertEqual(sidebar["screen"]["sidebar_visible"].bool, false)
        let closed = try await invoke("close_pane", screen: screen, fields: ["pane": .string("secondary")])
        XCTAssertEqual(closed["screen"]["revision"].integer, 8)
        XCTAssertEqual(closed["screen"]["split"], .null)
        XCTAssertEqual(closed["screen"]["focused_pane"].string, "primary")
        XCTAssertNil(screen.secondary)
    }

    func testManualChangeDuringReferenceReadRejectsLatePublication() async throws {
        let screen = ScreenPresentation(), inspector = InspectorPresentation()
        _ = screen.attach(inspector: inspector, primary: first)
        let split = try request("split_right", screen)
        do {
            _ = try await screen.execute(split, source: first, authorize: {}, read: { scope in
                inspector.selection = "memory"
                inspector.isPresented = true
                return self.reference(scope)
            }, navigate: { _, _ in XCTFail("Navegación principal inesperada.") })
            XCTFail("El panel no debía aceptar una revisión anterior.")
        } catch let issue as ScreenIssue {
            XCTAssertEqual(issue, .contextChanged)
        }
        XCTAssertNil(screen.secondary)
        XCTAssertEqual(inspector.selection, "memory")
        XCTAssertTrue(inspector.isPresented)
    }

    func testDetachAndReattachNeverAcceptAnOldWindowRequest() async throws {
        let screen = ScreenPresentation(), inspector = InspectorPresentation()
        let token = screen.attach(inspector: inspector, primary: first)
        let stale = try request("show_surface", screen, ["surface": .string("browser")])
        let otherWindow = screen.attach(inspector: InspectorPresentation(), primary: first)
        XCTAssertFalse(screen.isAttached(otherWindow))
        screen.detach(otherWindow)
        XCTAssertTrue(screen.isAttached(token))
        screen.detach(token)
        _ = screen.attach(inspector: inspector, primary: first)
        do {
            _ = try await screen.execute(stale, source: first, authorize: {
                XCTFail("No debía consultar la autorización de la ventana anterior.")
            }, read: { self.reference($0) }, navigate: { _, _ in XCTFail("Navegación principal inesperada.") })
            XCTFail("La revisión de otra ventana no debía ejecutarse.")
        } catch let issue as ScreenIssue {
            XCTAssertEqual(issue, .contextChanged)
        }
        XCTAssertFalse(inspector.isPresented)
    }

    func testSecondaryNavigationRejectsAResponseFromAnotherScope() async throws {
        let screen = ScreenPresentation(), inspector = InspectorPresentation()
        _ = screen.attach(inspector: inspector, primary: first)
        screen.showReference(reference(first), split: .down)
        let command = try request("navigate", screen, ["pane": .string("secondary"),
            "target_session_id": .string(second.sessionID), "target_temporary": .bool(true)])
        do {
            _ = try await screen.execute(command, source: first, authorize: {}, read: { _ in
                self.reference(self.first)
            }, navigate: { _, _ in XCTFail("Navegación principal inesperada.") })
            XCTFail("El transcript de otro chat no debía reemplazar la referencia.")
        } catch let issue as ScreenIssue {
            XCTAssertEqual(issue, .targetUnavailable)
        }
        XCTAssertEqual(screen.primary, first)
        XCTAssertEqual(screen.secondary?.scope, first)
        XCTAssertEqual(screen.split, .down)
    }

    func testPrimaryNavigationKeepsBothDraftsAndPublishesOnlyExactTranscript() async throws {
        let (store, inspector) = try navigationFixture()
        let command = try request("navigate", store.screen, ["pane": .string("primary"),
            "target_session_id": .string(second.sessionID), "target_temporary": .bool(true)])
        let result = try await store.screen.execute(command, source: first, authorize: {}, read: {
            self.reference($0)
        }, navigate: { target, check in
            try await store.navigateScreenPrimary(target, beforePublish: check)
        })
        XCTAssertEqual(result["screen"]["primary"], .object(second.params))
        XCTAssertEqual(store.selected?.scope, second)
        XCTAssertEqual(store.messages.map(\.text), ["Transcript de B"])
        XCTAssertEqual(store.mcp.context, second)
        XCTAssertEqual(store.draft, "Borrador B")
        store.selectedID = first.sessionID
        XCTAssertEqual(store.draft, "Borrador A")
        XCTAssertFalse(inspector.isPresented)
    }

    func testLostReviewLeavesOriginalTranscriptAndMCPContextIntact() async throws {
        let (store, inspector) = try navigationFixture()
        do {
            try await store.navigateScreenPrimary(second) { throw ScreenIssue.contextChanged }
            XCTFail("La navegación perdió su revisión antes de publicar.")
        } catch let issue as ScreenIssue {
            XCTAssertEqual(issue, .contextChanged)
        }
        XCTAssertEqual(store.selected?.scope, first)
        XCTAssertEqual(store.messages.map(\.text), ["Transcript de A"])
        XCTAssertEqual(store.mcp.context, first)
        XCTAssertEqual(store.draft, "Borrador A")
        XCTAssertFalse(store.busy)
        XCTAssertFalse(inspector.isPresented)
    }

    private func navigationFixture() throws -> (ChatStore, InspectorPresentation) {
        let target = second
        let store = ChatStore(request: { method, parameters in
            guard method == "sessions.messages", parameters["session_id"]?.string == target.sessionID,
                  parameters["temporary"]?.bool == target.temporary else { throw RPCFailure.unavailable }
            return .object(["messages": .array([.object([
                "message_id": .string(String(repeating: "c", count: 32)),
                "session_id": .string(target.sessionID), "role": .string("assistant"),
                "sequence": .number(1), "text": .string("Transcript de B"),
            ])]), "has_more": .bool(false)])
        })
        store.sessions = try [first, second].map { scope in
            var row = scope.params
            row["title"] = .string("Prueba")
            row["agent_id"] = .string("jarvis")
            return try XCTUnwrap(ChatSession(.object(row)))
        }
        store.selectedID = second.sessionID
        store.draft = "Borrador B"
        store.selectedID = first.sessionID
        store.draft = "Borrador A"
        store.ready = true
        store.messages = [ChatMessage(id: "a", role: "assistant", text: "Transcript de A")]
        store.mcp.context = first
        let inspector = InspectorPresentation()
        _ = store.screen.attach(inspector: inspector, primary: first)
        return (store, inspector)
    }
}
