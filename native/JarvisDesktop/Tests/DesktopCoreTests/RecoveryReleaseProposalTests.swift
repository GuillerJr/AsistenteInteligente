import Foundation
import Observation
import XCTest
@testable import DesktopCore

private enum ProposalFixture {
    static let profile = String(repeating: "1", count: 32)
    static let session = String(repeating: "2", count: 32)
    static let run = String(repeating: "3", count: 32)
    static let request = String(repeating: "4", count: 32)
    static let copy = String(repeating: "5", count: 32)
    static let verificationID = String(repeating: "6", count: 32)
    static let installation = "/private/tmp/installation"
    static let package = "/private/tmp/fixture-v2"
    static let hash = RecoveryFixture.hash
    static let scope = RPCValue.object(["profile_id": .string(profile), "generation": .number(7)])

    static func ticket(_ action: String = "update_local", changes: [String: RPCValue] = [:]) -> RPCValue {
        var fields = scope.object!
        fields["session_id"] = .string(session)
        fields["run_id"] = .string(run)
        fields["request_id"] = .string(request)
        fields["action"] = .string(action)
        return .object(fields.merging(changes) { _, replacement in replacement })
    }

    static func verification(root: RPCValue = RecoveryFixture.identity) throws -> MaintenanceVerification {
        var row = scope.object!
        row["artifact_id"] = .string(copy)
        row["root_identity"] = root
        row["authenticity"] = .string("not_established")
        row["manifest_sha256"] = .string(hash)
        row["resource_hashes"] = .array([.array([.string("state"), .string(hash)])])
        row["excluded"] = .array(MaintenanceValidation.exclusions.sorted().map(RPCValue.string))
        return try MaintenanceVerification(.object([
            "verification_id": .string(verificationID), "verification": .object(row)
        ]))
    }

    static func review(rollback: Bool = false, proposal: RPCValue?) throws -> RPCValue {
        let pin: RPCValue = .object([
            "profile_id": .string(profile), "generation": .number(7),
            "root_identity": RecoveryFixture.identity, "source_fingerprint": .string(hash),
            "schemas": .object(["state": .number(1), "memory": .number(1), "schedules": .number(1)]),
            "maintenance_purposes": .array([.string("release.rollback.apply"), .string("release.update.apply")]),
            "backup_manifest_sha256": .string(hash), "restored_profile_activation_requires_owner": .bool(true),
            "profile_data_modified": .bool(false), "automatic_replay": .bool(false)
        ])
        var fields: [String: RPCValue] = [
            "profile_id": .string(profile), "generation": .number(7),
            "kind": .string(rollback ? "release.rollback.apply" : "release.update.apply"),
            "artifact_root": .string(rollback ? installation + "/releases/v2" : package),
            "install_root": .string(installation), "version_key": .string("v2"),
            "manifest_sha256": .string(hash), "expected_current_sha256": .string(hash),
            "expected_installation_sha256": .string(hash), "previous_key": .string("v1"),
            "profile_pin": pin, "channel": .string("development"), "release_authenticity": .string("not_established"),
            "platform_evidence": .object(["synthetic": .bool(true)]), "files": .number(8), "bytes": .number(400),
            "external_dependencies": .object(["python": .string("external_required"), "codex": .string("external_official_required")]),
            "entrypoints": .object(["python": .string("python/jarvis_core/service.py"),
                                    "native": .string("app/Jarvis.app/Contents/MacOS/Jarvis")]),
            "digest": .string(hash), "source": MaintenanceFixtures.review["metadata"]["source"],
            "source_profile_and_recovery_copy_match": .bool(true),
            "recovery_copy": .object(["path": .string("/private/tmp/backup"), "manifest_sha256": .string(hash),
                                      "artifact_id": .string(copy), "root_identity": RecoveryFixture.identity])
        ]
        for key in ["launch_performed", "profile_mutation_performed", "provider_used",
                    "backup_created_by_this_operation", "profile_data_modified", "credentials_included"] {
            fields[key] = .bool(false)
        }
        fields["proposal"] = proposal
        return try RecoveryFixture.wrap(.object(fields))
    }

