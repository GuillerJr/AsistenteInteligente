import DesktopCore
import Foundation
import SwiftUI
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

    private func portal(_ scope: SessionScope, id: String, expired: Bool = false) async throws -> PortalDescriptor {
        let client = PortalClient(request: { method, params in
            XCTAssertEqual(method, "portal.list")
            XCTAssertEqual(params, scope.params)
            var fields = scope.params
            fields["portal_id"] = .string(id)
            fields["label"] = .string("Vista reservada")
            fields["target_port"] = .number(8181)
            fields["path"] = .string("/prueba")
            fields["expires_ns"] = .number((Date().timeIntervalSince1970 + (expired ? -30 : 60)) * 1e9)
            return .object(["portals": .array([.object(fields)])])
        })
        let rows = try await client.list(scope: scope)
        return try XCTUnwrap(rows.first)
    }

    func testOnlyDirectedPortalReceiptIdentifiesSelectionAndOldRefreshCannotClearNewOne() async throws {
        let screen = ScreenPresentation(), inspector = InspectorPresentation()
        let token = screen.attach(inspector: inspector, primary: first)
        let a = try await portal(first, id: String(repeating: "c", count: 32))
        let b = try await portal(first, id: String(repeating: "d", count: 32))
        @MainActor func show(_ row: PortalDescriptor) async throws -> RPCValue {
            let operation = try request("show_surface", screen, [
                "surface": .string("portal"), "portal_id": .string(row.id), "placement": .string("down")
            ])
            return try await screen.execute(operation, source: first, authorize: {},
                read: { self.reference($0) }, listPortals: { scope in
                    XCTAssertEqual(scope, self.first)
                    return [a, b]
                }, navigate: { _, _ in XCTFail() })
        }
        let directed = try await show(b)
        XCTAssertEqual(directed["schema"].string, "jarvis.screen.v4")
        XCTAssertNil(directed.object?["portal_id"])
        XCTAssertEqual(directed["screen"]["portal_id"].string, b.id)
        XCTAssertEqual(screen.selectedPortal, b)
        XCTAssertEqual(inspector.selection, "portals")
        XCTAssertEqual(inspector.placement, .down)
        let status = try await invoke("status", screen: screen)
        XCTAssertEqual(status["schema"].string, "jarvis.screen.v3")
        var layout = try XCTUnwrap(directed["screen"].object)
        layout.removeValue(forKey: "portal_id")
        XCTAssertEqual(status["screen"], .object(layout))
        let wire = String(decoding: try JSONEncoder().encode(directed), as: UTF8.self)
        for hidden in [a.id, b.path, b.label, "target_port", "expires_ns", "http://"] {
            XCTAssertFalse(wire.contains(hidden))
        }
        let focus = screen.portalFocusRequest
        _ = try await show(b)
        XCTAssertEqual(screen.portalFocusRequest, focus + 1)
        _ = try await show(a)
        let revision = screen.revision
        screen.clearPortalSelection(b)
        XCTAssertEqual(screen.revision, revision)
        XCTAssertEqual(screen.selectedPortal, a)
        screen.clearPortalSelection(a)
        XCTAssertNil(screen.selectedPortal)
        XCTAssertEqual(screen.revision, revision + 1)

        _ = try await show(b)
        let plain = try await invoke("show_surface", screen: screen, fields: ["surface": .string("portal")])
        XCTAssertEqual(plain["schema"].string, "jarvis.screen.v3")
        XCTAssertNil(plain["screen"].object?["portal_id"])
        XCTAssertNil(screen.selectedPortal)
        _ = try await show(a)
        _ = try await invoke("hide_surface", screen: screen, fields: ["surface": .string("portal")])
        XCTAssertNil(screen.selectedPortal)
        _ = try await show(b)
        inspector.selection = "tools"
        XCTAssertNil(screen.selectedPortal)
        _ = try await show(a)
        inspector.isPresented = false
        XCTAssertNil(screen.selectedPortal)
        _ = try await show(b)
        screen.synchronizePrimary(second)
        XCTAssertNil(screen.selectedPortal)
        screen.synchronizePrimary(first)
        _ = try await show(a)
        screen.detach(token)
        XCTAssertNil(screen.selectedPortal)
    }

    func testDirectedPortalRequiresLiveExactChatAndFreshPermissionAfterLookup() async throws {
        let screen = ScreenPresentation(), inspector = InspectorPresentation(isPresented: true, selection: "memory")
        _ = screen.attach(inspector: inspector, primary: first)
        let id = String(repeating: "e", count: 32)
        let operation = try request("show_surface", screen, ["surface": .string("portal"), "portal_id": .string(id)])
        let live = try await portal(first, id: id)
        let other = try await portal(second, id: id)
        let expired = try await portal(first, id: id, expired: true)
        let wrong = try await portal(first, id: String(repeating: "c", count: 32))
        for rows in [[], [other], [expired], [wrong]] {
            do {
                _ = try await screen.execute(operation, source: first, authorize: {}, read: { self.reference($0) },
                    listPortals: { _ in rows }, navigate: { _, _ in XCTFail() })
                XCTFail("Un identificador ajeno, ausente o vencido no debe mover el inspector.")
            } catch let issue as ScreenIssue { XCTAssertEqual(issue, .targetUnavailable) }
        }
        var authorized = true
        do {
            _ = try await screen.execute(operation, source: first, authorize: {
                guard authorized else { throw ScreenIssue.contextChanged }
            }, read: { self.reference($0) }, listPortals: { _ in
                authorized = false
                return [live]
            }, navigate: { _, _ in XCTFail() })
            XCTFail("La revocación durante la consulta debe impedir la selección.")
        } catch let issue as ScreenIssue { XCTAssertEqual(issue, .contextChanged) }
        XCTAssertFalse(authorized)
        XCTAssertEqual(screen.revision, operation.expectedRevision)
        do {
            _ = try await screen.execute(operation, source: first, authorize: {}, read: { self.reference($0) },
                listPortals: { _ in
                    screen.synchronizePrimary(self.second)
                    return [live]
                }, navigate: { _, _ in XCTFail() })
            XCTFail("La selección no puede seguir al usuario a otro chat.")
        } catch let issue as ScreenIssue { XCTAssertEqual(issue, .contextChanged) }
        XCTAssertNil(screen.selectedPortal)
        XCTAssertEqual(screen.portalFocusRequest, 0)
        XCTAssertEqual(inspector.selection, "memory")
    }

    func testPortalClientRejectsOtherScopesAndRetiredSelectionBeforeRPC() async throws {
        let (store, inspector) = try navigationFixture()
        defer { withExtendedLifetime(inspector) {} }
        let client = store.portalClient()
        // The fixture rejects any dispatched RPC except sessions.messages with RPCFailure.
        for scope in [second, SessionScope(sessionID: first.sessionID, temporary: !first.temporary)] {
            do {
                _ = try await client.list(scope: scope)
                XCTFail("Sólo se admite el ámbito exacto del chat seleccionado.")
            } catch is CancellationError {}
        }
        store.selectedID = second.sessionID
        do {
            _ = try await client.list(scope: second)
            XCTFail("El cliente del chat anterior no debe seguir a la nueva selección.")
        } catch is CancellationError {}
    }

    func testKeyboardCyclesOnlyInspectorSurfacesAndInvalidatesThePriorReview() async throws {
        let screen = ScreenPresentation()
        let inspector = InspectorPresentation(isPresented: false, selection: "automation")
        defer { withExtendedLifetime(inspector) {} }
        _ = screen.attach(inspector: inspector, primary: first)
        screen.showReference(reference(second), split: .right, pane: .secondary)
        let original = screen.references
        let keys = ScreenSurface.allCases.compactMap(\.inspectorKey)
        XCTAssertEqual(Set(keys).count, 19)
        let hiddenRevision = screen.revision
        inspector.step(backward: false)
        XCTAssertEqual(screen.revision, hiddenRevision)
        inspector.isPresented = true
        let old = try request("close_pane", screen, ["pane": .string("secondary")])
        for key in keys {
            XCTAssertEqual(inspector.selection, key)
            let revision = screen.revision
            inspector.step(backward: false)
            let status = try await invoke("status", screen: screen)
            XCTAssertEqual(status["screen"]["revision"].integer, revision + 1)
            XCTAssertEqual(status["screen"]["focused_pane"].string, "secondary")
            XCTAssertEqual(screen.references, original)
        }
        XCTAssertEqual(inspector.selection, "automation")
        inspector.step(backward: true)
        XCTAssertEqual(inspector.selection, "telegram")
        do {
            _ = try await screen.execute(old, source: first, authorize: { XCTFail() },
                                         read: { self.reference($0) }, navigate: { _, _ in XCTFail() })
            XCTFail("No debe cerrar otro panel con una revisión anterior.")
        } catch let issue as ScreenIssue { XCTAssertEqual(issue, .contextChanged) }
        XCTAssertEqual(screen.references, original)
    }

    func testEveryInspectorSurfaceUsesTheSameReviewedDestinationAndDock() async throws {
        let screen = ScreenPresentation(), inspector = InspectorPresentation()
        _ = screen.attach(inspector: inspector, primary: first)
        let keys = ScreenSurface.allCases.compactMap(\.inspectorKey)
        XCTAssertEqual(keys.count, 19)
        XCTAssertEqual(Set(keys).count, keys.count)
        for surface in ScreenSurface.allCases where surface != .sidebar {
            for mode in ScreenPlacement.allCases {
                let revision = screen.revision
                let response = try await invoke("show_surface", screen: screen,
                    fields: ["surface": .string(surface.rawValue), "placement": .string(mode.rawValue)])
                XCTAssertEqual(screen.revision, revision + 1)
                XCTAssertEqual(inspector.selection, surface.inspectorKey)
                XCTAssertEqual(inspector.placement, mode)
                XCTAssertEqual(response["screen"]["placement"].string, mode.rawValue)
                XCTAssertEqual(response["screen"]["surface"].string, surface.rawValue)
                XCTAssertEqual(response["screen"]["primary"], .object(first.params))
            }
            let hidden = try await invoke("hide_surface", screen: screen, fields: ["surface": .string(surface.rawValue)])
            XCTAssertEqual(hidden["screen"]["placement"], .null)
            XCTAssertEqual(hidden["screen"]["surface"], .null)
            XCTAssertFalse(inspector.isPresented)
        }
    }

    func testInspectorRejectsWrongPanelAndChangedPlacement() async throws {
        let screen = ScreenPresentation(), inspector = InspectorPresentation(isPresented: true, selection: "memory")
        _ = screen.attach(inspector: inspector, primary: first)
        let oldRevision = screen.revision
        do {
            _ = try await invoke("hide_surface", screen: screen, fields: ["surface": .string("mcp")])
            XCTFail("No debe ocultar Memoria al solicitar el cierre de MCP.")
        } catch let error as ScreenIssue { XCTAssertEqual(error, .panelUnavailable) }
        XCTAssertEqual(oldRevision, screen.revision)
        let old = try request("hide_surface", screen, ["surface": .string("memory")])
        inspector.placement = .down
        do {
            _ = try await screen.execute(old, source: first, authorize: {}, read: { self.reference($0) },
                                         navigate: { _, _ in XCTFail() })
            XCTFail("No debe aceptar la revisión anterior.")
        } catch let error as ScreenIssue { XCTAssertEqual(error, .contextChanged) }
        XCTAssertTrue(inspector.isPresented)
        XCTAssertEqual(inspector.selection, "memory")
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

    func testFourPanesRetainStableSlotsAfterMiddleCloseAndRetireUnavailableSessions() async throws {
        let (store, inspector) = try navigationFixture()
        defer { withExtendedLifetime(inspector) {} }
        let screen = store.screen
        let another: [String: RPCValue] = [
            "target_session_id": .string(second.sessionID), "target_temporary": .bool(true),
            "pane": .string("tertiary")
        ]
        _ = try await invoke("split_down", screen: screen)
        _ = try await invoke("split_right", screen: screen, fields: another)
        let opened = try await invoke("split_right", screen: screen, fields: ["pane": .string("quaternary")])
        XCTAssertEqual(opened["schema"].string, "jarvis.screen.v3")
        XCTAssertEqual(opened["pane"].string, "quaternary")
        XCTAssertEqual(opened["screen"]["additional_panes"]["tertiary"]["scope"], .object(second.params))
        XCTAssertEqual(opened["screen"]["additional_panes"]["quaternary"]["scope"], .object(first.params))
        XCTAssertEqual(screen.openPanes, [.secondary, .tertiary, .quaternary])
        XCTAssertNil(screen.nextPane)
        XCTAssertEqual(screen.focusedPane, .quaternary)
        let moved = try await invoke("dock_down", screen: screen, fields: ["pane": .string("tertiary")])
        XCTAssertEqual(moved["screen"]["additional_panes"]["tertiary"]["split"].string, "down")
        XCTAssertEqual(moved["screen"]["additional_panes"]["tertiary"]["scope"], .object(second.params))
        XCTAssertEqual(screen.focusedPane, .tertiary)
        let before = screen.revision
        let closed = try await invoke("close_pane", screen: screen, fields: ["pane": .string("secondary")])
        XCTAssertEqual(closed["screen"]["secondary"], .null)
        XCTAssertEqual(closed["screen"]["split"], .null)
        XCTAssertEqual(screen.nextPane, .secondary)
        XCTAssertEqual(screen.openPanes, [.tertiary, .quaternary])
        XCTAssertEqual(screen.focusedPane, .tertiary)
        XCTAssertEqual(screen.revision, before + 1)
        do {
            _ = try await invoke("focus", screen: screen, fields: ["pane": .string("secondary")])
            XCTFail("Un panel cerrado no puede tomar el foco.")
        } catch let issue as ScreenIssue { XCTAssertEqual(issue, .panelUnavailable) }
        XCTAssertEqual(screen.revision, before + 1)
        await store.navigateScreenReference(second, pane: .quaternary)
        XCTAssertEqual(screen.references[.quaternary]?.reference.messages.map(\.text), ["Transcript de B"])
        XCTAssertEqual(screen.focusedPane, .quaternary)
        XCTAssertEqual(store.draft, "Borrador A")
        XCTAssertEqual(store.selected?.scope, first)
        screen.showReference(reference(first), split: .down)
        screen.focus(.tertiary)
        let revision = screen.revision
        store.sessions = store.sessions.filter { $0.scope != second }
        XCTAssertEqual(screen.openPanes, [.secondary])
        XCTAssertEqual(screen.focusedPane, .primary)
        XCTAssertEqual(screen.revision, revision + 1)
    }

    func testObservedFocusInvalidatesPendingNavigationWithoutSendingFocusBack() async throws {
        let (store, inspector) = try navigationFixture()
        defer { withExtendedLifetime(inspector) {} }
        let screen = store.screen
        screen.showReference(reference(second), split: .down, pane: .secondary)
        screen.showReference(reference(first), split: .right, pane: .tertiary)
        screen.showReference(reference(first), split: .down, pane: .quaternary)
        let original = screen.references
        let revision = screen.revision
        let focusRequest = screen.focusRequest
        let operation = try request("navigate", screen, [
            "pane": .string("quaternary"), "target_session_id": .string(second.sessionID),
            "target_temporary": .bool(second.temporary)
        ])
        do {
            _ = try await screen.execute(operation, source: first, authorize: {}, read: { scope in
                // The same observer receives keyboard changes and echoes of programmatic focus.
                screen.observeFocus(.quaternary)
                XCTAssertEqual(screen.revision, revision)
                screen.observeFocus(.secondary)
                screen.observeFocus(.secondary)
                return self.reference(scope)
            }, navigate: { _, _ in XCTFail("El foco no debe navegar en el panel principal.") })
            XCTFail("La navegación revisada antes del cambio de foco debe caducar.")
        } catch let issue as ScreenIssue { XCTAssertEqual(issue, .contextChanged) }
        let status = try await invoke("status", screen: screen)
        XCTAssertEqual(status["screen"]["view_id"].string, operation.viewID)
        XCTAssertEqual(status["screen"]["revision"].integer, revision + 1)
        XCTAssertEqual(status["screen"]["focused_pane"].string, "secondary")
        XCTAssertEqual(screen.focusRequest, focusRequest)
        XCTAssertEqual(screen.references, original)
        XCTAssertEqual(store.selected?.scope, first)
        XCTAssertEqual(store.mcp.context, first)
        XCTAssertEqual(store.draft, "Borrador A")

        screen.close(.secondary)
        screen.observeFocus(.secondary)
        XCTAssertEqual(screen.focusedPane, .primary)
        XCTAssertEqual(screen.focusRequest, focusRequest + 1)
        XCTAssertEqual(screen.revision, revision + 2)
    }

    func testReadOfClosedAndReopenedSlotCannotReplaceNewerTranscript() async throws {
        let screen = ScreenPresentation(), inspector = InspectorPresentation()
        _ = screen.attach(inspector: inspector, primary: first)
        screen.showReference(reference(first), split: .right, pane: .quaternary)
        let operation = try request("navigate", screen, [
            "pane": .string("quaternary"), "target_session_id": .string(second.sessionID),
            "target_temporary": .bool(true)
        ])
        do {
            _ = try await screen.execute(operation, source: first, authorize: {}, read: { scope in
                screen.close(.quaternary)
                screen.showReference(self.reference(self.first), split: .down, pane: .quaternary)
                return self.reference(scope)
            }, navigate: { _, _ in XCTFail("Navegación principal inesperada.") })
            XCTFail("Se perdió la revisión de este panel.")
        } catch let issue as ScreenIssue { XCTAssertEqual(issue, .contextChanged) }
        XCTAssertEqual(screen.references[.quaternary]?.reference.scope, first)
        XCTAssertEqual(screen.references[.quaternary]?.split, .down)
        XCTAssertEqual(screen.revision, 4)
        XCTAssertFalse(inspector.isPresented)
    }

    func testFourPanelLayoutKeepsReadingSpaceOnNarrowAndWideWindows() {
        let right = ScreenDock(reference: reference(first), split: .right)
        let lower = ScreenDock(reference: reference(second), split: .down)
        let slots: [ScreenPane: ScreenDock] = [.secondary: lower, .tertiary: right, .quaternary: right]
        let wide = ScreenWorkspaceLayout(available: CGSize(width: 1024, height: 720), docks: slots)
        XCTAssertTrue(wide.overflow.isEmpty)
        XCTAssertEqual(wide.right, [.tertiary, .quaternary])
        XCTAssertEqual(wide.bottom, [.secondary])
        XCTAssertGreaterThanOrEqual(wide.size.height - wide.bottomHeight, 348)
        let compact = ScreenWorkspaceLayout(available: CGSize(width: 420, height: 380), docks: slots)
        XCTAssertTrue(compact.overflow.contains(.horizontal))
        XCTAssertTrue(compact.overflow.contains(.vertical))
        XCTAssertGreaterThanOrEqual(compact.size.width - compact.rightWidth - 1, 480)
        XCTAssertGreaterThanOrEqual(compact.bottomHeight, 176)
        let row = ScreenWorkspaceLayout(available: CGSize(width: 430, height: 650),
            docks: [.quaternary: lower, .secondary: lower, .tertiary: lower])
        XCTAssertEqual(row.bottom, [.secondary, .tertiary, .quaternary])
        XCTAssertGreaterThanOrEqual(row.size.width / 3, 248)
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
