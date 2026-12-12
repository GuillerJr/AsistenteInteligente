import Foundation
import XCTest
@testable import DesktopCore

private enum ProductInteractionFixture {
    static let session = String(repeating: "a", count: 32)
    static let otherSession = String(repeating: "b", count: 32)
    static let run = String(repeating: "c", count: 32)
    static let questionID = String(repeating: "d", count: 32)
    static let scope = SessionScope(sessionID: session, temporary: false)
    static func suggestions(status: String = "active", revision: Int = 1) -> RPCValue {
        .object(["id": .string("suggestions_a"), "kind": .string("suggestions"),
            "scope_run_id": .string(run), "revision": .number(Double(revision)), "status": .string(status),
            "expires_ns": .number((Date().timeIntervalSince1970 + 900) * 1_000_000_000),
            "payload": .object(["execution": .string("draft_only"), "suggestions": .array([
                .object(["id": .string("continue_a"), "label": .string("Continuar"),
                    "text": .string("Borrador sintético para revisar")])])])])
    }
    static func question(_ changes: [String: RPCValue] = [:]) -> RPCValue {
        let options: [RPCValue] = ["simple", "expanded"].map { id in .object([
            "id": .string(id), "label": .string(id == "simple" ? "Simple" : "Amplio"),
            "description": .string("Descripción sintética")]) }
        var value: [String: RPCValue] = ["id": .string(questionID), "kind": .string("question"),
            "scope_run_id": .string(run), "revision": .number(1), "status": .string("pending"),
            "expires_ns": .number((Date().timeIntervalSince1970 + 900) * 1_000_000_000),
            "payload": .object(["grants_tool_approval": .bool(false), "questions": .array([
                .object(["id": .string("style"), "header": .string("Estilo"),
                    "prompt": .string("¿Qué estilo prefieres?"), "allow_freeform": .bool(true),
                    "options": .array(options)])])])]
        value.merge(changes) { _, new in new }; return .object(value)
    }
    static func snapshot(session: String = ProductInteractionFixture.session,
                         run: String = ProductInteractionFixture.run, generation: Int = 0,
                         records: [RPCValue]? = nil) -> RPCValue {
        .object(["scope": .object(["session_id": .string(session), "run_id": .string(run),
            "agent_id": .string("jarvis"), "workspace_id": .string(String(repeating: "e", count: 64)),
            "temporary": .bool(false), "generation": .number(Double(generation))]),
            "interactions": .array(records ?? [question()]),
            "notification_preferences": .object(["revision": .number(0), "enabled": .bool(false), "silenced": .bool(false)])])
    }

    static func dashboard(focus: String = "notas", width: Int = 6, widgetInOtherTab: Bool = false,
                          otherID: String = "principal") -> RPCValue {
        .object(["focused_tab_id": .string(focus), "sizes": .object([
            "nota": .object(["width": .number(Double(width)), "height": .number(4)])
        ]), "tabs": .array([
            .object(["id": .string(otherID), "title": .string("Principal"),
                "widgets": .array(widgetInOtherTab ? [.string("nota")] : [])]),
            .object(["id": .string("notas"), "title": .string("Notas"), "widgets": .array([.string("nota")])])
        ])])
    }

    static func panelPayload(_ dashboard: RPCValue? = nil) -> RPCValue {
        let panel = ProductCanvasDefinition(widgets: [ProductCanvasWidget(id: "nota", type: "text", title: "Nota")])
        var payload = panel.submission.object!
        if let dashboard { payload["dashboard"] = dashboard }
        return .object(payload)
    }
}

