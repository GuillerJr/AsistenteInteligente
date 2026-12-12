import AppKit
import SwiftUI
import XCTest
@testable import JarvisApp

final class ScheduleActionReviewTests: XCTestCase {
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
