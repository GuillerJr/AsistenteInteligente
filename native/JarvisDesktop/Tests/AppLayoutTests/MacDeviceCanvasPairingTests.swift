import Foundation
import XCTest
@testable import DesktopCore
@testable import JarvisApp

private actor CanvasPairingWire {
    enum Behavior: Sendable { case legacy, pendingUpgrade, upgraded, disconnected, duplicateCapability }

    private let nodeID: String
    private var behavior: Behavior
    private var offers: [[String]] = []

    init(nodeID: String, behavior: Behavior) {
        self.nodeID = nodeID
        self.behavior = behavior
    }

    func authorizeUpgrade() { behavior = .upgraded }
    func recordedOffers() -> [[String]] { offers }

    func request(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        if method == "node.challenge" {
            let digest = String(repeating: "a", count: 64)
            return .object(["node_id": .string(nodeID), "binding": .string(digest), "server_id": .string(digest),
                "nonce": .string(digest), "expires_in_seconds": .number(15)])
        }
        guard method == "node.request", let base64 = params["body"]?.string, let body = Data(base64Encoded: base64)
        else { throw RPCFailure.invalidResponse }
        let request = try JSONDecoder().decode(RPCValue.self, from: body)
        guard request["method"].string == "pair", let offered = request["params"]["capabilities"].array
        else { throw RPCFailure.invalidResponse }
        let names = offered.compactMap(\.string)
        guard names.count == offered.count else { throw RPCFailure.invalidResponse }
        offers.append(names)
        let legacy = offered.filter { $0.string?.hasPrefix("canvas.") == false }
        var result: [String: RPCValue] = ["node_id": .string(nodeID), "status": .string("paired"), "expires_at": .null]
        switch behavior {
        case .legacy:
            guard legacy == offered else { throw RPCFailure.remote(-32045, "node_capabilities_invalid") }
        case .pendingUpgrade:
            result["capabilities"] = .array(legacy)
            result["upgrade_pending"] = .bool(true)
        case .upgraded:
            result["capabilities"] = .array(offered)
            result["upgrade_pending"] = .bool(false)
        case .disconnected: throw RPCFailure.disconnected
        case .duplicateCapability:
            result["capabilities"] = .array([.string("canvas.present"), .string("canvas.present")])
            result["upgrade_pending"] = .bool(false)
        }
        return .object(result)
    }
}

final class MacDeviceCanvasPairingTests: XCTestCase {
    private func fixture(_ behavior: CanvasPairingWire.Behavior) throws -> (MacDeviceNodeClient, CanvasPairingWire) {
        let identity = try RPCClientIdentity(raw: Data(repeating: 8, count: 32))
        let wire = CanvasPairingWire(nodeID: identity.clientID, behavior: behavior)
        return (MacDeviceNodeClient(identity: identity) { try await wire.request($0, $1) }, wire)
    }

    @MainActor func testUpgradeDoesNotAnnounceCanvasUntilOwnerApproves() async throws {
        let (node, wire) = try fixture(.pendingUpgrade)
        let pending = try await MacDeviceControls.pair(node)
        XCTAssertTrue(pending.paired)
        XCTAssertTrue(pending.upgradePending)
        XCTAssertEqual(Set(pending.capabilities), Set(MacDeviceCommand.allCases.filter { !$0.isCanvas }))
        await wire.authorizeUpgrade()
        let approved = try await MacDeviceControls.pair(node)
        XCTAssertTrue(approved.paired)
        XCTAssertFalse(approved.upgradePending)
        XCTAssertEqual(Set(approved.capabilities), Set(MacDeviceCommand.allCases))
        XCTAssertTrue(AccessStore.requiresFreshApproval("canvas"))
    }

    @MainActor func testOnlyExplicitLegacyRejectionRetriesWithoutCanvas() async throws {
        let (legacyNode, legacyWire) = try fixture(.legacy)
        let legacy = try await MacDeviceControls.pair(legacyNode)
        XCTAssertTrue(legacy.paired)
        XCTAssertFalse(legacy.upgradePending)
        XCTAssertEqual(Set(legacy.capabilities), Set(MacDeviceCommand.allCases.filter { !$0.isCanvas }))
        let offers = await legacyWire.recordedOffers()
        XCTAssertEqual(offers.count, 2)
        XCTAssertTrue(offers.first?.contains("canvas.present") == true)
        XCTAssertFalse(offers.last?.contains("canvas.present") == true)

        for (mode, expected) in [(CanvasPairingWire.Behavior.disconnected, RPCFailure.disconnected),
                                 (.duplicateCapability, .invalidResponse)] {
            let (node, wire) = try fixture(mode)
            do {
                _ = try await MacDeviceControls.pair(node)
                XCTFail("An unconfirmed or invalid reply must not start pairing again.")
            } catch { XCTAssertEqual(error as? RPCFailure, expected) }
            let attempts = await wire.recordedOffers()
            XCTAssertEqual(attempts.count, 1)
        }
    }
}
