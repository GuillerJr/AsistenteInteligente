import AppKit
import CoreGraphics
import DesktopCore
import Foundation
import SwiftUI
import XCTest
@testable import JarvisApp

private enum ThemeFixture {
    static let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: false)
    static let runID = String(repeating: "b", count: 32)
    static let light: [String: RPCValue] = [
        "background": .string("#FFFDF8"), "foreground": .string("#0D1117"),
        "surface": .string("#FFF6E5"), "surface_foreground": .string("#171E27"),
        "secondary_foreground": .string("#414A55"), "accent": .string("#004a69"),
        "accent_foreground": .string("#FFFFFF"), "border": .string("#BAAAA0"),
    ]
    static let dark: [String: RPCValue] = [
        "background": .string("#141821"), "foreground": .string("#FBF7F0"),
        "surface": .string("#1C2230"), "surface_foreground": .string("#F5F1EC"),
        "secondary_foreground": .string("#C2CBDE"), "accent": .string("#96E7FF"),
        "accent_foreground": .string("#101925"), "border": .string("#4F6479"),
    ]

    static func definition(light: [String: RPCValue] = ThemeFixture.light) -> RPCValue {
        .object(["name": .string("Bahía"), "description": .string("Tema para el perfil sintético"),
                 "font": .string("rounded"), "light": .object(light), "dark": .object(dark)])
    }

    static func status(revision: Int = 1, id: String? = "bahia", mode: String = "system",
                       rows: [RPCValue]? = nil) -> RPCValue {
        .object(["revision": .number(Double(revision)),
                 "selection": .object(["id": id.map(RPCValue.string) ?? .null, "mode": .string(mode)]),
                 "themes": .array(rows ?? [entry("bahia")])])
    }

    static func entry(_ id: String) -> RPCValue {
        .object(["id": .string(id), "definition": definition()])
    }

    static func set(_ id: RPCValue = .string("bahia")) -> [String: RPCValue] {
        ["action": .string("set"), "id": id, "mode": .string("dark"), "expected_revision": .number(1)]
    }

    static func install(_ id: String = "nuevo") -> [String: RPCValue] {
        ["action": .string("import"), "id": .string(id), "expected_revision": .number(1),
         "definition": definition()]
    }

    static func review(_ args: [String: RPCValue], scope: SessionScope = ThemeFixture.scope) -> ProfileThemeReview? {
        ProfileThemeReview(argumentsJSON: ManagementValidation.json(.object(args)), source: scope)
    }

    static func approval(_ args: [String: RPCValue], signed: Bool = true) -> RPCValue {
        .object(["approval_id": .string(String(repeating: "1", count: 32)),
                 "session_id": .string(scope.sessionID), "run_id": .string(runID),
                 "temporary": .bool(false), "tool_name": .string("theme"),
                 "arguments_json": .string(ManagementValidation.json(.object(args))),
                 "digest": .string(String(repeating: "e", count: 64)),
                 "requester_client_id": signed ? .string(String(repeating: "c", count: 64)) : .null,
                 "expires_at": .number(Date().addingTimeInterval(90).timeIntervalSince1970)])
    }
}

private actor ProfileThemeWire {
    var response: RPCValue
    let approval: RPCValue
    private var decisions: [[String: RPCValue]] = []

    init(_ approval: RPCValue) { self.approval = approval; response = ThemeFixture.status() }

    func changeRevision() { response = ThemeFixture.status(revision: 2, id: nil) }
    func decisionParams() -> [[String: RPCValue]] { decisions }
    func request(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        switch method {
        case "themes.status":
            guard params.isEmpty else { throw RPCFailure.invalidResponse }
            return response
        case "approvals.list":
            return .object(["approvals": .array(decisions.isEmpty ? [approval] : [])])
        case "approvals.decide":
            decisions.append(params)
            return .object(["accepted": .bool(true)])
        default:
            throw RPCFailure.invalidResponse
        }
    }
}

private actor ThemeReadGate {
    private var pending: CheckedContinuation<RPCValue, Never>?
    private var waiter: CheckedContinuation<Void, Never>?

    func read() async -> RPCValue {
        await withCheckedContinuation { continuation in
            pending = continuation
            waiter?.resume()
            waiter = nil
        }
    }

    func waitUntilReading() async {
        if pending == nil { await withCheckedContinuation { waiter = $0 } }
    }

    func release() {
        pending?.resume(returning: ThemeFixture.status())
        pending = nil
    }
}

