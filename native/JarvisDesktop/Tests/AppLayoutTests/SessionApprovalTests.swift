import AppKit
import SwiftUI
import XCTest
@testable import DesktopCore
@testable import JarvisApp

private enum SessionApprovalFixture {
    static let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: false)
    static let run = String(repeating: "b", count: 32)
    static let workspace = String(repeating: "c", count: 32)
    static let group = String(repeating: "d", count: 32)
    static let client = String(repeating: "e", count: 64)
    static let destination = String(repeating: "9", count: 32)
    static let directory: [String: RPCValue] = [
        "workspace_id": .string(destination), "revision": .number(4),
        "name": .string("Pruebas\u{202e} Git"), "worktree": .bool(true),
    ]

    static func workspaceRequest(start: Bool = false) -> [String: RPCValue] {
        var fields: [String: RPCValue] = [
            "name": .string("Diseño"), "group_id": .string(group),
            "expected_group_revision": .number(8), "directory": .object(directory),
        ]
        if start {
            fields["title"] = .string("Chat\nprivado")
            fields["default_pinned"] = .bool(true)
        }
        return mutation(start ? "group_start" : "group_workspace", fields)
    }

    static func target(_ letter: String, title: String = "Conversación de prueba") -> RPCValue {
        .object(["session_id": .string(String(repeating: letter, count: 32)),
                 "expected_revision": .number(7), "expected_title": .string(title)])
    }

    static func mutation(_ action: String, _ fields: [String: RPCValue]) -> [String: RPCValue] {
        fields.merging(["action": .string(action), "workspace_id": .string(workspace),
                        "security_generation": .number(2)]) { _, base in base }
    }

    static func review(_ arguments: [String: RPCValue]) -> SessionsToolReview? {
        SessionsToolReview(argumentsJSON: ManagementValidation.json(.object(arguments)))
    }

    static func operation(_ arguments: [String: RPCValue], temporary: Bool = false,
                          requester: String? = client, toolName: String = SessionsToolReview.toolName) -> RPCValue {
        let json = ManagementValidation.json(.object(arguments))
        return .object(["approval_id": .string(String(repeating: "f", count: 32)),
                        "session_id": .string(scope.sessionID), "temporary": .bool(temporary),
                        "run_id": .string(run), "tool_name": .string(toolName),
                        "arguments_json": .string(json), "digest": .string(ManagementValidation.digest(json)),
                        "requester_client_id": requester.map(RPCValue.string) ?? .null,
                        "expires_at": .number(Date().addingTimeInterval(90).timeIntervalSince1970)])
    }
}

private enum SessionSendApprovalFixture {
    static let targetID = String(repeating: "1", count: 32)
    static let targetRunID = String(repeating: "2", count: 32)
    static let sourceRunID = String(repeating: "3", count: 32)
    static let sendID = String(repeating: "4", count: 32)
    static let title = "Revisión\u{202e} de tareas"
    static let message = "Primer paso\nSegundo\u{202e} paso"

    static let target: [String: RPCValue] = [
        "session_id": .string(targetID), "expected_title": .string(title), "expected_revision": .number(7),
        "workspace_id": .string(SessionApprovalFixture.workspace), "security_generation": .number(2),
        "agent_revision": .number(9),
    ]
    static let link: [String: RPCValue] = ["source_run_id": .string(sourceRunID), "send_id": .string(sendID)]

    static func send(_ mode: String, extra: [String: RPCValue] = [:]) -> [String: RPCValue] {
        let values: [String: RPCValue] = ["mode": .string(mode), "target": .object(target),
                                          "message": .string(message), "timeout_seconds": .number(30)]
        return values.merging(extra) { _, override in override }
    }

    static func review(_ arguments: [String: RPCValue]) -> SessionSendReview? {
        SessionSendReview(argumentsJSON: ManagementValidation.json(.object(arguments)),
                          source: SessionApprovalFixture.scope)
    }

    static func operation(_ arguments: [String: RPCValue], temporary: Bool = false,
                          requester: String? = SessionApprovalFixture.client) -> RPCValue {
        SessionApprovalFixture.operation(arguments, temporary: temporary, requester: requester,
                                         toolName: SessionSendReview.toolName)
    }
}

private enum SessionYieldApprovalFixture {
    static let yieldID = String(repeating: "5", count: 32)
    static let link: [String: RPCValue] = [
        "source_run_id": .string(SessionApprovalFixture.run), "yield_id": .string(yieldID),
        "source": .object(SessionSendApprovalFixture.target),
    ]
    static let yieldArguments: [String: RPCValue] = [
        "mode": .string("yield"), "controller": .object(SessionSendApprovalFixture.target),
        "checkpoint": .string(SessionSendApprovalFixture.message), "expires_in_seconds": .number(1800),
    ]

    static func review(_ arguments: [String: RPCValue]) -> SessionYieldReview? {
        SessionYieldReview(argumentsJSON: ManagementValidation.json(.object(arguments)),
                           source: SessionApprovalFixture.scope)
    }

    static func operation(_ arguments: [String: RPCValue], temporary: Bool = false,
                          requester: String? = SessionApprovalFixture.client) -> RPCValue {
        SessionApprovalFixture.operation(arguments, temporary: temporary, requester: requester,
                                         toolName: SessionYieldReview.toolName)
    }

