import Darwin
import Foundation

/// A settled request from the signed owner endpoint, never decoded from a
/// conversation, an event preview or the model's summary of a tool result.
public struct ServiceRestartRequest: Sendable, Equatable {
    public let requestID: String
    public let sessionID: String
    public let runID: String
    public let scope: MaintenanceScope
    public let predecessor: ServiceOwnerIdentity
    public let root: MaintenanceFileIdentity
    fileprivate let clientID: UUID

    fileprivate init(_ value: RPCValue, sessionID: String, origin: LocalProfileStatus,
                     predecessor: ServiceOwnerIdentity, clientID: UUID) throws {
        try MaintenanceValidation.keys(value, ["request_id", "session_id", "run_id", "profile_id", "generation", "pid"])
        let scope = try MaintenanceScope(value)
        guard let requestID = value["request_id"].string, ManagementValidation.identifier(requestID),
              let runID = value["run_id"].string, ManagementValidation.identifier(runID),
              value["session_id"] == .string(sessionID), scope == origin.scope,
              value["pid"].integer == Int(predecessor.processIdentifier) else { throw RPCFailure.invalidResponse }
        self.requestID = requestID
        self.sessionID = sessionID
        self.runID = runID
        self.scope = scope
        self.predecessor = predecessor
        self.root = origin.identity
        self.clientID = clientID
    }

    fileprivate var params: [String: RPCValue] {
        ["request_id": .string(requestID), "session_id": .string(sessionID), "run_id": .string(runID),
         "profile_id": .string(scope.profileID), "generation": .number(Double(scope.generation)),
         "pid": .number(Double(predecessor.processIdentifier))]
    }
}

/// The eight seconds include RPC latency and native cleanup. This ticket is
/// deliberately neither serializable nor reusable after a failed handoff.
@MainActor public final class ServiceRestartAcknowledgment {
    public let request: ServiceRestartRequest
    private let deadline: ContinuousClock.Instant
    private let now: () -> ContinuousClock.Instant
    private var used = false

    fileprivate init(_ request: ServiceRestartRequest, deadline: ContinuousClock.Instant,
                     now: @escaping () -> ContinuousClock.Instant) {
        self.request = request
        self.deadline = deadline
        self.now = now
    }

    var isTimely: Bool { now() < deadline }
    func consume() throws {
        guard !used else { throw RPCFailure.configuration }
        used = true
        guard isTimely else { throw RPCFailure.disconnected }
    }
}

@MainActor public final class ServiceRestartClient {
    private let clientID = UUID()
    private let request: MaintenanceClient.Request
    private let now: () -> ContinuousClock.Instant
    private var consumed = Set<String>()

    public convenience init(transport: LocalRPCClient) {
        self.init(request: { try await transport.call($0, params: $1) })
    }

    public convenience init(request: @escaping MaintenanceClient.Request) {
        self.init(request: request, now: { .now })
    }

    init(request: @escaping MaintenanceClient.Request, now: @escaping () -> ContinuousClock.Instant) {
        self.request = request
        self.now = now
    }

    public func status(sessionID: String, origin: LocalProfileStatus,
                       predecessor: ServiceOwnerIdentity) async throws -> ServiceRestartRequest? {
        guard ManagementValidation.identifier(sessionID), ManagementValidation.identifier(origin.scope.profileID),
              predecessor.processIdentifier > 0 else { throw RPCFailure.configuration }
        try Task.checkCancellation()
        let result = try await request("gateway.service_restart.status", ["session_id": .string(sessionID)])
        try Task.checkCancellation()
        try MaintenanceValidation.keys(result, ["request"])
        guard result["request"] != .null else { return nil }
        let ticket = try ServiceRestartRequest(result["request"], sessionID: sessionID, origin: origin,
                                               predecessor: predecessor, clientID: clientID)
        return consumed.contains(ticket.requestID) ? nil : ticket
    }

    private func reserve(_ ticket: ServiceRestartRequest) throws {
        try Task.checkCancellation()
        // Reserve before suspending. An ambiguous response must not lead to a
        // second mutation, even if a status poll was already in flight.
        guard ticket.clientID == clientID, consumed.insert(ticket.requestID).inserted else {
            throw RPCFailure.configuration
        }
    }

    public func dismiss(_ ticket: ServiceRestartRequest) async throws {
        try reserve(ticket)
        let result = try await request("gateway.service_restart.dismiss", ticket.params)
        guard result == .object(["dismissed": .bool(true)]) else { throw RPCFailure.invalidResponse }
    }

