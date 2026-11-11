import Foundation
import XCTest
@testable import DesktopCore

final class SystemAssistantTests: XCTestCase {
    func testReviewPinsScopePhysicalIdentityAndDeadline() throws {
        let requestedAt = Date(timeIntervalSince1970: 100)
        let review = try SystemWorkspaceReview(SetupFixture.review, requestedAt: requestedAt)
        XCTAssertEqual(review.scope.profileID, "synthetic_profile")
        XCTAssertEqual(review.scope.generation, 7)
        XCTAssertEqual(review.before.path, "/private/tmp/jarvis-private")
        XCTAssertEqual(review.path, "/private/tmp/jarvis-selected")
        XCTAssertEqual(review.identity.device, "16777230")
        XCTAssertEqual(review.identity.inode, "18446744073709551615")
        XCTAssertEqual(review.expiresAt, requestedAt.addingTimeInterval(90))

        var fields = try XCTUnwrap(SetupFixture.review.object)
        fields["expires_in_seconds"] = .number(91)
        XCTAssertThrowsError(try SystemWorkspaceReview(.object(fields)))
        fields = try XCTUnwrap(SetupFixture.review.object)
        fields["before"] = .object(["path": .string("relative"), "available": .bool(true),
                                    "private_default": .bool(true)])
        XCTAssertThrowsError(try SystemWorkspaceReview(.object(fields)))
    }

    func testResultRejectsMismatchedReviewOrDestination() throws {
        let review = try SystemWorkspaceReview(SetupFixture.review)
        let applied = try SystemWorkspaceResult(SetupFixture.result("applied"), review: review)
        XCTAssertEqual(applied.workspace?.path, review.path)
        XCTAssertTrue(applied.state.settled)

        var fields = try XCTUnwrap(SetupFixture.result("applied").object)
        fields["review_digest"] = .string(String(repeating: "0", count: 64))
        XCTAssertThrowsError(try SystemWorkspaceResult(.object(fields), review: review))
        fields = try XCTUnwrap(SetupFixture.result("applied").object)
        fields["workspace"] = .object(["path": .string("/private/tmp/other"), "available": .bool(true),
                                       "private_default": .bool(false)])
        XCTAssertThrowsError(try SystemWorkspaceResult(.object(fields), review: review))
        fields["status"] = .string("denied")
        XCTAssertThrowsError(try SystemWorkspaceResult(.object(fields), review: review))
    }

    @MainActor func testSelectedFolderReviewSendsPhysicalPathEvenThroughTmpAlias() async throws {
        let files = FileManager.default
        let parent = files.temporaryDirectory.appendingPathComponent("jarvis-setup-" + UUID().uuidString)
        let folder = parent.appendingPathComponent("workspace", isDirectory: true)
        let alias = parent.appendingPathComponent("selection", isDirectory: true)
        try files.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? files.removeItem(at: parent) }
        try files.createSymbolicLink(at: alias, withDestinationURL: folder)
        let path = try ManagementValidation.physicalPath(parent.path) + "/workspace"

        let backend = SetupScript(disconnect: false, reviewedPath: path)
        let store = SystemAssistantStore()
        store.configure(MaintenanceClient(request: { try await backend.call($0, $1) }))
        store.setVisible(UUID(), visible: true)

        await store.prepareWorkspace(selection: alias)

