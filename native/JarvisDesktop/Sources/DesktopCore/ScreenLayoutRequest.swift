import Foundation

public enum ScreenPane: String, Hashable, CaseIterable, Sendable {
    case primary, secondary, tertiary, quaternary

    public var label: String {
        switch self {
        case .primary: "Panel principal"
        case .secondary: "Panel secundario"
        case .tertiary: "Tercer panel"
        case .quaternary: "Cuarto panel"
        }
    }
}

public enum ScreenSurface: String, CaseIterable, Sendable {
    case sidebar, desktop, browser, dashboard, coordination, projects, context, clients, delegation
    case queue, tools, memory, mcp, agents, skills, plugins, schedules, terminal, portal, telegram

    public var inspectorKey: String? {
        switch self {
        case .sidebar: nil
        case .desktop: "automation"
        case .browser: "screenBrowser"
        case .dashboard: "product"
        case .context: "sessionCore"
        case .queue: "runInput"
        case .terminal: "processes"
        case .portal: "portals"
        default: rawValue
        }
    }

    public var label: String {
        switch self {
        case .sidebar: "Barra lateral"
        case .desktop: "Mac y navegador"
        case .browser: "Pestañas del navegador"
        case .dashboard: "Actividad y panel"
        case .coordination: "Conversaciones y colaboración"
        case .projects: "Proyectos y GitHub"
        case .context: "Contexto y ramas"
        case .clients: "Clientes locales"
        case .delegation: "Delegación y objetivos"
        case .queue: "Turno y cola"
        case .tools: "Herramientas"
        case .memory: "Memoria"
        case .mcp: "MCP"
        case .agents: "Agentes"
        case .skills: "Skills"
        case .plugins: "Plugins"
        case .schedules: "Programador"
        case .terminal: "Procesos"
        case .portal: "Portales"
        case .telegram: "Telegram"
        }
    }
}

public enum ScreenPlacement: String, CaseIterable, Sendable {
    case right, down, expanded

    public var label: String {
        switch self {
        case .right: "A la derecha"
        case .down: "Abajo"
        case .expanded: "Ampliado"
        }
    }
}

/// The same finite command is decoded for owner review and native execution.
public struct ScreenLayoutRequest: Equatable, Sendable {
    public enum Action: String, Equatable, Sendable {
        case status, focus, navigate
        case splitRight = "split_right"
        case splitDown = "split_down"
        case dockRight = "dock_right"
        case dockDown = "dock_down"
        case closePane = "close_pane"
        case showSurface = "show_surface"
        case hideSurface = "hide_surface"
    }

    public static let toolName = "screen"
    public static let maximumRevision = 9_007_199_254_740_991
    public let action: Action
    public let viewID: String?
    public let expectedRevision: Int?
    public let pane: ScreenPane?
    public let target: SessionScope?
    public let surface: ScreenSurface?
    public let placement: ScreenPlacement?
    public let portalID: String?

    public var displacesMCP: Bool {
        (action == .hideSurface && surface == .mcp)
            || (action == .showSurface && surface != .sidebar && surface != .mcp)
    }

    public init?(argumentsJSON: String) {
        guard argumentsJSON.utf8.count <= 4096,
              let value = try? JSONDecoder().decode(RPCValue.self, from: Data(argumentsJSON.utf8)),
              let request = try? Self(value) else { return nil }
        self = request
    }

    public init(_ value: RPCValue) throws {
        guard let values = value.object, let raw = value["action"].string,
              let action = Action(rawValue: raw) else { throw RPCFailure.invalidResponse }
        self.action = action
        let fields = Set(values.keys)
        if action == .status {
            guard fields == ["action"] else { throw RPCFailure.invalidResponse }
            viewID = nil
            expectedRevision = nil
            pane = nil
            target = nil
            surface = nil
            placement = nil
            portalID = nil
            return
        }
        let base = Set(["action", "view_id", "expected_revision"])
        guard let viewID = value["view_id"].string, ManagementValidation.identifier(viewID),
              let revision = value["expected_revision"].integer,
              (1..<Self.maximumRevision).contains(revision) else { throw RPCFailure.invalidResponse }
        self.viewID = viewID
        expectedRevision = revision

        let targetKeys = Set(["target_session_id", "target_temporary"])
        let extra = fields.subtracting(base)
        let split = action == .splitRight || action == .splitDown
        let dock = action == .dockRight || action == .dockDown
        let needsPane = action == .focus || action == .closePane || action == .navigate
            || dock || (split && extra.contains("pane"))
        let needsSurface = action == .showSurface || action == .hideSurface
        let canTarget = split || action == .navigate
        var accepted = Set<String>()
        if needsPane { accepted.insert("pane") }
        if needsSurface { accepted.insert("surface") }
        if action == .showSurface, extra.contains("placement") {
            guard value["surface"].string != ScreenSurface.sidebar.rawValue,
                  let raw = value["placement"].string, let mode = ScreenPlacement(rawValue: raw)
            else { throw RPCFailure.invalidResponse }
            placement = mode
            accepted.insert("placement")
        } else { placement = nil }
        if extra.contains("portal_id") {
            guard action == .showSurface, value["surface"].string == ScreenSurface.portal.rawValue,
                  let id = value["portal_id"].string, ManagementValidation.identifier(id)
            else { throw RPCFailure.invalidResponse }
            portalID = id
            accepted.insert("portal_id")
        } else { portalID = nil }
        if canTarget && (action == .navigate || !extra.isDisjoint(with: targetKeys)) {
            accepted.formUnion(targetKeys)
        }
        guard extra == accepted else { throw RPCFailure.invalidResponse }

        if needsPane {
            guard let raw = value["pane"].string, let pane = ScreenPane(rawValue: raw),
                  pane != .primary || action == .navigate || action == .focus else {
                throw RPCFailure.invalidResponse
            }
            self.pane = pane
        } else { pane = split ? .secondary : nil }
        if needsSurface {
            guard let raw = value["surface"].string, let surface = ScreenSurface(rawValue: raw)
            else { throw RPCFailure.invalidResponse }
            self.surface = surface
        } else { surface = nil }
        if accepted.contains("target_session_id") {
            guard let id = value["target_session_id"].string, ManagementValidation.identifier(id),
                  let temporary = value["target_temporary"].bool else { throw RPCFailure.invalidResponse }
            target = SessionScope(sessionID: id, temporary: temporary)
        } else { target = nil }
    }
}
