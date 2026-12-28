import Foundation

/// Session/schedule enumeration opens SQLite and can consume the WAL/journal
/// under recovery. This local UI mode is neither a sandbox nor an RPC grant.
public enum RecoveryBootstrap {
    public static func inspect(request: MaintenanceClient.Request) async throws -> LocalProfileStatus {
        let health = try await request("health", [:])
        try RPCFrame.validateHealth(health)
        return try await LocalProfileStatus(request("service.local_status", [:]))
    }
}
