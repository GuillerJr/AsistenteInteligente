import Foundation

public struct SystemAssistantStatus: Equatable, Sendable {
    public let scope: MaintenanceScope
    public let workspaceAvailable: Bool
    public let privateWorkspace: Bool
    public let providerSelected: Bool
    public let providerRequired: Bool
    public let maintenanceBlocked: Bool

    public init(_ value: RPCValue) throws {
        try MaintenanceValidation.keys(value, ["profile_id", "generation", "workspace", "provider", "maintenance_blocked"])
        let workspace = value["workspace"], provider = value["provider"]
        try MaintenanceValidation.keys(workspace, ["available", "private_default"])
        try MaintenanceValidation.keys(provider, ["selected", "required"])
        guard let available = workspace["available"].bool,
              let privateDefault = workspace["private_default"].bool,
              let selected = provider["selected"].bool,
              let required = provider["required"].bool,
              let blocked = value["maintenance_blocked"].bool else { throw RPCFailure.invalidResponse }
        scope = try MaintenanceScope(value)
        workspaceAvailable = available; privateWorkspace = privateDefault
        providerSelected = selected; providerRequired = required; maintenanceBlocked = blocked
    }
}

public struct SystemWorkspaceSummary: Equatable, Sendable {
    public let path: String
    public let available: Bool
    public let privateDefault: Bool

    init(_ value: RPCValue) throws {
        try MaintenanceValidation.keys(value, ["path", "available", "private_default"])
        guard let path = value["path"].string, MaintenanceValidation.path(path),
              let available = value["available"].bool,
              let privateDefault = value["private_default"].bool else { throw RPCFailure.invalidResponse }
        self.path = path; self.available = available; self.privateDefault = privateDefault
    }
}

public struct SystemWorkspaceReview: Equatable, Identifiable, Sendable {
    public let id: String
    public let digest: String
    public let scope: MaintenanceScope
    public let before: SystemWorkspaceSummary
    public let path: String
    public let identity: MaintenanceFileIdentity
    public let expiresAt: Date

    public init(_ value: RPCValue, requestedAt: Date = .now) throws {
        try MaintenanceValidation.keys(value, ["review_id", "review_digest", "expires_in_seconds",
                                               "profile_id", "generation", "before", "workspace"])
        guard let id = value["review_id"].string, ManagementValidation.identifier(id),
              let digest = value["review_digest"].string, ManagementValidation.hash(digest),
              let seconds = value["expires_in_seconds"].integer, (1...90).contains(seconds)
        else { throw RPCFailure.invalidResponse }
        let workspace = value["workspace"]
        try MaintenanceValidation.keys(workspace, ["path", "device", "inode"])
        guard let path = workspace["path"].string, MaintenanceValidation.path(path)
        else { throw RPCFailure.invalidResponse }
        self.id = id; self.digest = digest; self.path = path
        scope = try MaintenanceScope(value)
        before = try SystemWorkspaceSummary(value["before"])
        identity = try MaintenanceFileIdentity(.object(["device": workspace["device"], "inode": workspace["inode"]]))
        expiresAt = requestedAt.addingTimeInterval(Double(seconds))
    }

    var params: [String: RPCValue] { ["review_id": .string(id), "review_digest": .string(digest)] }
}

public struct SystemWorkspaceResult: Equatable, Sendable {
    public enum State: String, Sendable {
        case pending, applying, applied, denied, failed, unknown, expired, cancelled
        public var settled: Bool { self != .pending && self != .applying }
    }

    public let state: State
    public let workspace: SystemWorkspaceSummary?
    public let errorCode: String?

    public init(_ value: RPCValue, review: SystemWorkspaceReview) throws {
        try MaintenanceValidation.keys(value, ["review_id", "review_digest", "status", "workspace", "error_code"])
        guard value["review_id"].string == review.id, value["review_digest"].string == review.digest,
              let raw = value["status"].string, let state = State(rawValue: raw)
        else { throw RPCFailure.invalidResponse }
        self.state = state
        errorCode = try MaintenanceValidation.code(value["error_code"])
        if state == .applied {
            let current = try SystemWorkspaceSummary(value["workspace"])
            guard current.path == review.path, !current.privateDefault
            else { throw RPCFailure.invalidResponse }
            workspace = current
        } else {
            guard value["workspace"] == .null else { throw RPCFailure.invalidResponse }
            workspace = nil
        }
        if ![.failed, .unknown, .expired, .cancelled].contains(state), errorCode != nil {
            throw RPCFailure.invalidResponse
        }
    }
}