final class ProfileThemeTests: XCTestCase {
    @MainActor func testThemeFileAndHTTPSUseOwnerReviewAndPinTheOriginalBytes() async throws {
        _ = NSApplication.shared
        let service = try ThemeIntegrationService()
        addTeardownBlock { try await service.close() }
        try await service.start()
        let scope = try await service.scope()
        let access = connectedAccess(service, scope: scope)
        await access.refreshProfileTheme(force: true)
        let original = try XCTUnwrap(access.profileTheme)
        let url = "https://fixture.example.org/tema.json"
        let remote = try await access.prepareThemeImport(url: url, mode: .dark)
        XCTAssertEqual(remote.url, url)
        XCTAssertNil(remote.preview)
        _ = try await access.decideThemeImport(remote, allow: false)
        let raw = try JSONEncoder().encode(ThemeFixture.entry("papel"))
        let denied = try await access.prepareThemeImport(file: raw, mode: nil)
        XCTAssertFalse(try XCTUnwrap(denied.preview).apply)
        _ = try await access.decideThemeImport(denied, allow: false)
        XCTAssertEqual(access.profileTheme, original)
        let approval = try await access.prepareThemeImport(file: raw, mode: .dark)
        XCTAssertEqual(approval.hash, MacDeviceFile.digest(raw))
        XCTAssertEqual(approval.bytes, raw.count)
        let preview = try XCTUnwrap(approval.preview)
        let colors = try renderedColors(ProfileThemeApprovalDetails(preview: preview).frame(width: 430))
        let theme = try XCTUnwrap(preview.definition)
        assertRendered(colors, theme.light)
        assertRendered(colors, theme.dark)
        _ = try await access.decideThemeImport(approval, allow: true)
        XCTAssertEqual(access.profileTheme?.selectedID, "papel")
        XCTAssertEqual(access.profileTheme?.mode, .dark)
        do {
            _ = try await access.decideThemeImport(approval, allow: true)
            XCTFail("Una revisión consumida se volvió a usar.")
        } catch {}
        await access.close()
    }

    func testImportRejectsChangedBytesOriginStageOrMode() throws {
        let status = try ProfileThemeStatus(ThemeFixture.status())
        let hash = String(repeating: "f", count: 64)
        let url = "https://fixture.example.org/tema.json"
        let fields: [String: RPCValue] = [
            "review_id": .string(String(repeating: "b", count: 32)), "digest": .string(hash),
            "stage": .string("install"), "expected_revision": .number(1),
            "url": .null, "mode": .null, "expires_at": .number(Date().timeIntervalSince1970 + 60),
            "id": .string("nuevo"), "definition": ThemeFixture.definition(),
            "sha256": .string(hash), "bytes": .number(1400)]
        XCTAssertThrowsError(try ProfileThemeImport(.object(fields), status: status, url: nil,
                                                    mode: nil, fileHash: String(repeating: "0", count: 64)))
        XCTAssertThrowsError(try ProfileThemeImport(.object(fields), status: status, url: nil,
                                                    mode: .dark, fileHash: hash))
        let remote = RPCValue.object(fields.merging(["url": .string(url)]) { _, new in new })
        XCTAssertThrowsError(try ProfileThemeImport(remote, status: status, url: url, mode: nil))
        XCTAssertThrowsError(try ProfileThemeImport(remote, status: status, url: url + "x",
                                                    mode: nil, afterDownload: true))
        let accepted = try ProfileThemeImport(remote, status: status, url: url, mode: nil, afterDownload: true)
        XCTAssertEqual(accepted.preview?.id, "nuevo")
    }

    func testThemeResolvesSystemAndExplicitModes() throws {
        let status = try ProfileThemeStatus(ThemeFixture.status())
        let theme = try XCTUnwrap(status.active)
        XCTAssertEqual(theme.font, .rounded)
        XCTAssertEqual(theme.palette(mode: status.mode, systemIsDark: false).hex(.accent), "#004A69")
        XCTAssertEqual(theme.palette(mode: status.mode, systemIsDark: true).hex(.accent), "#96E7FF")
        XCTAssertEqual(theme.palette(mode: .dark, systemIsDark: false), theme.dark)
        XCTAssertEqual(theme.palette(mode: .light, systemIsDark: true), theme.light)
        XCTAssertNil(try ProfileThemeStatus(ThemeFixture.status(id: nil, mode: "dark")).active)
    }

