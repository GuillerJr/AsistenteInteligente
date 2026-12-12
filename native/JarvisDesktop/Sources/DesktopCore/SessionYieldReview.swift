import Foundation

/// One reviewed handoff between two private, durable conversations.
public struct SessionYieldReview: Equatable, Sendable {
    public enum Mode: String, Equatable, Sendable {
        case inspect, yield, status, resume
        case yieldChild = "yield_child"

        public var title: String {
            switch self {
            case .inspect: "Consultar conversación para la cesión"
            case .yield: "Ceder el turno de esta conversación"
            case .yieldChild: "Continuar al terminar la tarea hija"
            case .status: "Consultar una cesión"
            case .resume: "Continuar el turno cedido"
            }
        }

        public var buttonTitle: String {
            switch self {
            case .inspect: "Consultar conversación"
            case .yield: "Ceder turno"
            case .yieldChild: "Autorizar una continuación"
            case .status: "Consultar cesión"
            case .resume: "Continuar turno"
            }
        }

        public var effect: String {
            switch self {
            case .inspect:
                "Codex podrá consultar la identidad de esta conversación para preparar una revisión."
            case .yield:
                "Jarvis cerrará este turno y guardará su contexto localmente. La conversación autorizada podrá continuarlo una vez con una nueva aprobación."
            case .yieldChild:
                "Jarvis cerrará este turno. Si la delegación termina bien dentro del plazo, Codex recibirá el contexto y hasta 2048 bytes del informe de esta tarea. Continuará aquí una sola vez, sin herramientas ni otra aprobación. Cancelar la delegación o cerrar el servicio anula la espera."
            case .status:
                "Esta conversación autorizada podrá consultar el estado de la cesión y recibir el resultado de su continuación."
            case .resume:
                "Jarvis abrirá un único turno sin herramientas en la conversación que cedió, con el contexto guardado y el texto de continuación."
            }
        }
    }

    public struct Reference: Equatable, Sendable {
        public let sourceRunID: String
        public let yieldID: String

        fileprivate init(_ value: RPCValue) throws {
            guard let runID = value["source_run_id"].string, ManagementValidation.identifier(runID),
                  let yieldID = value["yield_id"].string, ManagementValidation.identifier(yieldID)
            else { throw RPCFailure.invalidResponse }
            self.sourceRunID = runID
            self.yieldID = yieldID
        }
    }

    public static let toolName = "sessions_yield"
    public let mode: Mode
    public let endpoint: SessionSendReview.Destination
    public let reference: Reference?
    public let goalID: String?
    public let childRunID: String?
    public let text: String?
    public let seconds: Int?
    public var displayText: String? {
        text.map { ManagementValidation.visibleApprovalText($0, preservingLineBreaks: true) }
    }

    public init?(argumentsJSON: String, source: SessionScope) {
        guard !source.temporary, argumentsJSON.utf8.count <= 32_768,
              let value = try? JSONDecoder().decode(RPCValue.self, from: Data(argumentsJSON.utf8)),
              let review = try? Self(value, source: source) else { return nil }
        self = review
    }

    private init(_ value: RPCValue, source: SessionScope) throws {
        guard let rawMode = value["mode"].string, let mode = Mode(rawValue: rawMode),
              let object = value.object else { throw RPCFailure.invalidResponse }
        self.mode = mode
        let keys = Set(object.keys)
        goalID = value["goal_id"].string
        childRunID = value["child_run_id"].string
        switch mode {
        case .inspect:
            guard keys == ["mode", "session_id", "expected_title"] else { throw RPCFailure.invalidResponse }
            endpoint = try .init(value, source: source, binding: nil)
            reference = nil; text = nil; seconds = nil
        case .yield, .yieldChild:
            var required: Set<String> = ["mode", "controller", "checkpoint", "expires_in_seconds"]
            if mode == .yieldChild {
                required.formUnion(["goal_id", "child_run_id"])
                guard let goalID, let childRunID, ManagementValidation.identifier(goalID),
                      ManagementValidation.identifier(childRunID), goalID != childRunID
                else { throw RPCFailure.invalidResponse }
            }
            guard keys == required,
                  let checkpoint = value["checkpoint"].string, ManagementValidation.text(checkpoint, limit: 4000),
                  let expiry = value["expires_in_seconds"].integer, (30...1800).contains(expiry)
            else { throw RPCFailure.invalidResponse }
            endpoint = try .bound(value["controller"], source: source)
            reference = nil; text = checkpoint; seconds = expiry
        case .status:
            guard keys == ["mode", "source", "source_run_id", "yield_id"]
            else { throw RPCFailure.invalidResponse }
            endpoint = try .bound(value["source"], source: source)
            reference = try Reference(value); text = nil; seconds = nil
        case .resume:
            guard keys == ["mode", "source", "source_run_id", "yield_id", "message", "timeout_seconds"],
                  let message = value["message"].string, ManagementValidation.text(message, limit: 4000),
                  let timeout = value["timeout_seconds"].integer, (1...30).contains(timeout)
            else { throw RPCFailure.invalidResponse }
            endpoint = try .bound(value["source"], source: source)
            reference = try Reference(value); text = message; seconds = timeout
        }
    }
}
