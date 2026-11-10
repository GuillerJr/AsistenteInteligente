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

/// One incarnation of the workspace window. The companion contains a bounded
/// transcript preview and never becomes a source of input, approvals or runs.
@MainActor @Observable
final class ScreenPresentation {
    private(set) var sidebarVisible = true
    private(set) var split: ScreenSplit?
    private(set) var secondary: ScreenReference?
    private(set) var focusedPane: ScreenPane = .primary
    private(set) var focusRequest = 0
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
        split = nil
        secondary = nil
        focusedPane = .primary
    }

    func synchronizePrimary(_ scope: SessionScope?) {
        guard viewID != nil, primary != scope else { return }
        primary = scope
        if focusedPane == .secondary { requestFocus(.primary) }
        advance()
    }

    func retainReference(in sessions: [ChatSession]) {
        guard let secondary, !sessions.contains(where: { $0.scope == secondary.scope && !$0.archived }) else {
            return
        }
        closeSecondary()
    }

    func setSidebarVisible(_ visible: Bool) {
        guard viewID != nil, sidebarVisible != visible else { return }
        sidebarVisible = visible
        advance()
    }

    func observeFocus(_ pane: ScreenPane) {
        guard viewID != nil, focusedPane != pane, pane == .primary || secondary != nil else { return }
        focusedPane = pane
        advance()
    }

    func focus(_ pane: ScreenPane) {
        guard viewID != nil, pane == .primary || secondary != nil else { return }
        requestFocus(pane)
        advance()
    }

    func closeSecondary() {
        guard viewID != nil, secondary != nil else { return }
        secondary = nil
        split = nil
        if focusedPane == .secondary { requestFocus(.primary) }
        advance()
    }

    func showReference(_ reference: ScreenReference, split: ScreenSplit) {
        guard viewID != nil else { return }
        secondary = reference
        self.split = split
        requestFocus(.secondary)
        advance()
    }

    func execute(
        _ request: ScreenLayoutRequest,
        source: SessionScope,
        authorize: @escaping @MainActor () async throws -> Void,
        read: @MainActor (SessionScope) async throws -> ScreenReference,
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
            let scope = request.target ?? source
            let reference = try await read(scope)
            guard reference.scope == scope else { throw ScreenIssue.targetUnavailable }
            try await check()
            showReference(reference, split: request.action == .splitRight ? .right : .down)
        case .focus:
            guard let pane = request.pane, pane == .primary || secondary != nil else {
                throw ScreenIssue.panelUnavailable
            }
            focus(pane)
        case .closePane:
            guard request.pane == .secondary, secondary != nil else { throw ScreenIssue.panelUnavailable }
            closeSecondary()
        case .navigate:
            guard let scope = request.target else { throw ScreenIssue.invalidOperation }
            if request.pane == .primary {
                if scope == source { focus(.primary) }
                else { try await navigate(scope, check) }
            } else {
                guard request.pane == .secondary, let split else { throw ScreenIssue.panelUnavailable }
                let reference = try await read(scope)
                guard reference.scope == scope else { throw ScreenIssue.targetUnavailable }
                try await check()
                showReference(reference, split: split)
            }
        case .showSurface, .hideSurface:
            guard let surface = request.surface else { throw ScreenIssue.invalidOperation }
            try present(surface, visible: request.action == .showSurface)
        }
        let expectedPrimary = request.action == .navigate && request.pane == .primary ? request.target : source
        guard viewID == id, revision == reviewed + (request.action == .status ? 0 : 1),
              primary == expectedPrimary, let primary else {
            // A later native change can obscure a result after the effect.
            throw RPCFailure.invalidResponse
        }
        return .object([
            "schema": .string("jarvis.screen.v1"), "succeeded": .bool(true),
            "verified": .bool(true), "effect_status": .string("known"),
            "action": .string(request.action.rawValue),
            "screen": .object([
                "view_id": .string(id), "revision": .number(Double(revision)),
                "primary": .object(primary.params),
                "secondary": secondary.map { .object($0.scope.params) } ?? .null,
                "split": split.map { .string($0.rawValue) } ?? .null,
                "focused_pane": .string(focusedPane.rawValue),
                "sidebar_visible": .bool(sidebarVisible),
                "surface": presentedSurface.map { .string($0.rawValue) } ?? .null,
            ]),
        ])
    }

    private var presentedSurface: ScreenSurface? {
        guard let inspector, inspector.isPresented else { return nil }
        switch inspector.selection {
        case "processes": return .terminal
        case "screenBrowser": return .browser
        case "automation": return .desktop
        case "portals": return .portal
        default: return nil
        }
    }

    private func present(_ surface: ScreenSurface, visible: Bool) throws {
        if surface == .sidebar {
            sidebarVisible = visible
        } else {
            guard let inspector else { throw ScreenIssue.windowUnavailable }
            applyingInspector = true
            defer { applyingInspector = false }
            if visible {
                switch surface {
                case .terminal: inspector.selection = "processes"
                case .browser: inspector.selection = "screenBrowser"
                case .desktop: inspector.selection = "automation"
                case .portal: inspector.selection = "portals"
                case .sidebar: break
                }
                inspector.isPresented = true
            } else if presentedSurface == surface {
                inspector.isPresented = false
            }
        }
        advance()
    }

    private func requestFocus(_ pane: ScreenPane) {
        focusedPane = pane
        focusRequest &+= 1
    }

    private func advance() {
        if revision < ScreenLayoutRequest.maximumRevision { revision += 1 }
        else { viewID = Self.identifier(); revision = 1 }
    }

    private static func identifier() -> String {
        UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
    }
}
