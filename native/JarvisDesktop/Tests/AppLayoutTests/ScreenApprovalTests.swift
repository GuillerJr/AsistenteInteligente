import DesktopCore
import XCTest
@testable import JarvisApp

final class ScreenApprovalTests: XCTestCase {
    private let view = String(repeating: "a", count: 32)
    private let target = String(repeating: "b", count: 32)

    func testPositionIsLimitedToShowingInspectorsAndSwitchingProtectsMCP() throws {
        func parse(_ action: String, _ panel: String, _ mode: String? = nil) throws -> ScreenLayoutRequest {
            var fields: [String: RPCValue] = ["action": .string(action), "surface": .string(panel),
                "view_id": .string(view), "expected_revision": .number(1)]
            if let mode { fields["placement"] = .string(mode) }
            return try ScreenLayoutRequest(.object(fields))
        }
        XCTAssertTrue(try parse("show_surface", "dashboard", "down").displacesMCP)
        XCTAssertTrue(try parse("hide_surface", "mcp").displacesMCP)
        XCTAssertFalse(try parse("show_surface", "mcp", "expanded").displacesMCP)
        XCTAssertFalse(try parse("show_surface", "sidebar").displacesMCP)
        XCTAssertThrowsError(try parse("hide_surface", "memory", "down"))
        XCTAssertThrowsError(try parse("show_surface", "sidebar", "right"))
        XCTAssertThrowsError(try parse("show_surface", "projects", "float"))
        XCTAssertThrowsError(try parse("show_surface", "credentials"))
    }

    @MainActor func testScreenApprovalUsesOneDecisionAndStatusHasNoExtraScope() {
        XCTAssertTrue(AccessStore.requiresFreshApproval(ScreenLayoutRequest.toolName))
        let status = ScreenLayoutRequest(argumentsJSON: #"{"action":"status"}"#)
        XCTAssertEqual(status?.action, .status)
        XCTAssertNil(status?.target)
        XCTAssertNil(status?.viewID)
        XCTAssertNil(ScreenLayoutRequest(argumentsJSON: """
            {"action":"status","target_session_id":"\(target)","target_temporary":false}
            """))
    }

    func testSplitAndNavigationPreserveExactTarget() throws {
        let current = "\"view_id\":\"\(view)\",\"expected_revision\":7"
        let split = try XCTUnwrap(ScreenLayoutRequest(argumentsJSON: """
            {"action":"split_down",\(current),"target_session_id":"\(target)","target_temporary":true}
            """))
        XCTAssertEqual(split.action, .splitDown)
        XCTAssertEqual(split.viewID, view)
        XCTAssertEqual(split.expectedRevision, 7)
        XCTAssertEqual(split.target, SessionScope(sessionID: target, temporary: true))
        XCTAssertNil(ScreenLayoutRequest(argumentsJSON: """
            {"action":"split_down",\(current),"target_session_id":"\(target)"}
            """))
        XCTAssertNil(ScreenLayoutRequest(argumentsJSON: """
            {"action":"navigate",\(current),"pane":"secondary","target_temporary":true}
            """))
    }

    func testReviewRefusesUnsupportedPanelAndUnusableRevisions() {
        let current = "\"view_id\":\"\(view)\",\"expected_revision\":1"
        XCTAssertNil(ScreenLayoutRequest(argumentsJSON: """
            {"action":"close_pane",\(current),"pane":"primary"}
            """))
        XCTAssertNil(ScreenLayoutRequest(argumentsJSON: """
            {"action":"show_surface",\(current),"surface":"settings"}
            """))
        XCTAssertNil(ScreenLayoutRequest(argumentsJSON: """
            {"action":"focus","view_id":"\(view)","expected_revision":9007199254740991,"pane":"primary"}
            """))
        XCTAssertEqual(ScreenLayoutRequest(argumentsJSON: """
            {"action":"hide_surface",\(current),"surface":"portal"}
            """)?.surface, .portal)
    }

    func testNamedSplitAndDockRequireOneExactReadOnlySlot() throws {
        let current = "\"view_id\":\"\(view)\",\"expected_revision\":1"
        for pane in ["secondary", "tertiary", "quaternary"] {
            for action in ["split_down", "split_right", "dock_down", "dock_right", "focus", "close_pane"] {
                let request = try XCTUnwrap(ScreenLayoutRequest(argumentsJSON: """
                    {"action":"\(action)",\(current),"pane":"\(pane)"}
                    """))
                XCTAssertEqual(request.pane?.rawValue, pane)
            }
        }
        for fields in [#""action":"dock_down""#, #""action":"dock_right","pane":"primary""#,
                       #""action":"split_right","pane":"primary""#, #""action":"focus","pane":"fifth""#,
                       #""action":"close_pane","pane":"tertiary","surface":"sidebar""#] {
            XCTAssertNil(ScreenLayoutRequest(argumentsJSON: "{\(current),\(fields)}"))
        }
        let legacy = try XCTUnwrap(ScreenLayoutRequest(argumentsJSON: """
            {"action":"split_right",\(current)}
            """))
        XCTAssertEqual(legacy.pane, .secondary)
    }
}
