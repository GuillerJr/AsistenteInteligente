import AppKit
import Foundation
import SwiftUI
import XCTest
@testable import DesktopCore
@testable import JarvisApp

private enum NodeApprovalFixture {
    static let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: false)
    static let run = String(repeating: "b", count: 32)
    static let node = String(repeating: "c", count: 64)
    static let target = String(repeating: "d", count: 64)
    static let selection = String(repeating: "e", count: 32)
    static let digest = String(repeating: "f", count: 64)
    static let attachment = String(repeating: "1", count: 32)
    static let fileHash = String(repeating: "2", count: 64)

    static func operation(_ command: MacDeviceCommand, changingArgs: (inout [String: RPCValue]) -> Void = { _ in },
                          changingReview: (inout [String: RPCValue]) -> Void = { _ in }) -> RPCValue {
        var arguments: [String: RPCValue] = ["command": .string(command.rawValue), "node_id": .string(node),
                                            "node_session_id": .string("mac-desktop"), "target": .string(target)]
        var destination = arguments
        destination["node_label"] = .string("Mac sintético")
        destination["session_label"] = .string("Mesa de dispositivos")
        destination["digest"] = .string(digest)
        destination["attachment"] = .null
        switch command {
        case .camera: arguments["camera_id"] = .string(node)
        case .screen: arguments["surface_id"] = .string(selection)
        case .read, .write: arguments["selection_id"] = .string(selection)
        default: break
        }
        if command == .write {
            arguments["attachment_id"] = .string(attachment)
            arguments["sha256"] = .string(fileHash)
            destination["attachment"] = .object(["attachment_id": .string(attachment), "sha256": .string(fileHash),
                "name": .string("nota.txt"), "bytes": .number(48), "mime": .string("text/plain")])
        }
        changingArgs(&arguments)
        changingReview(&destination)
        let exact = ManagementValidation.json(.object(arguments))
        return .object(["approval_id": .string(selection), "session_id": .string(scope.sessionID),
            "run_id": .string(run), "tool_name": .string("nodes"), "arguments_json": .string(exact),
            "digest": .string(ManagementValidation.digest(exact)), "node_destination": .object(destination),
            "expires_at": .number(Date().addingTimeInterval(120).timeIntervalSince1970)])
    }
}

private actor NodeApprovalWire {
    let card: RPCValue
    private var recorded: [[String: RPCValue]] = []
    init(card: RPCValue) { self.card = card }

    func request(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        switch method {
        case "approvals.list":
            return .object(["approvals": .array(recorded.isEmpty ? [card] : [])])
        case "approvals.decide":
            recorded.append(params)
            return .object(["accepted": .bool(true)])
        default: throw RPCFailure.invalidResponse
        }
    }

    func decisions() -> [[String: RPCValue]] { recorded }
}

final class NodeApprovalTests: XCTestCase {
    @MainActor func testPermissionMatchesTheIncomingCommandEvenIfThePickerShowsAnotherAction() async {
        let locations: [MacLocationAccess?] = [nil, .notRequested, .denied, .restricted, .disabled,
                                               .missingPurpose, .granted]
        let notices: [MacNoticeAccess?] = [nil, .unavailable, .notRequested, .denied, .alertsOff, .allowed]
        for location in locations {
            for notice in notices {
                for pending in [false, true] {
                    let canLocate = MacDeviceControlsView.permissionReady(for: .location, location: location,
                        waitingForLocation: pending, notice: notice)
                    let canNotify = MacDeviceControlsView.permissionReady(for: .notification, location: location,
                        waitingForLocation: pending, notice: notice)
                    XCTAssertEqual(canLocate, location == .granted && !pending)
                    XCTAssertEqual(canNotify, notice == .allowed)
                }
            }
        }
    }

    @MainActor func testNoticePermissionFitsNarrowPanelAndRenderingDoesNotRequestAccess() async {
        _ = NSApplication.shared
        let states: [MacNoticeAccess?] = [nil, .unavailable, .notRequested, .denied, .alertsOff, .allowed]
        for state in states {
            for asking in [false, true] {
                let panel = NSHostingView(rootView: MacNoticePermissionView(access: state, asking: asking,
                    request: { XCTFail("El permiso requiere una decisión explícita") },
                    refresh: { XCTFail("El panel no inicia consultas por sí solo") }).frame(width: 260))
                XCTAssertEqual(panel.fittingSize.width, 260, accuracy: 1)
                XCTAssertGreaterThan(panel.fittingSize.height, 10)
            }
        }
    }

    @MainActor func testNoticeOutcomeDistinguishesDeliveryFromExpiredOrUncertainReceipt() async throws {
        var fields: [String: RPCValue] = [
            "work_id": .string(NodeApprovalFixture.run), "node_id": .string(NodeApprovalFixture.node),
            "session_id": .string("desk"), "command": .string("notification.show"),
            "status": .string("reported"), "effect": .string("reported_unverified"),
            "percent": .number(100), "result": .object(["delivered": .bool(true)])
        ]
        func message() throws -> String {
            NodeOwnerControlsView.noticeOutcome(try NodeOwnerClient.Work(.object(fields)))
        }
        XCTAssertTrue(try message().contains("No se sabe si alguien lo leyó"))
        fields["result"] = .null
        XCTAssertTrue(try message().contains("ya no está disponible"))
        fields["status"] = .string("unknown")
        fields["effect"] = .string("unknown")
        fields["percent"] = .number(0)
        XCTAssertTrue(try message().contains("No se confirmó la entrega"))
    }

