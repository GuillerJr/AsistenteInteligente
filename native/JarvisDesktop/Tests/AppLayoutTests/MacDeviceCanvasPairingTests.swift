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

    @MainActor func testPresenceNegotiatesChecksOnceAndNeverDowngradesAnEstablishedConnection() async throws {
        for rejection in [nil, RPCFailure.remote(-32045, "node_params_invalid"), .disconnected] {
            let identity = try RPCClientIdentity(raw: Data(repeating: 9, count: 32))
            let wire = DevicePresenceWire(nodeID: identity.clientID, rejection: rejection)
            let client = MacDeviceNodeClient(identity: identity) { try await wire.request($0, $1) }
            if rejection == .disconnected {
                do {
                    _ = try await MacDeviceControls.announceReady(client, capabilities: [.camera])
                    XCTFail("Una desconexión no autoriza repetir el anuncio.")
                } catch { XCTAssertEqual(error as? RPCFailure, .disconnected) }
                let offers = await wire.offers()
                XCTAssertEqual(offers, [true])
                continue
            }
            let supported = try await MacDeviceControls.announceReady(client, capabilities: [.camera])
            XCTAssertEqual(supported, rejection == nil)
            _ = try await MacDeviceControls.announceReady(client, capabilities: [.camera], supportsModelChecks: supported)
            let offers = await wire.offers()
            XCTAssertEqual(offers, supported ? [true, true] : [true, false, false])

            if supported {
                await wire.rejectNewShape()
                do {
                    _ = try await MacDeviceControls.announceReady(client, capabilities: [.camera], supportsModelChecks: true)
                    XCTFail("Una conexión negociada no puede perder la comprobación firmada.")
                } catch { XCTAssertEqual(error as? RPCFailure, .remote(-32045, "node_params_invalid")) }
                let after = await wire.offers()
                XCTAssertEqual(after, [true, true, true])
            }
        }
    }
}

private actor DevicePresenceWire {
    let nodeID: String
    private var rejection: RPCFailure?
    private var sent: [Bool] = []

    init(nodeID: String, rejection: RPCFailure?) { self.nodeID = nodeID; self.rejection = rejection }
    func offers() -> [Bool] { sent }
    func rejectNewShape() { rejection = .remote(-32045, "node_params_invalid") }

    func request(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        if method == "node.challenge" {
            let hash = String(repeating: "c", count: 64)
            return .object(["node_id": .string(nodeID), "binding": .string(hash), "server_id": .string(hash),
                "nonce": .string(hash), "expires_in_seconds": .number(15)])
        }
        guard method == "node.request", let raw = params["body"]?.string, let data = Data(base64Encoded: raw)
        else { throw RPCFailure.invalidResponse }
        let request = try JSONDecoder().decode(RPCValue.self, from: data)
        let body = request["params"]
        guard request["method"] == .string("presence"), body["status"] == .string("ready"),
              body["capabilities"] == .array([.string("camera.snapshot")])
        else { throw RPCFailure.invalidResponse }
        let optedIn = body["model_effect_checks"] == .bool(true)
        XCTAssertEqual(body.object?.keys.count, optedIn ? 3 : 2)
        sent.append(optedIn)
        if optedIn, let rejection { throw rejection }
        return .object(["presence": .string("online")])
    }
}
