import Foundation

public struct NodeApprovalDestination: Equatable, Sendable {
    public struct Attachment: Equatable, Sendable {
        public let name: String
        public let bytes: Int
        public let sha256: String
    }

    public let nodeID: String
    public let nodeLabel: String
    public let sessionID: String
    public let sessionLabel: String
    public let command: MacDeviceCommand
    public let selection: String?
    public let attachment: Attachment?
    let digest: String

    init(_ value: RPCValue, arguments: [String: Any]) throws {
        let targetFields: Set<String> = ["command", "node_id", "node_session_id", "target"]
        guard let fields = value.object, Set(fields.keys) == targetFields.union([
            "node_label", "session_label", "digest", "attachment",
        ]),
              let nodeID = value["node_id"].string, ManagementValidation.hash(nodeID),
              arguments["node_id"] as? String == nodeID,
              let sessionID = value["node_session_id"].string,
              arguments["node_session_id"] as? String == sessionID,
              let sessionLabel = value["session_label"].string,
              let nodeLabel = value["node_label"].string, Self.isReviewLabel(nodeLabel),
              Self.isReviewLabel(sessionLabel),
              let target = value["target"].string, ManagementValidation.hash(target),
              arguments["target"] as? String == target,
              let commandName = value["command"].string, arguments["command"] as? String == commandName,
              let command = MacDeviceCommand(rawValue: commandName), command.supportsModelDeviceReview,
              let digest = value["digest"].string, ManagementValidation.hash(digest)
        else { throw RPCFailure.invalidResponse }
        _ = try NodeOwnerClient.Session(.object(["id": .string(sessionID), "label": .string(sessionLabel)]))
        let selectionKey: String?
        switch command {
        case .camera: selectionKey = "camera_id"
        case .screen: selectionKey = "surface_id"
        case .read, .write: selectionKey = "selection_id"
        default: selectionKey = nil
        }
        var argumentFields = targetFields
        if let selectionKey {
            guard let code = arguments[selectionKey] as? String,
                  (command == .camera ? ManagementValidation.hash(code) : ManagementValidation.identifier(code))
            else { throw RPCFailure.invalidResponse }
            argumentFields.insert(selectionKey)
            selection = code
        } else { selection = nil }
        if command == .write {
            argumentFields.formUnion(["attachment_id", "sha256"])
            let file = value["attachment"]
            guard let metadata = file.object,
                  Set(metadata.keys) == ["attachment_id", "sha256", "name", "bytes", "mime"],
                  let id = file["attachment_id"].string, ManagementValidation.identifier(id),
                  arguments["attachment_id"] as? String == id,
                  let sha = file["sha256"].string, ManagementValidation.hash(sha),
                  arguments["sha256"] as? String == sha,
                  let bytes = file["bytes"].integer, (1...MacDeviceFile.maximumBytes).contains(bytes),
                  let name = file["name"].string, Self.isReviewLabel(name), !name.contains("/"),
                  let mime = file["mime"].string, Self.isReviewLabel(mime)
            else { throw RPCFailure.invalidResponse }
            attachment = Attachment(name: name, bytes: bytes, sha256: sha)
        } else {
            guard value["attachment"] == .null else { throw RPCFailure.invalidResponse }
            attachment = nil
        }
        guard Set(arguments.keys) == argumentFields else { throw RPCFailure.invalidResponse }
        self.nodeID = nodeID; self.nodeLabel = nodeLabel
        self.sessionID = sessionID; self.sessionLabel = sessionLabel
        self.command = command; self.digest = digest
    }

    private static func isReviewLabel(_ value: String) -> Bool {
        ManagementValidation.text(value, limit: 480) && value.unicodeScalars.allSatisfy {
            !CharacterSet.controlCharacters.contains($0)
                && ![.format, .lineSeparator, .paragraphSeparator].contains($0.properties.generalCategory)
        }
    }
}
