import Foundation

/// One launch, repeated read-only readiness checks. No mutation is retried here.
@MainActor
public enum ServiceBootstrap {
    public static func waitForHealth(stateDirectory: String, timeout: TimeInterval = 30,
                                     isRunning: () -> Bool) async throws {
        precondition(timeout.isFinite && timeout > 0 && timeout <= 60)
        let client = LocalRPCClient(stateDirectory: stateDirectory, timeout: min(1, timeout))
        let deadline = ProcessInfo.processInfo.systemUptime + timeout
        var lastError: Error = RPCFailure.unavailable
        do {
            while ProcessInfo.processInfo.systemUptime < deadline {
                try Task.checkCancellation()
                guard isRunning() else { throw RPCFailure.serviceExited }
                do {
                    let health = try await client.call("health")
                    try RPCFrame.validateHealth(health)
                    await client.close()
                    return
                } catch RPCFailure.incompatibleProtocol {
                    throw RPCFailure.incompatibleProtocol
                } catch RPCFailure.remote(let code, let message) where [-32600, -32601, -32602].contains(code) {
                    throw RPCFailure.remote(code, message)
                } catch {
                    lastError = error
                }
                try await Task.sleep(for: .milliseconds(100))
            }
            if let failure = lastError as? RPCFailure, failure == .unavailable || failure == .disconnected {
                guard isRunning() else { throw RPCFailure.serviceExited }
                throw RPCFailure.startupUnconfirmed
            }
            throw lastError
        } catch {
            await client.close()
            throw error
        }
    }
}