    static func operation(_ kind: String, for review: RPCValue) throws -> RPCValue {
        let phase = kind.hasSuffix(".review") ? "complete" : "awaiting_owner"
        var row = try XCTUnwrap(RecoveryFixture.operation(kind: kind, phase: phase, review: review).object)
        row["scope"] = scope
        return .object(row)
    }

    static func readRelease(plan: Bool, generation: Double) throws -> RPCValue {
        let kind = plan ? "release.resolve_launch" : "release.inspect"
        let review = try self.review(proposal: nil)
        let pin = review["metadata"]["profile_pin"]
        var row = try XCTUnwrap(RecoveryFixture.operation(kind: kind, phase: "complete", review: review).object)
        row["scope"] = .object(["profile_id": .string(profile), "generation": .number(generation)])
        if plan {
            let root = installation + "/releases/v1"
            let launch: RPCValue = .object([
                "release_root": .string(root), "install_root": .string(installation),
                "version_key": .string("v1"), "current_sha256": .string(hash), "manifest_sha256": .string(hash),
                "native_executable": .string(root + "/app/Jarvis.app/Contents/MacOS/Jarvis"),
                "python_source": .string(root + "/python"), "profile_pin": pin,
                "maintenance_purposes": pin["maintenance_purposes"],
                "payload_verified": .bool(true), "same_release_source_and_native": .bool(true),
                "release_authenticity": .string("not_established"), "channel": .string("development"),
                "external_python_required": .bool(true), "external_official_codex_required": .bool(true),
                "launch_performed": .bool(false), "restored_profile_activation_requires_owner": .bool(true)
            ])
            row["result"] = .object(["release_launch": launch])
        } else {
            let summary: RPCValue = .object([
                "installation": .null, "installation_sha256": .null, "current": .null, "current_sha256": .null,
                "pending": .null, "pending_sha256": .null, "temporary_current_files": .array([]),
                "root_identity": RecoveryFixture.identity, "mutation_performed": .bool(false),
                "launch_performed": .bool(false), "automatic_replay": .bool(false),
                "prior_publication_durability": .string("not_established"),
                "release_payload_verification": .string("not_performed_by_control_readback")
            ])
            row["result"] = .object(["release_installation": summary])
        }
        return .object(row)
    }

    static func approval(_ review: RPCValue) throws -> RPCValue {
        let args = try MaintenanceValidation.canonical(.object([
            "review_id": review["review_id"], "review_digest": review["review_digest"], "review": review["metadata"]
        ]))
        let purpose = review["metadata"]["kind"]
        let binding: RPCValue = .object([
            "domain": .string("jarvis.host.approval/1"), "profile": .string(profile), "generation": .number(7),
            "purpose": purpose, "operation": .string(RecoveryFixture.operationID), "arguments_json": .string(args)
        ])
        return try RecoveryFixture.approval([
            "scope": scope, "purpose": purpose, "arguments_json": .string(args),
            "digest": .string(ManagementValidation.digest(try MaintenanceValidation.canonical(binding)))
        ])
    }
}

private actor ProposalWire {
    typealias F = ProposalFixture
    let ticket: RPCValue
    let review: RPCValue
    var submitted: RPCValue?
    var dismissed = false
    private var generation = 7.0
    func advanceGeneration() { generation += 1 }
    var calls: [(String, [String: RPCValue])] = []

    init(rollback: Bool = false, omitTicketInReview: Bool = false) throws {
        let ticket = F.ticket(rollback ? "rollback_local" : "update_local")
        self.ticket = ticket
        review = try F.review(rollback: rollback, proposal: omitTicketInReview ? nil : ticket)
    }

    func requests(_ name: String) -> [[String: RPCValue]] {
        calls.filter { $0.0 == name }.map { $0.1 }
    }

    func request(_ name: String, _ params: [String: RPCValue]) async throws -> RPCValue {
        calls.append((name, params))
        switch name {
        case "maintenance.status":
            return .object(["profile_id": .string(F.profile), "generation": .number(generation), "closing": .bool(false),
                            "operations": .array(submitted.map { [$0] } ?? []), "previous_operations": .array([])])
        case "maintenance.release.inspect", "maintenance.release.resolve_launch":
            return try F.readRelease(plan: name == "maintenance.release.resolve_launch", generation: generation)
        case "gateway.update.proposal.status":
            return .object(["proposal": dismissed ? .null : ticket])
        case "gateway.update.proposal.dismiss":
            dismissed = true
            return .object(["dismissed": .bool(true)])
        case "gateway.update.proposal.review", "gateway.update.review":
            let kind = ticket["action"] == .string("update_local") ? "release.review" : "release.rollback.review"
            return try F.operation(kind, for: review)
        case "gateway.update.apply", "maintenance.release.rollback.apply":
            let op = try F.operation(XCTUnwrap(review["metadata"]["kind"].string), for: review)
            submitted = op
            return op
        case "maintenance.pending":
            let tickets = submitted != nil ? [try F.approval(review)] : []
            return .object(["profile_id": .string(F.profile), "generation": .number(generation), "pending": .array(tickets)])
        case "maintenance.decide":
            return .object(["accepted": .bool(true)])
        default:
            throw RPCFailure.configuration
        }
    }
}