private actor ProductInteractionWire {
    private var calls: [(String, [String: RPCValue])] = []
    private var readGate: CheckedContinuation<Void, Never>?
    private var actionGate: CheckedContinuation<Void, Never>?
    private var holdRead = false
    private var holdAction = false
    private var readStarted = false
    private var actionStarted = false
    private var loseAnswerACK = false
    private var generation = 0
    private var showSuggestions = false
    private var suggestionDismissed = false
    private var credentialSnapshot: RPCValue?
    func useSuggestions() { showSuggestions = true }
    func useCredentialSnapshot(_ value: RPCValue) { credentialSnapshot = value }
    func holdNextRead() { holdRead = true; readStarted = false }
    func holdNextAction() { holdAction = true; actionStarted = false }
    func loseACK() { loseAnswerACK = true }
    func setGeneration(_ value: Int) { generation = value }
    func releaseRead() { readGate?.resume(); readGate = nil }
    func releaseAction() { actionGate?.resume(); actionGate = nil }
    func waitForRead() async { while !readStarted { await Task.yield() } }
    func waitForAction() async { while !actionStarted { await Task.yield() } }
    func actionCount() -> Int { calls.filter { $0.0 == "product.interaction" }.count }
    func lastAction() -> [String: RPCValue]? { calls.last { $0.0 == "product.interaction" }?.1 }
    func request(_ method: String, _ params: [String: RPCValue]) async throws -> RPCValue {
        calls.append((method, params))
        if method == "product.snapshot" {
            readStarted = true
            if holdRead { holdRead = false; await withCheckedContinuation { readGate = $0 } }
            if let credentialSnapshot { return credentialSnapshot }
            return ProductInteractionFixture.snapshot(session: params["session_id"]?.string ?? "",
                run: params["run_id"]?.string ?? ProductInteractionFixture.run, generation: generation,
                records: showSuggestions ? [ProductInteractionFixture.suggestions(
                    status: suggestionDismissed ? "cancelled" : "active", revision: suggestionDismissed ? 2 : 1)] : nil)
        }
        guard method == "product.interaction" else { throw RPCFailure.invalidResponse }
        actionStarted = true
        if holdAction { holdAction = false; await withCheckedContinuation { actionGate = $0 } }
        if loseAnswerACK { throw RPCFailure.disconnected }
        let args = params["arguments"] ?? .null
        if params["kind"]?.string == "question.answer" {
            return .object(["result": .object(["id": args["id"], "status": .string("answered"),
                "revision": .number(Double((args["revision"].integer ?? 0) + 1)), "grants_tool_approval": .bool(false)])])
        }
        if params["kind"]?.string == "suggestion.dismiss" {
            XCTAssertEqual(args["revision"].integer, 1)
            suggestionDismissed = true
            return .object(["result": ProductInteractionFixture.suggestions(status: "cancelled", revision: 2)])
        }
        throw RPCFailure.invalidResponse
    }
}

private actor ProductDashboardWire {
    private(set) var actions: [[String: RPCValue]] = []
    private var revision = 1

    func request(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        let dashboard = ProductInteractionFixture.dashboard(focus: revision == 1 ? "principal" : "notas")
        if method == "product.snapshot" {
            let rows: [RPCValue] = params["session_id"] == .string(ProductInteractionFixture.session) ? [
                .object(["id": .string("panel_fixture"), "kind": .string("panel"), "status": .string("active"),
                    "scope_run_id": .string("host"), "revision": .number(Double(revision)), "expires_ns": .number(0),
                    "payload": ProductInteractionFixture.panelPayload(dashboard)])
            ] : []
            return ProductInteractionFixture.snapshot(session: params["session_id"]?.string ?? "", records: rows)
        }
        guard method == "product.interaction", params["kind"] == .string("panel.dashboard"),
              let args = params["arguments"]?.object else { throw RPCFailure.invalidResponse }
        actions.append(params)
        revision += 1
        return .object(["result": .object(["id": args["id"] ?? .null, "revision": .number(Double(revision)),
            "dashboard": ProductInteractionFixture.dashboard()])])
    }
}

final class ProductInteractionTests: XCTestCase {
    func testBoundedParserBindsScopeRunAndQuestionDataWithoutAuthority() throws {
        let value = try ProductInteractionSnapshot(ProductInteractionFixture.snapshot(), expectedScope: ProductInteractionFixture.scope)
        XCTAssertEqual(value.interactions.first?.scopeRunID, ProductInteractionFixture.run)
        XCTAssertTrue(value.interactions.first?.mayAnswer == true)
        XCTAssertFalse(value.notificationPreferences.enabled)
        let prompt = try XCTUnwrap(value.interactions.first?.questions.first)
        XCTAssertTrue(ProductQuestionAnswer.option("simple").valid(for: prompt))
        XCTAssertFalse(ProductQuestionAnswer.option("unlisted").valid(for: prompt))
        XCTAssertFalse(ProductQuestionAnswer.text("").valid(for: prompt))
        XCTAssertThrowsError(try ProductInteractionSnapshot(ProductInteractionFixture.snapshot(),
            expectedScope: SessionScope(sessionID: ProductInteractionFixture.otherSession, temporary: false)))
        XCTAssertThrowsError(try ProductInteractionSnapshot(ProductInteractionFixture.snapshot(),
            expectedScope: ProductInteractionFixture.scope, expectedRunID: "different_run"))
        XCTAssertThrowsError(try ProductInteractionSnapshot(ProductInteractionFixture.snapshot(records: [
            ProductInteractionFixture.question(), ProductInteractionFixture.question()]), expectedScope: ProductInteractionFixture.scope))
    }

