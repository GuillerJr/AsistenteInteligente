import AppKit
import DesktopCore
import Foundation
import Observation

enum ScreenSplit: String, Equatable { case right, down }

struct ScreenReference: Equatable {
    let scope: SessionScope
    let title: String
    let messages: [ChatMessage]
    let truncated: Bool
}

struct ScreenDock: Equatable {
    let reference: ScreenReference
    let split: ScreenSplit
}

enum ScreenIssue: String, Error {
    case contextChanged = "screen_context_changed"
    case windowUnavailable = "screen_window_unavailable"
    case targetUnavailable = "screen_target_unavailable"
    case panelUnavailable = "screen_panel_unavailable"
    case layoutBusy = "screen_layout_busy"
    case invalidOperation = "screen_operation_invalid"

    var receipt: RPCValue {
        .object(["schema": .string("jarvis.screen.v1"), "succeeded": .bool(false),
                 "verified": .bool(false), "effect_status": .string("known"),
                 "error": .string(rawValue)])
    }
}

/// The primary chat is the only source of input, approvals and runs. Read-only
/// slots keep their identities even when an earlier slot closes or changes dock.
@MainActor @Observable
final class ScreenPresentation {
    private(set) var sidebarVisible = true
    private(set) var references: [ScreenPane: ScreenDock] = [:]
    var secondary: ScreenReference? { references[.secondary]?.reference }
    var split: ScreenSplit? { references[.secondary]?.split }
    var openPanes: [ScreenPane] { ScreenPane.allCases.filter { references[$0] != nil } }
    var nextPane: ScreenPane? {
        ScreenPane.allCases.first { $0 != .primary && references[$0] == nil }
    }
    private(set) var focusedPane: ScreenPane = .primary
    private(set) var focusRequest = 0
    private(set) var selectedPortal: PortalDescriptor?
    private(set) var portalFocusRequest = 0
    private(set) var viewID: String?
    private(set) var revision = 1
    private(set) var primary: SessionScope?
    @ObservationIgnored private var attachment: UUID?
    @ObservationIgnored private weak var inspector: InspectorPresentation?
    @ObservationIgnored private weak var window: NSWindow?
    @ObservationIgnored private var applyingInspector = false

    func attach(inspector: InspectorPresentation, primary: SessionScope?) -> UUID {
        let token = UUID()
        guard attachment == nil else { return token }
        attachment = token
        self.inspector = inspector
        self.primary = primary
        resetForConnection()
        inspector.onScreenChange = { [weak self] in
            guard let self, self.isAttached(token), !self.applyingInspector else { return }
            if self.presentedSurface != .portal { self.selectedPortal = nil }
            self.advance()
        }
        return token
    }

    func isAttached(_ token: UUID) -> Bool { attachment == token }

    var isCurrentWindow: Bool {
        guard let window else { return false }
        return NSApp.isActive && NSApp.keyWindow === window && window.isKeyWindow
            && window.isVisible && !window.isMiniaturized
    }

    func bindWindow(_ window: NSWindow?, to token: UUID) {
        guard isAttached(token) else { return }
        if let old = self.window, old !== window { resetForConnection() }
        self.window = window
    }

    func detach(_ token: UUID) {
        guard isAttached(token) else { return }
        inspector?.onScreenChange = nil
        inspector = nil
        window = nil
        attachment = nil
        primary = nil
        resetForConnection()
    }

    func resetForConnection() {
        viewID = attachment.map { _ in Self.identifier() }
        revision = 1
        references.removeAll()
        selectedPortal = nil
        focusedPane = .primary
    }

    func synchronizePrimary(_ scope: SessionScope?) {
        guard viewID != nil, primary != scope else { return }
        primary = scope
        selectedPortal = nil
        if focusedPane != .primary { requestFocus(.primary) }
        advance()
    }

    func clearPortalSelection(_ descriptor: PortalDescriptor) {
        guard selectedPortal == descriptor else { return }
        selectedPortal = nil
        advance()
    }