final class RecoveryReleaseProposalTests: XCTestCase {
    private typealias F = ProposalFixture

    @MainActor private func select(_ store: RecoveryExtensionStore, action: String = "update_local",
                                   requestID: String = F.request) {
        store.setProposalContext(sessionID: F.session, runID: F.run, requestID: requestID, action: action)
    }

    @MainActor private func makeStore(_ wire: ProposalWire) -> RecoveryExtensionStore {
        let runtime = ProfileRuntimeGuard()
        let store = RecoveryExtensionStore(runtime: runtime, maxPolls: 1, pause: {})
        store.configure(RecoveryExtensionClient(runtime: runtime) { try await wire.request($0, $1) })
        store.setVisible(UUID(), visible: true)
        return store
    }

    @MainActor func testReleaseReadingsBelongToInstallationHashAndProfileGeneration() async throws {
        let wire = try ProposalWire()
        let store = makeStore(wire)
        await store.inspectRelease(installation: F.installation)
        XCTAssertNotNil(store.installationNotice, store.errorMessage ?? "")
        store.discardLaunchPlan()
        XCTAssertNotNil(store.installationNotice, "A change to the expected hash only affects the launch plan")
        store.discardReleaseReadings()
        XCTAssertNil(store.installationNotice)
        await store.inspectRelease(installation: F.installation)
        await store.inspectRelease(installation: "relative")
        XCTAssertNil(store.installationNotice)
        XCTAssertNotNil(store.errorMessage)

        await store.resolveLaunch(installation: F.installation, verificationID: F.verificationID, expectedCurrent: F.hash)
        XCTAssertEqual(store.launchPlan?.versionKey, "v1", store.errorMessage ?? "")
        store.discardLaunchPlan()
        XCTAssertNil(store.launchPlan)
        for (root, hash) in [(F.installation + "-other", F.hash), (F.installation, String(repeating: "d", count: 64))] {
            await store.resolveLaunch(installation: root, verificationID: F.verificationID, expectedCurrent: hash)
            XCTAssertNil(store.launchPlan)
            XCTAssertNotNil(store.errorMessage)
        }
        await store.resolveLaunch(installation: F.installation, verificationID: F.verificationID, expectedCurrent: "")
        XCTAssertNotNil(store.launchPlan, store.errorMessage ?? "")
        await store.refresh()
        XCTAssertNotNil(store.launchPlan)
        await wire.advanceGeneration()
        await store.refresh()
        XCTAssertNil(store.launchPlan)
        await store.close()
    }

    @MainActor func testFreshInspectionInNewGenerationSucceedsButOldPlanPinFails() async throws {
        let wire = try ProposalWire()
        let store = makeStore(wire)
        await store.refresh()
        await wire.advanceGeneration()
        await store.inspectRelease(installation: F.installation)
        XCTAssertNotNil(store.installationNotice, store.errorMessage ?? "")
        // The reply envelope belongs to generation 8, but the plan still pins generation 7.
        await store.resolveLaunch(installation: F.installation, verificationID: F.verificationID, expectedCurrent: "")
        XCTAssertNil(store.installationNotice)
        XCTAssertNil(store.launchPlan)
        XCTAssertNotNil(store.errorMessage)
        XCTAssertFalse(store.blocksInteraction)
        await store.close()
    }

