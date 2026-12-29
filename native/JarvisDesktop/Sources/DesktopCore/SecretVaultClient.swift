import Foundation

public enum SecretAdapter: String, CaseIterable, Identifiable, Sendable {
    case github
    case telegram
    case tavily

    public var id: Self { self }
    public var isRetired: Bool { self == .tavily }
    public var title: String {
        switch self {
        case .github: "GitHub"
        case .telegram: "Telegram"
        case .tavily: "Tavily Search"
        }
    }
}

public struct SecretDestination: Equatable, Sendable {
    public let adapter: SecretAdapter
    public let address: String

    public init?(githubOwner: String, repository: String) {
        guard ProductProjectValidation.repository(owner: githubOwner, name: repository) else { return nil }
        adapter = .github
        address = "https://api.github.com/repos/\(githubOwner)/\(repository)"
    }

    public init?(telegramBotID: String) {
        guard let number = TelegramValidation.chatID(telegramBotID), String(number) == telegramBotID else { return nil }
        adapter = .telegram
        address = "https://api.telegram.org/bot/\(number)"
    }

    public static let tavilySearch = Self(adapter: .tavily, fixedAddress: "https://api.tavily.com/search")

    private init(adapter: SecretAdapter, fixedAddress: String) {
        self.adapter = adapter
        address = fixedAddress
    }

    fileprivate init(adapter: SecretAdapter, address: String) throws {
        let destination: Self?
        switch adapter {
        case .github:
            let prefix = "https://api.github.com/repos/"
            guard address.hasPrefix(prefix) else { throw RPCFailure.invalidResponse }
            let components = address.dropFirst(prefix.count).split(separator: "/", omittingEmptySubsequences: false)
            destination = components.count == 2
                ? Self(githubOwner: String(components[0]), repository: String(components[1])) : nil
        case .telegram:
            let prefix = "https://api.telegram.org/bot/"
            guard address.hasPrefix(prefix) else { throw RPCFailure.invalidResponse }
            destination = Self(telegramBotID: String(address.dropFirst(prefix.count)))
        case .tavily:
            destination = Self.tavilySearch
        }
        guard let destination, destination.address == address else { throw RPCFailure.invalidResponse }
        self = destination
    }

    public func accepts(_ value: String) -> Bool {
        guard (1...512).contains(value.utf8.count), value.utf8.allSatisfy({ (33...126).contains($0) }) else {
            return false
        }
        switch adapter {
        case .github:
            return true
        case .telegram:
            guard let colon = value.firstIndex(of: ":") else { return false }
            return TelegramValidation.token(value) && address.hasSuffix("/" + String(value[..<colon]))
        case .tavily:
            return false
        }
    }
}

public struct SecretTarget: Equatable, Sendable {
    public let label: String
    public let destination: SecretDestination
    public let agentID: String

    public init?(label: String, destination: SecretDestination, agentID: String = "jarvis") {
        guard ManagementValidation.text(label, limit: 120), SecretVaultWire.safeText(label),
              ManagementValidation.identifier(agentID, agent: true), SecretVaultWire.safeText(agentID),
              destination.adapter == .github || agentID == "jarvis" else { return nil }
        self.label = label
        self.destination = destination
        self.agentID = agentID
    }

    fileprivate init(_ value: RPCValue) throws {
        let agent = value.object?["agent_id"]
        guard let adapterName = value["adapter"].string, let adapter = SecretAdapter(rawValue: adapterName),
              let address = value["destination"].string, let label = value["label"].string,
              agent == nil || (agent?.string != nil && agent?.string != "jarvis"),
              let target = try Self(label: label, destination: SecretDestination(adapter: adapter, address: address),
                                    agentID: agent?.string ?? "jarvis")
        else { throw RPCFailure.invalidResponse }
        self = target
    }

    public static func == (lhs: Self, rhs: Self) -> Bool {
        lhs.agentID == rhs.agentID && lhs.destination == rhs.destination && lhs.label.utf8.elementsEqual(rhs.label.utf8)
    }
}

public struct SecretReference: Identifiable, Equatable, Sendable {
    public let id: String
    public let revision: Int
    public let target: SecretTarget

    fileprivate init(_ value: RPCValue) throws {
        var keys: Set<String> = ["secret_id", "revision", "label", "adapter", "destination"]
        if value.object?["agent_id"] != nil { keys.insert("agent_id") }
        guard SecretVaultWire.keys(value, keys),
              let id = value["secret_id"].string, ManagementValidation.identifier(id),
              let revision = value["revision"].integer, revision > 0 else { throw RPCFailure.invalidResponse }
        self.id = id
        self.revision = revision
        target = try SecretTarget(value)
    }
}

