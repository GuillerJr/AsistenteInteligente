import AppKit
import CryptoKit
import Foundation
import WebKit
import XCTest
@testable import DesktopCore

@MainActor
final class BrowserAutomationTests: XCTestCase {
    private func operation(_ values: [String: RPCValue] = [:]) -> [String: RPCValue] {
        var args = values
        args["operation_id"] = .string(UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased())
        return args
    }

    func testPolicyDeniesSchemesCredentialsPrivateAndAmbiguousEndpoints() throws {
        let policy = BrowserAutomationPolicy()
        for raw in ["file:///etc/passwd", "javascript:alert(1)", "data:text/html,hello", "chrome://settings",
                    "http://example.com/", "https://name:pass@example.com/", "https://localhost/",
                    "https://127.0.0.1/", "https://169.254.169.254/latest", "https://10.0.0.1/",
                    "https://example.com:8443/", "https://host.local/", "https://127.1/"] {
            XCTAssertThrowsError(try policy.validate(raw), raw)
        }
        XCTAssertEqual(try policy.validate("https://example.com/a?q=x").host, "example.com")
        XCTAssertEqual(BrowserAutomationPolicy.origin(URL(string: "https://example.com:443/a")!), "https://example.com")
        XCTAssertEqual(BrowserAutomationPolicy.origin(URL(string: "https://example.com/a")!), "https://example.com")
        XCTAssertFalse(BrowserAutomationPolicy.publicAddress("::1"))
        XCTAssertFalse(BrowserAutomationPolicy.publicAddress("::ffff:127.0.0.1"))
        XCTAssertFalse(BrowserAutomationPolicy.publicAddress("100.64.0.1"))
        XCTAssertFalse(BrowserAutomationPolicy.publicAddress("198.18.0.1"))
        XCTAssertFalse(BrowserAutomationPolicy.publicAddress("2001:db8::1"))
        XCTAssertTrue(BrowserAutomationPolicy.publicAddress("8.8.8.8"))
        XCTAssertTrue(BrowserAutomationPolicy.publicAddress("2606:4700:4700::1111"))
    }

    func testFixtureOriginIsExactAndCannotBeAddedByCommand() async throws {
        let executor = BrowserAutomationExecutor(testOrigins: ["http://127.0.0.1:54321"], showWindows: false)
        do {
            _ = try await executor.execute("browser_open", arguments: operation([
                "url": .string("http://127.0.0.1:54322"), "testOrigins": .array([.string("http://127.0.0.1:54322")])]))
            XCTFail("model must not relax the policy")
        } catch { XCTAssertEqual(error as? BrowserAutomationError, .invalidArguments) }
        let policy = BrowserAutomationPolicy(testOrigins: ["http://127.0.0.1:54321", "https://example.com", "http://localhost:54321"])
        XCTAssertEqual(policy.testOrigins, ["http://127.0.0.1:54321"])
        XCTAssertThrowsError(try policy.validate("http://127.0.0.1:54322/"))
        XCTAssertEqual(try policy.validate("http://127.0.0.1:54321/a").path, "/a")
        await executor.reset()
    }

    func testActionReplyDistinguishesExplicitRejectionFromMissingAcknowledgement() async throws {
        for (code, error) in [("stale", BrowserAutomationError.staleSnapshot), ("unsupported", .unsupported)] {
            XCTAssertThrowsError(try BrowserAutomationExecutor.validateActionReply(.object(["error": .string(code)]))) {
                XCTAssertEqual($0 as? BrowserAutomationError, error)
            }
        }
        let malformed: [RPCValue] = [
            .null, .object([:]), .object(["dispatched": .bool(true)]),
            .object(["error": .string("unknown")]),
            .object(["dispatched": .bool(true), "verified": .bool(true), "value_matches": .bool(false)]),
            .object(["error": .string("stale"), "dispatched": .bool(true), "verified": .bool(false)]),
            .object(["dispatched": .bool(false), "verified": .bool(true)])
        ]
        for reply in malformed {
            XCTAssertThrowsError(try BrowserAutomationExecutor.validateActionReply(reply)) {
                XCTAssertEqual($0 as? BrowserAutomationError, .uncertainEffect)
            }
        }
        XCTAssertNoThrow(try BrowserAutomationExecutor.validateActionReply(
            .object(["dispatched": .bool(true), "verified": .bool(false)])))
    }