    static let expiry = 1_800_000_000.0
    static let proof: [String: RPCValue] = [
        "yield_id": .string(yieldID), "controller_session_id": .string(SessionSendApprovalFixture.targetID),
        "expires_at_ns": .number(expiry * 1_000_000_000),
    ]
    static let finishedRun: [String: RPCValue] = [
        "run_id": .string(SessionApprovalFixture.run), "status": .string("completed"),
        "outcome": .string("known"), "cleanup_confirmed": .bool(true), "answer": .null,
        "answer_source": .null, "error": .null, "turn_handoff": .object(proof),
        "action_receipts": .array([.object([
            "operation_id": .string(yieldID), "tool_name": .string(SessionYieldReview.toolName),
            "succeeded": .bool(true), "verified": .bool(true), "effect_status": .string("known"),
            "output": .string("{\"status\":\"closing\"}"),
        ])]),
    ]
}

private actor SessionApprovalWire {
    let card: RPCValue
    private var recorded: [[String: RPCValue]] = []

    init(_ card: RPCValue) { self.card = card }

    func decisions() -> [[String: RPCValue]] { recorded }

    func request(_ method: String, _ parameters: [String: RPCValue]) throws -> RPCValue {
        switch method {
        case "approvals.list": return .object(["approvals": .array(recorded.isEmpty ? [card] : [])])
        case "approvals.decide":
            recorded.append(parameters)
            return .object(["accepted": .bool(true)])
        default: throw RPCFailure.invalidResponse
        }
    }
}

final class SessionApprovalTests: XCTestCase {
    @MainActor func testDelegationAmountWrapsInNarrowPanels() throws {
        _ = NSApplication.shared
        let amount = "9007199254740991 tokens · 999999999999999999.123456789012 USD"
        for scheme in [ColorScheme.light, .dark] {
            let label = BudgetAllocationLabel(title: "Reserva total para las tareas", amount: amount)
                .font(.callout).environment(\.colorScheme, scheme)
            let wide = try XCTUnwrap(ImageRenderer(content: label.frame(width: 800)).cgImage)
            let compact = try XCTUnwrap(ImageRenderer(content: label.frame(width: 270)).cgImage)
            XCTAssertEqual(compact.width, 270)
            XCTAssertGreaterThan(compact.height, wide.height * 2)
        }
    }

    @MainActor func testBackgroundDelegationShowsTotalAndRejectsRememberedApproval() async throws {
        let value = SessionApprovalFixture.operation([
            "background": .bool(true), "background_tokens": .number(6000),
            "background_cost": .string("0.123456789012")
        ], toolName: "agents_delegate")
        let (store, wire, operation) = try await fixture(value)
        XCTAssertTrue(store.requiresFreshApproval(operation))
        XCTAssertEqual(operation.delegationAllocation, "6000 tokens · 0.123456789012 USD")
        await store.decide(operation, allow: true, remember: "always")
        let decisions = await wire.decisions()
        XCTAssertTrue(decisions.isEmpty)
    }

    func testBatchShowsEveryExactTargetAndGroup() throws {
        let targets = [SessionApprovalFixture.target("1", title: "Diseño"),
                       SessionApprovalFixture.target("2", title: "Implementación")]
        let arguments = SessionApprovalFixture.mutation("patch_many", [
            "targets": .array(targets), "group_id": .string(SessionApprovalFixture.group),
            "changes": .object(["pinned": .bool(true), "group": .string("Plan de entrega")]),
        ])
        let review = try XCTUnwrap(SessionApprovalFixture.review(arguments))
        XCTAssertEqual(review.targets.map(\.title), ["Diseño", "Implementación"])
        XCTAssertEqual(review.targets.map(\.id), targets.compactMap { $0["session_id"].string })
        XCTAssertEqual(review.targets.map(\.revision), [7, 7])
        XCTAssertTrue(review.effect.contains("lote completo"))
        XCTAssertTrue(review.fields.contains("Fijar conversaciones"))
        XCTAssertTrue(review.fields.contains { $0.contains("Plan de entrega") })
        XCTAssertTrue(review.fields.contains { $0.contains(SessionApprovalFixture.group) })
        XCTAssertTrue(review.fields.contains { $0.contains(SessionApprovalFixture.workspace) })
    }

    func testOrderReviewPreservesChatAndCatalogSequenceAndRejectsDuplicates() throws {
        let entries: [RPCValue] = [
            .object(["name": .string("Beta"), "group_id": .string(SessionApprovalFixture.group),
                     "expected_group_revision": .number(5)]),
            .object(["name": .string("Alfa"), "group_id": .string(String(repeating: "8", count: 32)),
                     "expected_group_revision": .number(3)])
        ]
        var fields = SessionApprovalFixture.mutation("group_order", ["groups": .array(entries)])
        let review = try XCTUnwrap(SessionApprovalFixture.review(fields))
        XCTAssertTrue(review.fields[1].contains("1. Beta · revisión 5"))
        XCTAssertTrue(review.fields[2].contains("2. Alfa · revisión 3"))
        fields["groups"] = .array(entries + entries)
        XCTAssertNil(SessionApprovalFixture.review(fields))
        let targets = [SessionApprovalFixture.target("2", title: "Segundo"),
                       SessionApprovalFixture.target("1", title: "Primero")]
        fields = SessionApprovalFixture.mutation("order", ["targets": .array(targets)])
        let chatReview = try XCTUnwrap(SessionApprovalFixture.review(fields))
        XCTAssertEqual(chatReview.targets.map(\.title), ["Segundo", "Primero"])
        fields["targets"] = .array(targets + targets)
        XCTAssertNil(SessionApprovalFixture.review(fields))
    }

