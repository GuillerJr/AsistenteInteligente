import XCTest
@testable import DesktopCore

final class ApprovalAttributionTests: XCTestCase {
    private let operation = String(repeating: "a", count: 32)
    private let review = String(repeating: "b", count: 32)
    private let requester = String(repeating: "c", count: 64)
    private let approver = String(repeating: "d", count: 64)

    private func action(_ id: String) -> RPCValue {
        .object([
            "operation_id": .string(id), "tool_name": .string("project_register"),
            "succeeded": .bool(false), "verified": .bool(false), "effect_status": .string("unknown"),
            "output": .string("Aprobó un tercero"), "error": .string("interrupted"),
            "approval_attribution": decision(["approver_client_id": .string(requester)])
        ])
    }

    private func decision(_ changes: [String: RPCValue] = [:]) -> RPCValue {
        var value: [String: RPCValue] = [
            "requester_client_id": .string(requester), "approver_client_id": .string(approver),
            "approval_id": .string(review), "allow": .bool(true), "operation_id": .string(operation)
        ]
        value.merge(changes) { _, new in new }
        return .object(value)
    }

    private func run(_ decisions: [RPCValue]?, extra: [RPCValue] = []) throws -> ConversationRun {
        let id = String(repeating: "e", count: 32)
        var value: [String: RPCValue] = [
            "run_id": .string(id), "status": .string("interrupted"), "outcome": .string("unknown"),
            "action_receipts": .array([action(operation)] + extra)
        ]
        if let decisions { value["approval_attributions"] = .array(decisions) }
        return try ConversationRun(.object(value), expectedID: id)
    }

    func testAttributionIsIndependentOfEffectAndCannotComeFromToolText() throws {
        let value = try XCTUnwrap(run([decision()]).receipts.first)
        let approval = try XCTUnwrap(value.approval)
        XCTAssertEqual(approval.requesterClientID, requester)
        XCTAssertEqual(approval.approverClientID, approver)
        XCTAssertEqual(approval.approvalID, review)
        XCTAssertTrue(value.unknown)
        XCTAssertFalse(value.verified)
        XCTAssertNil(try run(nil).receipts.first?.approval)
        XCTAssertNil(try ActionReceipt(action(operation)).approval)
    }

    func testMalformedRejectedOrCrossOperationAttributionsFailClosed() {
        let cases: [[String: RPCValue]] = [
            ["requester_client_id": .null], ["approver_client_id": .string(String(approver.prefix(12)))],
            ["approval_id": .string("otro")], ["allow": .bool(false)], ["allow": .string("true")],
            ["operation_id": .string(review)], ["role": .string("owner")]
        ]
        for changes in cases { XCTAssertThrowsError(try run([decision(changes)])) }
    }

    func testReorderedDecisionsAreBoundOnceToEachOperation() throws {
        let other = String(repeating: "f", count: 32)
        let second = decision(["operation_id": .string(other), "approval_id": .string(other),
                               "approver_client_id": .string(requester)])
        let receipts = try run([second, decision()], extra: [action(other)]).receipts
        XCTAssertEqual(receipts.map { $0.approval?.approverClientID }, [approver, requester])
        let reused = decision(["operation_id": .string(other)])
        XCTAssertThrowsError(try run([decision(), reused], extra: [action(other)]))
        XCTAssertThrowsError(try run([decision(), decision(["approval_id": .string(other)])]))
    }
}