    func testProfileThemeFailsClosedForInvalidPalettesAndIdentity() {
        for (key, value) in [("border", "#12345678"), ("accent", "#FFFDF8"),
                             ("accent", "rgba(0,0,0,1)"), ("foreground", "#FFFDF8")] {
            var light = ThemeFixture.light
            light[key] = .string(value)
            XCTAssertThrowsError(try ProfileThemeDefinition(ThemeFixture.definition(light: light)))
        }
        let missing = ThemeFixture.light.filter { $0.key != "border" }
        XCTAssertThrowsError(try ProfileThemeDefinition(ThemeFixture.definition(light: missing)))
        XCTAssertThrowsError(try ProfileThemeStatus(ThemeFixture.status(id: "otro")))
        XCTAssertThrowsError(try ProfileThemeStatus(ThemeFixture.status(id: nil, rows: [
            ThemeFixture.entry("bahia"), ThemeFixture.entry("bahia"),
        ])))
        XCTAssertThrowsError(try ProfileThemeStatus(ThemeFixture.status(id: nil, rows: [
            ThemeFixture.entry("bahia\n"),
        ])))
    }

    func testReviewPreviewsExactTargetAndRejectsStaleOrUnexpectedArgs() throws {
        let status = try ProfileThemeStatus(ThemeFixture.status(mode: "light"))
        let selected = try XCTUnwrap(ThemeFixture.review(ThemeFixture.set())?.preview(in: status))
        XCTAssertEqual(selected.definition, status.active)
        XCTAssertEqual(selected.mode, .dark)
        XCTAssertEqual(selected.previousMode, .light)
        XCTAssertEqual(selected.previousName, "Bahía")
        XCTAssertNil(ThemeFixture.review(ThemeFixture.set(.string("desconocido")))?.preview(in: status))
        XCTAssertNil(ThemeFixture.review(ThemeFixture.install("bahia"))?.preview(in: status))
        XCTAssertNil(ThemeFixture.review(ThemeFixture.set())?.preview(in: try .init(ThemeFixture.status(revision: 2))))
        let reset = try XCTUnwrap(ThemeFixture.review(ThemeFixture.set(.null))?.preview(in: status))
        XCTAssertNil(reset.definition)
        XCTAssertTrue(reset.apply)
        let installed = try XCTUnwrap(ThemeFixture.review(ThemeFixture.install())?.preview(in: status))
        XCTAssertFalse(installed.apply)
        XCTAssertNil(installed.mode)
        var applying = ThemeFixture.install()
        applying["mode"] = .string("dark")
        XCTAssertNil(ThemeFixture.review(applying))
        applying["mode"] = nil
        applying["apply"] = .bool(true)
        XCTAssertEqual(ThemeFixture.review(applying)?.preview(in: status)?.mode, .light)
        applying["profile"] = .string("otro")
        XCTAssertNil(ThemeFixture.review(applying))
        let temporary = SessionScope(sessionID: ThemeFixture.scope.sessionID, temporary: true)
        XCTAssertNil(ThemeFixture.review(ThemeFixture.set(), scope: temporary))
        let unsigned = try ApprovalOperation(ThemeFixture.approval(ThemeFixture.set(), signed: false),
                                             expectedScope: ThemeFixture.scope, expectedRunID: ThemeFixture.runID)
        XCTAssertNil(unsigned.profileThemeReview)
    }

    @MainActor func testApprovalRechecksRevisionAndLeavesDenialAvailable() async throws {
        let wire = ProfileThemeWire(ThemeFixture.approval(ThemeFixture.set()))
        let access = AccessStore(request: { try await wire.request($0, $1) })
        access.toolsEnabled = true
        access.setContext(ThemeFixture.scope)
        try await access.refreshApprovals(runID: ThemeFixture.runID)
        let operation = try XCTUnwrap(access.approvals.first)
        XCTAssertTrue(access.mayApprove(operation))
        XCTAssertTrue(access.requiresFreshApproval(operation))
        await access.decide(operation, allow: true, remember: "session")
        await wire.changeRevision()
        await access.decide(operation, allow: true)
        let before = await wire.decisionParams()
        XCTAssertTrue(before.isEmpty)
        XCTAssertFalse(access.mayApprove(operation))
        XCTAssertEqual(access.profileTheme?.revision, 2)
        await access.decide(operation, allow: false)
        let after = await wire.decisionParams()
        XCTAssertEqual(after.map { $0["allow"] }, [.bool(false)])
    }

