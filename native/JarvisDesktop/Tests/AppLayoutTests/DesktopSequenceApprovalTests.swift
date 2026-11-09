import AppKit
import DesktopCore
import SwiftUI
import XCTest
@testable import JarvisApp

final class DesktopSequenceApprovalTests: XCTestCase {
    private func arguments(plan: [RPCValue]) throws -> String {
        let target = MacAutomationTarget(bundleID: "org.jarvis.fixture", pid: 300,
                                         launchID: String(repeating: "a", count: 64))
        let request: RPCValue = .object([
            "action": .string("replay"), "target": target.wire,
            "window_ref": .string(String(repeating: "b", count: 64)),
            "recording_id": .string(String(repeating: "c", count: 32)),
            "plan_digest": .string(String(repeating: "d", count: 64)), "plan": .array(plan),
        ])
        return String(decoding: try JSONEncoder().encode(request), as: UTF8.self)
    }

    @MainActor func testReplayReviewKeepsStepOrderAndLiteralValuesInRenderedCard() throws {
        _ = NSApplication.shared
        let input = "  texto\ncon espacio \u{202e}"
        let review = try XCTUnwrap(DesktopSequenceReview(toolName: "desktop_sequence", argumentsJSON: arguments(plan: [
            .object(["action": .string("focus"), "element": .string("Editor")]),
            .object(["action": .string("type_text"), "element": .string("Editor"), "value": .string(input)]),
            .object(["action": .string("press"), "element": .string("Verificar"),
                     "verify_element": .string("Resultado"), "expected_value": .string(input)]),
        ])))
        XCTAssertTrue(review.isReplay)
        XCTAssertEqual(review.target.bundleID, "org.jarvis.fixture")
        XCTAssertEqual(review.steps.map(\.action), ["Dar foco", "Escribir", "Pulsar"])
        XCTAssertEqual(review.steps[1].value, input)
        XCTAssertEqual(review.steps[2].expectedValue, input)
        XCTAssertEqual(DesktopSequenceReview.literal(input), "\"  texto\\ncon espacio \\u{202e}\"")
        for width: CGFloat in [300, 540] {
            let renderer = ImageRenderer(content: DesktopSequencePlanView(review: review).frame(width: width))
            let bitmap = try XCTUnwrap(renderer.cgImage)
            XCTAssertEqual(bitmap.width, Int(width))
            XCTAssertGreaterThan(bitmap.height, 95)
        }
    }

    @MainActor func testReplayReviewRejectsUnrenderableStepAndDisallowsRemembering() throws {
        let step: RPCValue = .object([
            "action": .string("press"), "element": .string("Botón"), "verify_element": .string("Resultado"),
        ])
        XCTAssertNil(DesktopSequenceReview(toolName: "desktop_sequence", argumentsJSON: try arguments(plan: [step])))
        XCTAssertTrue(AccessStore.requiresFreshApproval("desktop_sequence"))
        XCTAssertTrue(AccessStore.requiresFreshApproval("desktop_record_action"))
    }
}
