import Foundation
import XCTest
@testable import DesktopCore
@testable import JarvisApp

final class ServiceRestartReviewTests: XCTestCase {
    private let chat = String(repeating: "1", count: 32)
    private let run = String(repeating: "2", count: 32)
    private let profile = String(repeating: "3", count: 32)
    private let generation = String(repeating: "a", count: 32)

    private func operation(_ action: String = "restart_service", signed: Bool = true,
                           temporary: Bool = false, extra: [String: RPCValue] = [:]) throws -> ApprovalOperation {
        let scope = SessionScope(sessionID: chat, temporary: temporary)
        let arguments: [String: RPCValue] = ["action": .string(action), "expected_generation": .string(generation)]
        let json = ManagementValidation.json(.object(arguments.merging(extra) { _, new in new }))
        return try ApprovalOperation(.object([
            "approval_id": .string(String(repeating: "5", count: 32)),
            "session_id": .string(chat), "run_id": .string(run), "temporary": .bool(temporary),
            "arguments_json": .string(json), "digest": .string(ManagementValidation.digest(json)),
            "requester_client_id": signed ? .string(String(repeating: "c", count: 64)) : .null,
            "tool_name": .string("gateway"), "expires_at": .number(Date().addingTimeInterval(120).timeIntervalSince1970),
        ]), expectedScope: scope, expectedRunID: run)
    }

    @MainActor func testChatApprovalSchedulesOnlyAndNeverRemembers() async throws {
        let store = AccessStore(request: { _, _ in
            XCTFail("No se debe enviar la decisión")
            throw RPCFailure.invalidResponse
        })
        let card = try operation()
        store.setContext(card.scope)
        store.approvals = [card]
        let review = try XCTUnwrap(GatewayActionReview(card))
        XCTAssertEqual(review, .restartService)
        XCTAssertTrue(review.detail.contains("otra confirmación"))
        XCTAssertTrue(review.detail.contains("credenciales en memoria"))
        XCTAssertTrue(store.requiresFreshApproval(card))
        XCTAssertTrue(store.mayApprove(card))
        await store.decide(card, allow: true, remember: "always")
        await store.decide(card, allow: true, remember: "session")
        XCTAssertEqual(GatewayActionReview(try operation("restart")), .restart)
        XCTAssertEqual(GatewayActionReview(try operation("cleanup")), .cleanup)
        let invalid = try [
            operation(temporary: true), operation(signed: false), operation("unknown"),
            operation(extra: ["expected_generation": .string("x")]),
            operation(extra: ["immediate": .bool(true)]),
        ]
        for item in invalid {
            store.setContext(item.scope)
            store.approvals = [item]
            XCTAssertFalse(store.mayApprove(item))
            await store.decide(item, allow: true)
        }
    }

    @MainActor func testNoStatusWithoutOwnerAndNoHandoffDuringWorkOrWithTemporaryDrafts() async throws {
        let store = ChatStore(request: { _, _ in
            XCTFail("No se puede consultar otro servicio")
            throw RPCFailure.invalidResponse
        })
        func session(_ id: String, temporary: Bool = false) throws -> ChatSession {
            try XCTUnwrap(ChatSession(.object([
                "session_id": .string(id), "temporary": .bool(temporary), "agent_id": .string("jarvis"),
                "title": .string("Prueba de reinicio"),
            ])))
        }
        let a = try session(chat), b = try session(String(repeating: "8", count: 32))
        let temporary = try session(String(repeating: "9", count: 32), temporary: true)
        store.ready = true
        store.sessions = [a, b]
        store.selectedID = a.id
        store.draft = "Texto A"
        XCTAssertTrue(store.serviceRestartIdle)
        XCTAssertNil(store.restartSource)
        XCTAssertTrue(store.serviceRestartClient === store.serviceRestartClient)
        let previous = store.restartSelectionID
        store.selectedID = b.id
        store.draft = "Texto B"
        store.selectedID = a.id
        XCTAssertNotEqual(store.restartSelectionID, previous)
        store.handoffPreparing = true
        XCTAssertFalse(store.mayHandoff)
        XCTAssertTrue(store.serviceRestartIdle)
        store.handoffPreparing = false
        store.activeRunID = run
        XCTAssertFalse(store.serviceRestartIdle)
        store.activeRunID = nil
        store.access.approvals = [try operation()]
        XCTAssertFalse(store.serviceRestartIdle)
        store.access.approvals = []
        store.sessions.append(temporary)
        XCTAssertFalse(store.serviceRestartIdle)
        store.selectedID = temporary.id
        store.draft = "Temporal"
        store.selectedID = a.id
        store.sessions = [a, b]
        XCTAssertTrue(store.hasTemporaryRestartState)
        XCTAssertFalse(store.serviceRestartIdle)
        let snapshot = store.durableDraftSnapshot
        XCTAssertEqual(snapshot.value(for: a.scope), "Texto A")
        XCTAssertEqual(snapshot.value(for: b.scope), "Texto B")
        XCTAssertTrue(snapshot.value(for: temporary.scope).isEmpty)
    }

