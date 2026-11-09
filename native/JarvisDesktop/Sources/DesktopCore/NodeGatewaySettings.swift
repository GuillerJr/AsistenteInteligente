import Foundation

public struct NodeGatewayEndpoint: Equatable, Sendable {
    public let address: String
    public let port: Int
    public let peers: String
    public let advertised: Bool
    public let fingerprint: String

    init(_ value: RPCValue) throws {
        guard let address = value["address"].string,
              let port = value["port"].integer, (1...65535).contains(port),
              let peers = value["peers"].string,
              let advertised = value["advertised"].bool,
              let fingerprint = value["certificate_sha256"].string,
              ManagementValidation.hash(fingerprint), value["protocol"].string == "jarvis-node/1"
        else { throw RPCFailure.invalidResponse }
        self.address = address
        self.port = port
        self.peers = peers
        self.advertised = advertised
        self.fingerprint = fingerprint
    }
}

/// Privileged local controls are separate from the peer's network connection.
public struct NodeGatewaySettings: Sendable {
    public struct MaintenanceStatus: Equatable, Sendable {
        public let endpoint: NodeGatewayEndpoint?
        public let cleanupAvailable: Bool

        init(_ value: RPCValue) throws {
            endpoint = try NodeGatewaySettings.endpoint(value)
            guard let cleanup = value["cleanup_available"].bool, !cleanup || endpoint == nil else {
                throw RPCFailure.invalidResponse
            }
            cleanupAvailable = cleanup
        }
    }

    public struct Review: Sendable {
        fileprivate let id: String
        fileprivate let digest: String
        public let endpoint: NodeGatewayEndpoint?
    }

    private let transport: LocalRPCClient

    public init(stateDirectory: String, runtime: ProfileRuntimeGuard) {
        transport = LocalRPCClient(stateDirectory: stateDirectory, timeout: 15, runtime: runtime)
    }

    public func status() async throws -> NodeGatewayEndpoint? {
        let value = try await transport.call("gateway.status")
        return try Self.endpoint(value)
    }

    public func maintenanceStatus() async throws -> MaintenanceStatus {
        let value = try await transport.call("gateway.maintenance.status")
        return try MaintenanceStatus(value)
    }

    public func review(address: String, port: Int, peers: String, announce: Bool) async throws -> Review {
        guard !address.isEmpty, !peers.isEmpty, (0...65535).contains(port)
        else { throw RPCFailure.configuration }
        return try await review(action: "start", arguments: [
            "address": .string(address), "port": .number(Double(port)),
            "peers": .string(peers), "advertise": .bool(announce)
        ])
    }

    public func reviewStop() async throws -> Review { try await review(action: "stop", arguments: [:]) }

    public func reviewRestart() async throws -> Review {
        let prepared = try await review(action: "restart", arguments: [:])
        guard prepared.endpoint != nil else { throw RPCFailure.invalidResponse }
        return prepared
    }

    public func reviewCleanup() async throws -> Review {
        let prepared = try await review(action: "cleanup", arguments: [:])
        guard prepared.endpoint == nil else { throw RPCFailure.invalidResponse }
        return prepared
    }

    private func review(action: String, arguments: [String: RPCValue]) async throws -> Review {
        let value = try await transport.call("gateway.review",
            params: ["action": .string(action), "arguments": .object(arguments)])
        guard value["action"].string == action, value["arguments"].object == arguments,
              let id = value["review_id"].string, ManagementValidation.identifier(id),
              let digest = value["review_digest"].string, ManagementValidation.hash(digest)
        else { throw RPCFailure.invalidResponse }
        return try Review(id: id, digest: digest, endpoint: Self.endpoint(value["expected_status"]))
    }

    public func authorize(_ review: Review) async throws -> NodeGatewayEndpoint? {
        let value = try await transport.call("gateway.decide", params: [
            "review_id": .string(review.id), "review_digest": .string(review.digest),
            "approve": .bool(true)
        ])
        guard value["approved"].bool == true else { throw RPCFailure.invalidResponse }
        return try Self.endpoint(value)
    }

    public func close() async { await transport.close() }

    private static func endpoint(_ value: RPCValue) throws -> NodeGatewayEndpoint? {
        if value["running"].bool == true { return try NodeGatewayEndpoint(value["endpoint"]) }
        guard value["running"].bool == false, value["endpoint"] == .null
        else { throw RPCFailure.invalidResponse }
        return nil
    }
}