    func testMismatchedProfileBackupPointsToMaintenance() {
        let error = RPCFailure.remote(-32040, "release_recovery_copy_does_not_match_current_profile")
        let message = RecoveryExtensionPresentation.error(error)
        XCTAssertTrue(message.contains("perfil actual"))
        XCTAssertTrue(message.contains("Mantenimiento"))
    }

    @MainActor func testSupersededReleaseReadSettlesWithoutRestoringItsResult() async throws {
        for change in ["installation", "hash", "profile"] {
            let wire = try ProposalWire()
            let runtime = ProfileRuntimeGuard()
            let store = RecoveryExtensionStore(runtime: runtime)
            store.configure(RecoveryExtensionClient(runtime: runtime) { [weak store] method, params in
                let result = try await wire.request(method, params)
                if method == "maintenance.release.inspect" {
                    await store?.discardReleaseReadings()
                } else if method == "maintenance.release.resolve_launch" {
                    switch change {
                    case "installation": await store?.discardReleaseReadings()
                    case "hash": await store?.discardLaunchPlan()
                    default: await wire.advanceGeneration()
                    }
                }
                return result
            })
            store.setVisible(UUID(), visible: true)
            await store.inspectRelease(installation: F.installation)
            XCTAssertNil(store.installationNotice)
            await store.resolveLaunch(installation: F.installation, verificationID: F.verificationID, expectedCurrent: F.hash)
            XCTAssertNil(store.launchPlan)
            XCTAssertNil(store.errorMessage)
            XCTAssertFalse(store.blocksInteraction)
            let checks = await wire.requests("maintenance.release.resolve_launch")
            XCTAssertEqual(checks.count, 1)
            await store.close()
        }
    }

    @MainActor func testVersionReviewClearsInspectionAndDoesNotAuthorizeChanges() async throws {
        let wire = try ProposalWire(omitTicketInReview: true)
        let store = makeStore(wire)
        await store.inspectRelease(installation: F.installation)
        XCTAssertNotNil(store.installationNotice, store.errorMessage ?? "")
        await store.prepareRelease(artifact: F.package, installation: F.installation, verificationID: F.verificationID)
        XCTAssertEqual(store.preview?.kind, "release.update.apply", store.errorMessage ?? "")
        XCTAssertNil(store.installationNotice)
        let writes = await wire.requests("gateway.update.apply")
        XCTAssertTrue(writes.isEmpty)
        await store.close()
    }

    func testStrictProposalAndReleaseBindingRejectUnknownKeysAndWrongCopy() throws {
        for malformed in [
            F.ticket("restart_service"), F.ticket(changes: ["generation": .bool(true)]),
            F.ticket(changes: ["request_id": .string("123")]), F.ticket(changes: ["session_id": .null]),
            F.ticket(changes: ["run_id": .string(F.run + "1")]), F.ticket(changes: ["profile_id": .string("p")]),
            F.ticket(changes: ["artifact_path": .string("/private/tmp/injected")])
        ] { XCTAssertThrowsError(try RecoveryReleaseProposal(malformed)) }
        for mismatch in [F.ticket("rollback_local"), F.ticket(changes: ["generation": .number(8)]), RPCValue.null] {
            XCTAssertThrowsError(try RecoveryExtensionReview(F.review(proposal: mismatch)))
        }
        let ticket = try RecoveryReleaseProposal(F.ticket())
        let review = try RecoveryExtensionReview(F.review(proposal: F.ticket()))
        let different = try F.verification(root: .object(["device": .string("1"), "inode": .string("43")]))
        XCTAssertThrowsError(try ticket.validate(review, artifact: F.package, installation: F.installation, verification: different))
        XCTAssertThrowsError(try ticket.validate(review, artifact: "/other", installation: F.installation, verification: F.verification()))
        XCTAssertThrowsError(try ticket.validate(review, artifact: F.package, installation: "/other", verification: F.verification()))
    }

