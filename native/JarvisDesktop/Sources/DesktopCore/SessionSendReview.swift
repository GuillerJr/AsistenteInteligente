import Foundation

/// The destination and exact input reviewed for one intersession operation.
public struct SessionSendReview: Equatable, Sendable {
    public enum Mode: String, Equatable, Sendable {
        case inspect, status, followup, steer, resume

        public var title: String {
            switch self {
            case .inspect: "Consultar conversación de destino"
            case .status: "Consultar resultado de un envío"
            case .followup: "Iniciar turno en otra conversación"
            case .steer: "Guiar turno en otra conversación"
            case .resume: "Reanudar conversación desde un envío"
            }
        }

        public var buttonTitle: String {
            switch self {
            case .inspect: "Consultar destino"
            case .status: "Consultar envío"
            case .followup: "Iniciar turno"
            case .steer: "Enviar indicación"
            case .resume: "Reanudar conversación"
            }
        }

        public var effect: String {
            switch self {
            case .inspect:
                "Codex podrá consultar la identidad del destino y el estado de su turno."
            case .status:
                "Codex podrá recibir el resultado del envío vinculado a la conversación de origen."
            case .followup:
                "Jarvis iniciará un turno sin herramientas en el destino y vinculará su resultado a este envío."
            case .steer:
                "Jarvis enviará la indicación al turno activo. El acuse de la indicación y el resultado del turno se mostrarán por separado."
            case .resume:
                "Jarvis iniciará un turno sin herramientas a partir del resultado confirmado del envío anterior."
            }
        }
    }

    public struct Destination: Equatable, Sendable {
        public struct Binding: Equatable, Sendable {
            public let workspaceID: String
            public let revision: Int
            public let generation: Int
            public let agentRevision: Int

            fileprivate init(_ value: RPCValue) throws {
                guard let workspaceID = value["workspace_id"].string,
                      ManagementValidation.identifier(workspaceID),
                      let revision = value["expected_revision"].integer, revision > 0,
                      let generation = value["security_generation"].integer, generation >= 0,
                      let agentRevision = value["agent_revision"].integer, agentRevision > 0
                else { throw RPCFailure.invalidResponse }
                self.workspaceID = workspaceID
                self.revision = revision
                self.generation = generation
                self.agentRevision = agentRevision
            }
        }

        public let id: String
        public let title: String
        public let binding: Binding?
        public var displayTitle: String { ManagementValidation.visibleApprovalText(title) }

        init(_ value: RPCValue, source: SessionScope, binding: Binding?) throws {
            guard let id = value["session_id"].string, ManagementValidation.identifier(id),
                  id != source.sessionID, let title = value["expected_title"].string,
                  ManagementValidation.text(title, limit: 512)
            else { throw RPCFailure.invalidResponse }
            self.id = id
            self.title = title
            self.binding = binding
        }

        static func bound(_ value: RPCValue, source: SessionScope) throws -> Self {
            guard let fields = value.object,
                  Set(fields.keys) == ["session_id", "expected_title", "expected_revision",
                                       "workspace_id", "security_generation", "agent_revision"]
            else { throw RPCFailure.invalidResponse }
            return try Self(value, source: source, binding: Binding(value))
        }
    }

    public struct Link: Equatable, Sendable {
        public let sourceRunID: String
        public let sendID: String

        fileprivate init(_ value: RPCValue) throws {
            guard let sourceRunID = value["source_run_id"].string, let sendID = value["send_id"].string,
                  ManagementValidation.identifier(sourceRunID), ManagementValidation.identifier(sendID)
            else { throw RPCFailure.invalidResponse }
            self.sourceRunID = sourceRunID
            self.sendID = sendID
        }
    }

    public static let toolName = "sessions_send"
    public let mode: Mode
    public let destination: Destination?
    public let link: Link?
    public let expectedRunID: String?
    public let message: String?
    public let timeoutSeconds: Int?
    public var displayMessage: String? {
        message.map { ManagementValidation.visibleApprovalText($0, preservingLineBreaks: true) }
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
        switch mode {
        case .inspect:
            guard keys == ["mode", "session_id", "expected_title"] else { throw RPCFailure.invalidResponse }
            destination = try Destination(value, source: source, binding: nil)
            link = nil
            expectedRunID = nil
            message = nil
            timeoutSeconds = nil
        case .status:
            guard keys == ["mode", "source_run_id", "send_id"] else { throw RPCFailure.invalidResponse }
            destination = nil
            link = try Link(value)
            expectedRunID = nil
            message = nil
            timeoutSeconds = nil
        case .followup, .steer, .resume:
            var expectedKeys: Set<String> = ["mode", "target", "message", "timeout_seconds"]
            if mode == .steer { expectedKeys.insert("expected_run_id") }
            if mode == .resume { expectedKeys.formUnion(["source_run_id", "send_id"]) }
            let target = value["target"]
            guard keys == expectedKeys,
                  let message = value["message"].string, ManagementValidation.text(message, limit: 4000),
                  let seconds = value["timeout_seconds"].integer, (1...30).contains(seconds)
            else { throw RPCFailure.invalidResponse }
            destination = try Destination.bound(target, source: source)
            link = mode == .resume ? try Link(value) : nil
            self.message = message
            timeoutSeconds = seconds
            if mode == .steer {
                guard let runID = value["expected_run_id"].string, ManagementValidation.identifier(runID)
                else { throw RPCFailure.invalidResponse }
                expectedRunID = runID
            } else {
                expectedRunID = nil
            }
        }
    }
}