public struct SecretVaultStatus: Equatable, Sendable {
    public enum State: String, Equatable, Sendable { case unconfigured, locked, unlocked }

    public let state: State
    public let revision: Int
    public let references: [SecretReference]
    public let cleanupPending: Bool

    fileprivate init(_ value: RPCValue, cleanupPending: Bool = false) throws {
        guard SecretVaultWire.keys(value, ["state", "revision", "secrets"]),
              let stateName = value["state"].string, let state = State(rawValue: stateName),
              let revision = value["revision"].integer, state == .unconfigured ? revision == 0 : revision > 0
        else { throw RPCFailure.invalidResponse }
        let references = try ManagementValidation.rows(value["secrets"], limit: 32, parse: SecretReference.init)
        guard Set(references.map(\.id)).count == references.count,
              state == .unlocked || references.isEmpty,
              references.allSatisfy({ $0.revision <= revision }) else { throw RPCFailure.invalidResponse }
        self.state = state
        self.revision = revision
        self.references = references
        self.cleanupPending = cleanupPending
    }
}

public enum SecretVaultAction: Equatable, Sendable {
    case put(SecretTarget)
    case rotate(SecretReference)
    case revoke(SecretReference)
    case use(SecretReference)

    public var target: SecretTarget {
        switch self {
        case .put(let target): target
        case .rotate(let row), .revoke(let row), .use(let row): row.target
        }
    }

    var name: String {
        switch self {
        case .put: "put"
        case .rotate: "rotate"
        case .revoke: "revoke"
        case .use: "use"
        }
    }

    var reference: SecretReference? {
        switch self {
        case .put: nil
        case .rotate(let row), .revoke(let row), .use(let row): row
        }
    }

    public var requiresValue: Bool { name == "put" || name == "rotate" }

    public var isSupported: Bool {
        if case .revoke = self { return true }
        return !target.destination.adapter.isRetired
    }
}

public struct SecretVaultReview: Sendable {
    public let expiresAt: Date
    fileprivate let id: String
    fileprivate let digest: String
    fileprivate let action: SecretVaultAction
    fileprivate let expectedRevision: Int
}

public enum SecretVaultDecision: Equatable, Sendable {
    case denied
    case updated(SecretVaultStatus)
    case connected(SecretVaultStatus, SecretAdapter)
}

public final class SecretVaultClient: Sendable {
    public typealias Request = @Sendable (String, [String: RPCValue]) async throws -> RPCValue
    private let request: Request

    public convenience init(transport: LocalRPCClient) {
        self.init(request: { try await transport.call($0, params: $1) })
    }

    public init(request: @escaping Request) { self.request = request }

    public static func acceptsPassphrase(_ value: String) -> Bool {
        (12...1024).contains(value.utf8.count)
            && !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && SecretVaultWire.safeText(value)
    }

    public func status() async throws -> SecretVaultStatus {
        try SecretVaultWire.status(await request("secrets.status", [:]))
    }

    public func open(create: Bool, passphrase: String) async throws -> SecretVaultStatus {
        guard Self.acceptsPassphrase(passphrase) else { throw RPCFailure.invalidResponse }
        let status = try SecretVaultWire.status(await request("secrets.open", [
            "action": .string(create ? "create" : "unlock"), "passphrase": .string(passphrase),
        ]))
        guard status.state == .unlocked else { throw RPCFailure.invalidResponse }
        return status
    }

    public func lock() async throws -> SecretVaultStatus {
        let status = try SecretVaultWire.status(await request("secrets.lock", [:]))
        guard status.state != .unlocked else { throw RPCFailure.invalidResponse }
        return status
    }