        let requests = await backend.recorded("setup.workspace.review")
        XCTAssertEqual(requests, [["path": .string(path)]])
        XCTAssertEqual(store.review?.path, path)
        XCTAssertNil(store.errorMessage)
    }

    @MainActor func testLostDecisionAcknowledgementReadsResultWithoutResending() async throws {
        let backend = SetupScript(disconnect: true)
        let store = SystemAssistantStore(maxPolls: 3, pause: {})
        store.configure(MaintenanceClient(request: { try await backend.call($0, $1) }))
        let settings = UUID()
        store.setVisible(settings, visible: true)
        await store.prepareWorkspace(path: "/private/tmp/jarvis-selected")
        let review = try XCTUnwrap(store.review)
        XCTAssertTrue(store.canDecide(review))
        XCTAssertTrue(store.blocksInteraction)

        store.setVisible(settings, visible: false)
        XCTAssertFalse(store.canDecide(review))
        XCTAssertFalse(store.blocksInteraction)
        XCTAssertEqual(store.review, review)
        store.setVisible(settings, visible: true)
        await store.decide(review, allow: true)
        await store.decide(review, allow: true)
        XCTAssertEqual(store.result?.state, .applied)
        XCTAssertFalse(store.blocksInteraction)
        let decisions = await backend.recorded("setup.workspace.decide")
        XCTAssertEqual(decisions, [review.params.merging(["allow": .bool(true)]) { _, new in new }])
        let reads = await backend.recorded("setup.workspace.result")
        XCTAssertEqual(reads, [review.params, review.params])
    }

    @MainActor func testExplicitDenialIsTerminal() async throws {
        let backend = SetupScript(disconnect: false)
        let store = SystemAssistantStore(maxPolls: 1, pause: {})
        store.configure(MaintenanceClient(request: { try await backend.call($0, $1) }))
        store.setVisible(UUID(), visible: true)
        await store.prepareWorkspace(path: "/private/tmp/jarvis-selected")
        let review = try XCTUnwrap(store.review)
        await store.decide(review, allow: false)
        XCTAssertEqual(store.result?.state, .denied)
        XCTAssertNil(store.result?.workspace)
        XCTAssertFalse(store.blocksInteraction)
        let decisions = await backend.recorded("setup.workspace.decide")
        XCTAssertEqual(decisions.first?["allow"], .bool(false))
    }

    @MainActor func testRepairNavigationHandsOffOnlyAllowedRole() {
        let navigation = SettingsOwnerNavigation()
        navigation.configure(runtimeID: UUID())
        navigation.revealRepair(role: "schedules")
        XCTAssertEqual(navigation.selectedTab, "recovery")
        XCTAssertEqual(navigation.focusID, SettingsOwnerNavigation.repairFocusID)
        XCTAssertEqual(navigation.takeRepairFocus()?.role, "schedules")
        XCTAssertNil(navigation.takeRepairFocus())
        navigation.revealRepair(role: "provider_token")
        let invalid = navigation.takeRepairFocus()
        XCTAssertNotNil(invalid)
        XCTAssertNil(invalid?.role)
    }
}

private enum SetupFixture {
    static let id = String(repeating: "a", count: 32)
    static let digest = String(repeating: "b", count: 64)
    static let status = RPCValue.object([
        "profile_id": .string("synthetic_profile"), "generation": .number(7),
        "workspace": .object(["available": .bool(true), "private_default": .bool(true)]),
        "provider": .object(["selected": .bool(false), "required": .bool(true)]),
        "maintenance_blocked": .bool(false),
    ])
    static var review: RPCValue { review(path: "/private/tmp/jarvis-selected") }
    static func review(path: String) -> RPCValue { .object([
        "profile_id": .string("synthetic_profile"), "generation": .number(7),
        "review_id": .string(id), "review_digest": .string(digest), "expires_in_seconds": .number(90),
        "before": .object(["path": .string("/private/tmp/jarvis-private"), "available": .bool(true),
                           "private_default": .bool(true)]),
        "workspace": .object(["path": .string(path),
                              "device": .string("16777230"), "inode": .string("18446744073709551615")]),
    ]) }
    static func result(_ state: String) -> RPCValue {
        .object(["review_id": .string(id), "review_digest": .string(digest), "status": .string(state),
                 "workspace": state == "applied" ? .object(["path": .string("/private/tmp/jarvis-selected"),
                                                            "available": .bool(true), "private_default": .bool(false)]) : .null,
                 "error_code": .null])
    }
}

private actor SetupScript {
    private var calls: [(String, [String: RPCValue])] = []
    private var allowed = false
    private var reads = 0
    private let disconnect: Bool
    private let reviewedPath: String

    init(disconnect: Bool, reviewedPath: String = "/private/tmp/jarvis-selected") {
        self.disconnect = disconnect; self.reviewedPath = reviewedPath
    }

    func call(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        calls.append((method, params))
        switch method {
        case "setup.status": return SetupFixture.status
        case "setup.workspace.review": return SetupFixture.review(path: reviewedPath)
        case "setup.workspace.decide":
            allowed = params["allow"] == .bool(true)
            if disconnect { throw RPCFailure.disconnected }
            return .object(["accepted": .bool(true)])
        case "setup.workspace.result":
            reads += 1
            return SetupFixture.result(allowed ? (reads == 1 ? "applying" : "applied") : "denied")
        default: throw RPCFailure.invalidResponse
        }
    }

    func recorded(_ method: String) -> [[String: RPCValue]] {
        calls.filter { $0.0 == method }.map { $0.1 }
    }
}
