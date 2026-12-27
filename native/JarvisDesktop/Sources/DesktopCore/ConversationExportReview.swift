import Foundation

/// Only the signed service reads the transcript and writes the file. A decision
/// carries the review identity, never a replacement filename or a transcript.
public struct ConversationExportReview: Equatable, Sendable {
    public enum Outcome: String, Sendable { case exported, denied, uncertain }

    public let scope: SessionScope
    public let id: String
    private let digest: String
    public let title: String
    public let filename: String
    public let workspace: String
    public let revision: Int
    public let messageCount: Int
    public let attachmentCount: Int
    public let bytes: Int
    public let sha256: String
    public static let lifetime = 120

    public static func validFilename(_ name: String) -> Bool {
        guard (4...180).contains(name.utf8.count) else { return false }
        let lower = name.lowercased()
        guard lower.hasSuffix(".md"), !name.hasPrefix("."), !["agents.md", "claude.md", "skill.md"].contains(lower),
              name == name.trimmingCharacters(in: .whitespacesAndNewlines),
              name.rangeOfCharacter(from: CharacterSet(charactersIn: "/\\:")) == nil else { return false }
        return name.unicodeScalars.allSatisfy { scalar in
            switch scalar.properties.generalCategory {
            case .control, .format, .privateUse, .unassigned, .lineSeparator, .paragraphSeparator: return false
            case .spaceSeparator: return scalar == " "
            default: return true
            }
        }
    }

    public init(_ value: RPCValue, session: SessionScope, title: String, filename: String) throws {
        try MaintenanceValidation.keys(value, ["session_id", "temporary", "title", "title_sha256", "review_id", "review_digest",
            "filename", "workspace", "revision", "message_count", "attachment_count", "bytes", "sha256",
            "expires_in_seconds"])
        guard !session.temporary, ManagementValidation.identifier(session.sessionID),
              value["session_id"].string == session.sessionID, value["temporary"].bool == false,
              value["title_sha256"].string == ManagementValidation.digest(title),
              let exportedTitle = value["title"].string, ManagementValidation.text(exportedTitle, limit: 2048),
              Self.validFilename(filename), value["filename"].string?.utf8.elementsEqual(filename.utf8) == true,
              let workspace = value["workspace"].string, MaintenanceValidation.path(workspace),
              workspace == ManagementValidation.visibleApprovalText(workspace),
              let id = value["review_id"].string, ManagementValidation.identifier(id),
              let digest = value["review_digest"].string, ManagementValidation.hash(digest),
              let hash = value["sha256"].string, ManagementValidation.hash(hash),
              value["expires_in_seconds"].integer == Self.lifetime
        else { throw RPCFailure.invalidResponse }
        self.scope = session
        self.id = id
        self.digest = digest
        self.title = ManagementValidation.visibleApprovalText(exportedTitle)
        self.filename = filename
        self.workspace = workspace
        self.sha256 = hash
        revision = try MaintenanceValidation.integer(value["revision"])
        messageCount = try MaintenanceValidation.integer(value["message_count"])
        attachmentCount = try MaintenanceValidation.integer(value["attachment_count"])
        bytes = try MaintenanceValidation.integer(value["bytes"], max: 8 * 1024 * 1024)
        guard messageCount > 0, bytes > 0 else { throw RPCFailure.invalidResponse }
    }

    public func decision(allow: Bool) -> [String: RPCValue] {
        var params = scope.params
        params["review_id"] = .string(id)
        params["review_digest"] = .string(digest)
        params["allow"] = .bool(allow)
        return params
    }

    public func outcome(_ value: RPCValue, allow: Bool) throws -> Outcome {
        try MaintenanceValidation.keys(value, ["status", "operation_id", "filename", "workspace", "sha256",
            "bytes", "message_count", "attachment_count"])
        guard let raw = value["status"].string, let result = Outcome(rawValue: raw),
              (allow ? result != .denied : result == .denied),
              value["operation_id"].string == id,
              value["filename"].string?.utf8.elementsEqual(filename.utf8) == true,
              value["workspace"].string?.utf8.elementsEqual(workspace.utf8) == true,
              value["sha256"].string == sha256, value["bytes"].integer == bytes,
              value["message_count"].integer == messageCount, value["attachment_count"].integer == attachmentCount
        else { throw RPCFailure.invalidResponse }
        return result
    }
}
