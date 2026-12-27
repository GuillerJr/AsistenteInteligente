import AppKit
import SwiftUI
import XCTest
@testable import DesktopCore
@testable import JarvisApp

final class ServiceExchangeSheetTests: XCTestCase {
    @MainActor func testReviewPresentsBothIdentitiesWithoutApprovingOnDisplay() throws {
        _ = NSApplication.shared
        func contact(_ session: String, _ code: String) -> RPCValue {
            .object(["code": .string(code), "fingerprint": .string(ManagementValidation.digest(code)),
                     "agent_id": .string("jarvis"), "session_id": .string(session)])
        }
        let scope = SessionScope(sessionID: String(repeating: "1", count: 32), temporary: false)
        let context = try ProductInteractionBinding(.object([
            "session_id": .string(scope.sessionID), "temporary": .bool(false), "run_id": .string("host"),
            "agent_id": .string("jarvis"), "workspace_id": .string(String(repeating: "3", count: 32)),
            "generation": .number(1)
        ]), expectedScope: scope)
        let code = "jarvis1.cGVlcg"
        let local = contact(scope.sessionID, "jarvis1.bG9jYWw")
        let peer = contact(String(repeating: "2", count: 32), code)
        let status = try ServiceExchangeStatus(.object([
            "local": local, "peer": .null, "run_id": .null, "items": .array([])
        ]), context: context)
        let review = try ServiceExchangeReview(.object([
            "review_id": .string(String(repeating: "5", count: 32)),
            "review_digest": .string(String(repeating: "6", count: 64)),
            "action": .string("pair"), "local": local, "peer": peer, "parent_id": .null,
            "text": .null, "run_id": .null, "timeout_seconds": .null, "expires_in_seconds": .number(120)
        ]), action: .pair(code: code), status: status, started: Date())
        for scheme in [ColorScheme.light, .dark] {
            let view = ServiceExchangeSheet(review: review, canApprove: true) { _ in
                XCTFail("La revisión requiere una decisión explícita")
            }
            let hosting = NSHostingView(rootView: view.environment(\.colorScheme, scheme))
            XCTAssertEqual(hosting.fittingSize.width, 530, accuracy: 1)
            XCTAssertEqual(hosting.fittingSize.height, 490, accuracy: 1)
        }
    }
}