    private func status(_ version: Int, inode: String = "15", profileID: String? = nil) throws -> LocalProfileStatus {
        try LocalProfileStatus(.object([
            "profile_id": .string(profileID ?? profile), "generation": .number(Double(version)),
            "root_identity": .object(["device": .string("7"), "inode": .string(inode)]),
            "restore_admission": .null, "provider_choice": .object([
                "required": .bool(false), "selected": .bool(true), "query_status_allowed": .bool(true), "revision": .number(1),
            ]),
        ]))
    }

    @MainActor func testOnlyConsultationMayAdvanceGenerationAndReviewBindsExactOwnerRootAndTurn() async throws {
        let local = try status(7)
        let owner = ServiceOwnerIdentity(ownerID: UUID(), processIdentifier: 5551)
        let response: RPCValue = .object(["request": .object([
            "request_id": .string(generation), "session_id": .string(chat), "run_id": .string(run),
            "profile_id": .string(profile), "generation": .number(7), "pid": .number(5551),
        ])])
        let client = ServiceRestartClient(request: { method, _ in
            XCTAssertEqual(method, "gateway.service_restart.status")
            return response
        })
        let pending = try await client.status(sessionID: chat, origin: local, predecessor: owner)
        let ticket = try XCTUnwrap(pending)
        func source(_ status: LocalProfileStatus, id: String? = nil, turn: String? = nil,
                    predecessor: ServiceOwnerIdentity? = nil) -> ServiceRestartSource {
            ServiceRestartSource(runtime: UUID(), selection: UUID(), sessionID: id ?? chat, runID: turn ?? run,
                context: "fixture", profile: status.scope, root: status.identity, owner: predecessor ?? owner)
        }
        let selected = source(local)
        let review = try XCTUnwrap(ServiceRestartReview(source: selected, request: ticket))
        XCTAssertTrue(review.detail(dismissing: false).contains(run))
        XCTAssertTrue(review.detail(dismissing: false).contains("5551"))
        XCTAssertTrue(review.detail(dismissing: false).contains("La sesión de Codex puede seguir guardada"))
        XCTAssertFalse(review.detail(dismissing: true).contains("credenciales"))
        XCTAssertTrue(review.detail(dismissing: true).contains("seguirá en ejecución"))
        XCTAssertTrue(selected.matches(try status(8), consulting: true))
        XCTAssertFalse(selected.matches(try status(8), consulting: false))
        XCTAssertFalse(selected.matches(try status(6), consulting: true))
        XCTAssertFalse(selected.matches(try status(8, inode: "29"), consulting: true))
        XCTAssertFalse(selected.matches(try status(8, profileID: generation), consulting: true))
        let mismatch = try [
            source(local, id: generation), source(local, turn: generation), source(status(6)),
            source(status(7, inode: "29")),
            source(local, predecessor: ServiceOwnerIdentity(ownerID: UUID(), processIdentifier: 5551)),
        ]
        for other in mismatch {
            XCTAssertNil(ServiceRestartReview(source: other, request: ticket))
        }
    }
}