    func retainReference(in sessions: [ChatSession]) {
        let invalid: [ScreenPane] = references.compactMap { pane, dock in
            sessions.contains(where: { $0.scope == dock.reference.scope && !$0.archived }) ? nil : pane
        }
        let lostPortal = selectedPortal.map { descriptor in
            !sessions.contains { $0.scope == descriptor.scope && !$0.archived }
        } ?? false
        guard !invalid.isEmpty || lostPortal else { return }
        if lostPortal { selectedPortal = nil }
        for pane in invalid { references.removeValue(forKey: pane) }
        if invalid.contains(focusedPane) { requestFocus(.primary) }
        advance()
    }

    func setSidebarVisible(_ visible: Bool) {
        guard viewID != nil, sidebarVisible != visible else { return }
        sidebarVisible = visible
        advance()
    }

    func observeFocus(_ pane: ScreenPane) {
        guard viewID != nil, focusedPane != pane, pane == .primary || references[pane] != nil else { return }
        focusedPane = pane
        advance()
    }

    func focus(_ pane: ScreenPane) {
        guard viewID != nil, pane == .primary || references[pane] != nil else { return }
        requestFocus(pane)
        advance()
    }

    func close(_ pane: ScreenPane) {
        guard viewID != nil, references.removeValue(forKey: pane) != nil else { return }
        if focusedPane == pane { requestFocus(.primary) }
        advance()
    }

    func dock(_ pane: ScreenPane, split: ScreenSplit) {
        guard let current = references[pane] else { return }
        showReference(current.reference, split: split, pane: pane)
    }

    func showReference(_ reference: ScreenReference, split: ScreenSplit, pane: ScreenPane = .secondary) {
        guard viewID != nil, pane != .primary else { return }
        references[pane] = ScreenDock(reference: reference, split: split)
        requestFocus(pane)
        advance()
    }

