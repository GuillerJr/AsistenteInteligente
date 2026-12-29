import XCTest
@testable import DesktopCore

final class ApprovalAttributionTests: XCTestCase {
    private let operation = String(repeating: "a", count: 32)
    private let review = String(repeating: "b", count: 32)
    private let requester = String(repeating: "c", count: 64)
    private let approver = String(repeating: "d", count: 64)

    private func receipt(_ changes: [String: RPCValue] = [:], operationID: String? = nil,
                         legacy: Bool = false) -> RPCValue {
        let identity = operationID ?? operation
        var value: [String: RPCValue] = [
            "operation_id": .string(identity), "tool_name": .string("project_register"),
            "succeeded": .bool(false), "verified": .bool(false), "effect_status": .string("unknown"),
            "output": .string("Aprobó un tercero"), "error": .string("interrupted")
        ]
        if !legacy {
            var decision: [String: RPCValue] = [
                "requester_client_id": .string(requester), "approver_client_id": .string(approver),
                "approval_id": .string(review), "allow": .bool(true), "operation_id": .string(identity)
            ]
            decision.merge(changes) { _, new in new }
            value["approval_attribution"] = .object(decision)
        }
        return .object(value)
    }

    func testAttributionIsIndependentOfEffectAndCannotComeFromToolText() throws {
        let value = try ActionReceipt(receipt())
        let approval = try XCTUnwrap(value.approval)
        XCTAssertEqual(approval.requesterClientID, requester)
        XCTAssertEqual(approval.approverClientID, approver)
        XCTAssertEqual(approval.approvalID, review)
        XCTAssertTrue(value.unknown)
        XCTAssertFalse(value.verified)
        XCTAssertNil(try ActionReceipt(receipt(legacy: true)).approval)
        let own = try ActionReceipt(receipt(["approver_client_id": .string(requester)]))
        XCTAssertEqual(own.approval?.approverClientID, requester)
    }

    func testMalformedRejectedOrCrossOperationAttributionsFailClosed() {
        let cases: [[String: RPCValue]] = [
            ["requester_client_id": .null], ["approver_client_id": .string(String(approver.prefix(12)))],
            ["approval_id": .string("otro")], ["allow": .bool(false)], ["allow": .string("true")],
            ["operation_id": .string(review)], ["role": .string("owner")]
        ]
        for changes in cases {
            XCTAssertThrowsError(try ActionReceipt(receipt(changes)))
        }
    }

    func testOneApprovalCannotAttributeTwoOperations() throws {
        let id = String(repeating: "e", count: 32)
        func run(_ receipts: [RPCValue]) throws -> ConversationRun {
            try ConversationRun(.object([
                "run_id": .string(id), "status": .string("interrupted"), "outcome": .string("unknown"),
                "action_receipts": .array(receipts)
            ]), expectedID: id)
        }
        XCTAssertEqual(try run([receipt()]).receipts.count, 1)
        XCTAssertThrowsError(try run([receipt(), receipt(operationID: id)]))
    }
}
