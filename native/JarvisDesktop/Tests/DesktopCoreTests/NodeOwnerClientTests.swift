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

    func testReceiptRequiresTheExactNodeSessionAndCommand() throws {
        let response: RPCValue = .object(["approved": .bool(true), "work_id": .string(Self.workID),
            "node_id": .string(Self.nodeID), "session_id": .string("work"),
            "command": .string("notification.show"), "status": .string("reported"), "percent": .number(100),
            "effect": .string("reported_unverified"), "result": .object(["delivered": .bool(true)])])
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