    @MainActor func testValidDecisionPreservesExactDigestAndOmitsRemember() async throws {
        let wire = ProfileThemeWire(ThemeFixture.approval(ThemeFixture.install()))
        let access = AccessStore(request: { try await wire.request($0, $1) })
        access.toolsEnabled = true
        access.setContext(ThemeFixture.scope)
        try await access.refreshApprovals(runID: ThemeFixture.runID)
        let operation = try XCTUnwrap(access.approvals.first)
        await access.decide(operation, allow: true)
        let decisions = await wire.decisionParams()
        XCTAssertEqual(decisions, [operation.decision(allow: true)])
        XCTAssertTrue(access.approvals.isEmpty)
    }

    @MainActor func testLateAppearanceReadDoesNotSurviveClosingProfile() async {
        let gate = ThemeReadGate()
        let access = AccessStore(request: { _, _ in await gate.read() })
        let refresh = Task { await access.refreshProfileTheme() }
        await gate.waitUntilReading()
        await access.close()
        await gate.release()
        await refresh.value
        XCTAssertNil(access.profileTheme)
    }

    @MainActor func testSignedThemeLifecycleRendersReviewAndBothModesAcrossRestart() async throws {
        _ = NSApplication.shared
        let service = try ThemeIntegrationService()
        addTeardownBlock { try await service.close() }
        try await service.start()
        let scope = try await service.scope()
        let access = connectedAccess(service, scope: scope)
        await access.refreshProfileTheme(force: true)
        let initial = try XCTUnwrap(access.profileTheme)
        XCTAssertNil(initial.active)
        XCTAssertTrue(initial.themes.isEmpty)

        let id = "bahia-qa"
        let theme = try ProfileThemeDefinition(ThemeFixture.definition())
        var importArguments = ThemeFixture.install(id)
        importArguments["expected_revision"] = .number(Double(initial.revision))
        let importing = try await proposed(importArguments, client: service.client, access: access, scope: scope)
        let review = try XCTUnwrap(access.themePreview(importing))
        XCTAssertEqual(review.approvalTitle, "Importar tema al perfil")
        XCTAssertEqual(review.approvalButtonTitle, "Importar tema")
        XCTAssertEqual(review.definition, theme)
        XCTAssertFalse(review.apply)
        XCTAssertEqual(access.profileTheme, initial)
        let preview = try renderedColors(ProfileThemeApprovalDetails(preview: review).frame(width: 430))
        assertRendered(preview, theme.light)
        assertRendered(preview, theme.dark)

        await access.decide(importing, allow: true)
        try await assertSaved(importing, client: service.client)
        await access.refreshProfileTheme(force: true)
        let imported = try XCTUnwrap(access.profileTheme)
        XCTAssertEqual(imported.revision, initial.revision + 1)
        XCTAssertEqual(imported.themes, [id: theme])
        XCTAssertEqual(imported.selectedID, initial.selectedID)

        var active = imported
        for mode: ProfileThemeMode in [.light, .dark] {
            let request = try await proposed([
                "action": .string("set"), "id": .string(id), "mode": .string(mode.rawValue),
                "expected_revision": .number(Double(active.revision)),
            ], client: service.client, access: access, scope: scope)
            let choice = try XCTUnwrap(access.themePreview(request))
            XCTAssertEqual(choice.approvalButtonTitle, "Aplicar tema")
            XCTAssertEqual(choice.definition, theme)
            XCTAssertEqual(choice.previousMode, active.mode)
            XCTAssertEqual(choice.mode, mode)
            XCTAssertEqual(access.profileTheme, active)
            await access.decide(request, allow: true)
            try await assertSaved(request, client: service.client)
            await access.refreshProfileTheme(force: true)
            let selected = try XCTUnwrap(access.profileTheme)
            XCTAssertEqual(selected.revision, active.revision + 1)
            XCTAssertEqual(selected.selectedID, id)
            XCTAssertEqual(selected.mode, mode)
            XCTAssertEqual(selected.themes, imported.themes)
            try assertActiveRendering(access, theme: theme, mode: mode)
            active = selected
        }

        var deniedArguments = ThemeFixture.install("tema-rechazado")
        deniedArguments["expected_revision"] = .number(Double(active.revision))
        deniedArguments["mode"] = .string("light")
        deniedArguments["apply"] = .bool(true)
        let denied = try await proposed(deniedArguments, client: service.client, access: access, scope: scope)
        XCTAssertEqual(access.themePreview(denied)?.approvalButtonTitle, "Importar y aplicar")
        XCTAssertEqual(access.themePreview(denied)?.previousMode, .dark)
        await access.decide(denied, allow: false)
        let deniedRun = try await terminal(denied, client: service.client)
        XCTAssertEqual(deniedRun["error"], .string("approval_denied"))
        XCTAssertEqual(deniedRun["action_receipts"].array, [])
        XCTAssertTrue(access.approvals.isEmpty)
        await access.refreshProfileTheme(force: true)
        XCTAssertEqual(access.profileTheme, active)
        try assertActiveRendering(access, theme: theme, mode: .dark)

        await access.close()
        try await service.restart()
        let reopened = connectedAccess(service, scope: scope)
        await reopened.refreshProfileTheme(force: true)
        XCTAssertEqual(reopened.profileTheme, active)
        try assertActiveRendering(reopened, theme: theme, mode: .dark)
        await reopened.close()
    }

