import Foundation
import XCTest
@testable import DesktopCore

final class SubagentControlReviewTests: XCTestCase {
    private let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: false)
    private let parent = String(repeating: "b", count: 32)
    private let goal = String(repeating: "c", count: 32)
    private let child = String(repeating: "d", count: 32)

    private func arguments(_ action: String, childRun: String? = nil) -> [String: RPCValue] {
        var value: [String: RPCValue] = ["action": .string(action), "parent_run_id": .string(parent),
                                         "goal_id": .string(goal)]
        value["child_run_id"] = childRun.map(RPCValue.string)
        return value
    }

    private func review(_ value: [String: RPCValue], in source: SessionScope? = nil) -> SubagentControlReview? {
        SubagentControlReview(argumentsJSON: ManagementValidation.json(.object(value)), source: source ?? scope)
    }

    func testListAndWaitAreBoundToDirectChildMetadata() throws {
        let list = try XCTUnwrap(review(arguments("list")))
        XCTAssertEqual(list.action, .list)
        XCTAssertEqual(list.parentRunID, parent)
        XCTAssertEqual(list.goalID, goal)
        XCTAssertNil(list.childRunID)
        XCTAssertNil(review(arguments("list", childRun: child)))
        var wait = arguments("wait", childRun: child)
        XCTAssertEqual(review(wait)?.timeoutSeconds, 15)
        wait["timeout_seconds"] = .number(0)
        XCTAssertEqual(review(wait)?.timeoutSeconds, 0)
        wait["timeout_seconds"] = .number(26)
        XCTAssertNil(review(wait))
    }

    func testSteerRequiresExactTurnAndDisplaysLiteralText() throws {
        var args = arguments("steer", childRun: child)
        args["message"] = .string("Primera línea\nSegunda\u{202e}")
        XCTAssertNil(review(args))
        args["expected_turn_sha256"] = .string(String(repeating: "f", count: 64))
        let steer = try XCTUnwrap(review(args))
        XCTAssertEqual(steer.action, .steer)
        XCTAssertEqual(steer.childRunID, child)
        XCTAssertEqual(steer.displayMessage, "Primera línea\nSegunda\\u{202e}")
        args["message"] = .string(String(repeating: "ñ", count: 4001))
        XCTAssertNil(review(args))
    }

    func testStopRequiresAnExactChildInADurableSource() throws {
        let args = arguments("stop", childRun: child)
        let stop = try XCTUnwrap(review(args))
        XCTAssertEqual(stop.action, .stop)
        XCTAssertTrue(stop.detail.contains("descendientes"))
        XCTAssertNil(review(arguments("stop", childRun: parent)))
        XCTAssertNil(review(args, in: SessionScope(sessionID: scope.sessionID, temporary: true)))
    }
}