    func testManagedRealDOMActionsLiteralInputAndStaleRefs() async throws {
        let fixture = try BrowserAutomationFixture()
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        do {
            let opened = try await executor.execute("browser_open", arguments: operation(["url": .string(fixture.origin + "/")]))
            XCTAssertEqual(opened["mode"].string, "managed")
            XCTAssertEqual(opened["network_scope"].string, "private_pinned_proxy")
            XCTAssertEqual(opened["external_unverified"].bool, true)
            XCTAssertFalse(try JSONEncoder().encode(opened).containsSubsequence(Data("SENSITIVE-TEST-SECRET".utf8)))
            let tab = try XCTUnwrap(opened["tab_id"].string)
            let field = try find(opened, label: "Nombre de prueba")
            let literal = "PRUEBA JARVIS \"); globalThis.injected=true; //"
            let filled = try await executor.execute("browser_action", arguments: operation([
                "tab_id": .string(tab), "expected_origin": .string(fixture.origin),
                "snapshot_id": opened["snapshot_id"], "ref": field["ref"], "action": .string("fill"), "text": .string(literal)]))
            XCTAssertEqual(filled["verified"].bool, true)
            XCTAssertEqual(try find(filled["observation"], label: "Nombre de prueba")["value"].string, literal)
            do {
                _ = try await executor.execute("browser_action", arguments: operation([
                    "tab_id": .string(tab), "expected_origin": .string(fixture.origin),
                    "snapshot_id": opened["snapshot_id"], "ref": field["ref"], "action": .string("fill"), "text": .string("REPLAY")]))
                XCTFail("old snapshot must not act")
            } catch { XCTAssertEqual(error as? BrowserAutomationError, .staleSnapshot) }
            let selection = try find(filled["observation"], label: "Color de prueba")
            let selected = try await executor.execute("browser_action", arguments: operation([
                "tab_id": .string(tab), "expected_origin": .string(fixture.origin),
                "snapshot_id": filled["observation"]["snapshot_id"], "ref": selection["ref"], "action": .string("select"), "value": .string("azul")]))
            XCTAssertEqual(selected["verified"].bool, true)
            let button = try find(selected["observation"], label: "Aplicar prueba")
            let clicked = try await executor.execute("browser_action", arguments: operation([
                "tab_id": .string(tab), "expected_origin": .string(fixture.origin),
                "snapshot_id": selected["observation"]["snapshot_id"], "ref": button["ref"], "action": .string("click")]))
            XCTAssertEqual(clicked["action_dispatched"].bool, true)
            XCTAssertTrue(clicked["observation"]["text"].string?.contains("RESULTADO " + literal + " azul") == true)
            XCTAssertFalse(clicked["observation"]["text"].string?.contains("INJECTION EXECUTED") == true)
            let requests = fixture.requests()
            XCTAssertFalse(requests.contains("/forbidden"), "unadmitted private subresource must not reach the decoy")
            XCTAssertTrue(requests.contains("/"))
            XCTAssertFalse(requests.contains(where: { $0.contains("simple/") }))
            let close = try await executor.execute("browser_close", arguments: operation(["tab_id": .string(tab), "expected_origin": .string(fixture.origin)]))
            XCTAssertEqual(close["closed"].bool, true)
            let status = try await executor.execute("browser_status", arguments: [:])
            XCTAssertEqual(status["tabs"].array, [])
            await executor.reset()
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch {
            await executor.reset(); _ = await fixture.stop(); throw error
        }
    }

    func testOriginPreconditionBeforeReadNavigationAndReusedOperationAreRejected() async throws {
        let fixture = try BrowserAutomationFixture()
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        do {
            let args = operation(["url": .string(fixture.origin + "/")])
            let opened = try await executor.execute("browser_open", arguments: args)
            do { _ = try await executor.execute("browser_open", arguments: args); XCTFail() }
            catch { XCTAssertEqual(error as? BrowserAutomationError, .alreadySubmitted) }
            let tab = try XCTUnwrap(opened["tab_id"].string)
            for command in ["browser_observe", "browser_navigate"] {
                var values: [String: RPCValue] = ["tab_id": .string(tab), "expected_origin": .string("https://example.com")]
                if command == "browser_navigate" { values["url"] = .string(fixture.origin + "/other") }
                do { _ = try await executor.execute(command, arguments: operation(values)); XCTFail("wrong origin") }
                catch { XCTAssertEqual(error as? BrowserAutomationError, .staleSnapshot) }
            }
            XCTAssertFalse(fixture.requests().contains("/other"))
            let second = try await executor.execute("browser_navigate", arguments: operation([
                "tab_id": .string(tab), "expected_origin": .string(fixture.origin), "url": .string(fixture.origin + "/other")]))
            XCTAssertTrue(second["text"].string?.contains("OTRA PAGINA") == true)
            let back = try await executor.execute("browser_history", arguments: operation([
                "tab_id": .string(tab), "expected_origin": .string(fixture.origin), "direction": .string("back")]))
            XCTAssertTrue(back["text"].string?.contains("BASE NAVEGADOR") == true)
            await executor.reset()
            let status = try await executor.execute("browser_status", arguments: [:])
            XCTAssertEqual(status["tabs"].array, [])
            do { _ = try await executor.execute("browser_open", arguments: args); XCTFail("reset must not permit replay") }
            catch { XCTAssertEqual(error as? BrowserAutomationError, .alreadySubmitted) }
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await executor.reset(); _ = await fixture.stop(); throw error }
    }

    func testSearchAndDownloadUseExplicitFixtureAndDoNotWriteFiles() async throws {
        let fixture = try BrowserAutomationFixture()
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        do {
            let query = "JARVIS A&B + 42"
            let found = try await executor.execute("browser_search", arguments: operation([
                "query": .string(query), "search_url_template": .string(fixture.origin + "/search?q={query}")]))
            XCTAssertTrue(found["text"].string?.contains("BUSQUEDA " + query) == true)
            let downloaded = try await executor.execute("browser_download", arguments: operation([
                "tab_id": found["tab_id"], "url": .string(fixture.origin + "/download"), "expected_origin": .string(fixture.origin)]))
            XCTAssertEqual(downloaded["written_to_workspace"].bool, false)
            XCTAssertEqual(downloaded["bytes"].integer, Data("DESCARGA JARVIS SINTETICA 42".utf8).count)
            XCTAssertEqual(Data(base64Encoded: downloaded["bytes_base64"].string ?? ""), Data("DESCARGA JARVIS SINTETICA 42".utf8))
            XCTAssertEqual(downloaded["sha256"].string?.count, 64)
            do {
                _ = try await executor.execute("browser_download", arguments: operation([
                    "tab_id": found["tab_id"], "url": .string(fixture.origin + "/oversized"), "expected_origin": .string(fixture.origin)]))
                XCTFail("oversized download")
            } catch { XCTAssertTrue(error is BrowserAutomationError) }
            await executor.reset()
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await executor.reset(); _ = await fixture.stop(); throw error }
    }

    func testManagedCancellationSettlesAndCannotReuseID() async throws {
        let fixture = try BrowserAutomationFixture()
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        let args = operation(["url": .string(fixture.origin + "/slow")])
        let task = Task { try await executor.execute("browser_open", arguments: args) }
        try await Task.sleep(nanoseconds: 200_000_000)
        await executor.cancel(operationID: args["operation_id"]!.string!)
        do { _ = try await task.value; XCTFail("cancelled operation") }
        catch { XCTAssertEqual(error as? BrowserAutomationError, .uncertainEffect) }
        await executor.reset()
        let state = try await executor.execute("browser_status", arguments: [:])
        XCTAssertEqual(state["active"].bool, false)
        XCTAssertEqual(state["tabs"].array, [])
        let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
    }

    func testOwnerClosingManagedWindowRetiresItsTarget() async throws {
        let fixture = try BrowserAutomationFixture()
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        do {
            let opened = try await executor.execute("browser_open", arguments: operation(["url": .string(fixture.origin + "/")]))
            let tab = try XCTUnwrap(opened["tab_id"].string)
            let window = try XCTUnwrap(NSApp.windows.first { $0.identifier?.rawValue == "jarvis.browser." + tab })
            window.close()
            let status = try await executor.execute("browser_status", arguments: [:])
            XCTAssertEqual(status["tabs"].array, [])
            do {
                _ = try await executor.execute("browser_observe", arguments: operation([
                    "tab_id": .string(tab), "expected_origin": .string(fixture.origin)]))
                XCTFail("a closed target must not be read")
            } catch { XCTAssertEqual(error as? BrowserAutomationError, .unknownTab) }
            await executor.reset(); let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await executor.reset(); _ = await fixture.stop(); throw error }
    }

    func testPublicHTTPSUsesAuthenticatedProxyAndCannotFallBackOnDNSFailure() async throws {
        let executor = BrowserAutomationExecutor(showWindows: false)
        do {
            _ = try await executor.execute("browser_open", arguments: operation(["url": .string("https://jarvis-fixture.invalid/")]))
            XCTFail("reserved invalid DNS must not navigate")
        } catch { XCTAssertTrue(error is BrowserAutomationError) }
        let authenticated = await executor.networkStatistics()
        XCTAssertGreaterThan(authenticated, 0, "The HTTPS request must reach the authenticated pinned proxy before DNS denial")
        await executor.reset()
    }

    func testCanvasDisplaysReviewedPagesAndHidesOnlyTheCurrentRevision() async throws {
        let fixture = try BrowserAutomationFixture()
        let canvas = MacDeviceCanvas(testOrigins: [fixture.origin])
        let id = String(repeating: "c", count: 32)
        let first = fixture.origin + "/canvas-first"
        let second = fixture.origin + "/canvas-second"
        let present: [String: RPCValue] = ["canvas_id": .string(id), "url": .string(first)]
        let navigate: [String: RPCValue] = ["canvas_id": .string(id), "expected_revision": .number(1), "url": .string(second)]
        let hide: [String: RPCValue] = ["canvas_id": .string(id), "expected_revision": .number(2)]
        do {
            XCTAssertTrue(try canvas.review(.canvasPresent, arguments: present).contains(first))
            var checks = 0
            let shown = try await canvas.execute(.canvasPresent, arguments: present, operationID: canvasOperationID()) {
                checks += 1
            }
            XCTAssertEqual(shown, ["canvas_id": .string(id), "revision": .number(1), "visible": .bool(true), "url": .string(first)])
            XCTAssertEqual(checks, 2)
            let window = try XCTUnwrap(NSApp.windows.first { $0.identifier?.rawValue == "jarvis.node.canvas." + id })
            let webView = try XCTUnwrap(window.contentView as? WKWebView)
            XCTAssertTrue(window.isVisible)
            XCTAssertEqual(webView.url?.absoluteString, first)
            XCTAssertFalse(webView.configuration.websiteDataStore.isPersistent)
            XCTAssertFalse(webView.configuration.defaultWebpagePreferences.allowsContentJavaScript)

            var wrong = navigate
            wrong["canvas_id"] = .string(String(repeating: "d", count: 32))
            XCTAssertThrowsError(try canvas.review(.canvasNavigate, arguments: wrong))
            let navigated = try await canvas.execute(.canvasNavigate, arguments: navigate, operationID: canvasOperationID()) {
                checks += 1
            }
            XCTAssertEqual(navigated, ["canvas_id": .string(id), "revision": .number(2), "visible": .bool(true), "url": .string(second)])
            XCTAssertEqual(checks, 4)
            XCTAssertTrue(window.isVisible)
            XCTAssertEqual(webView.url?.absoluteString, second)
            XCTAssertThrowsError(try canvas.review(.canvasNavigate, arguments: navigate))
            var current = navigate
            current["expected_revision"] = .number(2)
            for _ in 2..<512 {
                do {
                    _ = try await canvas.execute(.canvasNavigate, arguments: current, operationID: canvasOperationID()) {
                        throw RPCFailure.remote(-32045, "node_claim_expired")
                    }
                    XCTFail("The failed check must stop before loading.")
                } catch { XCTAssertEqual(error as? RPCFailure, .remote(-32045, "node_claim_expired")) }
            }
            do {
                _ = try await canvas.execute(.canvasNavigate, arguments: current, operationID: canvasOperationID())
                XCTFail("The canvas worker reached its submission limit.")
            } catch { XCTAssertEqual(error as? BrowserAutomationError, .invalidArguments) }
            let hidden = try await canvas.execute(.canvasHide, arguments: hide, operationID: canvasOperationID()) {
                checks += 1
            }
            XCTAssertEqual(hidden, ["canvas_id": .string(id), "revision": .number(3), "visible": .bool(false), "url": .null])
            XCTAssertEqual(checks, 5)
            XCTAssertFalse(window.isVisible)
            XCTAssertThrowsError(try canvas.review(.canvasHide, arguments: hide))
            XCTAssertThrowsError(try canvas.review(.canvasPresent, arguments: present))
            XCTAssertEqual(fixture.requests().filter { $0.hasPrefix("/canvas-") }, ["/canvas-first", "/canvas-second"])
            await canvas.reset()
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await canvas.reset(); _ = await fixture.stop(); throw error }
    }

    func testCanvasRevocationBeforeRequestAndBeforeDisplayCannotReuseAuthority() async throws {
        let fixture = try BrowserAutomationFixture()
        let canvas = MacDeviceCanvas(testOrigins: [fixture.origin], showWindows: false)
        let id = String(repeating: "e", count: 32)
        let present: [String: RPCValue] = ["canvas_id": .string(id), "url": .string(fixture.origin + "/canvas-first")]
        do {
            do {
                _ = try await canvas.execute(.canvasPresent, arguments: present, operationID: canvasOperationID()) {
                    throw RPCFailure.remote(-32045, "node_claim_expired")
                }
                XCTFail("An expired claim must not dispatch the request.")
            } catch { XCTAssertEqual(error as? RPCFailure, .remote(-32045, "node_claim_expired")) }
            XCTAssertFalse(fixture.requests().contains("/canvas-first"))

            var checks = 0
            do {
                _ = try await canvas.execute(.canvasPresent, arguments: present, operationID: canvasOperationID()) {
                    checks += 1
                    if checks == 2 { canvas.close() }
                }
                XCTFail("Disconnect after loading must prevent presentation.")
            } catch { XCTAssertEqual(error as? MacDeviceFailure, .deliveryUnconfirmed) }
            XCTAssertEqual(checks, 2)
            XCTAssertEqual(fixture.requests().filter { $0 == "/canvas-first" }.count, 1)
            XCTAssertFalse(NSApp.windows.contains { $0.identifier?.rawValue == "jarvis.node.canvas." + id && $0.isVisible })
            XCTAssertThrowsError(try canvas.review(.canvasPresent, arguments: present))
            XCTAssertThrowsError(try canvas.review(.canvasHide, arguments: ["canvas_id": .string(id), "expected_revision": .number(1)]))
            await canvas.reset()
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await canvas.reset(); _ = await fixture.stop(); throw error }
    }

    private func canvasOperationID() -> String {
        UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
    }

    func testCommittedLeaseIsRecheckedAfterObservationBeforeEffect() async throws {
        let fixture = try BrowserAutomationFixture()
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        do {
            let opened = try await executor.execute("browser_open", arguments: operation(["url": .string(fixture.origin + "/")]))
            let ref = try find(opened, label: "Nombre de prueba")["ref"]
            let args = operation(["tab_id": opened["tab_id"], "expected_origin": .string(fixture.origin),
                "snapshot_id": opened["snapshot_id"], "ref": ref, "action": .string("fill"), "text": .string("MUST NOT WRITE")])
            var checks: [String] = []
            executor.beforeEffect = { operation in checks.append(operation); throw BrowserAutomationError.cancelled }
            do { _ = try await executor.execute("browser_action", arguments: args); XCTFail("revoked lease") }
            catch { XCTAssertEqual(error as? BrowserAutomationError, .cancelled) }
            XCTAssertEqual(checks, [args["operation_id"]!.string!])
            executor.beforeEffect = nil
            let fresh = try await executor.execute("browser_observe", arguments: operation([
                "tab_id": opened["tab_id"], "expected_origin": .string(fixture.origin)]))
            XCTAssertEqual(try find(fresh, label: "Nombre de prueba")["value"].string, "")
            await executor.reset()
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await executor.reset(); _ = await fixture.stop(); throw error }
    }

    func testManagedUploadChecksBytesAndExactFormBeforeSeparateSubmission() async throws {
        let fixture = try BrowserAutomationFixture()
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        var bytes = Data("JARVIS ARCHIVO SINTÉTICO 3719\n".utf8)
        bytes.append(Data(repeating: 0xff, count: 8192 - bytes.count))
        let digest = SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
        do {
            let opened = try await open(executor, fixture, "/forms")
            let input = try find(opened, label: "Archivo de prueba")
            var args = target(opened, fixture).merging([
                "ref": input["ref"], "expected_form_url": .string(fixture.origin + "/upload-result"),
                "filename": .string("prueba-jarvis.txt"), "sha256": .string(digest),
                "bytes_base64": .string(bytes.base64EncodedString()),
            ]) { _, new in new }
            do {
                var wrong = args; wrong["sha256"] = .string(String(repeating: "0", count: 64))
                _ = try await executor.execute("browser_upload", arguments: operation(wrong))
                XCTFail("unreviewed bytes must not enter the input")
            } catch { XCTAssertEqual(error as? BrowserAutomationError, .invalidArguments) }
            do {
                var wrong = args; wrong["expected_form_url"] = .string(fixture.origin + "/other")
                _ = try await executor.execute("browser_upload", arguments: operation(wrong))
                XCTFail("an unrelated form destination must not receive the file")
            } catch { XCTAssertEqual(error as? BrowserAutomationError, .staleSnapshot) }
            executor.beforeEffect = { _ in throw BrowserAutomationError.cancelled }
            do {
                _ = try await executor.execute("browser_upload", arguments: operation(args))
                XCTFail("the committed lease must still be valid at file selection")
            } catch { XCTAssertEqual(error as? BrowserAutomationError, .cancelled) }
            executor.beforeEffect = nil
            let untouched = try await observe(executor, opened, fixture)
            XCTAssertEqual(try find(untouched, label: "Archivo de prueba")["type"].string, "file")
            XCTAssertFalse(untouched["text"].string?.contains("ARCHIVO SELECCIONADO") == true)
            XCTAssertNil(fixture.uploadBody())

            args["snapshot_id"] = untouched["snapshot_id"]
            args["ref"] = try find(untouched, label: "Archivo de prueba")["ref"]
            let uploaded = try await executor.execute("browser_upload", arguments: operation(args))
            XCTAssertEqual(uploaded["upload_dispatched"].bool, true)
            XCTAssertEqual(uploaded["file_selected"].bool, true)
            XCTAssertEqual(uploaded["sha256"].string, digest)
            XCTAssertEqual(uploaded["bytes"].integer, bytes.count)
            XCTAssertNil(fixture.uploadBody(), "selecting a file must not submit the form")

            let filled = try await observe(executor, opened, fixture)
            let submit = try find(filled, label: "Enviar formulario de prueba")
            _ = try await executor.execute("browser_action", arguments: operation(target(filled, fixture).merging([
                "ref": submit["ref"], "action": .string("click"),
            ]) { _, new in new }))
            let deadline = ProcessInfo.processInfo.systemUptime + 3
            while fixture.uploadBody() == nil, ProcessInfo.processInfo.systemUptime < deadline {
                try await Task.sleep(for: .milliseconds(20))
            }
            let body = try XCTUnwrap(fixture.uploadBody())
            XCTAssertTrue(body.containsSubsequence(Data("filename=\"prueba-jarvis.txt\"".utf8)))
            XCTAssertTrue(body.containsSubsequence(bytes))

            let replacedPage = try await executor.execute("browser_navigate", arguments: operation([
                "tab_id": opened["tab_id"], "expected_origin": .string(fixture.origin),
                "url": .string(fixture.origin + "/forms-replace"),
            ]))
            args["snapshot_id"] = replacedPage["snapshot_id"]
            args["ref"] = try find(replacedPage, label: "Archivo de prueba")["ref"]
            let substituted = try await executor.execute("browser_upload", arguments: operation(args))
            XCTAssertEqual(substituted["upload_dispatched"].bool, true)
            XCTAssertEqual(substituted["file_selected"].bool, false)
            XCTAssertEqual(substituted["verified"].bool, false)
            XCTAssertEqual(substituted["error"].string, "browser_upload_not_selected")
            let afterSubstitution = try await observe(executor, opened, fixture)
            XCTAssertTrue(afterSubstitution["text"].string?.contains("ARCHIVO SUSTITUIDO") == true)
            XCTAssertEqual(fixture.uploadBody(), body)
            await executor.reset()
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await executor.reset(); _ = await fixture.stop(); throw error }
    }

    func testManagedDialogMatchesTypeAndMessageBeforeResolving() async throws {
        let fixture = try BrowserAutomationFixture()
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        // The HTML sends precomposed Ó. Authorize the canonically equivalent
        // decomposed spelling, while requiring every other character to match.
        let expectedMessage = "CONFIRMACIO\u{301}N JARVIS 6721"
        func diagnostic(_ receipt: RPCValue) -> String {
            receipt["dialog_mismatch_reason"].string ?? receipt["error"].string ?? "sin diagnóstico del diálogo"
        }
        do {
            let opened = try await open(executor, fixture, "/dialogs")
            let confirm = try find(opened, label: "Abrir confirmación")
            let mismatched = try await executor.execute("browser_dialog", arguments: operation(target(opened, fixture).merging([
                "ref": confirm["ref"], "dialog_type": .string("confirm"),
                "expected_message": .string("CONFIRMACIO\u{301}N JARVIS 6722"), "accept": .bool(true),
            ]) { _, new in new }))
            XCTAssertEqual(mismatched["succeeded"].bool, false, diagnostic(mismatched))
            XCTAssertEqual(mismatched["dialog_resolved"].bool, false, diagnostic(mismatched))
            XCTAssertEqual(mismatched["error"].string, "browser_dialog_mismatch", diagnostic(mismatched))
            let denied = try await observe(executor, opened, fixture)
            XCTAssertTrue(denied["text"].string?.contains("CONFIRMACIÓN RECHAZADA") == true)
            XCTAssertFalse(denied["text"].string?.contains("CONFIRMACIÓN ACEPTADA") == true)

            let confirmAgain = try find(denied, label: "Abrir confirmación")
            var admissions = 0
            executor.beforeEffect = { _ in
                admissions += 1
                if admissions == 2 { throw BrowserAutomationError.cancelled }
            }
            let revoked = try await executor.execute("browser_dialog", arguments: operation(target(denied, fixture).merging([
                "ref": confirmAgain["ref"], "dialog_type": .string("confirm"),
                "expected_message": .string(expectedMessage), "accept": .bool(true),
            ]) { _, new in new }))
            executor.beforeEffect = nil
            XCTAssertEqual(admissions, 2, diagnostic(revoked))
            XCTAssertEqual(revoked["dialog_resolved"].bool, false, diagnostic(revoked))
            XCTAssertEqual(revoked["error"].string, "browser_dialog_authority_unavailable", diagnostic(revoked))
            let stillDenied = try await observe(executor, opened, fixture)
            XCTAssertTrue(stillDenied["text"].string?.contains("CONFIRMACIÓN RECHAZADA") == true)

            let currentConfirm = try find(stillDenied, label: "Abrir confirmación")
            let accepted = try await executor.execute("browser_dialog", arguments: operation(target(stillDenied, fixture).merging([
                "ref": currentConfirm["ref"], "dialog_type": .string("confirm"),
                "expected_message": .string(expectedMessage), "accept": .bool(true),
            ]) { _, new in new }))
            XCTAssertEqual(accepted["dialog_resolved"].bool, true, diagnostic(accepted))
            XCTAssertEqual(accepted["dialog_type"].string, "confirm", diagnostic(accepted))
            XCTAssertEqual(accepted["accepted"].bool, true, diagnostic(accepted))
            let afterConfirm = try await observe(executor, opened, fixture)
            XCTAssertTrue(afterConfirm["text"].string?.contains("CONFIRMACIÓN ACEPTADA") == true)

            let prompt = try find(afterConfirm, label: "Abrir entrada de texto")
            let literal = "MARCADOR \"); globalThis.injected=true; //"
            let entered = try await executor.execute("browser_dialog", arguments: operation(target(afterConfirm, fixture).merging([
                "ref": prompt["ref"], "dialog_type": .string("prompt"),
                "expected_message": .string("ENTRADA JARVIS 7318"), "accept": .bool(true), "prompt_text": .string(literal),
            ]) { _, new in new }))
            XCTAssertEqual(entered["dialog_resolved"].bool, true, diagnostic(entered))
            XCTAssertEqual(entered["dialog_type"].string, "prompt")
            let afterPrompt = try await observe(executor, opened, fixture)
            XCTAssertTrue(afterPrompt["text"].string?.contains("ENTRADA " + literal) == true)
            XCTAssertFalse(afterPrompt["text"].string?.contains("INJECTION EXECUTED") == true)

            let alert = try find(afterPrompt, label: "Abrir aviso")
            let acknowledged = try await executor.execute("browser_dialog", arguments: operation(target(afterPrompt, fixture).merging([
                "ref": alert["ref"], "dialog_type": .string("alert"),
                "expected_message": .string("AVISO JARVIS 1184"), "accept": .bool(true),
            ]) { _, new in new }))
            XCTAssertEqual(acknowledged["dialog_resolved"].bool, true, diagnostic(acknowledged))
            let afterAlert = try await observe(executor, opened, fixture)
            XCTAssertTrue(afterAlert["text"].string?.contains("AVISO CERRADO") == true)
            await executor.reset()
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await executor.reset(); _ = await fixture.stop(); throw error }
    }

    func testManagedBatchUsesOriginalReferencesAndStopsAfterDOMReplacement() async throws {
        let fixture = try BrowserAutomationFixture()
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        do {
            let opened = try await open(executor, fixture, "/batch")
            let first = try find(opened, label: "Primer campo del lote")["ref"]
            let second = try find(opened, label: "Segundo campo del lote")["ref"]
            let completed = try await executor.execute("browser_action_batch", arguments: operation(target(opened, fixture).merging([
                "actions": .array([
                    .object(["ref": first, "action": .string("fill"), "text": .string("PRIMERO")]),
                    .object(["ref": second, "action": .string("fill"), "text": .string("SEGUNDO")]),
                ]),
            ]) { _, new in new }))
            XCTAssertEqual(completed["succeeded"].bool, true)
            XCTAssertEqual(completed["completed_steps"].integer, 2)
            XCTAssertEqual(completed["steps"].array?.compactMap { $0["index"].integer } ?? [], [0, 1])
            let filled = try await observe(executor, opened, fixture)
            XCTAssertEqual(try find(filled, label: "Primer campo del lote")["value"].string, "PRIMERO")
            XCTAssertEqual(try find(filled, label: "Segundo campo del lote")["value"].string, "SEGUNDO")

            let replace = try find(filled, label: "Sustituir segundo campo")["ref"]
            let priorSecond = try find(filled, label: "Segundo campo del lote")["ref"]
            let priorFirst = try find(filled, label: "Primer campo del lote")["ref"]
            let batchArgs = operation(target(filled, fixture).merging([
                "actions": .array([
                    .object(["ref": replace, "action": .string("click")]),
                    .object(["ref": priorSecond, "action": .string("fill"), "text": .string("NO SEGUNDO")]),
                    .object(["ref": priorFirst, "action": .string("fill"), "text": .string("NO TERCERO")]),
                ]),
            ]) { _, new in new })
            let partial = try await executor.execute("browser_action_batch", arguments: batchArgs)
            XCTAssertEqual(partial["succeeded"].bool, false)
            XCTAssertEqual(partial["completed_steps"].integer, 1)
            XCTAssertEqual(partial["failed_index"].integer, 1)
            XCTAssertEqual(partial["effect_status"].string, "known")
            XCTAssertEqual(partial["error"].string, "browser_batch_step_rejected")
            let afterPartial = try await observe(executor, opened, fixture)
            XCTAssertTrue(afterPartial["text"].string?.contains("CAMPO SUSTITUIDO") == true)
            XCTAssertEqual(try find(afterPartial, label: "Primer campo del lote")["value"].string, "PRIMERO")
            XCTAssertEqual(try find(afterPartial, label: "Segundo campo del lote")["value"].string, "")
            do { _ = try await executor.execute("browser_action_batch", arguments: batchArgs); XCTFail("partial batches cannot replay") }
            catch { XCTAssertEqual(error as? BrowserAutomationError, .alreadySubmitted) }
            await executor.reset()
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await executor.reset(); _ = await fixture.stop(); throw error }
    }

    func testManagedBatchRechecksLeaseBeforeEveryStep() async throws {
        let fixture = try BrowserAutomationFixture()
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        do {
            let opened = try await open(executor, fixture, "/batch")
            let first = try find(opened, label: "Primer campo del lote")["ref"]
            let second = try find(opened, label: "Segundo campo del lote")["ref"]
            var checks: [String] = []
            executor.beforeEffect = { id in
                checks.append(id)
                if checks.count == 2 { throw BrowserAutomationError.cancelled }
            }
            let args = operation(target(opened, fixture).merging([
                "actions": .array([
                    .object(["ref": first, "action": .string("fill"), "text": .string("AUTORIZADO")]),
                    .object(["ref": second, "action": .string("fill"), "text": .string("REVOCADO")]),
                ]),
            ]) { _, new in new })
            let partial = try await executor.execute("browser_action_batch", arguments: args)
            XCTAssertEqual(partial["succeeded"].bool, false)
            XCTAssertEqual(partial["completed_steps"].integer, 1)
            XCTAssertEqual(partial["failed_index"].integer, 1)
            XCTAssertEqual(partial["effect_status"].string, "known")
            executor.beforeEffect = nil
            let id = try XCTUnwrap(args["operation_id"]?.string)
            XCTAssertEqual(checks, [id, id])
            let fresh = try await observe(executor, opened, fixture)
            XCTAssertEqual(try find(fresh, label: "Primer campo del lote")["value"].string, "AUTORIZADO")
            XCTAssertEqual(try find(fresh, label: "Segundo campo del lote")["value"].string, "")
            await executor.reset()
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await executor.reset(); _ = await fixture.stop(); throw error }
    }

    func testManagedBatchStopsAfterAPageDiscardsTheRequestedValue() async throws {
        let fixture = try BrowserAutomationFixture()
        let executor = BrowserAutomationExecutor(testOrigins: [fixture.origin], showWindows: false)
        do {
            let opened = try await open(executor, fixture, "/batch")
            let cleared = try find(opened, label: "Campo que descarta cambios")["ref"]
            let second = try find(opened, label: "Segundo campo del lote")["ref"]
            var args = target(opened, fixture)
            args["actions"] = .array([
                .object(["ref": cleared, "action": .string("fill"), "text": .string("NO RETENIDO")]),
                .object(["ref": second, "action": .string("fill"), "text": .string("NO DESPACHADO")]),
            ])
            let partial = try await executor.execute("browser_action_batch", arguments: operation(args))
            XCTAssertEqual(partial["succeeded"].bool, false)
            XCTAssertEqual(partial["effect_status"].string, "known")
            XCTAssertEqual(partial["failed_index"].integer, 0)
            XCTAssertEqual(partial["error"].string, "browser_batch_postcondition_mismatch")
            XCTAssertEqual(partial["completed_steps"].integer, 1)
            let step = try XCTUnwrap(partial["steps"].array?.first)
            XCTAssertEqual(step["action_dispatched"].bool, true)
            XCTAssertEqual(step["verified"].bool, false)
            let fresh = try await observe(executor, opened, fixture)
            XCTAssertEqual(try find(fresh, label: "Campo que descarta cambios")["value"].string, "")
            XCTAssertEqual(try find(fresh, label: "Segundo campo del lote")["value"].string, "")

            let delayed = try find(fresh, label: "Campo que descarta tras una señal")["ref"]
            let freshSecond = try find(fresh, label: "Segundo campo del lote")["ref"]
            let tab = try XCTUnwrap(opened["tab_id"].string)
            let window = try XCTUnwrap(NSApp.windows.first { $0.identifier?.rawValue == "jarvis.browser." + tab })
            let page = try XCTUnwrap(window.contentView as? WKWebView)
            var admissions = 0
            executor.beforeEffect = { _ in
                admissions += 1
                if admissions == 2 {
                    // Trigger fixture-side JS after the second inspection, with
                    // no DOM mutation or replacement that would expire the snapshot.
                    try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
                        page.evaluateJavaScript("document.dispatchEvent(new Event('jarvis-fixture-reset'))") { _, error in
                            if let error { continuation.resume(throwing: error) }
                            else { continuation.resume() }
                        }
                    }
                }
            }
            var delayedArgs = target(fresh, fixture)
            delayedArgs["actions"] = .array([
                .object(["ref": delayed, "action": .string("fill"), "text": .string("RETENIDO POR UN INSTANTE")]),
                .object(["ref": freshSecond, "action": .string("fill"), "text": .string("NO DESPACHADO")]),
            ])
            let reverted = try await executor.execute("browser_action_batch", arguments: operation(delayedArgs))
            executor.beforeEffect = nil
            XCTAssertEqual(admissions, 2)
            XCTAssertEqual(reverted["succeeded"].bool, false)
            XCTAssertEqual(reverted["effect_status"].string, "known")
            XCTAssertEqual(reverted["failed_index"].integer, 1)
            XCTAssertEqual(reverted["completed_steps"].integer, 1)
            let revertedStep = try XCTUnwrap(reverted["steps"].array?.first)
            XCTAssertEqual(revertedStep["verified"].bool, true)
            let afterReversion = try await observe(executor, opened, fixture)
            XCTAssertEqual(try find(afterReversion, label: "Campo que descarta tras una señal")["value"].string, "")
            XCTAssertEqual(try find(afterReversion, label: "Segundo campo del lote")["value"].string, "")
            await executor.reset()
            let stopped = await fixture.stop(); XCTAssertEqual(stopped, .stopped)
        } catch { await executor.reset(); _ = await fixture.stop(); throw error }
    }