    func execute(
        _ request: ScreenLayoutRequest,
        source: SessionScope,
        authorize: @escaping @MainActor () async throws -> Void,
        read: @MainActor (SessionScope) async throws -> ScreenReference,
        listPortals: @MainActor (SessionScope) async throws -> [PortalDescriptor] = { _ in
            throw ScreenIssue.targetUnavailable
        },
        navigate: @MainActor (SessionScope, @escaping @MainActor () async throws -> Void) async throws -> Void
    ) async throws -> RPCValue {
        guard let id = viewID, inspector != nil else { throw ScreenIssue.windowUnavailable }
        guard primary == source,
              request.action == .status || (request.viewID == id && request.expectedRevision == revision) else {
            throw ScreenIssue.contextChanged
        }
        let reviewed = revision
        @MainActor func check() async throws {
            try Task.checkCancellation()
            try await authorize()
            try Task.checkCancellation()
            guard viewID == id, primary == source, revision == reviewed else {
                throw ScreenIssue.contextChanged
            }
        }
        try await check()
        switch request.action {
        case .status:
            break
        case .splitRight, .splitDown:
            guard let pane = request.pane else { throw ScreenIssue.invalidOperation }
            let scope = request.target ?? source
            let reference = try await read(scope)
            guard reference.scope == scope else { throw ScreenIssue.targetUnavailable }
            try await check()
            showReference(reference, split: request.action == .splitRight ? .right : .down, pane: pane)
        case .dockRight, .dockDown:
            guard let pane = request.pane, references[pane] != nil else { throw ScreenIssue.panelUnavailable }
            dock(pane, split: request.action == .dockRight ? .right : .down)
        case .focus:
            guard let pane = request.pane, pane == .primary || references[pane] != nil else {
                throw ScreenIssue.panelUnavailable
            }
            focus(pane)
        case .closePane:
            guard let pane = request.pane, references[pane] != nil else { throw ScreenIssue.panelUnavailable }
            close(pane)
        case .navigate:
            guard let scope = request.target else { throw ScreenIssue.invalidOperation }
            if request.pane == .primary {
                if scope == source { focus(.primary) }
                else { try await navigate(scope, check) }
            } else {
                guard let pane = request.pane, let split = references[pane]?.split else {
                    throw ScreenIssue.panelUnavailable
                }
                let reference = try await read(scope)
                guard reference.scope == scope else { throw ScreenIssue.targetUnavailable }
                try await check()
                showReference(reference, split: split, pane: pane)
            }
        case .showSurface, .hideSurface:
            guard let surface = request.surface else { throw ScreenIssue.invalidOperation }
            var portal: PortalDescriptor?
            if let portalID = request.portalID {
                // Resolve the reviewed ID from this chat's live list, never from the inspector cache.
                let rows = try await listPortals(source)
                try await check()
                guard let row = rows.first(where: { $0.id == portalID && $0.scope == source }),
                      row.expiresAt > Date() else { throw ScreenIssue.targetUnavailable }
                portal = row
            }
            try present(surface, visible: request.action == .showSurface, placement: request.placement, portal: portal)
        }
        let expectedPrimary = request.action == .navigate && request.pane == .primary ? request.target : source
        guard viewID == id, revision == reviewed + (request.action == .status ? 0 : 1),
              primary == expectedPrimary, let primary else {
            // A later native change can obscure a result after the effect.
            throw RPCFailure.invalidResponse
        }
        var additional: [String: RPCValue] = [:]
        for (pane, dock) in references where pane != .secondary {
            additional[pane.rawValue] = .object(["scope": .object(dock.reference.scope.params),
                                                 "split": .string(dock.split.rawValue)])
        }
        let shown = presentedSurface
        let placement: ScreenPlacement? = shown == nil ? nil : inspector?.placement
        var layout: [String: RPCValue] = [
            "view_id": .string(id), "revision": .number(Double(revision)),
            "primary": .object(primary.params),
            "secondary": secondary.map { .object($0.scope.params) } ?? .null,
            "split": split.map { .string($0.rawValue) } ?? .null,
            "additional_panes": .object(additional),
            "focused_pane": .string(focusedPane.rawValue),
            "sidebar_visible": .bool(sidebarVisible),
            "surface": shown.map { .string($0.rawValue) } ?? .null,
            "placement": placement.map { .string($0.rawValue) } ?? .null,
        ]
        if let portalID = request.portalID {
            guard shown == .portal, selectedPortal?.id == portalID, selectedPortal?.scope == primary else {
                throw RPCFailure.invalidResponse
            }
            layout["portal_id"] = .string(portalID)
        }
        return .object([
            "schema": .string(request.portalID == nil ? "jarvis.screen.v3" : "jarvis.screen.v4"),
            "succeeded": .bool(true),
            "verified": .bool(true), "effect_status": .string("known"),
            "action": .string(request.action.rawValue),
            "pane": request.pane.map { .string($0.rawValue) } ?? .null,
            "screen": .object(layout),
        ])
    }

    private var presentedSurface: ScreenSurface? {
        guard let inspector, inspector.isPresented else { return nil }
        return ScreenSurface.allCases.first { $0.inspectorKey == inspector.selection }
    }

    private func present(_ surface: ScreenSurface, visible: Bool, placement: ScreenPlacement?,
                         portal: PortalDescriptor?) throws {
        if surface == .sidebar {
            sidebarVisible = visible
        } else {
            guard let inspector else { throw ScreenIssue.windowUnavailable }
            applyingInspector = true
            defer { applyingInspector = false }
            if visible {
                guard let selection = surface.inspectorKey else { throw ScreenIssue.invalidOperation }
                inspector.selection = selection
                if let placement { inspector.placement = placement }
                inspector.isPresented = true
            } else {
                guard presentedSurface == surface else { throw ScreenIssue.panelUnavailable }
                inspector.isPresented = false
            }
            selectedPortal = portal
            if portal != nil { portalFocusRequest &+= 1 }
        }
        advance()
    }

    private func requestFocus(_ pane: ScreenPane) {
        focusedPane = pane
        focusRequest &+= 1
    }

    private func advance() {
        if revision < ScreenLayoutRequest.maximumRevision { revision += 1 }
        else { viewID = Self.identifier(); revision = 1; selectedPortal = nil }
    }

    private static func identifier() -> String {
        UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
    }
}