    @MainActor func testDismissalRequiresTheExactReceiptAndNeverStartsAReview() async throws {
        let wire = try ProposalWire(), store = makeStore(wire)
        await store.loadProposal()
        let empty = await wire.requests("gateway.update.proposal.status")
        XCTAssertTrue(empty.isEmpty)
        select(store, requestID: F.copy)
        await store.loadProposal()
        XCTAssertNil(store.proposal)
        select(store)
        await store.loadProposal()
        let ticket = try XCTUnwrap(store.proposal)
        await store.dismissProposal(ticket)
        await store.dismissProposal(ticket)
        XCTAssertNotNil(store.proposalNotice)
        await store.loadProposal()
        XCTAssertNil(store.proposal)
        XCTAssertNotNil(store.proposalNotice)
        let loads = await wire.requests("gateway.update.proposal.status")
        XCTAssertTrue(loads.allSatisfy { $0 == ["session_id": .string(F.session)] })
        let dismissed = await wire.requests("gateway.update.proposal.dismiss")
        XCTAssertEqual(dismissed, [ticket.parameters])
        let reviews = await wire.requests("gateway.update.proposal.review")
        XCTAssertTrue(reviews.isEmpty)
        await store.close()
    }

    @MainActor func testChangingAwayAndBackBeforeReviewDispatchInvalidatesSelection() async throws {
        let wire = try ProposalWire(), store = makeStore(wire)
        select(store)
        await store.loadProposal()
        let ticket = try XCTUnwrap(store.proposal)
        store.waitForSupervisionIdle = { [weak store] in
            store?.setProposalContext(sessionID: nil, runID: nil, requestID: nil, action: nil)
            store?.setProposalContext(sessionID: F.session, runID: F.run, requestID: F.request, action: "update_local")
        }
        await store.prepareProposal(ticket, artifact: F.package, installation: F.installation, verification: try F.verification())
        XCTAssertNil(store.preview)
        XCTAssertFalse(store.readAwaitingSettlement)
        let reviews = await wire.requests("gateway.update.proposal.review")
        XCTAssertTrue(reviews.isEmpty)
        await store.close()
    }

    @MainActor func testLateStatusCannotRepopulateAReselectedChat() async throws {
        let wire = try ProposalWire()
        let runtime = ProfileRuntimeGuard()
        let store = RecoveryExtensionStore(runtime: runtime)
        store.configure(RecoveryExtensionClient(runtime: runtime) { [weak store] method, params in
            let result = try await wire.request(method, params)
            if method == "gateway.update.proposal.status", let store {
                // The authentic ticket was already issued for the previous
                // selection before this chat became current again.
                await store.setProposalContext(sessionID: nil, runID: nil, requestID: nil, action: nil)
                await store.setProposalContext(sessionID: F.session, runID: F.run, requestID: F.request,
                                               action: "update_local")
            }
            return result
        })
        store.setVisible(UUID(), visible: true)
        select(store)
        await store.loadProposal()
        let calls = await wire.requests("gateway.update.proposal.status")
        XCTAssertEqual(calls.count, 1)
        XCTAssertNil(store.proposal)
        XCTAssertNil(store.proposalNotice)
        XCTAssertNil(store.errorMessage)
        XCTAssertFalse(store.isRequesting)
        await store.close()
    }

    @MainActor func testManualAndProposedReviewsCannotBeInterchanged() async throws {
        let manual = makeStore(try ProposalWire())
        await manual.prepareRelease(artifact: F.package, installation: F.installation, verificationID: F.verificationID)
        XCTAssertNil(manual.preview)
        await manual.close()
        let proposal = makeStore(try ProposalWire(omitTicketInReview: true))
        select(proposal)
        await proposal.loadProposal()
        let ticket = try XCTUnwrap(proposal.proposal)
        await proposal.prepareProposal(ticket, artifact: F.package, installation: F.installation, verification: try F.verification())
        XCTAssertNil(proposal.preview)
        XCTAssertFalse(proposal.hasReviewedProposal)
        XCTAssertNotNil(proposal.errorMessage)
        await proposal.close()
    }