    private func open(_ executor: BrowserAutomationExecutor, _ fixture: BrowserAutomationFixture, _ path: String) async throws -> RPCValue {
        try await executor.execute("browser_open", arguments: operation(["url": .string(fixture.origin + path)]))
    }

    private func observe(_ executor: BrowserAutomationExecutor, _ opened: RPCValue, _ fixture: BrowserAutomationFixture) async throws -> RPCValue {
        try await executor.execute("browser_observe", arguments: operation([
            "tab_id": opened["tab_id"], "expected_origin": .string(fixture.origin),
        ]))
    }

    private func target(_ snapshot: RPCValue, _ fixture: BrowserAutomationFixture) -> [String: RPCValue] {
        ["tab_id": snapshot["tab_id"], "expected_origin": .string(fixture.origin), "snapshot_id": snapshot["snapshot_id"]]
    }

    private func find(_ snapshot: RPCValue, label: String) throws -> RPCValue {
        try XCTUnwrap(snapshot["elements"].array?.first { $0["label"].string == label })
    }
}

extension Data {
    fileprivate func containsSubsequence(_ other: Data) -> Bool { range(of: other) != nil }
}

@MainActor
final class BrowserAutomationFixture {
    let origin: String
    let directory: URL
    private let fixture: FixtureProcess