    func testQuestionParserRejectsSyntheticApprovalAndSensitiveInput() throws {
        let snapshot = ProductInteractionFixture.snapshot()
        let binding = try ProductInteractionBinding(snapshot["scope"], expectedScope: ProductInteractionFixture.scope)
        var row = ProductInteractionFixture.question().object!
        var payload = row["payload"]!.object!
        payload["grants_tool_approval"] = .bool(true); row["payload"] = .object(payload)
        XCTAssertThrowsError(try ProductInteractionRecord(.object(row), binding: binding))
        payload["grants_tool_approval"] = .bool(false)
        var prompt = payload["questions"]!.array![0].object!
        prompt["sensitive"] = .bool(true)
        payload["questions"] = .array([.object(prompt)]); row["payload"] = .object(payload)
        XCTAssertThrowsError(try ProductInteractionRecord(.object(row), binding: binding))
    }

    func testPanelParserRejectsMarkupRemoteSourcesAndUnsafeStyles() throws {
        let panel = ProductCanvasDefinition(widgets: [ProductCanvasWidget(id: "text_a", type: "text", title: "Resumen", text: "Texto literal")])
        XCTAssertEqual(try ProductCanvasDefinition(panel.submission).widgets.count, 1)
        var object = panel.submission.object!
        object["html"] = .string("<script>accion()</script>")
        XCTAssertThrowsError(try ProductCanvasDefinition(.object(object)))
        object.removeValue(forKey: "html")
        var widget = object["widgets"]!.array![0].object!
        widget["source_id"] = .string("https://example.invalid/other-chat")
        object["widgets"] = .array([.object(widget)])
        XCTAssertThrowsError(try ProductCanvasDefinition(.object(object)))
        widget.removeValue(forKey: "source_id"); widget["symbol"] = .string("arbitrary.symbol")
        object["widgets"] = .array([.object(widget)])
        XCTAssertThrowsError(try ProductCanvasDefinition(.object(object)))
    }

    func testPluginWidgetRequiresPinnedIdentityAndNeverSubmitsItsOrigin() throws {
        let plugin = "plugin_" + String(repeating: "a", count: 32)
        let path = "widgets/nota.json"
        let widgetID = "widget_" + ManagementValidation.digest(plugin + ":" + path)
        let origin: [String: RPCValue] = [
            "plugin_id": .string(plugin), "revision": .number(2), "path": .string(path),
            "plugin_sha256": .string(String(repeating: "b", count: 64)),
            "sha256": .string(String(repeating: "c", count: 64))
        ]
        var fields: [String: RPCValue] = [
            "id": .string(widgetID), "type": .string("text"), "title": .string("Nota"),
            "text": .string("Texto externo"), "plugin_origin": .object(origin)
        ]
        let widget = try ProductCanvasWidget(.object(fields))
        XCTAssertEqual(widget.pluginOrigin?.pluginID, plugin)
        XCTAssertEqual(widget.pluginOrigin?.path, path)
        XCTAssertEqual(widget.pluginOrigin?.revision, 2)
        XCTAssertNil(widget.submission.object?["plugin_origin"])
        for (key, value) in ["path": RPCValue.string("widgets/otra.json"), "sha256": .string("incorrecto"),
                             "revision": .number(0), "html": .string("<p>externo</p>")] {
            fields["plugin_origin"] = .object(origin.merging([key: value]) { _, new in new })
            XCTAssertThrowsError(try ProductCanvasWidget(.object(fields)))
        }
        fields["plugin_origin"] = .object(origin)
        fields["source_id"] = .string("privado")
        XCTAssertThrowsError(try ProductCanvasWidget(.object(fields)))
    }

