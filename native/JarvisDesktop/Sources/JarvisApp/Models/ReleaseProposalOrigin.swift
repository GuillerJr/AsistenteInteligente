import DesktopCore
import Foundation

/// A receipt can point to a proposal. Only a fresh, signed status read can
/// supply the ticket required to review it.
struct ReleaseProposalOrigin: Equatable {
    let sessionID: String
    let runID: String
    let requestID: String
    let action: GatewayActionReview

    init?(run: ConversationRun, scope: SessionScope) {
        guard !scope.temporary, run.status == "completed", run.outcome == "known", run.errorCode == nil else { return nil }
        let proposals = run.receipts.compactMap { receipt -> (String, GatewayActionReview)? in
            guard receipt.toolName == "gateway", receipt.succeeded, receipt.verified, !receipt.unknown,
                  !receipt.outputTruncated, receipt.error == nil,
                  let value = try? JSONDecoder().decode(RPCValue.self, from: Data(receipt.output.utf8)),
                  value.object?.count == 6, value["proposed"] == .bool(true), value["applied"] == .bool(false),
                  value["owner_review_required"] == .bool(true), value["expires_in_seconds"] == .number(300),
                  let id = value["request_id"].string, ManagementValidation.identifier(id),
                  let raw = value["action"].string, let action = GatewayActionReview(rawValue: raw),
                  action.isReleaseProposal else { return nil }
            return (id, action)
        }
        guard proposals.count == 1, let proposal = proposals.first else { return nil }
        sessionID = scope.sessionID
        runID = run.id
        requestID = proposal.0
        action = proposal.1
    }

    func matches(_ ticket: RecoveryReleaseProposal) -> Bool {
        sessionID == ticket.sessionID && runID == ticket.runID
            && requestID == ticket.requestID && action.rawValue == ticket.action
    }
}