    @MainActor func testLocationPermissionGuidanceDoesNotTreatMissingDecisionAsDenial() async {
        let initial = MacLocationPermissionView.message(access: .notRequested, waiting: false, requested: false)
        XCTAssertEqual(initial, MacLocationAccess.notRequested.explanation)
        let waiting = MacLocationPermissionView.message(access: nil, waiting: true, requested: true)
        XCTAssertTrue(waiting.contains("Privacidad y seguridad → Localización"))
        let unanswered = MacLocationPermissionView.message(access: .notRequested, waiting: false, requested: true)
        XCTAssertTrue(unanswered.contains("Volver a comprobar el permiso"))
        for access in [MacLocationAccess.granted, .denied, .disabled, .restricted, .missingPurpose] {
            XCTAssertEqual(MacLocationPermissionView.message(access: access, waiting: false, requested: true),
                           access.explanation)
        }
    }

    @MainActor func testLocationPermissionFitsNarrowPanelWithoutReadingOrRequesting() async {
        _ = NSApplication.shared
        let states: [MacLocationAccess?] = [nil, .notRequested, .restricted, .denied,
                                          .disabled, .missingPurpose, .granted]
        for state in states {
            for waiting in [false, true] {
                let view = NSHostingView(rootView: MacLocationPermissionView(
                    access: state, waiting: waiting, request: { XCTFail("La vista no solicita permiso") },
                    refresh: { XCTFail("La vista no consulta el sensor") }).frame(width: 260))
                XCTAssertEqual(view.fittingSize.width, 260, accuracy: 1)
                XCTAssertGreaterThan(view.fittingSize.height, 30)
            }
        }
    }

    func testExactSelectionAndAttachmentAreDecodedForReview() throws {
        for command in [MacDeviceCommand.camera, .screen, .location, .read, .write] {
            let review = try ApprovalOperation(NodeApprovalFixture.operation(command),
                expectedScope: NodeApprovalFixture.scope, expectedRunID: NodeApprovalFixture.run)
            let destination = try XCTUnwrap(review.nodeDestination)
            XCTAssertEqual(destination.command, command)
            XCTAssertEqual(destination.nodeID, NodeApprovalFixture.node)
            XCTAssertEqual(destination.nodeLabel, "Mac sintético")
            XCTAssertEqual(destination.sessionLabel, "Mesa de dispositivos")
            XCTAssertEqual(destination.selection, command == .location ? nil :
                            command == .camera ? NodeApprovalFixture.node : NodeApprovalFixture.selection)
            XCTAssertEqual(destination.attachment?.name, command == .write ? "nota.txt" : nil)
            XCTAssertEqual(destination.attachment?.bytes, command == .write ? 48 : nil)
            XCTAssertEqual(destination.attachment?.sha256, command == .write ? NodeApprovalFixture.fileHash : nil)
            XCTAssertEqual(review.decision(allow: true)["destination_digest"], .string(NodeApprovalFixture.digest))
            XCTAssertNil(review.decision(allow: false)["destination_digest"])
        }
    }

    @MainActor func testApprovalFailsClosedForInvalidDestinationAndRemainsOneUse() async throws {
        let invalid = [
            NodeApprovalFixture.operation(.screen, changingArgs: { $0["surface_id"] = .string("/ruta/privada") }),
            NodeApprovalFixture.operation(.camera, changingArgs: { $0["camera_id"] = .string(NodeApprovalFixture.selection) }),
            NodeApprovalFixture.operation(.location, changingReview: { $0["target"] = .string(NodeApprovalFixture.node) }),
            NodeApprovalFixture.operation(.read, changingReview: { $0["node_session_id"] = .string("otro") }),
            NodeApprovalFixture.operation(.write, changingArgs: { $0["sha256"] = .string(NodeApprovalFixture.node) }),
            NodeApprovalFixture.operation(.notification),
        ]
        for card in invalid {
            let (store, wire, operation) = try await fixture(card)
            XCTAssertFalse(store.mayApprove(operation))
            await store.decide(operation, allow: true)
            let decisions = await wire.decisions()
            XCTAssertTrue(decisions.isEmpty)
            await store.decide(operation, allow: false)
            let rejections = await wire.decisions()
            XCTAssertEqual(rejections, [operation.decision(allow: false)])
        }

        let (store, wire, operation) = try await fixture(NodeApprovalFixture.operation(.write))
        XCTAssertTrue(store.mayApprove(operation))
        XCTAssertTrue(AccessStore.requiresFreshApproval("nodes"))
        await store.decide(operation, allow: true, remember: "session")
        await store.decide(operation, allow: true, remember: "always")
        let before = await wire.decisions()
        XCTAssertTrue(before.isEmpty)
        await store.decide(operation, allow: true)
        let after = await wire.decisions()
        XCTAssertEqual(after, [operation.decision(allow: true)])
    }

    @MainActor private func fixture(_ card: RPCValue) async throws -> (AccessStore, NodeApprovalWire, ApprovalOperation) {
        let wire = NodeApprovalWire(card: card)
        let store = AccessStore(request: { try await wire.request($0, $1) })
        store.setContext(NodeApprovalFixture.scope)
        store.refreshCapabilities(.object(["tools": .bool(true)]))
        try await store.refreshApprovals(runID: NodeApprovalFixture.run)
        return (store, wire, try XCTUnwrap(store.approvals.first))
    }
}