    func testDashboardParserKeepsLegacyPanelsAndRejectsInvalidTabAndWidgetAssignments() throws {
        let legacy = try ProductCanvasDefinition(ProductInteractionFixture.panelPayload())
        XCTAssertNil(legacy.dashboard)
        XCTAssertEqual(legacy.effectiveDashboard.focusedTab.id, "principal")
        XCTAssertEqual(legacy.effectiveDashboard.focusedTab.widgetIDs, ["nota"])
        XCTAssertEqual(legacy.effectiveDashboard.size(for: "nota"), .standard)

        let configured = try ProductCanvasDefinition(ProductInteractionFixture.panelPayload(ProductInteractionFixture.dashboard()))
        let dashboard = try XCTUnwrap(configured.dashboard)
        XCTAssertEqual(dashboard.tabs.map(\.id), ["principal", "notas"])
        XCTAssertEqual(dashboard.focusedTab.id, "notas")
        XCTAssertEqual(dashboard.size(for: "nota").width, 6)
        XCTAssertEqual(dashboard.size(for: "nota").height, 4)
        XCTAssertNil(configured.submission.object?["dashboard"])

        for invalid in [ProductInteractionFixture.dashboard(focus: "ausente"),
                        ProductInteractionFixture.dashboard(width: 13),
                        ProductInteractionFixture.dashboard(widgetInOtherTab: true),
                        ProductInteractionFixture.dashboard(otherID: "Principal_1")] {
            XCTAssertThrowsError(try ProductCanvasDefinition(ProductInteractionFixture.panelPayload(invalid)))
        }
    }

    @MainActor func testDashboardStoreBindsActionsToObservedPanelRevisionAndScope() async throws {
        let wire = ProductDashboardWire()
        let store = ProductInteractionStore()
        store.configure { try await wire.request($0, $1) }
        store.setScope(ProductInteractionFixture.scope)
        await store.refresh()
        let row = try XCTUnwrap(store.panels.first)
        let identity = store.viewIdentity
        let accepted = await store.editDashboard(.focusTab("notas"), interaction: row, expectedIdentity: identity)
        XCTAssertTrue(accepted)
        XCTAssertEqual(store.panels.first?.panel?.dashboard?.focusedTab.id, "notas")
        XCTAssertEqual(store.panels.first?.revision, 2)
        let stale = await store.editDashboard(.focusTab("principal"), interaction: row, expectedIdentity: identity)
        XCTAssertFalse(stale)
        let current = try XCTUnwrap(store.panels.first)
        let invalidSize = await store.editDashboard(.resizeWidget(id: "nota", width: 6, height: 21),
                                                   interaction: current, expectedIdentity: identity)
        XCTAssertFalse(invalidSize)

        store.setScope(SessionScope(sessionID: ProductInteractionFixture.otherSession, temporary: false))
        await store.refresh()
        let foreign = await store.editDashboard(.focusTab("principal"), interaction: current, expectedIdentity: identity)
        XCTAssertFalse(foreign)
        let actions = await wire.actions
        XCTAssertEqual(actions.count, 1)
        XCTAssertEqual(actions.first?["session_id"], .string(ProductInteractionFixture.session))
        XCTAssertEqual(actions.first?["run_id"], .string("host"))
        XCTAssertEqual(actions.first?["arguments"], .object(["action": .string("focus_tab"),
            "id": .string("panel_fixture"), "revision": .number(1), "tab_id": .string("notas")]))
    }

    func testDecoderHasNodeDepthAndByteBounds() {
        var deep = RPCValue.null
        for _ in 0...18 { deep = .array([deep]) }
        XCTAssertThrowsError(try ProductInteractionValidation.bounded(deep))
        XCTAssertThrowsError(try ProductInteractionValidation.bounded(.string(String(repeating: "a", count: 1_048_577))))
        XCTAssertFalse(ProductInteractionValidation.identifier("identity\n"))
    }

    func testHostScopeAndExpiredQuestionRemainDataAndResumeCannotStartActions() throws {
        let host = try ProductInteractionSnapshot(ProductInteractionFixture.snapshot(run: "host", records: []),
            expectedScope: ProductInteractionFixture.scope)
        XCTAssertEqual(host.binding.runID, "host"); XCTAssertTrue(host.interactions.isEmpty)
        let expired = try ProductInteractionRecord(ProductInteractionFixture.question(["expires_ns": .number(1)]), binding: host.binding)
        XCTAssertFalse(expired.mayAnswer)
        var result: [String: RPCValue] = ["session_id": .string(ProductInteractionFixture.session),
            "run_id": .string(ProductInteractionFixture.run), "navigation_only": .bool(true),
            "grants_tool_approval": .bool(false)]
        let navigation = try ProductNotificationNavigation(.object(result), scope: ProductInteractionFixture.scope,
            runID: ProductInteractionFixture.run)
        XCTAssertEqual(navigation.scope, ProductInteractionFixture.scope)
        result["navigation_only"] = .bool(false)
        XCTAssertThrowsError(try ProductNotificationNavigation(.object(result), scope: ProductInteractionFixture.scope,
            runID: ProductInteractionFixture.run))
    }

