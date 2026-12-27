import Foundation

/// Only the local Jarvis service interprets a contact code or communicates with
/// a peer. The desktop treats the code as opaque and pins both visible identities.
public struct ServiceContact: Equatable, Sendable {
    public let code: String
    public let fingerprint: String
    public let agentID: String
    public let sessionID: String

    public static func accepts(_ code: String) -> Bool {
        code.utf8.count <= 2048 &&
            code.range(of: #"^jarvis1\.[A-Za-z0-9_-]+\z"#, options: .regularExpression) != nil
    }

    init(_ value: RPCValue) throws {
        try MaintenanceValidation.keys(value, ["code", "fingerprint", "agent_id", "session_id"])
        guard let code = value["code"].string, Self.accepts(code),
              let agent = value["agent_id"].string, ManagementValidation.identifier(agent, agent: true)
        else { throw RPCFailure.invalidResponse }
        self.code = code
        agentID = agent
        fingerprint = try ProductCoordinationValidation.id(value["fingerprint"], client: true)
        sessionID = try ProductCoordinationValidation.id(value["session_id"])
        guard fingerprint == ManagementValidation.digest(code) else { throw RPCFailure.invalidResponse }
    }
}

public struct ServiceExchangeItem: Identifiable, Sendable {
    public enum State: String, Sendable { case pending, answered, expired, uncertain, sending }
    public let id: String
    public let runID: String
    public let incoming: Bool
    public let question: String
    public let answer: String?
    public let state: State
    public let remainingSeconds: Int
    public var canReply: Bool { incoming && state == .pending && remainingSeconds > 0 }

    init(_ value: RPCValue) throws {
        try MaintenanceValidation.keys(value, ["id", "run_id", "direction", "text", "reply", "status", "remaining_seconds"])
        id = try ProductCoordinationValidation.id(value["id"])
        runID = try ProductCoordinationValidation.id(value["run_id"])
        guard let direction = value["direction"].string, ["incoming", "outgoing"].contains(direction),
              let raw = value["status"].string, let state = State(rawValue: raw),
              let seconds = value["remaining_seconds"].integer, (0...300).contains(seconds),
              let text = value["text"].string, ServiceExchangeAction.accepts(text)
        else { throw RPCFailure.invalidResponse }
        self.state = state
        remainingSeconds = seconds
        incoming = direction == "incoming"
        question = ManagementValidation.visibleApprovalText(text, preservingLineBreaks: true)
        if let reply = value["reply"].string {
            guard state == .answered, ServiceExchangeAction.accepts(reply) else { throw RPCFailure.invalidResponse }
            answer = ManagementValidation.visibleApprovalText(reply, preservingLineBreaks: true)
        } else {
            guard value["reply"] == .null, state != .answered else { throw RPCFailure.invalidResponse }
            answer = nil
        }
    }
}

public struct ServiceExchangeStatus: Sendable {
    public let local: ServiceContact
    public let peer: ServiceContact?
    public let runID: String?
    public let items: [ServiceExchangeItem]
    let observedAt: Date

    init(_ value: RPCValue, context: ProductInteractionBinding, observedAt: Date = Date()) throws {
        try MaintenanceValidation.keys(value, ["local", "peer", "run_id", "items"])
        self.observedAt = observedAt
        local = try ServiceContact(value["local"])
        peer = value["peer"] == .null ? nil : try ServiceContact(value["peer"])
        runID = value["run_id"] == .null ? nil : try ProductCoordinationValidation.id(value["run_id"])
        items = try ManagementValidation.rows(value["items"], limit: 32, parse: ServiceExchangeItem.init)
        guard !context.scope.temporary, local.sessionID == context.scope.sessionID, local.agentID == context.agentID,
              local.fingerprint != peer?.fingerprint, peer != nil || items.isEmpty,
              Set(items.map(\.id)).count == items.count else { throw RPCFailure.invalidResponse }
    }

    /// A refresh can race the click. Recheck the question and never give it
    /// extra time because two polls rounded to the same remaining second.
    func replyDeadline(_ id: String, displayed: ServiceExchangeStatus) throws -> Date {
        guard local == displayed.local, peer == displayed.peer,
              let original = displayed.items.first(where: { $0.id == id }), original.canReply,
              let current = items.first(where: { $0.id == id }), current.canReply,
              current.runID == original.runID, current.question.utf8.elementsEqual(original.question.utf8)
        else { throw RPCFailure.configuration }
        return min(displayed.observedAt.addingTimeInterval(Double(original.remainingSeconds)),
                   observedAt.addingTimeInterval(Double(current.remainingSeconds)))
    }
}

public enum ServiceExchangeAction: Sendable {
    case pair(code: String)
    case ask(text: String, timeoutSeconds: Int)
    case reply(text: String, parentID: String)
    case revoke

    public static func accepts(_ text: String) -> Bool {
        ManagementValidation.text(text, limit: 4000)
            && !text.trimmingCharacters(in: .whitespacesAndNewlines).hasPrefix("/")
            && text.unicodeScalars.allSatisfy {
                $0 == "\n" || $0 == "\t" || $0.properties.generalCategory != .control
            }
    }

