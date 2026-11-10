import Foundation

public struct SubagentControlReview: Equatable, Sendable {
    public enum Action: String, Equatable, Sendable {
        case list, wait, steer, stop

        public var title: String {
            switch self {
            case .list: "Consultar subagentes"
            case .wait: "Esperar a una tarea delegada"
            case .steer: "Corregir el turno de un subagente"
            case .stop: "Cancelar una tarea delegada"
            }
        }

        public var buttonTitle: String {
            switch self {
            case .list: "Consultar estado"
            case .wait: "Esperar resultado"
            case .steer: "Enviar corrección"
            case .stop: "Solicitar cancelación"
            }
        }
    }

    public static let toolName = "subagents"
    public let action: Action
    public let goalID: String
    public let parentRunID: String
    public let childRunID: String?
    public let timeoutSeconds: Int?
    public let displayMessage: String?
    public var detail: String {
        switch action {
        case .list: "Codex recibirá el estado y los identificadores de las tareas directas de este objetivo."
        case .wait:
            if let timeoutSeconds, timeoutSeconds > 0 {
                "Jarvis esperará hasta \(timeoutSeconds) s. La tarea seguirá si vence el plazo."
            } else {
                "Jarvis consultará el estado actual de la tarea."
            }
        case .steer: "La corrección se enviará sólo al turno activo identificado en esta solicitud."
        case .stop: "Jarvis solicitará cancelar esta tarea y sus descendientes. El cierre se confirma por separado."
        }
    }

    public init?(argumentsJSON: String, source: SessionScope) {
        guard !source.temporary, argumentsJSON.utf8.count <= 65_536,
              let value = try? JSONDecoder().decode(RPCValue.self, from: Data(argumentsJSON.utf8)),
              let object = value.object,
              let rawAction = value["action"].string, let action = Action(rawValue: rawAction),
              let goal = value["goal_id"].string, ManagementValidation.identifier(goal),
              let parent = value["parent_run_id"].string, ManagementValidation.identifier(parent)
        else { return nil }
        let base: Set<String> = ["action", "goal_id", "parent_run_id"]
        let keys = Set(object.keys)
        self.action = action
        goalID = goal
        parentRunID = parent
        if action == .list {
            guard keys == base else { return nil }
            childRunID = nil
        } else {
            guard let child = value["child_run_id"].string,
                  ManagementValidation.identifier(child), child != parent else { return nil }
            childRunID = child
        }
        let childKeys = base.union(["child_run_id"])
        switch action {
        case .list, .stop:
            guard keys == (action == .list ? base : childKeys) else { return nil }
            timeoutSeconds = nil
            displayMessage = nil
        case .wait:
            guard keys == childKeys || keys == childKeys.union(["timeout_seconds"]) else { return nil }
            if keys.contains("timeout_seconds") {
                guard let timeout = value["timeout_seconds"].integer, (0...25).contains(timeout) else { return nil }
                timeoutSeconds = timeout
            } else {
                timeoutSeconds = 15
            }
            displayMessage = nil
        case .steer:
            guard keys == childKeys.union(["message", "expected_turn_sha256"]),
                  let hash = value["expected_turn_sha256"].string, ManagementValidation.hash(hash),
                  let message = value["message"].string, ManagementValidation.text(message, limit: 8000)
            else { return nil }
            timeoutSeconds = nil
            displayMessage = ManagementValidation.visibleApprovalText(message, preservingLineBreaks: true)
        }
    }
}