    @MainActor func testLateSnapshotCannotPopulateAnotherSelectedChat() async {
        let wire = ProductInteractionWire(), store = ProductInteractionStore()
        store.configure(request: { try await wire.request($0, $1) })
        store.setScope(ProductInteractionFixture.scope)
        await wire.holdNextRead()
        let refreshing = Task { await store.refresh() }
        await wire.waitForRead()
        let other = SessionScope(sessionID: ProductInteractionFixture.otherSession, temporary: false)
        store.setScope(other)
        await wire.releaseRead(); await refreshing.value
        XCTAssertEqual(store.scope, other); XCTAssertNil(store.snapshot)
        XCTAssertFalse(store.isRequesting)
    }

    @MainActor func testCredentialRequestIsBoundToRunAndUnconfirmedSubmitCannotRepeat() async throws {
        let fixture = ProductInteractionFixture.self
        let scope = fixture.scope
        let id = String(repeating: "e", count: 32)
        var snapshot = try XCTUnwrap(fixture.snapshot().object)
        var credential: [String: RPCValue] = [
            "id": .string(id), "run_id": .string(fixture.run), "adapter": .string("github"),
            "destination": .string("https://api.github.com/user"), "status": .string("pending"),
        ]
        snapshot["credential_request"] = .object(credential)
        let response = RPCValue.object(snapshot)
        credential["destination"] = .string("https://example.org/")
        snapshot["credential_request"] = .object(credential)
        XCTAssertThrowsError(try ProductInteractionSnapshot(.object(snapshot), expectedScope: scope))

        let store = ProductInteractionStore(), wire = ProductInteractionWire()
        await wire.useCredentialSnapshot(response)
        await wire.loseACK()
        store.configure(request: { try await wire.request($0, $1) })
        store.setScope(scope, runID: fixture.run)
        await store.refresh()
        let request = try XCTUnwrap(store.credentialRequest)
        await store.decideCredential(request, token: "synthetic-credential")
        XCTAssertTrue(store.responseUnconfirmed)
        await store.refresh()
        store.acknowledgeUnconfirmed()
        await store.decideCredential(request, token: "synthetic-credential")
        store.setScope(SessionScope(sessionID: fixture.otherSession, temporary: false))
        XCTAssertNil(store.credentialRequest)
        XCTAssertNil(store.credentialNotice)
        await store.decideCredential(request, token: "synthetic-credential")
        let submissions = await wire.actionCount(), params = await wire.lastAction()
        XCTAssertEqual(submissions, 1)
        XCTAssertEqual(params?["session_id"]?.string, scope.sessionID)
        XCTAssertEqual(params?["run_id"]?.string, fixture.run)
        XCTAssertEqual(params?["kind"]?.string, "credential.decide")
        XCTAssertEqual(params?["arguments"]?["id"].string, id)
        XCTAssertEqual(params?["arguments"]?["token"].string, "synthetic-credential")
    }

    @MainActor func testQuestionAnswerUsesOriginalRunAndLateReturnCannotAffectNewChat() async throws {
        let wire = ProductInteractionWire(), store = ProductInteractionStore()
        store.configure(request: { try await wire.request($0, $1) })
        store.setScope(ProductInteractionFixture.scope)
        await store.refresh()
        let question = try XCTUnwrap(store.pendingQuestions.first)
        await wire.holdNextAction()
        let answering = Task { await store.answer(question, answers: ["style": .option("simple")]) }
        await wire.waitForAction()
        let other = SessionScope(sessionID: ProductInteractionFixture.otherSession, temporary: false)
        store.setScope(other)
        await wire.releaseAction()
        let returned = await answering.value
        XCTAssertFalse(returned); XCTAssertEqual(store.scope, other); XCTAssertNil(store.snapshot)
        let action = await wire.lastAction()
        XCTAssertEqual(action?["session_id"], .string(ProductInteractionFixture.session))
        XCTAssertEqual(action?["run_id"], .string(ProductInteractionFixture.run))
        let stale = await store.answer(question, answers: ["style": .option("simple")])
        XCTAssertFalse(stale)
        let count = await wire.actionCount(); XCTAssertEqual(count, 1)
    }

