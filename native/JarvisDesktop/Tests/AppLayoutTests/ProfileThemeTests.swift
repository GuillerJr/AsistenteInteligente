import DesktopCore
import Foundation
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
}