    func parameters(for status: ServiceExchangeStatus) throws -> [String: RPCValue] {
        var params: [String: RPCValue] = [
            "local_fingerprint": .string(status.local.fingerprint),
            "peer_fingerprint": status.peer.map { .string($0.fingerprint) } ?? .null
        ]
        switch self {
        case .pair(let code):
            guard status.peer == nil, ServiceContact.accepts(code), status.local.code != code
            else { throw RPCFailure.configuration }
            params["action"] = .string("pair")
            params["code"] = .string(code)
        case .ask(let text, let timeout):
            guard status.peer != nil, let run = status.runID, Self.accepts(text), (1...300).contains(timeout)
            else { throw RPCFailure.configuration }
            params["action"] = .string("ask")
            params["text"] = .string(text)
            params["run_id"] = .string(run)
            params["timeout_seconds"] = .number(Double(timeout))
        case .reply(let text, let id):
            guard status.peer != nil, Self.accepts(text), status.items.contains(where: { $0.id == id && $0.canReply })
            else { throw RPCFailure.configuration }
            params["action"] = .string("reply")
            params["text"] = .string(text)
            params["parent_id"] = .string(id)
        case .revoke:
            guard status.peer != nil else { throw RPCFailure.configuration }
            params["action"] = .string("revoke")
        }
        return params
    }
}

public struct ServiceExchangeReview: Identifiable, Sendable {
    public let id: String
    public let digest: String
    public let action: ServiceExchangeAction
    public let local: ServiceContact
    public let peer: ServiceContact
    public let runID: String?
    public let parent: ServiceExchangeItem?
    public let message: String?
    public let expires: Date

    init(_ value: RPCValue, action: ServiceExchangeAction, status: ServiceExchangeStatus, started: Date,
         displayed: ServiceExchangeStatus? = nil) throws {
        try MaintenanceValidation.keys(value, ["review_id", "review_digest", "action", "local", "peer",
                                               "run_id", "parent_id", "text", "timeout_seconds", "expires_in_seconds"])
        let expected = try action.parameters(for: status)
        id = try ProductCoordinationValidation.id(value["review_id"])
        digest = try ProductCoordinationValidation.id(value["review_digest"], client: true)
        self.action = action
        local = try ServiceContact(value["local"])
        let remote = try ServiceContact(value["peer"])
        peer = remote
        let parentID = expected["parent_id"]?.string
        parent = status.items.first { $0.id == parentID }
        runID = expected["run_id"]?.string ?? parent?.runID
        guard local == status.local, peer.fingerprint != local.fingerprint,
              status.peer.map({ remote == $0 }) ?? (expected["code"]?.string == remote.code),
              value["action"] == expected["action"], value["expires_in_seconds"].integer == 120,
              value["run_id"] == (runID.map(RPCValue.string) ?? .null),
              value["parent_id"] == (expected["parent_id"] ?? .null),
              value["timeout_seconds"] == (expected["timeout_seconds"] ?? .null)
        else { throw RPCFailure.invalidResponse }
        if let text = expected["text"]?.string {
            guard value["text"].string?.utf8.elementsEqual(text.utf8) == true else { throw RPCFailure.invalidResponse }
            message = ManagementValidation.visibleApprovalText(text, preservingLineBreaks: true)
        } else {
            guard value["text"] == .null else { throw RPCFailure.invalidResponse }
            message = nil
        }
        let reviewDeadline = started.addingTimeInterval(120)
        if let parent {
            // A reply may have less time left than its local approval sheet.
            // The service enforces both deadlines on its own monotonic clock.
            expires = min(reviewDeadline, try status.replyDeadline(parent.id, displayed: displayed ?? status))
        } else {
            expires = reviewDeadline
        }
    }

    func receipt(_ value: RPCValue, allow: Bool) throws -> String {
        try MaintenanceValidation.keys(value, ["operation_id", "status", "message_id"])
        guard value["operation_id"].string == id, let state = value["status"].string
        else { throw RPCFailure.invalidResponse }
        if !allow {
            guard state == "denied", value["message_id"] == .null else { throw RPCFailure.invalidResponse }
            return "Operación rechazada."
        }
        switch action {
        case .pair:
            guard state == "paired", value["message_id"] == .null else { throw RPCFailure.invalidResponse }
            return "Perfil autorizado aquí. Comprueba que el otro perfil también haya aprobado el enlace."
        case .revoke:
            guard state == "revoked", value["message_id"] == .null else { throw RPCFailure.invalidResponse }
            return "Enlace revocado en este perfil."
        case .ask, .reply:
            let messageID = try ProductCoordinationValidation.id(value["message_id"])
            guard messageID == (parent?.id ?? id) else { throw RPCFailure.invalidResponse }
            if state == "uncertain" {
                return "Entrega sin confirmar. Consulta al otro perfil antes de volver a enviar."
            }
            guard state == "sent" else { throw RPCFailure.invalidResponse }
            return parent == nil ? "Pregunta enviada." : "Respuesta enviada."
        }
    }
}
