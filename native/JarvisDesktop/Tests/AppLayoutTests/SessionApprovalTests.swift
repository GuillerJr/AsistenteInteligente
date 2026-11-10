import Foundation
import XCTest
@testable import DesktopCore
@testable import JarvisApp

private enum SessionApprovalFixture {
    static let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: false)
    static let run = String(repeating: "b", count: 32)
    static let workspace = String(repeating: "c", count: 32)
    static let group = String(repeating: "d", count: 32)
    static let client = String(repeating: "e", count: 64)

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
                          requester: String? = client) -> RPCValue {
        let json = ManagementValidation.json(.object(arguments))
        return .object(["approval_id": .string(String(repeating: "f", count: 32)),
                        "session_id": .string(scope.sessionID), "temporary": .bool(temporary),
                        "run_id": .string(run), "tool_name": .string(SessionsToolReview.toolName),
                        "arguments_json": .string(json), "digest": .string(ManagementValidation.digest(json)),
                        "requester_client_id": requester.map(RPCValue.string) ?? .null,
                        "expires_at": .number(Date().addingTimeInterval(90).timeIntervalSince1970)])
    }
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