    @MainActor private func connectedAccess(_ service: ThemeIntegrationService, scope: SessionScope) -> AccessStore {
        let client = service.client
        let access = AccessStore(request: { try await client.call($0, params: $1) })
        access.toolsEnabled = true
        access.setContext(scope)
        return access
    }

    @MainActor private func proposed(_ arguments: [String: RPCValue], client: LocalRPCClient,
                                     access: AccessStore, scope: SessionScope) async throws -> ApprovalOperation {
        var start = scope.params
        start["message"] = .string(ManagementValidation.json(.object(arguments)))
        let response = try await client.call("runs.start", params: start)
        let runID = try XCTUnwrap(response["run_id"].string)
        let deadline = ContinuousClock.now.advanced(by: .seconds(6))
        while ContinuousClock.now < deadline {
            try await access.refreshApprovals(runID: runID)
            if let operation = access.approvals.first {
                XCTAssertEqual(access.approvals.count, 1)
                XCTAssertEqual(operation.toolName, ProfileThemeReview.toolName)
                XCTAssertEqual(try JSONDecoder().decode(RPCValue.self, from: Data(operation.argumentsJSON.utf8)),
                               .object(arguments))
                XCTAssertTrue(access.mayApprove(operation))
                XCTAssertTrue(access.requiresFreshApproval(operation))
                return operation
            }
            try await Task.sleep(for: .milliseconds(20))
        }
        return try XCTUnwrap(access.approvals.first, "No llegó la revisión firmada del tema.")
    }

    @MainActor private func terminal(_ operation: ApprovalOperation, client: LocalRPCClient) async throws -> RPCValue {
        var query = operation.scope.params
        query["run_id"] = .string(operation.runID)
        let deadline = ContinuousClock.now.advanced(by: .seconds(6))
        while ContinuousClock.now < deadline {
            let run = try await client.call("runs.get", params: query)["run"]
            if ["completed", "failed", "cancelled", "interrupted"].contains(run["status"].string ?? "") {
                return run
            }
            try await Task.sleep(for: .milliseconds(20))
        }
        XCTFail("El turno del tema no llegó a un estado terminal.")
        throw RPCFailure.unavailable
    }