    @MainActor func testDiscardingAReviewCannotOfferTheSameChatProposalAgain() async throws {
        for rollback in [false, true] {
            let wire = try ProposalWire(rollback: rollback), store = makeStore(wire)
            let action = rollback ? "rollback_local" : "update_local"
            select(store, action: action)
            await store.loadProposal()
            let ticket = try XCTUnwrap(store.proposal)
            XCTAssertFalse(store.hasReviewedProposal)
            await store.prepareProposal(ticket, artifact: rollback ? nil : F.package,
                                        installation: F.installation, verification: try F.verification())
            XCTAssertTrue(store.hasReviewedProposal)
            store.discardPreview()
            XCTAssertNil(store.preview)
            await wire.advanceGeneration()
            await store.refresh()
            XCTAssertNil(store.errorMessage)
            XCTAssertTrue(store.hasReviewedProposal)
            select(store, action: action, requestID: F.copy)
            XCTAssertFalse(store.hasReviewedProposal)
            store.setProposalContext(sessionID: F.session, runID: F.copy, requestID: F.request, action: action)
            XCTAssertFalse(store.hasReviewedProposal)
            select(store, action: rollback ? "update_local" : "rollback_local")
            XCTAssertFalse(store.hasReviewedProposal)
            select(store, action: action)
            XCTAssertTrue(store.hasReviewedProposal)
            await store.loadProposal()
            XCTAssertNil(store.proposal)
            let loads = await wire.requests("gateway.update.proposal.status")
            XCTAssertEqual(loads.count, 1)
            await store.close()
            XCTAssertFalse(store.hasReviewedProposal)
        }
    }

    @MainActor func testNativePathsAndSeparateApprovalForUpdateAndRollback() async throws {
        for rollback in [false, true] {
            let wire = try ProposalWire(rollback: rollback), store = makeStore(wire)
            let action = rollback ? "rollback_local" : "update_local"
            select(store, action: action)
            await store.loadProposal()
            let ticket = try XCTUnwrap(store.proposal)
            let verification = try F.verification()
            await store.prepareProposal(ticket, artifact: rollback ? F.package : nil,
                                         installation: F.installation, verification: verification)
            XCTAssertEqual(store.proposal, ticket)
            await store.prepareProposal(ticket, artifact: rollback ? nil : F.package,
                                         installation: F.installation, verification: verification)
            XCTAssertNil(store.proposal)
            XCTAssertEqual(store.preview?.release?.proposal, ticket, store.errorMessage ?? "Missing proposal")
            XCTAssertTrue(store.maySubmit)
            XCTAssertFalse(store.canDecide)
            let reviews = await wire.requests("gateway.update.proposal.review")
            var expected: [String: RPCValue] = ["proposal": .object(ticket.parameters),
                "install_root": .string(F.installation), "verification_id": .string(F.verificationID)]
            if !rollback { expected["artifact_path"] = .string(F.package) }
            XCTAssertEqual(reviews, [expected])
            let effect = rollback ? "maintenance.release.rollback.apply" : "gateway.update.apply"
            let before = await wire.requests(effect)
            XCTAssertTrue(before.isEmpty)
            let review = try XCTUnwrap(store.preview)
            await store.submit()
            if store.approval == nil {
                let published = expectation(description: "Approval awaiting owner")
                withObservationTracking { _ = store.approval } onChange: { published.fulfill() }
                await fulfillment(of: [published], timeout: 2)
            }
            let after = await wire.requests(effect)
            XCTAssertEqual(after, [review.params])
            let decision = try XCTUnwrap(store.approval, store.errorMessage ?? "Missing approval")
            XCTAssertTrue(store.canDecide)
            XCTAssertTrue(store.hasReviewedProposal)
            store.setProposalContext(sessionID: F.copy, runID: F.run, requestID: F.request, action: action)
            XCTAssertFalse(store.canDecide)
            XCTAssertFalse(store.hasReviewedProposal)
            await store.decide(allow: true, ticket: decision)
            let decisions = await wire.requests("maintenance.decide")
            XCTAssertTrue(decisions.isEmpty)
            await store.close()
        }
    }
}
