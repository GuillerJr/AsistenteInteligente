import CryptoKit
import Foundation
import XCTest
@testable import DesktopCore

@MainActor
enum ChromeRelayFixture {
    static func requireCI() throws {
        let env = ProcessInfo.processInfo.environment
        guard env["GITHUB_ACTIONS"] == "true", env["JARVIS_TEST_GUARD_PROFILE"] == "ci" else {
            throw XCTSkip("La prueba de Chrome real requiere el runner aislado de macOS.")
        }
    }

    static func withTab(directory: URL, origin: String, relay: BrowserExtensionRelay,
                        exercise: @MainActor (String) async throws -> Void) async throws {
        try requireCI()
        let env = ProcessInfo.processInfo.environment
        let source = try XCTUnwrap(env["JARVIS_DESKTOP_SOURCE"])
        let script = URL(fileURLWithPath: source).deletingLastPathComponent()
            .appendingPathComponent("browser/tests/real_chrome_relay.py")
        let process = Process(), input = Pipe()
        process.executableURL = URL(fileURLWithPath: try XCTUnwrap(env["JARVIS_DESKTOP_PYTHON"]))
        process.currentDirectoryURL = directory
        process.arguments = ["-I", "-B", "-u", script.path, origin]
        process.environment = ["JARVIS_RELAY_FIXTURE": "ci", "HOME": directory.path,
            "TMPDIR": directory.path, "PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"]
        process.standardInput = input
        process.standardOutput = FileHandle.nullDevice
        let child = FixtureProcess(process)
        func marker(_ name: String) -> Bool {
            FileManager.default.fileExists(atPath: directory.appendingPathComponent(name).path)
        }
        var failure: (any Error)?
        do {
            let port = try XCTUnwrap(relay.port)
            let code = try XCTUnwrap(relay.code)
            var payload = try JSONSerialization.data(withJSONObject: ["port": port, "code": code] as [String: Any])
            payload.append(10)
            try child.run()
            // A fresh invitation travels only on stdin. Keep the writer open for teardown.
            try input.fileHandleForWriting.write(contentsOf: payload)
            let deadline = ProcessInfo.processInfo.systemUptime + 35
            while !marker("paired"), !marker("chrome-stopped"), process.isRunning,
                  ProcessInfo.processInfo.systemUptime < deadline {
                try await Task.sleep(for: .milliseconds(50))
            }
            guard marker("paired") else { throw BrowserAutomationError.unavailable }
            XCTAssertTrue(relay.code == nil)
            let target = try XCTUnwrap(relay.targetID)
            try await exercise(target)
        } catch { failure = error }

        try? input.fileHandleForWriting.close()
        let deadline = ProcessInfo.processInfo.systemUptime + 13
        while !marker("chrome-stopped"), process.isRunning, ProcessInfo.processInfo.systemUptime < deadline {
            try? await Task.sleep(for: .milliseconds(50))
        }
        let stopped = await child.stop()
        XCTAssertEqual(stopped, .stopped)
        XCTAssertTrue(marker("chrome-stopped"), "El navegador debe cerrar antes de retirar el perfil.")
        XCTAssertTrue(marker("checked"), "Comprueba el destino y la pestaña de control desde Chrome.")
        if let failure { throw failure }
    }
}