    public func review(_ action: SecretVaultAction, revision: Int) async throws -> SecretVaultReview {
        guard action.isSupported, (1...9_007_199_254_740_991).contains(revision) else {
            throw RPCFailure.invalidResponse
        }
        var params: [String: RPCValue] = [
            "action": .string(action.name), "expected_revision": .number(Double(revision)),
        ]
        var expected: Set<String> = ["review_id", "digest", "expires_ns", "action", "expected_revision",
                                     "label", "adapter", "destination"]
        if action.target.agentID != "jarvis" {
            expected.insert("agent_id")
            if action.reference == nil { params["agent_id"] = .string(action.target.agentID) }
        }
        if let row = action.reference {
            params["secret_id"] = .string(row.id)
            params["revision"] = .number(Double(row.revision))
            expected.formUnion(["secret_id", "revision"])
        } else {
            params["label"] = .string(action.target.label)
            params["adapter"] = .string(action.target.destination.adapter.rawValue)
            params["destination"] = .string(action.target.destination.address)
        }
        let result = try await request("secrets.review", params)
        let value = result["review"]
        guard SecretVaultWire.keys(result, ["review"]), SecretVaultWire.keys(value, expected),
              value["action"].string == action.name, value["expected_revision"].integer == revision,
              value["secret_id"].string == action.reference?.id, value["revision"].integer == action.reference?.revision,
              try SecretTarget(value) == action.target,
              let id = value["review_id"].string, ManagementValidation.identifier(id),
              let digest = value["digest"].string, ManagementValidation.hash(digest),
              let expiry = SecretVaultWire.expiry(value["expires_ns"]) else { throw RPCFailure.invalidResponse }
        return SecretVaultReview(expiresAt: expiry, id: id, digest: digest, action: action,
                                 expectedRevision: revision)
    }

    public func decide(_ review: SecretVaultReview, allow: Bool, value: String? = nil) async throws -> SecretVaultDecision {
        var params: [String: RPCValue] = [
            "review_id": .string(review.id), "digest": .string(review.digest), "allow": .bool(allow),
        ]
        if allow && review.action.requiresValue {
            guard let value, review.action.target.destination.accepts(value) else { throw RPCFailure.invalidResponse }
            params["value"] = .string(value)
        } else if value != nil {
            throw RPCFailure.invalidResponse
        }
        let result = try await request("secrets.decide", params)
        guard allow else {
            guard SecretVaultWire.keys(result, ["denied"]), result["denied"].bool == true else {
                throw RPCFailure.invalidResponse
            }
            return .denied
        }
        if case .use(let row) = review.action {
            let status = try SecretVaultStatus(result["vault"])
            let connection = result["connection"]
            let adapter = row.target.destination.adapter
            guard SecretVaultWire.keys(result, ["vault", "connection"]),
                  SecretVaultWire.keys(connection, ["adapter", "destination", "status"]),
                  status.state == .unlocked,
                  connection["adapter"].string == adapter.rawValue,
                  connection["destination"].string == row.target.destination.address,
                  connection["status"].string == "connected", status.references.contains(row),
                  status.revision == review.expectedRevision else { throw RPCFailure.invalidResponse }
            return .connected(status, adapter)
        }
        let pending = try SecretVaultWire.cleanup(result, keys: ["vault", "secret"])
        let status = try SecretVaultStatus(result["vault"], cleanupPending: pending)
        guard status.state == .unlocked, status.revision == review.expectedRevision + 1 else {
            throw RPCFailure.invalidResponse
        }
        let row = try SecretReference(result["secret"])
        guard row.target == review.action.target else { throw RPCFailure.invalidResponse }
        switch review.action {
        case .put:
            guard row.revision == status.revision, status.references.contains(row) else {
                throw RPCFailure.invalidResponse
            }
        case .rotate(let previous):
            guard row.id == previous.id, row.revision == status.revision,
                  status.references.contains(row) else { throw RPCFailure.invalidResponse }
        case .revoke(let previous):
            guard row == previous,
                  !status.references.contains(where: { $0.id == row.id }) else { throw RPCFailure.invalidResponse }
        case .use:
            throw RPCFailure.invalidResponse
        }
        return .updated(status)
    }
}

private enum SecretVaultWire {
    static func keys(_ value: RPCValue, _ keys: Set<String>) -> Bool {
        value.object.map { Set($0.keys) == keys } ?? false
    }

    static func status(_ value: RPCValue) throws -> SecretVaultStatus {
        let pending = try cleanup(value, keys: ["vault"])
        return try SecretVaultStatus(value["vault"], cleanupPending: pending)
    }

    static func cleanup(_ value: RPCValue, keys: Set<String>) throws -> Bool {
        if Self.keys(value, keys) { return false }
        guard Self.keys(value, keys.union(["cleanup_pending"])), value["cleanup_pending"].bool == true else {
            throw RPCFailure.invalidResponse
        }
        return true
    }

    static func safeText(_ value: String) -> Bool {
        !value.unicodeScalars.contains {
            [.control, .format, .surrogate, .privateUse, .unassigned].contains($0.properties.generalCategory)
        }
    }

    static func expiry(_ value: RPCValue) -> Date? {
        guard case .number(let nanoseconds) = value, nanoseconds.isFinite, nanoseconds > 0,
              let seconds = ManagementValidation.timestamp(.number(nanoseconds / 1_000_000_000))
        else { return nil }
        return Date(timeIntervalSince1970: seconds)
    }
}
