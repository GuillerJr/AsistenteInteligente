import AppKit
import DesktopCore
import SwiftUI
import XCTest
@testable import JarvisApp

final class ScheduleActionReviewTests: XCTestCase {
    @MainActor func testOneTimePermissionForAnOtherwiseRememberableStep() throws {
        let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: false)
        let run = String(repeating: "b", count: 32)
        var fields: [String: RPCValue] = [
            "approval_id": .string(String(repeating: "c", count: 32)),
            "session_id": .string(scope.sessionID), "run_id": .string(run),
            "requester_client_id": .string(String(repeating: "e", count: 64)),
            "tool_name": .string("workspace_write"), "arguments_json": .string("{}"),
            "digest": .string(String(repeating: "d", count: 64)),
            "expires_at": .number(Date().timeIntervalSince1970 + 60)
        ]
        func operation() throws -> ApprovalOperation {
            try ApprovalOperation(.object(fields), expectedScope: scope, expectedRunID: run)
        }
        let access = AccessStore()
        XCTAssertFalse(access.requiresFreshApproval(try operation()))
        fields["requires_fresh_approval"] = .bool(true)
        XCTAssertTrue(access.requiresFreshApproval(try operation()))
        fields["requires_fresh_approval"] = .string("true")
        XCTAssertThrowsError(try operation())
        fields["requires_fresh_approval"] = .bool(false)
        fields["tool_name"] = .string("automations")
        XCTAssertTrue(access.requiresFreshApproval(try operation()))
    }

    @MainActor func testFlowReviewShowsEachCheckpointAndPendingEffect() throws {
        let review = try XCTUnwrap(ScheduleActionReview(argumentsJSON: """
        {"action":"flow_resume","steps":[{"prompt":"Primero","pause_after":true},
        {"prompt":"Después","pause_after":false}]}
        """))
        XCTAssertTrue(review.title.contains("Reanudar"))
        XCTAssertTrue(review.consequence.contains("pendientes"))
        XCTAssertTrue(review.consequence.contains("1 · Pausa al terminar\nPrimero"))
        XCTAssertTrue(review.consequence.contains("2\nDespués"))
        XCTAssertNil(ScheduleActionReview(argumentsJSON: #"{"action":"flow_resume","steps":[]}"#))
        XCTAssertNil(ScheduleActionReview(argumentsJSON: #"{"action":"flow_get"}"#))
    }

    @MainActor func testTimingAndConsequencesRemainReadableInNarrowPanels() throws {
        _ = NSApplication.shared
        let review = try XCTUnwrap(ScheduleActionReview(argumentsJSON:
            #"{"action":"update","kind":"daily","local_time":"08:04","timezone":"America/Guayaquil","enabled":false}"#))
        XCTAssertTrue(review.consequence.contains("08:04 · America/Guayaquil"))
        XCTAssertTrue(review.consequence.contains("pausada"))
        let view = ScheduleActionExplanation(review: review)
        let wide = try XCTUnwrap(ImageRenderer(content: view.frame(width: 800)).cgImage)
        let narrow = try XCTUnwrap(ImageRenderer(content: view.frame(width: 270)).cgImage)
        XCTAssertGreaterThan(narrow.height, wide.height)
        XCTAssertNil(ScheduleActionReview(argumentsJSON: #"{"action":"list"}"#))
        let run = try XCTUnwrap(ScheduleActionReview(argumentsJSON: #"{"action":"run"}"#))
        XCTAssertTrue(run.consequence.contains("extra"))
        let repeatTask = try XCTUnwrap(ScheduleActionReview(argumentsJSON:
            #"{"action":"add","kind":"interval","interval_seconds":60,"enabled":true}"#))
        XCTAssertTrue(repeatTask.consequence.contains("Cada 60 s"))
    }
}