    func testDefaultsAndJoinHaveDistinctReviewsWithExplicitPinningPolicy() throws {
        var fields = SessionApprovalFixture.mutation("group_defaults", [
            "name": .string("Cola"), "group_id": .string(SessionApprovalFixture.group),
            "expected_group_revision": .number(6), "default_pinned": .bool(false)
        ])
        let settings = try XCTUnwrap(SessionApprovalFixture.review(fields))
        XCTAssertTrue(settings.fields.contains("Desfijar conversaciones"))
        XCTAssertTrue(settings.targets.isEmpty)
        fields["targets"] = .array([SessionApprovalFixture.target("1")])
        XCTAssertNil(SessionApprovalFixture.review(fields))
        fields["action"] = .string("group_join")
        fields["default_pinned"] = .null
        let join = try XCTUnwrap(SessionApprovalFixture.review(fields))
        XCTAssertNotEqual(join.title, settings.title)
        XCTAssertTrue(join.fields.contains("Conservar la fijación de cada conversación"))
        XCTAssertEqual(join.targets.count, 1)
        fields["default_pinned"] = .number(1)
        XCTAssertNil(SessionApprovalFixture.review(fields))
        fields.removeValue(forKey: "default_pinned")
        XCTAssertNil(SessionApprovalFixture.review(fields))
    }