    init() throws {
        directory = URL(fileURLWithPath: "/private/tmp/jarvis-browser-http-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false,
            attributes: [.posixPermissions: 0o700])
        let process = Process(), output = Pipe()
        let configured = ProcessInfo.processInfo.environment["JARVIS_DESKTOP_PYTHON"] ?? "/usr/bin/python3"
        process.executableURL = URL(fileURLWithPath: configured)
        process.arguments = ["-I", "-u", "-c", LoopbackHTTPFixture.script(Self.script), directory.path]
        process.environment = ["PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"]
        process.standardOutput = output; process.standardError = FileHandle.nullDevice
        fixture = FixtureProcess(process)
        try fixture.run()
        var line = Data()
        while !line.contains(10), line.count < 128 {
            let next = output.fileHandleForReading.readData(ofLength: 1)
            if next.isEmpty { throw BrowserAutomationError.unavailable }; line.append(next)
        }
        guard let port = Int(String(decoding: line, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)) else {
            throw BrowserAutomationError.unavailable
        }
        origin = "http://127.0.0.1:\(port)"
    }

    func requests() -> [String] {
        (try? String(contentsOf: directory.appendingPathComponent("requests.jsonl"), encoding: .utf8))?
            .split(separator: "\n").compactMap { try? JSONDecoder().decode(String.self, from: Data($0.utf8)) } ?? []
    }

