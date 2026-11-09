import XCTest
@testable import DesktopCore

final class NodeGatewaySettingsTests: XCTestCase {
    func testMaintenanceStatusAllowsCleanupOnlyForAStoppedListener() throws {
        var stopped: [String: RPCValue] = ["running": .bool(false), "endpoint": .null,
                                           "cleanup_available": .bool(true)]
        let pending = try NodeGatewaySettings.MaintenanceStatus(.object(stopped))
        XCTAssertTrue(pending.cleanupAvailable)
        XCTAssertNil(pending.endpoint)
        stopped["cleanup_available"] = .bool(false)
        XCTAssertFalse(try NodeGatewaySettings.MaintenanceStatus(.object(stopped)).cleanupAvailable)
        stopped.removeValue(forKey: "cleanup_available")
        XCTAssertThrowsError(try NodeGatewaySettings.MaintenanceStatus(.object(stopped)))

        let endpoint: RPCValue = .object([
            "address": .string("127.0.0.1"), "port": .number(43121),
            "peers": .string("127.0.0.1/32"), "advertised": .bool(false),
            "certificate_sha256": .string(String(repeating: "a", count: 64)),
            "protocol": .string("jarvis-node/1")
        ])
        var active: [String: RPCValue] = ["running": .bool(true), "endpoint": endpoint,
                                           "cleanup_available": .bool(false)]
        XCTAssertEqual(try NodeGatewaySettings.MaintenanceStatus(.object(active)).endpoint?.port, 43121)
        active["cleanup_available"] = .bool(true)
        XCTAssertThrowsError(try NodeGatewaySettings.MaintenanceStatus(.object(active)))
    }
}
