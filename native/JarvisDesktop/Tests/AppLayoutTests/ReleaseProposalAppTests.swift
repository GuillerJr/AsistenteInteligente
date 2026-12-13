import Foundation
import XCTest
@testable import DesktopCore
@testable import JarvisApp

final class ReleaseProposalAppTests: XCTestCase {
    private let chat = String(repeating: "1", count: 32)
    private let runID = String(repeating: "2", count: 32)
    private let proposal = String(repeating: "3", count: 32)
    private let other = String(repeating: "4", count: 32)

    private func operation(_ action: String, signed: Bool = true, temporary: Bool = false,
                           fresh: Bool = true, extra: [String: RPCValue] = [:]) throws -> ApprovalOperation {
        let args: [String: RPCValue] = ["action": .string(action), "expected_generation": .string(proposal)]
        let json = ManagementValidation.json(.object(args.merging(extra) { _, new in new }))
        return try ApprovalOperation(.object([
            "approval_id": .string(other), "run_id": .string(runID), "session_id": .string(chat),
            "tool_name": .string("gateway"), "temporary": .bool(temporary), "arguments_json": .string(json),
            "digest": .string(ManagementValidation.digest(json)), "requires_fresh_approval": .bool(fresh),
            "requester_client_id": signed ? .string(String(repeating: "7", count: 64)) : .null,
            "expires_at": .number(Date().addingTimeInterval(120).timeIntervalSince1970)
        ]), expectedScope: SessionScope(sessionID: chat, temporary: temporary), expectedRunID: runID)
    }

    @MainActor func testProposalAlwaysRequiresFreshSignedReviewAndRejectsPaths() async throws {
        let access = AccessStore(request: { _, _ in
            XCTFail("La decisión no corresponde a esta solicitud.")
            throw RPCFailure.invalidResponse
        })
        for action in ["update_local", "rollback_local"] {
            let card = try operation(action)
            let review = try XCTUnwrap(GatewayActionReview(card))
            XCTAssertEqual(review.requestButton, "Crear propuesta")
            XCTAssertTrue(review.detail.contains("otra aprobación"))
            XCTAssertTrue(review.detail.contains("Recuperación"))
            access.setContext(card.scope)
            access.approvals = [card]
            XCTAssertTrue(access.mayApprove(card))
            XCTAssertTrue(access.requiresFreshApproval(card))
            await access.decide(card, allow: true, remember: "always")
            await access.decide(card, allow: true, remember: "session")
            let invalid = try [
                operation(action, signed: false), operation(action, temporary: true), operation(action, fresh: false),
                operation(action, extra: ["install_root": .string("/synthetic")]),
                operation(action, extra: ["artifact_path": .string("/synthetic")]),
                operation(action, extra: ["expected_generation": .string("")]),
                operation(action, extra: ["verification_id": .string(proposal)]),
            ]
            for item in invalid {
                access.setContext(item.scope)
                access.approvals = [item]
                XCTAssertFalse(access.mayApprove(item))
                await access.decide(item, allow: true)
            }
        }
    }

    private func ticket(_ action: String = "update_local", changing: [String: RPCValue] = [:]) throws -> RecoveryReleaseProposal {
        let params: [String: RPCValue] = [
            "profile_id": .string(String(repeating: "a", count: 32)), "generation": .number(8),
            "session_id": .string(chat), "run_id": .string(runID), "request_id": .string(proposal),
            "action": .string(action)
        ]
        return try RecoveryReleaseProposal(.object(params.merging(changing) { _, new in new }))
    }

    private func result(_ action: String = "update_local", extra: [String: RPCValue] = [:],
                        verified: Bool = true, truncated: Bool = false) -> RPCValue {
        let output: [String: RPCValue] = [
            "proposed": .bool(true), "applied": .bool(false), "action": .string(action),
            "owner_review_required": .bool(true), "request_id": .string(proposal), "expires_in_seconds": .number(300)
        ]
        let receipt: RPCValue = .object([
            "operation_id": .string(other), "tool_name": .string("gateway"), "succeeded": .bool(true),
            "effect_status": .string("known"), "verified": .bool(verified), "output_truncated": .bool(truncated),
            "output": .string(ManagementValidation.json(.object(output.merging(extra) { _, new in new })))
        ])
        return .object(["run_id": .string(runID), "status": .string("completed"), "outcome": .string("known"),
                        "action_receipts": .array([receipt])])
    }