    @MainActor func testLostAnswerACKIsNeverResentEvenAfterSwitchAndExplicitRead() async throws {
        let wire = ProductInteractionWire(), store = ProductInteractionStore()
        store.configure(request: { try await wire.request($0, $1) })
        store.setScope(ProductInteractionFixture.scope); await store.refresh()
        let question = try XCTUnwrap(store.pendingQuestions.first)
        await wire.loseACK()
        let first = await store.answer(question, answers: ["style": .text("Respuesta sintética")])
        XCTAssertFalse(first); XCTAssertTrue(store.responseUnconfirmed)
        await store.refresh(); store.acknowledgeUnconfirmed()
        let second = await store.answer(question, answers: ["style": .text("Respuesta sintética")])
        XCTAssertFalse(second)
        store.setScope(SessionScope(sessionID: ProductInteractionFixture.otherSession, temporary: false))
        store.setScope(ProductInteractionFixture.scope); await store.refresh(); store.acknowledgeUnconfirmed()
        let third = await store.answer(question, answers: ["style": .option("expanded")])
        XCTAssertFalse(third)
        let count = await wire.actionCount(); XCTAssertEqual(count, 1)
    }

    @MainActor func testGenerationChangeInvalidatesExistingQuestionBeforeSubmission() async throws {
        let wire = ProductInteractionWire(), store = ProductInteractionStore()
        store.configure(request: { try await wire.request($0, $1) })
        store.setScope(ProductInteractionFixture.scope); await store.refresh()
        let question = try XCTUnwrap(store.pendingQuestions.first), previousIdentity = store.viewIdentity
        await wire.setGeneration(1); await store.refresh()
        XCTAssertNotEqual(store.viewIdentity, previousIdentity)
        let returned = await store.answer(question, answers: ["style": .option("simple")])
        XCTAssertFalse(returned)
        let count = await wire.actionCount(); XCTAssertEqual(count, 0)
    }

    @MainActor func testDeferredPanelOrNotificationChoiceCannotMoveToAnotherChat() async {
        let wire = ProductInteractionWire(), store = ProductInteractionStore()
        store.configure(request: { try await wire.request($0, $1) })
        store.setScope(ProductInteractionFixture.scope); await store.refresh()
        let expectedIdentity = store.viewIdentity
        store.setScope(SessionScope(sessionID: ProductInteractionFixture.otherSession, temporary: false))
        await store.refresh()
        let saved = await store.setPanel(ProductCanvasDefinition(), revision: 0, expectedIdentity: expectedIdentity)
        await store.configureNotifications(enabled: true, silenced: false, expectedIdentity: expectedIdentity)
        XCTAssertFalse(saved)
        let count = await wire.actionCount(); XCTAssertEqual(count, 0)
    }

    @MainActor func testDismissSuggestionsBindsOriginalScopeAndRevisionWithoutSelectingOrSendingDraft() async throws {
        let wire = ProductInteractionWire(), store = ProductInteractionStore()
        store.configure(request: { try await wire.request($0, $1) })
        await wire.useSuggestions()
        store.setScope(ProductInteractionFixture.scope); await store.refresh()
        let row = try XCTUnwrap(store.suggestions.first)
        let dismissed = await store.dismissSuggestions(row); XCTAssertTrue(dismissed)
        XCTAssertTrue(store.suggestions.isEmpty)
        let action = await wire.lastAction()
        XCTAssertEqual(action?["kind"], .string("suggestion.dismiss"))
        XCTAssertEqual(action?["session_id"], .string(ProductInteractionFixture.session))
        XCTAssertEqual(action?["run_id"], .string(ProductInteractionFixture.run))
        XCTAssertEqual(action?["arguments"]?["revision"], .number(1))
        XCTAssertNil(action?["arguments"]?["suggestion_id"].string)
        let repeated = await store.dismissSuggestions(row); XCTAssertFalse(repeated)
        store.setScope(SessionScope(sessionID: ProductInteractionFixture.otherSession, temporary: false))
        await store.refresh()
        let stale = await store.dismissSuggestions(row); XCTAssertFalse(stale)
        let writes = await wire.actionCount(); XCTAssertEqual(writes, 1)
    }
}
