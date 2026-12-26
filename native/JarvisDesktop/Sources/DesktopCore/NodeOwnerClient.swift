import Foundation

public struct NodeOwnerClient: Sendable {
    public struct Node: Identifiable, Equatable, Sendable {
        public let id: String
        public let name: String
        public let commands: [MacDeviceCommand]
        public let available: [MacDeviceCommand]
        public let presence: String
        public let expiresAt: Date?

        init(_ value: RPCValue, pending: Bool) throws {
            guard let id = value["node_id"].string, ManagementValidation.hash(id),
                  let name = value["label"].string, ManagementValidation.text(name, limit: 480),
                  value["platform"].string == "macos" else { throw RPCFailure.invalidResponse }
            let commands = try Self.commandList(value["capabilities"])
            self.id = id
            self.name = name
            self.commands = commands
            if pending {
                guard let expiry = ManagementValidation.timestamp(value["expires_at"])
                else { throw RPCFailure.invalidResponse }
                available = []
                presence = "pending"
                expiresAt = Date(timeIntervalSince1970: expiry)
            } else {
                guard let presence = value["presence"].string,
                      ["online", "offline", "revoked"].contains(presence)
                else { throw RPCFailure.invalidResponse }
                available = try Self.commandList(value["available_capabilities"])
                guard Set(available).isSubset(of: commands),
                      presence == "online" || available.isEmpty else { throw RPCFailure.invalidResponse }
                self.presence = presence
                expiresAt = nil
            }
        }

        private static func commandList(_ value: RPCValue) throws -> [MacDeviceCommand] {
            let rows = try ManagementValidation.rows(value, limit: MacDeviceCommand.allCases.count) { entry in
                guard let raw = entry.string, let command = MacDeviceCommand(rawValue: raw)
                else { throw RPCFailure.invalidResponse }
                return command
            }
            guard Set(rows).count == rows.count else { throw RPCFailure.invalidResponse }
            return rows
        }
    }

    public struct Session: Identifiable, Equatable, Sendable {
        public let id: String
        public let name: String

        init(_ value: RPCValue) throws {
            guard let id = value["id"].string, (1...80).contains(id.utf8.count),
                  id.utf8.allSatisfy({ (48...57).contains($0) || (65...90).contains($0)
                      || (97...122).contains($0) || $0 == 45 || $0 == 95 }),
                  let name = value["label"].string, ManagementValidation.text(name, limit: 480)
            else { throw RPCFailure.invalidResponse }
            self.id = id
            self.name = name
        }
    }

    public struct Review: Sendable {
        fileprivate let id: String
        fileprivate let digest: String
        fileprivate let details: RPCValue
        public let expiresAt: Date

        public func matches(_ node: Node, session: Session? = nil) -> Bool {
            guard details["node_id"].string == node.id, details["label"].string == node.name,
                  details["platform"].string == "macos",
                  details["capabilities"] == .array(node.commands.map { .string($0.rawValue) })
            else { return false }
            if let expiry = node.expiresAt {
                guard ManagementValidation.timestamp(details["expires_at"]) == expiry.timeIntervalSince1970,
                      let pairingID = details["pairing_id"].string, ManagementValidation.identifier(pairingID)
                else { return false }
            }
            if let session {
                return details["session_id"].string == session.id
                    && details["session_label"].string == session.name
            }
            return true
        }
    }

    public struct Work: Equatable, Sendable {
        public let id: String
        public let nodeID: String
        public let sessionID: String
        public let command: MacDeviceCommand
        public let status: String
        public let effect: String
        public let percent: Int
        public let attachmentHash: String?
        public let attachmentBytes: Int?
        public let notificationReported: Bool
        public var canSaveReceivedFile: Bool {
            command == .read && status == "reported" && attachmentHash != nil && attachmentBytes != nil
        }