    func testGroupFolderReviewDistinguishesListingSelectionAndRemoval() throws {
        let lookup: [String: RPCValue] = ["action": .string("group_folders")]
        let catalog = try XCTUnwrap(SessionApprovalFixture.review(lookup))
        XCTAssertTrue(catalog.effect.contains("carpeta registrada"))
        XCTAssertTrue(catalog.fields.contains { $0.contains("rutas") })
        XCTAssertNil(SessionApprovalFixture.review(SessionApprovalFixture.mutation("group_folders", [:])))

        var fields = SessionApprovalFixture.workspaceRequest()
        let choice = try XCTUnwrap(SessionApprovalFixture.review(fields))
        XCTAssertTrue(choice.targets.isEmpty)
        XCTAssertTrue(choice.effect.contains("otra aprobación"))
        XCTAssertTrue(choice.fields.contains { $0.contains(SessionApprovalFixture.group) && $0.contains("revisión 8") })
        XCTAssertTrue(choice.fields.contains { $0.contains(SessionApprovalFixture.workspace) && $0.contains("generación 2") })
        XCTAssertTrue(choice.fields.contains { $0.contains(SessionApprovalFixture.destination) && $0.contains("revisión 4") })
        XCTAssertTrue(choice.fields.contains { $0.contains(#"Pruebas\u{202e} Git"#) })
        XCTAssertTrue(choice.fields.contains { $0.contains("árbol de trabajo Git ya registrado") })
        fields["directory"] = .null
        let clear = try XCTUnwrap(SessionApprovalFixture.review(fields))
        XCTAssertTrue(clear.title.contains("Quitar"))
        XCTAssertFalse(clear.fields.contains { $0.contains(SessionApprovalFixture.destination) })
        fields.removeValue(forKey: "directory")
        XCTAssertNil(SessionApprovalFixture.review(fields))
    }

    func testGroupStartShowsTheNewChatDestinationAndSavedPinPolicy() throws {
        var fields = SessionApprovalFixture.workspaceRequest(start: true)
        let start = try XCTUnwrap(SessionApprovalFixture.review(fields))
        XCTAssertTrue(start.targets.isEmpty)
        XCTAssertTrue(start.title.contains("privada"))
        XCTAssertTrue(start.effect.contains("chat vacío"))
        XCTAssertTrue(start.effect.contains("historial, miembros ni credenciales"))
        XCTAssertTrue(start.effect.contains("ni creará ramas"))
        XCTAssertTrue(start.fields.contains(#"Título · Chat\u{a}privado"#))
        XCTAssertTrue(start.fields.contains { $0.contains("Diseño") && $0.contains("espacio de destino") })
        XCTAssertTrue(start.fields.contains("Fijar la conversación nueva"))
        var directory = SessionApprovalFixture.directory
        directory["workspace_id"] = .string(SessionApprovalFixture.workspace)
        directory["worktree"] = .bool(false)
        fields["directory"] = .object(directory)
        fields["default_pinned"] = .bool(false)
        let same = try XCTUnwrap(SessionApprovalFixture.review(fields))
        XCTAssertFalse(same.fields.contains { $0.contains("espacio de destino") })
        XCTAssertTrue(same.fields.contains { $0.contains("sin requisito de árbol Git") })
        XCTAssertTrue(same.fields.contains("Dejar la conversación nueva sin fijar"))
        fields["default_pinned"] = .null
        fields["title"] = .string(String(repeating: "á", count: 64))
        let unpinned = try XCTUnwrap(SessionApprovalFixture.review(fields))
        XCTAssertTrue(unpinned.fields.contains("Sin preferencia de fijación"))
    }

    func testGroupWorkspaceAndStartRejectIncompleteOrExpandedDestinations() {
        let invalidDirectoryFields: [[String: RPCValue]] = [
            ["workspace_id": .string(String(repeating: "z", count: 32))],
            ["revision": .number(0)], ["revision": .number(1.5)], ["revision": .bool(true)],
            ["name": .string(" ")], ["name": .string(String(repeating: "ñ", count: 65))],
            ["worktree": .number(1)], ["worktree": .null], ["path": .string("/extra")],
        ]
        let invalidFields: [[String: RPCValue]] = [
            ["group_id": .null], ["expected_group_revision": .number(0)], ["targets": .array([])],
            ["default_pinned": .number(1)], ["title": .string(" ")],
            ["title": .string(String(repeating: "á", count: 65))],
        ]
        for starting in [false, true] {
            let request = SessionApprovalFixture.workspaceRequest(start: starting)
            for key in request.keys {
                XCTAssertNil(SessionApprovalFixture.review(request.filter { $0.key != key }))
            }
            var fields = request
            for replacement in invalidDirectoryFields {
                fields["directory"] = .object(SessionApprovalFixture.directory.merging(replacement) { _, new in new })
                XCTAssertNil(SessionApprovalFixture.review(fields))
            }
            for key in SessionApprovalFixture.directory.keys {
                fields["directory"] = .object(SessionApprovalFixture.directory.filter { $0.key != key })
                XCTAssertNil(SessionApprovalFixture.review(fields))
            }
            for amendment in invalidFields {
                XCTAssertNil(SessionApprovalFixture.review(request.merging(amendment) { _, new in new }))
            }
        }
        var start = SessionApprovalFixture.workspaceRequest(start: true)
        start["directory"] = .null
        XCTAssertNil(SessionApprovalFixture.review(start))
    }

    @MainActor func testGroupFolderOperationsNeedSeparateOneUseApprovals() async throws {
        let requests: [[String: RPCValue]] = [
            ["action": .string("group_folders")], SessionApprovalFixture.workspaceRequest(),
            SessionApprovalFixture.workspaceRequest(start: true),
        ]
        for request in requests {
            let (store, wire, operation) = try await fixture(SessionApprovalFixture.operation(request))
            XCTAssertTrue(store.requiresFreshApproval(operation))
            XCTAssertTrue(store.mayApprove(operation))
            await store.decide(operation, allow: true, remember: "session")
            await store.decide(operation, allow: true, remember: "always")
            let remembered = await wire.decisions()
            XCTAssertTrue(remembered.isEmpty)
            await store.decide(operation, allow: true)
            let decisions = await wire.decisions()
            XCTAssertEqual(decisions, [operation.decision(allow: true)])
        }
    }

    func testGroupOperationsDiscloseNamesAndConversationConsequences() throws {
        let create = SessionApprovalFixture.mutation("group_create", ["name": .string("Diseño")])
        let createReview = try XCTUnwrap(SessionApprovalFixture.review(create))
        XCTAssertEqual(createReview.title, "Crear grupo")
        XCTAssertTrue(createReview.targets.isEmpty)

        let groupFields: [String: RPCValue] = ["name": .string("Diseño"), "group_id": .null,
            "expected_group_revision": .number(0), "targets": .array([SessionApprovalFixture.target("2")])]
        let delete = SessionApprovalFixture.mutation("group_delete", groupFields)
        let deleteReview = try XCTUnwrap(SessionApprovalFixture.review(delete))
        XCTAssertTrue(deleteReview.effect.contains("se conservarán sin grupo"))
        XCTAssertEqual(deleteReview.targets.count, 1)

        var renameFields = groupFields
        renameFields["new_name"] = .string("Construcción")
        let rename = SessionApprovalFixture.mutation("group_rename", renameFields)
        let renameReview = try XCTUnwrap(SessionApprovalFixture.review(rename))
        XCTAssertTrue(renameReview.fields.contains { $0.contains("Diseño") })
        XCTAssertTrue(renameReview.fields.contains { $0.contains("Construcción") })
    }

    func testReviewMakesControlCharactersVisibleWithoutChangingTheApprovedTitle() throws {
        let title = "A\nB\u{202e}C"
        let target = SessionApprovalFixture.target("1", title: title)
        let arguments = SessionApprovalFixture.mutation("patch_many", [
            "targets": .array([target]), "group_id": .null,
            "changes": .object(["group": .string("Pruebas\n2026")]),
        ])
        let review = try XCTUnwrap(SessionApprovalFixture.review(arguments))
        XCTAssertEqual(review.targets.first?.title, title)
        XCTAssertEqual(review.targets.first?.displayTitle, #"A\u{a}B\u{202e}C"#)
        XCTAssertTrue(review.fields.contains { $0.contains(#"Pruebas\u{a}2026"#) })
    }

    func testAssignmentShowsResponsibilityWhileRetainingAccessRules() throws {
        let target = SessionApprovalFixture.target("1")
        let arguments = SessionApprovalFixture.mutation("assign_owner", ["target": target,
            "assignee": .object(["kind": .string("client"), "id": .string(SessionApprovalFixture.client)])])
        let review = try XCTUnwrap(SessionApprovalFixture.review(arguments))
        XCTAssertEqual(review.title, "Asignar responsable")
        XCTAssertTrue(review.effect.contains("permisos de la conversación"))
        XCTAssertTrue(review.fields.contains { $0.contains(SessionApprovalFixture.client) })
        let clear = SessionApprovalFixture.mutation("assign_owner", ["target": target, "assignee": .null])
        XCTAssertEqual(SessionApprovalFixture.review(clear)?.title, "Retirar responsable")
        let invalid = SessionApprovalFixture.mutation("assign_owner", ["target": target,
            "assignee": .object(["kind": .string("client"), "id": .string("inválido")])])
        XCTAssertNil(SessionApprovalFixture.review(invalid))
    }

    func testRejectsMalformedBatchAndListScope() {
        let target = SessionApprovalFixture.target("1")
        let changes: RPCValue = .object(["group": .null])
        let invalidRows: [[RPCValue]] = [[], [target, target], Array(repeating: target, count: 9),
            [SessionApprovalFixture.target("1", title: String(repeating: "á", count: 257))]]
        for rows in invalidRows {
            XCTAssertNil(SessionApprovalFixture.review(SessionApprovalFixture.mutation("patch_many", [
                "targets": .array(rows), "changes": changes,
            ])))
        }
        let list: [String: RPCValue] = ["action": .string("list"), "group_name": .string("Diseño"),
                                      "offset": .number(8), "limit": .number(4)]
        XCTAssertTrue(SessionApprovalFixture.review(list)?.effect.contains("Codex recibirá metadatos") == true)
        XCTAssertTrue(SessionApprovalFixture.review(list)?.fields.contains { $0.contains("Diseño") } == true)
        XCTAssertNil(SessionApprovalFixture.review(list.merging(["limit": .number(9)]) { _, changed in changed }))
        XCTAssertNil(SessionApprovalFixture.review(list.merging(["workspace_id": .string(SessionApprovalFixture.workspace)]) { _, changed in changed }))
    }

    @MainActor func testAllowRequiresTheReviewedShapeAndOneUseDecision() async throws {
        let valid = SessionApprovalFixture.operation(["action": .string("list")])
        let (store, wire, operation) = try await fixture(valid)
        XCTAssertTrue(store.requiresFreshApproval(operation))
        XCTAssertTrue(store.mayApprove(operation))
        await store.decide(operation, allow: true, remember: "session")
        await store.decide(operation, allow: true, remember: "always")
        let remembered = await wire.decisions()
        XCTAssertTrue(remembered.isEmpty)
        await store.decide(operation, allow: true)
        let decisions = await wire.decisions()
        XCTAssertEqual(decisions, [operation.decision(allow: true)])

        let malformed = SessionApprovalFixture.operation(["action": .string("patch_many")])
        let unsigned = SessionApprovalFixture.operation(["action": .string("list")], requester: nil)
        for card in [malformed, unsigned] {
            let (rejectedStore, rejectedWire, rejectedOperation) = try await fixture(card)
            XCTAssertFalse(rejectedStore.mayApprove(rejectedOperation))
            await rejectedStore.decide(rejectedOperation, allow: true)
            let approvals = await rejectedWire.decisions()
            XCTAssertTrue(approvals.isEmpty)
            await rejectedStore.decide(rejectedOperation, allow: false)
            let denials = await rejectedWire.decisions()
            XCTAssertEqual(denials, [rejectedOperation.decision(allow: false)])
        }
    }

    func testTemporarySourceDisablesSessionAdministrationReview() throws {
        let card = SessionApprovalFixture.operation(["action": .string("list")], temporary: true)
        let scope = SessionScope(sessionID: SessionApprovalFixture.scope.sessionID, temporary: true)
        let operation = try ApprovalOperation(card, expectedScope: scope, expectedRunID: SessionApprovalFixture.run)
        XCTAssertNil(operation.sessionsReview)
    }

    func testSessionSendShowsBoundDestinationDeadlineAndExactMessage() throws {
        let review = try XCTUnwrap(SessionSendApprovalFixture.review(SessionSendApprovalFixture.send("followup")))
        let destination = try XCTUnwrap(review.destination)
        let binding = try XCTUnwrap(destination.binding)
        XCTAssertEqual(review.mode, .followup)
        XCTAssertTrue(review.mode.effect.contains("turno sin herramientas"))
        XCTAssertEqual(destination.id, SessionSendApprovalFixture.targetID)
        XCTAssertEqual(destination.title, SessionSendApprovalFixture.title)
        XCTAssertEqual(destination.displayTitle, #"Revisión\u{202e} de tareas"#)
        XCTAssertEqual(binding.workspaceID, SessionApprovalFixture.workspace)
        XCTAssertEqual(binding.revision, 7)
        XCTAssertEqual(binding.generation, 2)
        XCTAssertEqual(binding.agentRevision, 9)
        XCTAssertEqual(review.timeoutSeconds, 30)
        XCTAssertEqual(review.message, SessionSendApprovalFixture.message)
        XCTAssertEqual(review.displayMessage, "Primer paso\nSegundo\\u{202e} paso")
    }

    func testSessionSendSteerAndResumeRequireExactRunAndPriorSend() throws {
        let steer = SessionSendApprovalFixture.send("steer", extra: [
            "expected_run_id": .string(SessionSendApprovalFixture.targetRunID),
        ])
        let guidance = try XCTUnwrap(SessionSendApprovalFixture.review(steer))
        XCTAssertEqual(guidance.mode, .steer)
        XCTAssertEqual(guidance.expectedRunID, SessionSendApprovalFixture.targetRunID)
        XCTAssertTrue(guidance.mode.effect.contains("se mostrarán por separado"))
        XCTAssertNil(guidance.link)
        XCTAssertNil(SessionSendApprovalFixture.review(SessionSendApprovalFixture.send("steer")))

        let resume = SessionSendApprovalFixture.send("resume", extra: SessionSendApprovalFixture.link)
        let successor = try XCTUnwrap(SessionSendApprovalFixture.review(resume))
        XCTAssertEqual(successor.mode, .resume)
        XCTAssertEqual(successor.link?.sourceRunID, SessionSendApprovalFixture.sourceRunID)
        XCTAssertEqual(successor.link?.sendID, SessionSendApprovalFixture.sendID)
        XCTAssertNil(successor.expectedRunID)
        XCTAssertNil(SessionSendApprovalFixture.review(SessionSendApprovalFixture.send("resume")))
    }

    func testSessionSendReadOperationsAreScopedAndHaveNoMessage() throws {
        let inspect: [String: RPCValue] = ["mode": .string("inspect"), "expected_title": .string("Destino"),
                                          "session_id": .string(SessionSendApprovalFixture.targetID)]
        let inspection = try XCTUnwrap(SessionSendApprovalFixture.review(inspect))
        XCTAssertEqual(inspection.mode, .inspect)
        XCTAssertEqual(inspection.destination?.id, SessionSendApprovalFixture.targetID)
        XCTAssertNil(inspection.destination?.binding)
        XCTAssertNil(inspection.message)

        let status = SessionSendApprovalFixture.link.merging(["mode": .string("status")]) { current, _ in current }
        let result = try XCTUnwrap(SessionSendApprovalFixture.review(status))
        XCTAssertEqual(result.mode, .status)
        XCTAssertEqual(result.link?.sendID, SessionSendApprovalFixture.sendID)
        XCTAssertNil(result.destination)
        XCTAssertNil(result.message)
        XCTAssertNil(SessionSendApprovalFixture.review(status.merging(["message": .string("extra")]) { _, new in new }))
    }

    func testSessionSendRejectsInvalidDestinationMessageAndDeadline() {
        let invalidChanges: [[String: RPCValue]] = [
            ["target": .object(SessionSendApprovalFixture.target.merging(["temporary": .bool(false)]) { _, new in new })],
            ["target": .object(SessionSendApprovalFixture.target.merging([
                "session_id": .string(SessionApprovalFixture.scope.sessionID),
            ]) { _, new in new })],
            ["target": .object(SessionSendApprovalFixture.target.merging(["agent_revision": .number(0)]) { _, new in new })],
            ["message": .string(String(repeating: "é", count: 2001))], ["message": .string(" x\0")],
            ["message": .string("\n ")], ["timeout_seconds": .number(31)], ["timeout_seconds": .bool(true)],
            ["timeout_seconds": .number(1.5)], ["expected_run_id": .string(SessionSendApprovalFixture.targetRunID)],
        ]
        for change in invalidChanges {
            XCTAssertNil(SessionSendApprovalFixture.review(SessionSendApprovalFixture.send("followup", extra: change)))
        }
    }

    @MainActor func testSessionSendApprovalOnlyAllowsAValidOneUseRequest() async throws {
        let arguments = SessionSendApprovalFixture.send("followup")
        let (store, wire, operation) = try await fixture(SessionSendApprovalFixture.operation(arguments))
        XCTAssertTrue(store.requiresFreshApproval(operation))
        XCTAssertTrue(store.mayApprove(operation))
        await store.decide(operation, allow: true, remember: "session")
        await store.decide(operation, allow: true, remember: "always")
        let remembered = await wire.decisions()
        XCTAssertTrue(remembered.isEmpty)
        await store.decide(operation, allow: true)
        let decisions = await wire.decisions()
        XCTAssertEqual(decisions, [operation.decision(allow: true)])

        let malformed = SessionSendApprovalFixture.operation(["mode": .string("steer")])
        let unsigned = SessionSendApprovalFixture.operation(arguments, requester: nil)
        for card in [malformed, unsigned] {
            let (rejectedStore, rejectedWire, rejectedOperation) = try await fixture(card)
            XCTAssertFalse(rejectedStore.mayApprove(rejectedOperation))
            await rejectedStore.decide(rejectedOperation, allow: true)
            let approvals = await rejectedWire.decisions()
            XCTAssertTrue(approvals.isEmpty)
            await rejectedStore.decide(rejectedOperation, allow: false)
            let denials = await rejectedWire.decisions()
            XCTAssertEqual(denials, [rejectedOperation.decision(allow: false)])
        }

        let temporary = SessionSendApprovalFixture.operation(arguments, temporary: true)
        let temporaryScope = SessionScope(sessionID: SessionApprovalFixture.scope.sessionID, temporary: true)
        let temporaryOperation = try ApprovalOperation(temporary, expectedScope: temporaryScope,
                                                       expectedRunID: SessionApprovalFixture.run)
        XCTAssertNil(temporaryOperation.sessionSendReview)
    }

    func testSessionYieldShowsBoundControllerPrivateCheckpointAndExpiry() throws {
        let arguments = SessionYieldApprovalFixture.yieldArguments
        let review = try XCTUnwrap(SessionYieldApprovalFixture.review(arguments))
        XCTAssertEqual(review.mode, .yield)
        XCTAssertEqual(review.endpoint.id, SessionSendApprovalFixture.targetID)
        XCTAssertEqual(review.endpoint.binding?.revision, 7)
        XCTAssertEqual(review.endpoint.binding?.generation, 2)
        XCTAssertEqual(review.endpoint.binding?.agentRevision, 9)
        XCTAssertEqual(review.seconds, 1800)
        XCTAssertEqual(review.text, SessionSendApprovalFixture.message)
        XCTAssertEqual(review.displayText, "Primer paso\nSegundo\\u{202e} paso")
        XCTAssertNil(review.reference)

        let invalidChanges: [[String: RPCValue]] = [
            ["expires_in_seconds": .number(29)], ["expires_in_seconds": .number(1801)],
            ["checkpoint": .string(String(repeating: "é", count: 2001))],
            ["checkpoint": .string("x\0")], ["message": .string("extra")],
            ["controller": .object(SessionSendApprovalFixture.target.merging([
                "session_id": .string(SessionApprovalFixture.scope.sessionID),
            ]) { _, changed in changed })],
        ]
        for change in invalidChanges {
            XCTAssertNil(SessionYieldApprovalFixture.review(arguments.merging(change) { _, changed in changed }))
        }
    }

    func testSessionYieldInspectStatusAndResumeExposeOnlyTheirExactReviewFields() throws {
        let inspect: [String: RPCValue] = ["mode": .string("inspect"),
            "session_id": .string(SessionSendApprovalFixture.targetID), "expected_title": .string("Pruebas")]
        let inspected = try XCTUnwrap(SessionYieldApprovalFixture.review(inspect))
        XCTAssertEqual(inspected.endpoint.title, "Pruebas")
        XCTAssertNil(inspected.endpoint.binding)
        XCTAssertNil(inspected.text)

        let status = SessionYieldApprovalFixture.link.merging(["mode": .string("status")]) { _, changed in changed }
        let reviewedStatus = try XCTUnwrap(SessionYieldApprovalFixture.review(status))
        XCTAssertEqual(reviewedStatus.reference?.yieldID, SessionYieldApprovalFixture.yieldID)
        XCTAssertEqual(reviewedStatus.reference?.sourceRunID, SessionApprovalFixture.run)
        XCTAssertNil(reviewedStatus.text)
        XCTAssertNil(SessionYieldApprovalFixture.review(status.merging(["message": .string("extra")]) { _, changed in changed }))

        let resume = SessionYieldApprovalFixture.link.merging([
            "mode": .string("resume"), "message": .string("Continuar"), "timeout_seconds": .number(1),
        ]) { _, changed in changed }
        let reviewedResume = try XCTUnwrap(SessionYieldApprovalFixture.review(resume))
        XCTAssertEqual(reviewedResume.reference, reviewedStatus.reference)
        XCTAssertEqual(reviewedResume.text, "Continuar")
        XCTAssertEqual(reviewedResume.seconds, 1)
        XCTAssertNil(SessionYieldApprovalFixture.review(resume.merging(["timeout_seconds": .number(31)]) { _, changed in changed }))
    }

    @MainActor func testChildYieldReviewAndReceiptBindTheExactTask() async throws {
        let goal = String(repeating: "7", count: 32)
        let child = String(repeating: "8", count: 32)
        let ids: [String: RPCValue] = ["goal_id": .string(goal), "child_run_id": .string(child)]
        var arguments = SessionYieldApprovalFixture.yieldArguments.merging(ids) { _, new in new }
        arguments["mode"] = .string("yield_child")
        let review = try XCTUnwrap(SessionYieldApprovalFixture.review(arguments))
        XCTAssertEqual(review.mode, .yieldChild)
        XCTAssertEqual(review.goalID, goal)
        XCTAssertEqual(review.childRunID, child)
        XCTAssertEqual(review.endpoint.id, SessionSendApprovalFixture.targetID)
        let (store, _, operation) = try await fixture(SessionYieldApprovalFixture.operation(arguments))
        XCTAssertTrue(store.requiresFreshApproval(operation))
        XCTAssertTrue(store.mayApprove(operation))
        for key in ids.keys {
            XCTAssertNil(SessionYieldApprovalFixture.review(arguments.filter { $0.key != key }))
        }
        arguments["child_run_id"] = .string(goal)
        XCTAssertNil(SessionYieldApprovalFixture.review(arguments))
        var proof = SessionYieldApprovalFixture.proof.merging(ids) { _, new in new }
        var fields = SessionYieldApprovalFixture.finishedRun
        fields["turn_handoff"] = .object(proof)
        let run = try ConversationRun(.object(fields), expectedID: SessionApprovalFixture.run,
                                      expectedScope: SessionApprovalFixture.scope)
        XCTAssertEqual(run.turnHandoff?.goalID, goal)
        XCTAssertEqual(run.turnHandoff?.childRunID, child)
        proof.removeValue(forKey: "child_run_id")
        fields["turn_handoff"] = .object(proof)
        XCTAssertThrowsError(try ConversationRun(.object(fields), expectedID: SessionApprovalFixture.run,
                                                  expectedScope: SessionApprovalFixture.scope))
    }

    @MainActor func testSessionYieldApprovalRequiresSignedDurableSourceAndFreshDecision() async throws {
        let arguments = SessionYieldApprovalFixture.yieldArguments
        let (store, wire, operation) = try await fixture(SessionYieldApprovalFixture.operation(arguments))
        XCTAssertTrue(store.requiresFreshApproval(operation))
        XCTAssertTrue(store.mayApprove(operation))
        await store.decide(operation, allow: true, remember: "session")
        let remembered = await wire.decisions()
        XCTAssertTrue(remembered.isEmpty)
        await store.decide(operation, allow: true)
        let decisions = await wire.decisions()
        XCTAssertEqual(decisions, [operation.decision(allow: true)])

        let malformed = SessionYieldApprovalFixture.operation(["mode": .string("resume")])
        let unsigned = SessionYieldApprovalFixture.operation(arguments, requester: nil)
        for card in [malformed, unsigned] {
            let (rejectedStore, rejectedWire, rejectedOperation) = try await fixture(card)
            XCTAssertFalse(rejectedStore.mayApprove(rejectedOperation))
            await rejectedStore.decide(rejectedOperation, allow: true)
            let approvals = await rejectedWire.decisions()
            XCTAssertTrue(approvals.isEmpty)
        }
        let temporaryScope = SessionScope(sessionID: SessionApprovalFixture.scope.sessionID, temporary: true)
        let temporary = try ApprovalOperation(SessionYieldApprovalFixture.operation(arguments, temporary: true),
                                             expectedScope: temporaryScope, expectedRunID: SessionApprovalFixture.run)
        XCTAssertNil(temporary.sessionYieldReview)
    }

    func testConfirmedHandoffReceiptRequiresKnownCleanTerminalRunAndMatchingAction() throws {
        let fields = SessionYieldApprovalFixture.finishedRun
        let runID = SessionApprovalFixture.run
        let scope = SessionApprovalFixture.scope
        let run = try ConversationRun(.object(fields), expectedID: runID, expectedScope: scope)
        let receipt = try XCTUnwrap(run.turnHandoff)
        XCTAssertEqual(receipt.yieldID, SessionYieldApprovalFixture.yieldID)
        XCTAssertEqual(receipt.sourceRunID, runID)
        XCTAssertEqual(receipt.controllerSessionID, SessionSendApprovalFixture.targetID)
        XCTAssertEqual(receipt.expiresAt.timeIntervalSince1970, SessionYieldApprovalFixture.expiry)

        let wrongController = SessionYieldApprovalFixture.proof.merging(["controller_session_id": .string(scope.sessionID)]) { _, changed in changed }
        let wrongYield = SessionYieldApprovalFixture.proof.merging(["yield_id": .string(String(repeating: "6", count: 32))]) { _, changed in changed }
        let invalidChanges: [[String: RPCValue]] = [
            ["cleanup_confirmed": .bool(false)], ["answer": .string("Respuesta incompatible")],
            ["status": .string("running"), "outcome": .string("pending")], ["action_receipts": .array([])],
            ["turn_handoff": .object(wrongController)], ["turn_handoff": .object(wrongYield)],
        ]
        for change in invalidChanges {
            let invalid = RPCValue.object(fields.merging(change) { _, changed in changed })
            XCTAssertThrowsError(try ConversationRun(invalid, expectedID: runID, expectedScope: scope))
        }
        let legacy = fields.filter { $0.key != "turn_handoff" }
        XCTAssertNil(try ConversationRun(.object(legacy), expectedID: runID, expectedScope: scope).turnHandoff)
    }

    @MainActor private func fixture(_ card: RPCValue) async throws
        -> (AccessStore, SessionApprovalWire, ApprovalOperation) {
        let wire = SessionApprovalWire(card)
        let store = AccessStore(request: { try await wire.request($0, $1) })
        store.setContext(SessionApprovalFixture.scope)
        store.refreshCapabilities(.object(["tools": .bool(true)]))
        try await store.refreshApprovals(runID: SessionApprovalFixture.run)
        return (store, wire, try XCTUnwrap(store.approvals.first))
    }
}
