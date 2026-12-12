import Foundation
import XCTest
@testable import DesktopCore

/// Both children use the CLI, lease, signed IPC, approval and shutdown paths
/// of the product. Only the first child's chat provider is synthetic.
final class ServiceRestartIntegrationTests: XCTestCase {
    private static let launcher = #"""
    import json, os, pathlib, sys
    args = sys.argv[1:]
    with pathlib.Path(__file__).with_name('launches').open('a') as log:
        print(json.dumps([str(os.getpid()), *args[args.index('--state'):]]), file=log)
    if '--expected-profile-device' not in args:
        args[args.index('-c') + 1] = r'''
    import json, sys
    from uuid import uuid4
    source, dependencies = sys.argv.pop(1), sys.argv.pop(1)
    sys.path[:0] = [source, dependencies]
    from jarvis_core import service
    class SyntheticPeer:
        async def account_status(self):
            return {'connected': True, 'mode': 'chatgpt'}
        async def chat(self, message, *, on_thread, on_tool_call, **kwargs):
            thread = 'fixture-' + uuid4().hex
            on_thread(thread)
            result = await on_tool_call('gateway_config', {
                'action': 'config.get', 'path': 'maintenance.service_restart_generation'})
            generation = json.loads(result['contentItems'][1]['text'].split(':\n', 1)[1])['value']
            await on_tool_call('gateway', {'action': 'restart_service', 'expected_generation': generation})
            return {'thread_id': thread, 'answer': 'Solicitud de prueba terminada'}
        async def aclose(self): pass
    class SyntheticHost(service.JarvisService):
        def _initialize(self, directory, provider):
            super()._initialize(directory, SyntheticPeer())
    service.JarvisService = SyntheticHost
    service.main()
    '''
    os.execv(sys.executable, [sys.executable, *args])
    """#

    @MainActor private func ready(_ process: ServiceProcess, options: LaunchOptions) async throws {
        try await process.startVerified(options)
        try await ServiceBootstrap.waitForHealth(stateDirectory: options.state) { process.isRunning }
        try process.confirmReadyProfile(options)
        try await process.confirmRestartIdentity(options)
    }

    @MainActor private func approveSyntheticTurn(_ client: LocalRPCClient) async throws -> (String, String) {
        let created = try await client.call("sessions.create", params: [
            "title": .string("Reinicio sintético"), "temporary": .bool(false),
        ])
        let id = try XCTUnwrap(created["session"]["session_id"].string)
        let run = try await client.call("runs.start", params: [
            "session_id": .string(id), "temporary": .bool(false), "message": .string("Prueba local"),
        ])
        let runID = try XCTUnwrap(run["run_id"].string)
        let params: [String: RPCValue] = ["session_id": .string(id), "temporary": .bool(false), "run_id": .string(runID)]
        let deadline = ContinuousClock.now.advanced(by: .seconds(10))
        while ContinuousClock.now < deadline {
            let pending = try await client.call("approvals.list", params: params)
            if let card = pending["approvals"].array?.first {
                guard card["tool_name"] == .string("gateway"),
                      card["arguments"]["action"] == .string("restart_service"),
                      card["requires_fresh_approval"] == .bool(true) else { throw RPCFailure.invalidResponse }
                let decision = try await client.call("approvals.decide", params: [
                    "session_id": .string(id), "temporary": .bool(false), "approval_id": card["approval_id"],
                    "digest": card["digest"], "allow": .bool(true),
                ])
                guard decision["accepted"] == .bool(true) else { throw RPCFailure.invalidResponse }
                return (id, runID)
            }
            try await Task.sleep(for: .milliseconds(20))
        }
        throw RPCFailure.unavailable
    }

    @MainActor func testApprovedSignedTurnReplacesOneOwnedChildWithPinnedRootOnlyOnce() async throws {
        let env = ProcessInfo.processInfo.environment
        guard let python = env["JARVIS_DESKTOP_PYTHON"], let source = env["JARVIS_DESKTOP_SOURCE"],
              let dependencies = env["JARVIS_DESKTOP_DEPENDENCIES"] else {
            throw XCTSkip("Se necesita el entorno de prueba aislado de script/test_desktop.sh.")
        }
        let directory = "/private/tmp/jvs-rst-" + UUID().uuidString.prefix(12)
        try FileManager.default.createDirectory(atPath: directory, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        let old = ServiceProcess(), successor = ServiceProcess()
        let gate = ProfileHandoffGate(makeSuccessor: { successor })
        addTeardownBlock { @MainActor in
            let priorClosed = await old.stop()
            let nextClosed = await successor.stop()
            guard priorClosed && nextClosed else { XCTFail("El cierre del hijo de prueba no se confirmó."); return }
            try FileManager.default.removeItem(atPath: directory)
        }
        let launcher = directory + "/fixture-python"
        try Data(("#!" + python + "\n" + Self.launcher).utf8).write(to: URL(fileURLWithPath: launcher))
        try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: launcher)
        let options = LaunchOptions(python: launcher, source: source, dependencies: dependencies,
                                    state: directory + "/state", codex: "/usr/bin/false")
        try await ready(old, options: options)
        let predecessor = try XCTUnwrap(old.ownedIdentity)
        let client = LocalRPCClient(stateDirectory: options.state)
        addTeardownBlock { await client.close() }
        let restart = ServiceRestartClient(transport: client)
        let (id, runID) = try await approveSyntheticTurn(client)
        let deadline = ContinuousClock.now.advanced(by: .seconds(10))
        while ContinuousClock.now < deadline {
            let pending = try await client.call("gateway.service_restart.status", params: ["session_id": .string(id)])
            if pending["request"] != .null { break }
            try await Task.sleep(for: .milliseconds(20))
        }
        let origin = try await LocalProfileStatus(client.call("service.local_status"))
        let ticket = try await restart.status(sessionID: id, origin: origin, predecessor: predecessor)
        let request = try XCTUnwrap(ticket)
        XCTAssertEqual(request.runID, runID)
        let ack = try await restart.claim(request)
        var starts = 0
        try await gate.restart(acknowledgment: ack, source: options, origin: origin, service: old,
            retireAndStop: {
                _ = await old.stop()
                await client.close()
                return old.lastStopReport
            }, start: { options, next in
                starts += 1
                XCTAssertTrue(next === successor)
                XCTAssertNil(old.ownedIdentity)
                try await self.ready(next, options: options)
                let transport = LocalRPCClient(stateDirectory: options.state)
                self.addTeardownBlock { await transport.close() }
                let local = try await LocalProfileStatus(transport.call("service.local_status"))
                let pending = try await transport.call("gateway.service_restart.status", params: ["session_id": .string(id)])
                XCTAssertEqual(pending, .object(["request": .null]))
                let run = try await transport.call("runs.get", params: [
                    "session_id": .string(id), "temporary": .bool(false), "run_id": .string(runID),
                ])
                XCTAssertEqual(run["run"]["status"], .string("completed"))
                XCTAssertEqual(run["run"]["cleanup_confirmed"], .bool(true))
                await transport.close()
                return local
            })
        XCTAssertEqual(starts, 1)
        XCTAssertTrue(try XCTUnwrap(old.lastStopReport).graceful)
        XCTAssertFalse(try XCTUnwrap(old.lastStopReport).killAccepted)
        XCTAssertThrowsError(try ack.consume())
        let launches = try String(contentsOfFile: directory + "/launches", encoding: .utf8)
            .split(separator: "\n").map { try JSONDecoder().decode([String].self, from: Data($0.utf8)) }
        let replacement = try XCTUnwrap(successor.ownedIdentity)
        XCTAssertNotEqual(replacement.processIdentifier, predecessor.processIdentifier)
        let common = ["--state", options.state, "--codex", "/usr/bin/false"]
        XCTAssertEqual(launches, [
            [String(predecessor.processIdentifier)] + common + ["--parent-watch-stdin"],
            [String(replacement.processIdentifier)] + common + ["--expected-profile-device", origin.identity.device,
                "--expected-profile-inode", origin.identity.inode, "--parent-watch-stdin"],
        ])
    }
}
