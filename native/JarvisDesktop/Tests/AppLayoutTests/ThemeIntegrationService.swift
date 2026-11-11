import DesktopCore
import Foundation
import XCTest

/// A private profile served by Jarvis. The scripted peer only translates each
/// test prompt into one theme tool call and never connects to a provider.
@MainActor
final class ThemeIntegrationService {
    let client: LocalRPCClient
    private let directory: URL
    private let state: String
    private let python: URL
    private let environment: [String: String]
    private var process: Process?

    init() throws {
        let settings = ProcessInfo.processInfo.environment
        guard let pythonPath = settings["JARVIS_DESKTOP_PYTHON"],
              let source = settings["JARVIS_DESKTOP_SOURCE"],
              let publicKey = settings["JARVIS_RPC_BOOTSTRAP_PUBLIC_KEY"],
              settings["JARVIS_RPC_CLIENT_KEY_FILE"] != nil else {
            throw XCTSkip("Ejecuta el caso con el supervisor Swift y su identidad sintética.")
        }
        let directory = URL(fileURLWithPath: "/private/tmp", isDirectory: true)
            .appendingPathComponent("jarvis-theme-" + UUID().uuidString.prefix(8), isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        let state = directory.appendingPathComponent("profile").path
        self.directory = directory
        self.state = state
        self.client = LocalRPCClient(stateDirectory: state, timeout: 4)
        self.python = URL(fileURLWithPath: pythonPath)
        self.environment = [
            "PATH": "/usr/bin:/bin", "HOME": directory.path, "TMPDIR": directory.path,
            "PYTHONPATH": [source, settings["JARVIS_DESKTOP_DEPENDENCIES"]]
                .compactMap { $0 }.joined(separator: ":"),
            "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
            "JARVIS_RPC_BOOTSTRAP_PUBLIC_KEY": publicKey,
        ]
    }

    func start() async throws {
        let child = Process()
        child.executableURL = python
        child.arguments = ["-c", Self.script, state]
        child.environment = environment
        try child.run()
        process = child
        try await ServiceBootstrap.waitForHealth(stateDirectory: state, timeout: 8) { child.isRunning }
    }

    func scope() async throws -> SessionScope {
        let product = try await client.call("product.initialize")
        let workspace = try XCTUnwrap(product["workspaces"].array?.first?["workspace_id"].string)
        let response = try await client.call("sessions.create", params: [
            "title": .string("Apariencia de prueba"), "workspace_id": .string(workspace),
        ])
        let session = try XCTUnwrap(response["session"]["session_id"].string)
        return SessionScope(sessionID: session, temporary: false)
    }

    func restart() async throws {
        try await stop()
        try await start()
    }

    func close() async throws {
        try await stop()
        try FileManager.default.removeItem(at: directory)
    }

    private func stop() async throws {
        await client.close()
        guard let child = process else { return }
        if child.isRunning { child.terminate() }
        let deadline = ContinuousClock.now.advanced(by: .seconds(5))
        while child.isRunning, ContinuousClock.now < deadline {
            try await Task.sleep(for: .milliseconds(25))
        }
        guard !child.isRunning else {
            XCTFail("El servicio sintético de temas no confirmó su cierre.")
            throw RPCFailure.unavailable
        }
        process = nil
        XCTAssertEqual(child.terminationStatus, 0)
    }

    private static let script = """
    import asyncio
    import json
    from pathlib import Path
    import signal
    import sys
    from uuid import uuid4

    from jarvis_core.service import JarvisService


    class ThemePeer:
        async def account_status(self):
            return {"connected": True, "mode": "chatgpt"}

        async def chat(self, message, *, on_thread, on_tool_call, **options):
            on_thread(options.get("thread_id") or "theme_test_" + uuid4().hex)
            await on_tool_call("theme", json.loads(message))
            return {"answer": "Apariencia de prueba"}

        async def aclose(self):
            pass


    async def main():
        service = JarvisService(Path(sys.argv[1]), ThemePeer())
        done = asyncio.Event()
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, done.set)
        try:
            await service.start()
            await done.wait()
        finally:
            await service.aclose()


    asyncio.run(main())
    """
}