    @MainActor private func assertSaved(_ operation: ApprovalOperation, client: LocalRPCClient) async throws {
        let run = try await terminal(operation, client: client)
        XCTAssertEqual(run["status"], .string("completed"))
        let receipts = try XCTUnwrap(run["action_receipts"].array)
        XCTAssertEqual(receipts.count, 1)
        let receipt = try XCTUnwrap(receipts.first)
        XCTAssertEqual(receipt["tool_name"], .string(ProfileThemeReview.toolName))
        XCTAssertEqual(receipt["succeeded"], .bool(true))
        let effectID = try XCTUnwrap(receipt["operation_id"].string)
        XCTAssertTrue(ManagementValidation.identifier(effectID))
        var query = operation.scope.params
        query["run_id"] = .string(operation.runID)
        let history = try await client.call("events.poll", params: query)
        let decisions = try XCTUnwrap(history["events"].array).filter {
            $0["kind"].string == "approval.decision_recorded"
        }
        XCTAssertEqual(decisions.count, 1)
        XCTAssertEqual(decisions.first?["payload"]["approval_id"], .string(operation.id))
        XCTAssertEqual(decisions.first?["payload"]["accepted"], .bool(true))
        XCTAssertEqual(receipt["verified"], .bool(true))
        XCTAssertEqual(receipt["effect_status"], .string("known"))
    }

    @MainActor private func assertActiveRendering(_ access: AccessStore, theme: ProfileThemeDefinition,
                                                  mode: ProfileThemeMode) throws {
        let active = mode == .dark ? theme.dark : theme.light
        let opposite = mode == .dark ? theme.light : theme.dark
        let rendered = try renderedColors(
            VStack {
                ProfileThemeSettingsSection(status: access.profileTheme)
            }.frame(width: 430)
                .modifier(ProfileAppearance(access: access, enabled: true))
                .environment(\.colorScheme, mode == .dark ? .light : .dark)
        )
        assertRendered(rendered, active)
        XCTAssertEqual(pixelCount(rendered, rgb: opposite.rgb(.accent)), 0)
    }

    @MainActor private func renderedColors<Content: View>(_ view: Content) throws -> [UInt32: Int] {
        let renderer = ImageRenderer(content: view)
        renderer.scale = 1
        renderer.colorMode = .nonLinear
        let image = try XCTUnwrap(renderer.cgImage)
        let space = try XCTUnwrap(CGColorSpace(name: CGColorSpace.sRGB))
        let rgba = CGImageAlphaInfo.premultipliedLast.rawValue | CGBitmapInfo.byteOrder32Big.rawValue
        // The theme values are encoded sRGB. Color-manage the rendered image
        // into that space before comparing its opaque bytes to the definition.
        let context = try XCTUnwrap(CGContext(data: nil, width: image.width, height: image.height,
            bitsPerComponent: 8, bytesPerRow: image.width * 4, space: space, bitmapInfo: rgba))
        context.setBlendMode(.copy)
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        let bytes = try XCTUnwrap(context.data?.assumingMemoryBound(to: UInt8.self))
        var colors: [UInt32: Int] = [:]
        for y in stride(from: 0, to: image.height, by: 2) {
            for x in stride(from: 0, to: image.width, by: 2) {
                let offset = y * context.bytesPerRow + x * 4
                guard bytes[offset + 3] == 255 else { continue }
                let color = UInt32(bytes[offset]) << 16 | UInt32(bytes[offset + 1]) << 8 | UInt32(bytes[offset + 2])
                colors[color, default: 0] += 1
            }
        }
        return colors
    }

    private func assertRendered(_ colors: [UInt32: Int], _ palette: ProfileThemePalette,
                                file: StaticString = #filePath, line: UInt = #line) {
        for role: ProfileThemePalette.Role in [.background, .surface, .accent] {
            let count = pixelCount(colors, rgb: palette.rgb(role))
            if count <= 12 {
                let observed = colors.sorted { $0.value > $1.value }.prefix(8)
                    .map { String(format: "#%06X (%d)", $0.key, $0.value) }.joined(separator: ", ")
                XCTFail("Se esperaban píxeles \(palette.hex(role)) de \(role.title). Muestra sRGB: \(observed)",
                        file: file, line: line)
            }
        }
    }

    private func pixelCount(_ colors: [UInt32: Int], rgb: UInt32) -> Int {
        colors.reduce(0) { count, entry in
            func matches(_ shift: UInt32) -> Bool {
                abs(Int((entry.key >> shift) & 255) - Int((rgb >> shift) & 255)) <= 2
            }
            return matches(16) && matches(8) && matches(0) ? count + entry.value : count
        }
    }
}