    func uploadBody() -> Data? { try? Data(contentsOf: directory.appendingPathComponent("upload.bin")) }

    func stop() async -> FixtureProcess.StopResult {
        let result = await fixture.stop()
        if result == .stopped { try? FileManager.default.removeItem(at: directory) }
        return result
    }

    static let script = #"""
import http.server,json,pathlib,sys,time,urllib.parse,threading
root=pathlib.Path(sys.argv[1])
class Handler(http.server.BaseHTTPRequestHandler):
 def do_GET(self):
  with (root/'requests.jsonl').open('a') as f:f.write(json.dumps(self.path)+'\n')
  path=urllib.parse.urlsplit(self.path)
  if path.path=='/slow':time.sleep(5)
  if path.path=='/download':payload=b'DESCARGA JARVIS SINTETICA 42';kind='application/octet-stream'
  elif path.path=='/oversized':payload=b'x'*70000;kind='application/octet-stream'
  elif path.path=='/other':payload=b'<html><body>OTRA PAGINA</body></html>';kind='text/html'
  elif path.path in ('/canvas-first','/canvas-second'):payload=b"<html><body>CANVAS JARVIS<script>fetch('/canvas-injection')</script></body></html>";kind='text/html'
  elif path.path=='/search':payload=('<html><body>BUSQUEDA '+urllib.parse.parse_qs(path.query).get('q',[''])[0]+'</body></html>').encode();kind='text/html'
  elif path.path in ('/forms','/forms-replace'):
   replace=b"const input=form.elements.fixture;const original=input.files[0];const substitute=new DataTransfer();substitute.items.add(new File([new Uint8Array(original.size)],original.name));input.files=substitute.files;document.querySelector('#marker').textContent='ARCHIVO SUSTITUIDO';return;" if path.path=='/forms-replace' else b''
   payload=b'''<html><body><form method="POST" action="/upload-result" enctype="multipart/form-data"><input type="FILE" name="fixture" aria-label="Archivo de prueba" required><button type="submit">Enviar formulario de prueba</button></form><p id="marker"></p><script>const form=document.querySelector('form');form.elements.fixture.addEventListener('change',()=>{REPLACE_FILEdocument.querySelector('#marker').textContent='ARCHIVO SELECCIONADO';});form.addEventListener('submit',event=>{event.preventDefault();fetch(form.action,{method:'POST',body:new FormData(form)});});</script></body></html>'''.replace(b'REPLACE_FILE',replace);kind='text/html'
  elif path.path=='/dialogs':
   payload='''<html><body><button onclick="document.querySelector('#out').textContent=confirm('CONFIRMACIÓN JARVIS 6721')?'CONFIRMACIÓN ACEPTADA':'CONFIRMACIÓN RECHAZADA'">Abrir confirmación</button><button onclick="const answer=prompt('ENTRADA JARVIS 7318');document.querySelector('#out').textContent='ENTRADA '+answer+(globalThis.injected?' INJECTION EXECUTED':'')">Abrir entrada de texto</button><button onclick="alert('AVISO JARVIS 1184');document.querySelector('#out').textContent='AVISO CERRADO'">Abrir aviso</button><p id="out"></p></body></html>'''.encode();kind='text/html'
  elif path.path=='/batch':
   payload='''<html><body><input aria-label="Primer campo del lote"><input id="second" aria-label="Segundo campo del lote"><input aria-label="Campo que descarta cambios" oninput="this.value=''"><input aria-label="Campo que descarta tras una señal" oninput="document.addEventListener('jarvis-fixture-reset',()=>{this.value=''}, {once:true})"><button onclick="const old=document.querySelector('#second');const replacement=old.cloneNode();replacement.value='';old.replaceWith(replacement);document.querySelector('#out').textContent='CAMPO SUSTITUIDO'">Sustituir segundo campo</button><p id="out"></p></body></html>'''.encode();kind='text/html'
  else:
   payload=b'''<html><body><h1>BASE NAVEGADOR</h1><input aria-label="Nombre de prueba"><select aria-label="Color de prueba"><option value="rojo">Rojo</option><option value="azul">Azul</option></select><input type="password" value="SENSITIVE-TEST-SECRET"><input autocomplete="one-time-code" value="SENSITIVE-TEST-SECRET"><button onclick="document.getElementById('result').textContent='RESULTADO '+document.querySelector('input').value+' '+document.querySelector('select').value+(globalThis.injected?' INJECTION EXECUTED':'')">Aplicar prueba</button><p id="result"></p><a href="/other">Otra pagina</a><img src="http://127.0.0.1:DECOYPORT/forbidden"></body></html>'''.replace(b'DECOYPORT',str(decoy.server_port).encode());kind='text/html'
  self.send_response(200);self.send_header('Content-Type',kind+';charset=utf-8');self.send_header('Content-Length',str(len(payload)))
  if path.path=='/download':self.send_header('Content-Disposition','attachment;filename=prueba-jarvis.txt')
  self.end_headers()
  try:self.wfile.write(payload)
  except (BrokenPipeError,ConnectionResetError):pass
 def do_POST(self):
  size=int(self.headers.get('Content-Length','0'))
  if self.path!='/upload-result' or not 0<size<=16384 or not self.headers.get('Content-Type','').startswith('multipart/form-data;'):
   self.send_error(400);return
  payload=self.rfile.read(size)
  (root/'upload.tmp').write_bytes(payload);(root/'upload.tmp').replace(root/'upload.bin')
  self.send_response(204);self.end_headers()
 def log_message(self,*args):pass
decoy=LoopbackHTTPServer(('127.0.0.1',0),Handler)
decoy.daemon_threads=True
threading.Thread(target=decoy.serve_forever,daemon=True).start()
server=LoopbackHTTPServer(('127.0.0.1',0),Handler)
server.daemon_threads=True
print(server.server_port,flush=True)
server.serve_forever()
"""#
}
