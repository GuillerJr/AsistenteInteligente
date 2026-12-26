import Foundation
import XCTest
@testable import DesktopCore

final class NodeOwnerClientTests: XCTestCase {
    private static let nodeID = String(repeating: "a", count: 64)
    private static let otherNode = String(repeating: "b", count: 64)
    private static let workID = String(repeating: "c", count: 32)
    private static let expiry: Double = 2_000_000_000

    func testReviewRejectsChangedRequestAndMatchesTheExactHostedSession() async throws {
        let arguments: [String: RPCValue] = ["node_id": .string(Self.nodeID)]
        let node: RPCValue = .object(["node_id": .string(Self.nodeID), "label": .string("Mac de prueba"),
            "platform": .string("macos"), "presence": .string("online"),
            "capabilities": .array([.string("notification.show")]),
            "available_capabilities": .array([.string("notification.show")])])
        let selected = try NodeOwnerClient.Node(node, pending: false)
        let session = try NodeOwnerClient.Session(.object(["id": .string("work"), "label": .string("Mesa")]))
        let wrongSession = try NodeOwnerClient.Session(.object(["id": .string("work"), "label": .string("Otra")]))
        let bad = NodeOwnerClient { _, _ in Self.review(arguments: ["node_id": .string(Self.otherNode)]) }
        do {
            _ = try await bad.review("invoke", arguments: arguments)
            XCTFail("Una revisión que cambia el nodo solicitado debe rechazarse.")
        } catch {
            XCTAssertEqual(error as? RPCFailure, .invalidResponse)
        }
        let correct = NodeOwnerClient { _, _ in Self.review(arguments: arguments) }
        let review = try await correct.review("invoke", arguments: arguments)
        XCTAssertTrue(review.matches(selected, session: session))
        XCTAssertFalse(review.matches(selected, session: wrongSession))
    }

    private static var notificationReceipt: [String: RPCValue] {
        ["approved": .bool(true), "work_id": .string(Self.workID),
            "node_id": .string(Self.nodeID), "session_id": .string("work"),
            "command": .string("notification.show"), "status": .string("reported"), "percent": .number(100),
            "effect": .string("reported_unverified"), "result": .object(["delivered": .bool(true)])]
    }

    func testReceiptRequiresTheExactNodeSessionAndCommand() throws {
        let response = RPCValue.object(Self.notificationReceipt)
        let receipt = try NodeOwnerClient.authorizedWork(response, nodeID: Self.nodeID,
                                                        sessionID: "work", command: .notification)
        XCTAssertEqual(receipt.id, Self.workID)
        XCTAssertTrue(receipt.notificationReported)
        XCTAssertEqual(receipt.effect, "reported_unverified")
        XCTAssertThrowsError(try NodeOwnerClient.authorizedWork(response, nodeID: Self.otherNode,
                                                                sessionID: "work", command: .notification))
        XCTAssertThrowsError(try NodeOwnerClient.authorizedWork(response, nodeID: Self.nodeID,
                                                                sessionID: "elsewhere", command: .notification))
        XCTAssertThrowsError(try NodeOwnerClient.authorizedWork(response, nodeID: Self.nodeID,
                                                                sessionID: "work", command: .screen))
    }

    func testNotificationRejectsAnotherWorkIdentifierDespiteMatchingDestination() async {
        let client = NodeOwnerClient { _, _ in .object(Self.notificationReceipt) }
        do {
            _ = try await client.work(String(repeating: "d", count: 32))
            XCTFail("El aviso pertenece a otra solicitud.")
        } catch {
            XCTAssertEqual(error as? RPCFailure, .invalidResponse)
        }
    }

