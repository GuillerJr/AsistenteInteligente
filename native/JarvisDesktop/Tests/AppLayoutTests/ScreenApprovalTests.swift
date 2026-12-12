import DesktopCore
import XCTest
@testable import JarvisApp

final class ScreenApprovalTests: XCTestCase {
    private let view = String(repeating: "a", count: 32)
    private let target = String(repeating: "b", count: 32)

    func testPortalSelectionRequiresOneExactIDOnShowAndExplainsItsScope() throws {
        let current = "\"view_id\":\"\(view)\",\"expected_revision\":5"
        let request = try XCTUnwrap(ScreenLayoutRequest(argumentsJSON: """
            {"action":"show_surface",\(current),"surface":"portal","portal_id":"\(target)","placement":"expanded"}
            """))
        XCTAssertEqual(request.portalID, target)
        XCTAssertEqual(request.placement, .expanded)
        XCTAssertTrue(request.displacesMCP)
        let source = SessionScope(sessionID: String(repeating: "c", count: 32), temporary: true)
        let detail = request.detail(source: source)
        XCTAssertTrue(detail.contains(source.sessionID))
        XCTAssertTrue(detail.contains("temporal"))
        XCTAssertTrue(detail.contains(view))
        XCTAssertTrue(detail.contains(target))
        XCTAssertTrue(detail.contains("sin abrirlo ni compartir su dirección"))
        for badID in [RPCValue.null, .number(2), .string(target.uppercased()),
                      .string(String(target.dropLast())), .string(target + "a"), .string(String(repeating: "x", count: 32))] {
            XCTAssertThrowsError(try ScreenLayoutRequest(.object([
                "action": .string("show_surface"), "surface": .string("portal"), "portal_id": badID,
                "view_id": .string(view), "expected_revision": .number(5),
            ])))
        }
        for fields in [#""action":"hide_surface","surface":"portal""#,
                       #""action":"show_surface","surface":"browser""#,
                       #""action":"focus","pane":"primary""#,
                       #""action":"show_surface","surface":"portal","url":"http://127.0.0.1""#] {
            XCTAssertNil(ScreenLayoutRequest(argumentsJSON: "{\(current),\(fields),\"portal_id\":\"\(target)\"}"))
        }
        XCTAssertNil(ScreenLayoutRequest(argumentsJSON: """
            {"action":"status","portal_id":"\(target)"}
            """))
    }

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
