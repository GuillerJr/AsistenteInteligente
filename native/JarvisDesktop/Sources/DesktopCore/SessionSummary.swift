import Foundation

public struct SessionSummaryPlan: Equatable, Sendable {
    public let scope: SessionScope
    public let revision: Int
    public let operationID: String
    public let budget: Int
    public let keepRecent: Int
    public let decisions: [String]
    public let sourceDigest: String
    public let sourceCount: Int
    public let omittedCount: Int
    public let sourceBytes: Int

    init(_ value: RPCValue, scope: SessionScope, revision: Int, operationID: String,
         budget: Int, keepRecent: Int, decisions: [String]) throws {
        guard value.object?.count == 10, value["session_id"].string == scope.sessionID,
              value["temporary"].bool == scope.temporary, value["operation_id"].string == operationID,
              value["expected_revision"].integer == revision, value["budget_bytes"].integer == budget,
              value["keep_recent"].integer == keepRecent,
              let digest = value["source_sha256"].string, ManagementValidation.hash(digest),
              let count = value["source_count"].integer, (1...80).contains(count),
              let omitted = value["omitted_count"].integer, omitted >= 0, omitted <= revision - count,
              let bytes = value["source_bytes"].integer, (1...24000).contains(bytes)
        else { throw RPCFailure.invalidResponse }
        self.scope = scope
        self.revision = revision
        self.operationID = operationID
        self.budget = budget
        self.keepRecent = keepRecent
        self.decisions = decisions
        sourceDigest = digest
        sourceCount = count
        omittedCount = omitted
        sourceBytes = bytes
    }

    var statusParams: [String: RPCValue] {
        var params = scope.params
        params["operation_id"] = .string(operationID)
        return params
    }

    public func reviewDetail(title: String) -> String {
        """
        «\(ManagementValidation.visibleApprovalText(title))» · Revisión \(revision)

        Jarvis enviará a un hilo temporal de Codex con ChatGPT solo el texto y el rol de mensajes completos que la compactación local dejaría fuera del contexto.

        Mensajes que se enviarán · \(sourceCount) (\(sourceBytes) bytes)
        Mensajes excluidos también de la síntesis · \(omittedCount)

        Codex generará una propuesta sin usar herramientas. Podrás revisarla antes de cambiar el contexto. Cancelar después del envío no retira los datos ya enviados.

        Huella de la selección (SHA-256)
        \(sourceDigest)
        """
    }
}

public struct SessionSummaryResult: Equatable, Sendable {
    public let plan: SessionSummaryPlan
    public let preview: SessionCompactPreview
    public let summary: String
    public let summaryDigest: String

    init(_ value: RPCValue, plan: SessionSummaryPlan) throws {
        guard value.object?.count == 8, value["source_sha256"].string == plan.sourceDigest,
              let text = value["summary"].string, ManagementValidation.text(text, limit: 3072),
              let digest = value["summary_sha256"].string, ManagementValidation.digest(text) == digest
        else { throw RPCFailure.invalidResponse }
        self.plan = plan
        preview = try SessionCompactPreview(value["preview"], scope: plan.scope, revision: plan.revision,
            operationID: plan.operationID, budget: plan.budget, keepRecent: plan.keepRecent, decisions: plan.decisions)
        summary = text
        summaryDigest = digest
    }

    public var visibleSummary: String {
        ManagementValidation.visibleApprovalText(summary, preservingLineBreaks: true)
    }

    public func reviewDetail(title: String) -> String {
        """
        \(preview.reviewDetail(title: title))

        Huella de la síntesis (SHA-256)
        \(summaryDigest)

        Propuesta de Codex sin verificar
        \(visibleSummary)
        """
    }
}

public enum SessionSummaryStatus: Equatable, Sendable {
    case running, ready(SessionSummaryResult), failed(String), cancelled, expired

    init(_ value: RPCValue, plan: SessionSummaryPlan) throws {
        guard value["session_id"].string == plan.scope.sessionID,
              value["temporary"].bool == plan.scope.temporary,
              value["operation_id"].string == plan.operationID else { throw RPCFailure.invalidResponse }
        switch (value["status"].string, value.object?.count) {
        case ("running", 4): self = .running
        case ("ready", 8): self = .ready(try SessionSummaryResult(value, plan: plan))
        case ("failed", 5):
            guard let code = value["error"].string, (1...128).contains(code.utf8.count),
                  code.utf8.allSatisfy({ (97...122).contains($0) || (48...57).contains($0) || $0 == 95 })
            else { throw RPCFailure.invalidResponse }
            self = .failed(code)
        case ("cancelled", 4): self = .cancelled
        case ("expired", 4): self = .expired
        default: throw RPCFailure.invalidResponse
        }
    }
}

enum SessionSummaryFailure: Error {
    case failed(String), expired, cancelled

    static func message(for code: String) -> String {
        switch code {
        case "context_summary_timeout": return "Codex no respondió a tiempo. El contexto se conserva."
        case "context_summary_revoked", "context_summary_source_changed":
            return "Cambió el chat o su acceso. Jarvis descartó la propuesta."
        case "context_essentials_exceed_budget":
            return "La síntesis y los datos imprescindibles no caben juntos. Aumenta el límite o usa la compactación local."
        case "coordination_budget_exceeded":
            return "Se agotó el presupuesto del chat. El contexto se conserva."
        case "invalid_context_summary", "context_summary_tool_denied":
            return "La propuesta no superó la revisión automática. Puedes usar la compactación local."
        default: return "Codex no pudo preparar la síntesis. El contexto se conserva."
        }
    }
}
