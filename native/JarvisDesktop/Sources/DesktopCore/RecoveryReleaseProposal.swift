import Foundation

/// A proposal is a reference to a finished, owner-approved chat operation.
/// Only the separate maintenance review can bind a package and recovery copy.
public struct RecoveryReleaseProposal: Equatable, Sendable {
    public let requestID: String
    public let sessionID: String
    public let runID: String
    public let scope: MaintenanceScope
    public let action: String
    public var isRollback: Bool { action == "rollback_local" }
    var reviewKind: String { isRollback ? "release.rollback.review" : "release.review" }
    var effectKind: String { isRollback ? "release.rollback.apply" : "release.update.apply" }

    init(_ value: RPCValue) throws {
        try MaintenanceValidation.keys(value, [
            "request_id", "session_id", "run_id", "profile_id", "generation", "action"
        ])
        let scope = try MaintenanceScope(value)
        guard ManagementValidation.identifier(scope.profileID),
              let requestID = value["request_id"].string, ManagementValidation.identifier(requestID),
              let sessionID = value["session_id"].string, ManagementValidation.identifier(sessionID),
              let runID = value["run_id"].string, ManagementValidation.identifier(runID),
              let action = value["action"].string, ["update_local", "rollback_local"].contains(action)
        else { throw RPCFailure.invalidResponse }
        self.scope = scope
        self.requestID = requestID
        self.sessionID = sessionID
        self.runID = runID
        self.action = action
    }

    var parameters: [String: RPCValue] {
        ["request_id": .string(requestID), "session_id": .string(sessionID), "run_id": .string(runID),
         "profile_id": .string(scope.profileID), "generation": .number(Double(scope.generation)),
         "action": .string(action)]
    }

    func validate(_ review: RecoveryExtensionReview, artifact: String?, installation: String,
                  verification: MaintenanceVerification) throws {
        guard review.scope == scope, review.kind == effectKind, let release = review.release,
              release.proposal == self, release.installRoot.utf8.elementsEqual(installation.utf8),
              release.backupSHA == verification.manifestHash,
              try MaintenanceFileIdentity(review.metadata["recovery_copy"]["root_identity"]) == verification.rootIdentity,
              review.metadata["recovery_copy"]["artifact_id"] == .string(verification.artifactID)
        else { throw RPCFailure.invalidResponse }
        if isRollback {
            let retained = installation + "/releases/" + release.versionKey
            guard artifact == nil, release.artifactPath.utf8.elementsEqual(retained.utf8)
            else { throw RPCFailure.invalidResponse }
        } else {
            guard let artifact, release.artifactPath.utf8.elementsEqual(artifact.utf8)
            else { throw RPCFailure.invalidResponse }
        }
    }
}