    func testVerifiedReceiptIsOnlyACorrelationToExactTicket() throws {
        let scope = SessionScope(sessionID: chat, temporary: false)
        func origin(_ value: RPCValue, _ scope: SessionScope) throws -> ReleaseProposalOrigin? {
            ReleaseProposalOrigin(run: try ConversationRun(value, expectedID: runID), scope: scope)
        }
        let update = try XCTUnwrap(origin(result(), scope))
        XCTAssertTrue(try update.matches(ticket()))
        XCTAssertTrue(try XCTUnwrap(origin(result("rollback_local"), scope)).matches(ticket("rollback_local")))
        XCTAssertFalse(try update.matches(ticket("rollback_local")))
        for key in ["request_id", "session_id", "run_id"] {
            XCTAssertFalse(try update.matches(ticket(changing: [key: .string(other)])))
        }
        XCTAssertNil(try origin(result(), SessionScope(sessionID: chat, temporary: true)))
        XCTAssertNil(try origin(result(verified: false), scope))
        XCTAssertNil(try origin(result(truncated: true), scope))
        XCTAssertNil(try origin(result("restart"), scope))
        XCTAssertNil(try origin(result(extra: ["applied": .bool(true)]), scope))
        XCTAssertNil(try origin(result(extra: ["owner_review_required": .bool(false)]), scope))
        XCTAssertNil(try origin(result(extra: ["install_root": .string("/synthetic")]), scope))
    }

    func testReleaseSelectionRequiresExplicitBackupAndOnlyUpdateAcceptsPackage() throws {
        let update = try ticket(), rollback = try ticket("rollback_local")
        var selection = ReleaseProposalSelection()
        XCTAssertFalse(selection.ready(for: update, verifiedID: proposal))
        selection.installation = "/test/installation"
        XCTAssertFalse(selection.ready(for: rollback, verifiedID: proposal))
        selection.verificationID = proposal
        XCTAssertTrue(selection.ready(for: rollback, verifiedID: proposal))
        XCTAssertFalse(selection.ready(for: update, verifiedID: proposal))
        selection.artifact = selection.installation
        XCTAssertFalse(selection.ready(for: update, verifiedID: proposal))
        selection.artifact = "/test/package"
        XCTAssertFalse(selection.ready(for: rollback, verifiedID: proposal))
        XCTAssertTrue(selection.ready(for: update, verifiedID: proposal))
        XCTAssertFalse(selection.ready(for: update, verifiedID: other))
        XCTAssertFalse(selection.ready(for: update, verifiedID: nil))
    }

    @MainActor func testSelectionChangeClearsReceiptEvenIfNextTranscriptIsEmpty() async throws {
        let run = result(), source = chat
        let store = ChatStore(request: { method, params in
            switch method {
            case "sessions.messages": return .object(["messages": .array([]), "has_more": .bool(false)])
            case "tools.list": return .object(["tools": .array([])])
            case "workspace.get":
                return .object(["workspace": .object(["path": .null, "available": .bool(false), "private_default": .bool(true)])])
            case "approvals.list": return .object(["approvals": .array([])])
            case "runs.list":
                let rows = params["session_id"] == .string(source) ? [run] : []
                return .object(["runs": .array(rows), "next_offset": .number(Double(rows.count)), "has_more": .bool(false)])
            case "runs.get": return .object(["run": run])
            default: throw RPCFailure.invalidResponse
            }
        })
        store.sessions = try [chat, other].map { id in
            try XCTUnwrap(ChatSession(.object(["session_id": .string(id), "title": .string("Prueba"),
                                               "temporary": .bool(false), "agent_id": .string("jarvis")])))
        }
        store.ready = true
        await store.selectSession(chat)
        XCTAssertEqual(store.releaseProposalOrigin?.requestID, proposal)
        await store.selectSession(other)
        XCTAssertEqual(store.selectedID, other)
        XCTAssertNil(store.releaseProposalOrigin)
        await store.selectSession(chat)
        XCTAssertEqual(store.releaseProposalOrigin?.runID, runID)
        store.activeRunID = other
        XCTAssertNil(store.releaseProposalOrigin)
        store.activeRunID = nil
        XCTAssertNil(store.releaseProposalOrigin)
        await store.selectSession(chat)
        XCTAssertEqual(store.releaseProposalOrigin?.runID, runID)
        store.ready = false
        XCTAssertNil(store.releaseProposalOrigin)
    }
}