        init(_ value: RPCValue) throws {
            guard let id = value["work_id"].string, ManagementValidation.identifier(id),
                  let nodeID = value["node_id"].string, ManagementValidation.hash(nodeID),
                  let sessionID = value["session_id"].string,
                  let name = value["command"].string, let command = MacDeviceCommand(rawValue: name),
                  let status = value["status"].string,
                  ["queued", "claimed", "dispatching", "reported", "denied", "failed", "unknown",
                   "expired", "cancelled", "revoked"].contains(status),
                  let effect = value["effect"].string,
                  ["none", "unknown", "reported_unverified"].contains(effect),
                  let percent = value["percent"].integer, (0...100).contains(percent)
            else { throw RPCFailure.invalidResponse }
            self.id = id
            self.nodeID = nodeID
            self.sessionID = sessionID
            self.command = command
            self.status = status
            self.effect = effect
            self.percent = percent
            let result = value["result"]
            attachmentHash = result["sha256"].string.flatMap { ManagementValidation.hash($0) ? $0 : nil }
            if command == .read, result != .null {
                guard status == "reported", effect == "reported_unverified", let attachmentHash
                else { throw RPCFailure.invalidResponse }
                attachmentBytes = try NodeOwnerClient.filePayload(result, hash: attachmentHash).count
            } else {
                attachmentBytes = result["bytes"].integer.flatMap { (1...MacDeviceFile.maximumBytes).contains($0) ? $0 : nil }
            }
            if command == .notification {
                guard value.object?["result"] != nil else { throw RPCFailure.invalidResponse }
                switch (status, effect) {
                case ("reported", "reported_unverified"):
                    // The service retains the work after its result expires. An
                    // old status alone is not evidence of an observed delivery.
                    guard percent == 100, result == .null || result == .object(["delivered": .bool(true)])
                    else { throw RPCFailure.invalidResponse }
                    notificationReported = result != .null
                case ("queued", "none"), ("claimed", "none"), ("expired", "none"),
                     ("cancelled", "none"), ("revoked", "none"), ("denied", "none"),
                     ("dispatching", "unknown"), ("unknown", "unknown"),
                     ("failed", "reported_unverified"), ("denied", "reported_unverified"):
                    guard percent < 100, result == .null else { throw RPCFailure.invalidResponse }
                    notificationReported = false
                default: throw RPCFailure.invalidResponse
                }
            } else {
                notificationReported = false
            }
        }
    }

    private let request: MaintenanceClient.Request

    public init(request: @escaping MaintenanceClient.Request) { self.request = request }

    public func pairings() async throws -> [Node] {
        let response = try await request("nodes.pairings", [:])
        let rows = try ManagementValidation.rows(response["pairings"], limit: 32) { try Node($0, pending: true) }
        guard Set(rows.map(\.id)).count == rows.count else { throw RPCFailure.invalidResponse }
        return rows
    }

    public func nodes() async throws -> [Node] {
        let response = try await request("nodes.list", [:])
        let rows = try ManagementValidation.rows(response["nodes"], limit: 16) { try Node($0, pending: false) }
        guard Set(rows.map(\.id)).count == rows.count else { throw RPCFailure.invalidResponse }
        return rows
    }

    public func sessions(nodeID: String) async throws -> [Session] {
        guard ManagementValidation.hash(nodeID) else { throw RPCFailure.configuration }
        let response = try await request("nodes.sessions", ["node_id": .string(nodeID)])
        let rows = try ManagementValidation.rows(response["sessions"], limit: 16) { try Session($0) }
        guard Set(rows.map(\.id)).count == rows.count else { throw RPCFailure.invalidResponse }
        return rows
    }

    public func review(_ action: String, arguments: [String: RPCValue]) async throws -> Review {
        guard ["pair", "revoke", "invoke"].contains(action) else { throw RPCFailure.configuration }
        let response = try await request("nodes.review", [
            "action": .string(action), "arguments": .object(arguments),
        ])
        guard response["action"].string == action, response["arguments"].object == arguments,
              let id = response["review_id"].string, ManagementValidation.identifier(id),
              let digest = response["review_digest"].string, ManagementValidation.hash(digest),
              let expiry = ManagementValidation.timestamp(response["expires_at"]),
              response["details"].object != nil else { throw RPCFailure.invalidResponse }
        return Review(id: id, digest: digest, details: response["details"],
                      expiresAt: Date(timeIntervalSince1970: expiry))
    }

    public func decide(_ review: Review, approve: Bool) async throws -> RPCValue {
        let response = try await request("nodes.decide", [
            "review_id": .string(review.id), "review_digest": .string(review.digest),
            "approve": .bool(approve),
        ])
        guard response["approved"].bool == approve else { throw RPCFailure.invalidResponse }
        return response
    }

    public func work(_ id: String) async throws -> Work {
        guard ManagementValidation.identifier(id) else { throw RPCFailure.configuration }
        let row = try Work(await request("nodes.work.get", ["work_id": .string(id)]))
        guard row.id == id else { throw RPCFailure.invalidResponse }
        return row
    }

    public func receivedFile(for reviewed: Work) async throws -> Data {
        guard reviewed.canSaveReceivedFile, let hash = reviewed.attachmentHash
        else { throw RPCFailure.configuration }
        let response = try await request("nodes.work.get", ["work_id": .string(reviewed.id)])
        guard try Work(response) == reviewed else { throw RPCFailure.invalidResponse }
        return try Self.filePayload(response["result"], hash: hash)
    }

    private static func filePayload(_ result: RPCValue, hash: String) throws -> Data {
        guard let fields = result.object, Set(fields.keys) == ["data_base64", "sha256"],
              fields["sha256"]?.string == hash else { throw RPCFailure.invalidResponse }
        return try MacDeviceCommand.transfer(fields)
    }

    public static func authorizedWork(_ response: RPCValue, nodeID: String, sessionID: String,
                                      command: MacDeviceCommand) throws -> Work {
        let work = try Work(response)
        guard response["approved"].bool == true, work.nodeID == nodeID,
              work.sessionID == sessionID, work.command == command else { throw RPCFailure.invalidResponse }
        return work
    }
}
