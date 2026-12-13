import DesktopCore
import Foundation

/// The approval names the exact local source. Only the core can bind the
/// workspace or the composer's selected item to this turn and verify its bytes.
struct GitHubEvidenceReview {
    let destination: String
    let path: String
    let bytes: Int
    let digest: String
    let attachmentID: String?
    let mime: String

    var source: String { attachmentID == nil ? "Carpeta de trabajo" : "Adjunto de este turno" }
    static let scopeNotice = "Jarvis enviará el archivo a uploads.github.com con la cuenta indicada. "
        + "No se ha verificado quién podrá verlo. La PR quedará intacta. Enlazar el archivo requiere otra aprobación."

    private static let formats = [
        "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif",
        "webp": "image/webp", "mp4": "video/mp4", "mov": "video/quicktime", "webm": "video/webm",
    ]

    init?(_ fields: RPCValue) {
        guard let keys = fields.object?.keys, fields["action"].string == "upload_evidence",
              let owner = fields["owner"].string, Self.isLogin(owner),
              let repository = fields["repository"].string,
              repository.range(of: #"\A[A-Za-z0-9][A-Za-z0-9._-]{0,99}\z"#, options: .regularExpression) != nil,
              let repositoryID = fields["repository_id"].integer, repositoryID > 0,
              let number = fields["number"].integer, (1...2_147_483_647).contains(number),
              let login = fields["login"].string, Self.isLogin(login),
              let accountID = fields["account_id"].integer, accountID > 0,
              let connection = fields["connection_id"].string, ManagementValidation.identifier(connection),
              let head = fields["expected_head_sha"].string,
              head.range(of: #"\A[0-9a-f]{40}\z"#, options: .regularExpression) != nil,
              let revision = fields["expected_pr_revision"].string, ManagementValidation.hash(revision),
              let digest = fields["sha256"].string, ManagementValidation.hash(digest),
              let bytes = fields["byte_length"].integer, (1...10_000_000).contains(bytes),
              let path = fields["evidence_path"].string, Self.isRelativePath(path),
              let mime = Self.formats[(path as NSString).pathExtension.lowercased()] else { return nil }

        var allowed: Set<String> = [
            "action", "owner", "repository", "repository_id", "number", "login", "account_id",
            "connection_id", "expected_head_sha", "expected_pr_revision", "evidence_source",
            "evidence_path", "byte_length", "sha256",
        ]
        switch fields["evidence_source"].string {
        case "composer":
            guard !path.contains("/"), let id = fields["attachment_id"].string,
                  ManagementValidation.identifier(id) else { return nil }
            allowed.insert("attachment_id")
            attachmentID = id
        case "workspace":
            attachmentID = nil
        default:
            return nil
        }
        guard Set(keys) == allowed else { return nil }
        destination = "\(owner)/\(repository) · PR #\(number) · \(head.prefix(12))\n"
            + "Cuenta @\(login) · ID \(accountID) · Repositorio \(repositoryID)"
        self.path = path
        self.bytes = bytes
        self.digest = digest
        self.mime = mime
    }

    func matches(_ file: MediaAttachment) -> Bool {
        file.id == attachmentID && file.source == "composer" && !file.revoked
            && file.sourceURL == nil && file.ingressRunID == nil && file.sourceKind == nil
            && file.name.utf8.elementsEqual(path.utf8) && file.bytes == bytes && file.sha256 == digest
            && file.mime == mime && file.kind == (mime.hasPrefix("image/") ? "image" : "video")
    }

    private static func isLogin(_ value: String) -> Bool {
        value.range(of: #"\A[A-Za-z0-9][A-Za-z0-9-]{0,38}\z"#, options: .regularExpression) != nil
    }

    private static func isRelativePath(_ value: String) -> Bool {
        guard ManagementValidation.text(value, limit: 512), !value.hasPrefix("~"), !value.contains(":"),
              value.components(separatedBy: "/").allSatisfy({
                  MediaFilePolicy.safeName($0) && $0 == $0.trimmingCharacters(in: .whitespacesAndNewlines)
              }) else { return false }
        return !value.unicodeScalars.contains { scalar in
            switch scalar.properties.generalCategory {
            case .control, .format, .lineSeparator, .paragraphSeparator: true
            default: false
            }
        }
    }
}

extension ApprovalOperation {
    var githubReview: GitHubPublicationReview? {
        guard toolName == "github_publish",
              let review = GitHubPublicationReview(argumentsJSON: argumentsJSON),
              review.upload == nil || (requesterClientID != nil && !scope.temporary) else { return nil }
        return review
    }
}