    public func claim(_ ticket: ServiceRestartRequest) async throws -> ServiceRestartAcknowledgment {
        try reserve(ticket)
        let ack = ServiceRestartAcknowledgment(ticket, deadline: now().advanced(by: .seconds(8)), now: now)
        let result: RPCValue
        do {
            result = try await request("gateway.service_restart.claim", ticket.params)
        } catch RPCFailure.remote(-32037, "profile_not_quiescent") {
            // Only this explicit refusal attests that the service did not
            // drain. The owner may choose to try again after reviewing it.
            consumed.remove(ticket.requestID)
            throw RPCFailure.remote(-32037, "profile_not_quiescent")
        }
        try Task.checkCancellation()
        guard result == .object(["request": .object(ticket.params), "draining": .bool(true)]) else {
            throw RPCFailure.invalidResponse
        }
        guard ack.isTimely else { throw RPCFailure.disconnected }
        return ack
    }
}

/// Pinned to one physical root, lease file and predecessor. A free lease is
/// checked after cleanup and again after any asynchronous bundle validation.
/// The child receives the root pin as well, before it opens profile state.
@MainActor final class ServiceRestartTransition {
    let ack: ServiceRestartAcknowledgment
    let source: LaunchOptions
    let origin: LocalProfileStatus
    let binding: String
    private let lease: (dev_t, ino_t)
    var signalled = false
    private var launched = false
    private var confirmed: (ServiceOwnerIdentity, MaintenanceScope)?

    init(ack: ServiceRestartAcknowledgment, source: LaunchOptions, origin: LocalProfileStatus) throws {
        guard !source.recoveryOnly, origin.scope == ack.request.scope, origin.identity == ack.request.root else {
            throw ServiceProcessFailure.recoveryContextChanged
        }
        self.ack = ack
        self.source = source
        self.origin = origin
        binding = try RPCClientIdentity.profileBinding(source.state)
        lease = try Self.leaseIdentity(source.state)
        try validateRoot()
    }

    private static func leaseIdentity(_ state: String) throws -> (dev_t, ino_t) {
        var file = stat()
        guard lstat(state + "/profile.lock", &file) == 0, file.st_mode & S_IFMT == S_IFREG,
              file.st_uid == getuid(), file.st_mode & 0o777 == 0o600, file.st_nlink == 1, file.st_size == 0 else {
            throw ServiceProcessFailure.recoveryContextChanged
        }
        return (file.st_dev, file.st_ino)
    }

    private func validateRoot() throws {
        var directory = stat()
        guard try RPCClientIdentity.profileBinding(source.state) == binding,
              lstat(source.state, &directory) == 0,
              String(directory.st_dev) == origin.identity.device, String(directory.st_ino) == origin.identity.inode,
              try Self.leaseIdentity(source.state) == lease else { throw ServiceProcessFailure.recoveryContextChanged }
    }

    func maySignal(_ owner: ServiceOwnerIdentity?) -> Bool {
        !signalled && owner == ack.request.predecessor && (try? validateRoot()) != nil && ack.isTimely
    }

    func checkFreeLease() throws {
        try validateRoot()
        try ServiceProcess.checkProfileLease(source, binding: binding)
    }

    func reserveLaunch(_ options: LaunchOptions) throws {
        guard !launched, signalled, options == source else { throw ServiceProcessFailure.recoveryContextChanged }
        try checkFreeLease()
        launched = true
    }

    func confirm(_ value: RPCValue, owner: ServiceOwnerIdentity) throws {
        try MaintenanceValidation.keys(value, ["profile_id", "generation", "pid"])
        let scope = try MaintenanceScope(value)
        let old = ack.request.predecessor
        guard launched, confirmed == nil, owner.ownerID != old.ownerID, owner.processIdentifier > 0,
              owner.processIdentifier != old.processIdentifier, value["pid"].integer == Int(owner.processIdentifier),
              ManagementValidation.identifier(scope.profileID), scope.profileID != origin.scope.profileID else {
            throw RPCFailure.invalidResponse
        }
        try validateRoot()
        confirmed = (owner, scope)
    }

    func verify(_ status: LocalProfileStatus, owner: ServiceOwnerIdentity?) throws {
        // The coordinator does not attach the native host or expose the
        // recovered conversations until both signed identity reads agree.
        guard let (successor, scope) = confirmed, successor == owner, scope == status.scope,
              status.identity == origin.identity, status.admission?.markerHash == origin.admission?.markerHash,
              status.admission?.admissionHash == origin.admission?.admissionHash,
              status.admission?.operationID == origin.admission?.operationID,
              status.admission?.restoredID == origin.admission?.restoredID else {
            throw ServiceProcessFailure.recoveryContextChanged
        }
        try validateRoot()
    }
}