@MainActor
final class BrowserRelayChromeTests: XCTestCase {
    func testLinkedTabNavigationAndVerifiedDownloadInRealChrome() async throws {
        try ChromeRelayFixture.requireCI()
        let env = ProcessInfo.processInfo.environment
        let fixture = try BrowserAutomationFixture()
        let relay = BrowserExtensionRelay()
        let browser = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false,
                                                canvasOnly: false, extensionRelay: relay)
        let owner = String(repeating: "1", count: 32)
        var failure: (any Error)?
        var verifiedDigest: String?
        do {
            try await browser.beginExtensionLink(sessionID: owner)
            try await ChromeRelayFixture.withTab(directory: fixture.directory, origin: fixture.origin, relay: relay) { target in
                verifiedDigest = try await exercise(browser, fixture: fixture, owner: owner, target: target)
            }
        } catch { failure = error }
        await browser.reset()
        let server = await fixture.stop()
        XCTAssertEqual(server, .stopped)
        if let failure { throw failure }
        // The guard keeps only the tail of XCTest output. Carry the actual
        // download digest forward, without the invitation or any profile data.
        let runRoot = try XCTUnwrap(env["JARVIS_TEST_GUARD_RUN_ROOT"])
        let digest = try XCTUnwrap(verifiedDigest)
        try Data(digest.utf8).write(to: URL(fileURLWithPath: runRoot)
            .appendingPathComponent("chrome-relay.sha256"), options: .withoutOverwriting)
    }

    private func exercise(_ browser: BrowserAutomationExecutor, fixture: BrowserAutomationFixture,
                          owner: String, target: String) async throws -> String {
        let origin = fixture.origin
        func args(_ fields: [String: RPCValue], session: String) -> [String: RPCValue] {
            var result = fields
            result["browser_session_id"] = .string(session)
            result["operation_id"] = .string(UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased())
            return result
        }
        let attached = try await browser.execute("browser_attach_relay", arguments: args([
            "target_id": .string(target), "expected_origin": .string(origin)
        ], session: owner))
        XCTAssertEqual(attached["mode"].string, "extension_relay")
        let tab = try XCTUnwrap(attached["tab_id"].string)
        func element(_ snapshot: RPCValue, _ label: String) throws -> RPCValue {
            try XCTUnwrap(snapshot["elements"].array?.first { $0["label"].string == label })
        }
        @MainActor
        func rejectStaleFill(_ snapshot: RPCValue, field: RPCValue) async throws {
            browser.beforeEffect = { _ in XCTFail("Una referencia obsoleta no debe llegar al despacho.") }
            defer { browser.beforeEffect = nil }
            do {
                _ = try await browser.execute("browser_action", arguments: args([
                    "tab_id": .string(tab), "expected_origin": .string(origin),
                    "snapshot_id": snapshot["snapshot_id"], "ref": field["ref"],
                    "action": .string("fill"), "text": .string("NO ESCRIBIR")
                ], session: owner))
                XCTFail("La referencia obsoleta debe rechazarse.")
            } catch { XCTAssertEqual(error as? BrowserAutomationError, .staleSnapshot) }
        }

        // The replacement occupies the same slot and keeps the label and URL.
        // A ref alone would target a different input in the new snapshot.
        let label = "Segundo campo del lote"
        let original = try element(attached, label)
        let replace = try element(attached, "Sustituir segundo campo")
        let clicked = try await browser.execute("browser_action", arguments: args([
            "tab_id": .string(tab), "expected_origin": .string(origin),
            "snapshot_id": attached["snapshot_id"], "ref": replace["ref"], "action": .string("click")
        ], session: owner))
        XCTAssertEqual(clicked["action_dispatched"].bool, true)
        let replaced = clicked["observation"]
        XCTAssertTrue(replaced["text"].string?.contains("CAMPO SUSTITUIDO") == true)
        XCTAssertEqual(replaced["url"], attached["url"])
        XCTAssertNotEqual(replaced["snapshot_id"], attached["snapshot_id"])
        let clone = try element(replaced, label)
        XCTAssertEqual(clone["ref"], original["ref"])
        XCTAssertEqual(clone["value"].string, "")
        try await rejectStaleFill(attached, field: original)
        let current = try await browser.execute("browser_observe", arguments: args([
            "tab_id": .string(tab), "expected_origin": .string(origin)
        ], session: owner))
        XCTAssertEqual(current["url"], replaced["url"])
        XCTAssertEqual(try element(current, label)["value"].string, "")

        let download: [String: RPCValue] = ["tab_id": .string(tab), "expected_origin": .string(origin),
                                            "url": .string(origin + "/download")]
        do {
            _ = try await browser.execute("browser_download", arguments: args(download, session: String(repeating: "2", count: 32)))
            XCTFail("Otro chat no puede descargar desde el vínculo.")
        } catch { XCTAssertEqual(error as? BrowserAutomationError, .unknownTab) }

        let moved = try await browser.execute("browser_navigate", arguments: args([
            "tab_id": .string(tab), "expected_origin": .string(origin), "url": .string(origin + "/other")
        ], session: owner))
        XCTAssertEqual(moved["tab_id"].string, tab)
        XCTAssertEqual(moved["mode"].string, "extension_relay")
        XCTAssertTrue(moved["url"].string == origin + "/other")
        XCTAssertTrue(moved["text"].string?.contains("OTRA PAGINA") == true)
        XCTAssertNotEqual(moved["snapshot_id"], current["snapshot_id"])
        try await rejectStaleFill(current, field: element(current, label))
        browser.beforeEffect = { _ in throw BrowserAutomationError.cancelled }
        do {
            _ = try await browser.execute("browser_download", arguments: args(download, session: owner))
            XCTFail("Una aprobación revocada no puede descargar.")
        } catch { XCTAssertEqual(error as? BrowserAutomationError, .cancelled) }
        browser.beforeEffect = nil
        XCTAssertFalse(fixture.requests().contains("/download"))
        let receipt = try await browser.execute("browser_download", arguments: args(download, session: owner))
        let bytes = Data("DESCARGA JARVIS SINTETICA 42".utf8)
        let digest = SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
        XCTAssertEqual(Data(base64Encoded: receipt["bytes_base64"].string ?? ""), bytes)
        XCTAssertEqual(receipt["sha256"].string, digest)
        XCTAssertEqual(receipt["bytes"].integer, bytes.count)
        XCTAssertEqual(receipt["written_to_workspace"].bool, false)
        XCTAssertEqual(receipt["external_unverified"].bool, true)
        browser.endExtensionLink()
        do {
            _ = try await browser.execute("browser_download", arguments: args(download, session: owner))
            XCTFail("Un vínculo revocado debe quedar inutilizable.")
        } catch { XCTAssertEqual(error as? BrowserAutomationError, .unknownTab) }
        XCTAssertEqual(fixture.requests().filter { $0 == "/download" }.count, 1)
        return try XCTUnwrap(receipt["sha256"].string)
    }
}