    func testNotificationRequiresAnExactDeliveryReportAndRetainsAgedWork() throws {
        var row = Self.notificationReceipt
        row["result"] = .null
        XCTAssertFalse(try NodeOwnerClient.Work(.object(row)).notificationReported)
        row.removeValue(forKey: "result")
        XCTAssertThrowsError(try NodeOwnerClient.Work(.object(row)))

        for alteration: [String: RPCValue] in [
            ["percent": .number(99)], ["effect": .string("none")], ["effect": .string("unknown")],
            ["result": .object([:])], ["result": .object(["delivered": .bool(false)])],
            ["result": .object(["delivered": .number(1)])],
            ["result": .object(["delivered": .bool(true), "detail": .string("privado")])],
        ] {
            let changed = Self.notificationReceipt.merging(alteration) { _, new in new }
            XCTAssertThrowsError(try NodeOwnerClient.Work(.object(changed)))
        }
    }

    func testNoDeliveryForPendingFailedOrUncertainNotifications() throws {
        for (status, effect) in [
            ("queued", "none"), ("claimed", "none"), ("dispatching", "unknown"),
            ("denied", "none"), ("denied", "reported_unverified"), ("failed", "reported_unverified"),
            ("unknown", "unknown"), ("expired", "none"), ("cancelled", "none"), ("revoked", "none"),
        ] {
            var row = Self.notificationReceipt
            row["status"] = .string(status)
            row["effect"] = .string(effect)
            row["percent"] = .number(0)
            XCTAssertThrowsError(try NodeOwnerClient.Work(.object(row)))
            row["result"] = .null
            XCTAssertFalse(try NodeOwnerClient.Work(.object(row)).notificationReported)
            row["percent"] = .number(100)
            XCTAssertThrowsError(try NodeOwnerClient.Work(.object(row)))
        }
    }

    func testReceivedFileRequiresAStillMatchingReceiptAndTheExactBytes() async throws {
        let bytes = Data("ARCHIVO SINTÉTICO".utf8)
        let result = try MacDeviceCommand.binaryResult(bytes)
        let reply: [String: RPCValue] = [
            "work_id": .string(Self.workID), "node_id": .string(Self.nodeID), "session_id": .string("work"),
            "command": .string("file.read"), "status": .string("reported"), "percent": .number(100),
            "effect": .string("reported_unverified"), "result": .object(result),
        ]
        let client = NodeOwnerClient { method, parameters in
            XCTAssertEqual(method, "nodes.work.get")
            XCTAssertEqual(parameters, ["work_id": .string(Self.workID)])
            return .object(reply)
        }
        let reviewed = try await client.work(Self.workID)
        XCTAssertTrue(reviewed.canSaveReceivedFile)
        XCTAssertEqual(reviewed.attachmentBytes, bytes.count)
        let retrieved = try await client.receivedFile(for: reviewed)
        XCTAssertEqual(retrieved, bytes)
        let corrupted = result.merging(["data_base64": .string(Data([0]).base64EncodedString())]) { _, new in new }
        let replacement = try MacDeviceCommand.binaryResult(Data("OTRO".utf8))
        for alteration: [String: RPCValue] in [
            ["session_id": .string("other")], ["node_id": .string(Self.otherNode)],
            ["result": .null], ["result": .object(corrupted)], ["result": .object(replacement)],
        ] {
            let changed = reply.merging(alteration) { _, new in new }
            let changedClient = NodeOwnerClient { _, _ in .object(changed) }
            do {
                _ = try await changedClient.receivedFile(for: reviewed)
                XCTFail("Un resultado cambiado o caducado no se guarda.")
            } catch { }
        }
    }

    private static func review(arguments: [String: RPCValue]) -> RPCValue {
        .object(["action": .string("invoke"), "arguments": .object(arguments),
                 "review_id": .string(workID), "review_digest": .string(nodeID),
                 "expires_at": .number(expiry), "details": .object([
                    "node_id": .string(nodeID), "label": .string("Mac de prueba"),
                    "platform": .string("macos"), "capabilities": .array([.string("notification.show")]),
                    "session_id": .string("work"), "session_label": .string("Mesa"),
                 ])])
    }
}
