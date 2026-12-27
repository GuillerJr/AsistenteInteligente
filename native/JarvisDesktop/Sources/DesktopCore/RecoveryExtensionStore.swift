import Foundation
import Observation

@MainActor @Observable public final class RecoveryExtensionStore {
    public private(set) var preview: RecoveryExtensionReview?
    public private(set) var effectReview: RecoveryExtensionReview?
    public private(set) var operation: MaintenanceOperation?
    public private(set) var readOperation: MaintenanceOperation?
    public private(set) var approval: MaintenanceApproval?
    public private(set) var launchPlan: RecoveryLaunchPlan?
    public private(set) var installationNotice: String?
    public private(set) var proposal: RecoveryReleaseProposal?
    public private(set) var proposalNotice: String?
    public private(set) var retainedReleases: RecoveryRetainedReleases?
    public private(set) var errorMessage: String?
    public private(set) var isRequesting = false
    public private(set) var isRefreshing = false
    public private(set) var responseUnconfirmed = false
    public private(set) var readAwaitingSettlement = false
    public private(set) var pollingPaused = false
    @ObservationIgnored public var waitForSupervisionIdle: (@MainActor () async throws -> Void)?
    @ObservationIgnored private var client: RecoveryExtensionClient?
    @ObservationIgnored private let runtime: ProfileRuntimeGuard
    @ObservationIgnored private let pause: @Sendable () async throws -> Void
    @ObservationIgnored private let maxPolls: Int
    @ObservationIgnored private var polling: Task<Void, Never>?
    private var epoch = 0
    private struct ProposalContext: Equatable {
        let sessionID: String
        let runID: String
        let requestID: String
        let action: String

        func matches(_ ticket: RecoveryReleaseProposal) -> Bool {
            ticket.sessionID == sessionID && ticket.runID == runID
                && ticket.requestID == requestID && ticket.action == action
        }
    }
    private var proposalContext: ProposalContext?
    // Keep only the last validated review for presentation. A later profile
    // generation cannot make that same chat request reusable.
    private var lastReviewedProposal: RecoveryReleaseProposal?
    public var hasReviewedProposal: Bool {
        guard let ticket = lastReviewedProposal, ticket.scope.profileID == currentScope?.profileID else { return false }
        return proposalContext?.matches(ticket) == true
    }
    private var proposalSelection = 0
    private var readSequence = 0
    private var visibleViews = Set<UUID>()
    // A late reply still needs settlement even when the selection has changed.
    // These counters affect presentation only, never the RPC or its approval.
    @ObservationIgnored private var releaseSelection = 0
    @ObservationIgnored private var launchSelection = 0
    private var currentScope: MaintenanceScope? {
        didSet {
            // A read may already start in a new generation. Only its final
            // scope determines whether that result is still current.
            if currentScope != oldValue { clearReleaseReadings() }
        }
    }
    private var hostResourcesPending = false
    private struct UnconfirmedRead {
        let kind: String
        let scope: MaintenanceScope
        let previousIDs: Set<String>
    }
    private var unconfirmedRead: UnconfirmedRead?
    private var configuredOnce = false
    public var blocksInteraction: Bool { isRequesting || isRefreshing || preview != nil || responseUnconfirmed || readAwaitingSettlement || hostResourcesPending || operation?.resourcesPending == true || readOperation?.resourcesPending == true }
    public var monitorPaused: Bool { !visibleViews.isEmpty || blocksInteraction }
    public var mayPrepare: Bool { runtime.isActive && !isRequesting && !isRefreshing && !responseUnconfirmed && !readAwaitingSettlement && !hostResourcesPending && operation?.resourcesPending != true && readOperation?.resourcesPending != true }
    public var maySubmit: Bool {
        guard mayPrepare, let preview, preview.expiresAt > Date(), preview.scope == currentScope,
              !preview.protectsRunningBundle else { return false }
        return matchesProposalContext(preview)
    }
    public var canDecide: Bool {
        guard runtime.isActive, !isRequesting, !responseUnconfirmed, !readAwaitingSettlement, let review = effectReview, let operation, let approval, currentScope == review.scope else { return false }
        return matchesProposalContext(review) && review.matches(approval, operation: operation)
    }
    public var cleanupOperation: MaintenanceOperation? {
        [readOperation, operation].compactMap { $0 }.first { $0.cleanupOwnerPending && !$0.workerPending }
    }
    public init(runtime: ProfileRuntimeGuard, maxPolls: Int = 240, pause: @escaping @Sendable () async throws -> Void = { try await Task.sleep(for: .milliseconds(500)) }) {
        self.runtime = runtime; self.maxPolls = min(240, max(1, maxPolls)); self.pause = pause
    }
    public func configure(_ transport: LocalRPCClient) { configure(RecoveryExtensionClient(transport: transport, runtime: runtime)) }
    public func configure(_ client: RecoveryExtensionClient) {
        guard runtime.isActive, !configuredOnce || !blocksInteraction else { errorMessage = "La recuperación conserva una operación o respuesta pendiente; no se cambiará su conexión."; return }
        epoch += 1; readSequence += 1; polling?.cancel(); self.client = client
        retainedReleases = nil; proposal = nil; proposalNotice = nil; proposalContext = nil
        lastReviewedProposal = nil
        configuredOnce = true
        preview = nil; effectReview = nil; operation = nil; readOperation = nil; approval = nil; launchPlan = nil; installationNotice = nil; errorMessage = nil
        currentScope = nil; unconfirmedRead = nil; hostResourcesPending = false; responseUnconfirmed = false; readAwaitingSettlement = false; isRequesting = false; isRefreshing = false; pollingPaused = false
    }
    public func discardLaunchPlan() {
        launchSelection += 1
        launchPlan = nil
    }
    private func clearReleaseReadings() {
        installationNotice = nil
        retainedReleases = nil
        launchPlan = nil
    }
    public func discardReleaseReadings() {
        releaseSelection += 1
        clearReleaseReadings()
    }
    public func close() async {
        epoch += 1; polling?.cancel(); preview = nil; approval = nil
        discardReleaseReadings()
        proposal = nil; proposalNotice = nil; proposalContext = nil
        lastReviewedProposal = nil
        let old = client; client = nil; await old?.close()
    }
    public func setVisible(_ id: UUID, visible: Bool) {
        if visible { visibleViews.insert(id) }
        else if visibleViews.remove(id) != nil, visibleViews.isEmpty {
            proposalSelection += 1
            discardReleaseReadings()
        }
        discardHiddenPreview()
    }
    public func discardPreview() { guard mayPrepare else { return }; preview = nil }
    private func discardHiddenPreview() {
        if visibleViews.isEmpty && !isRequesting {
            preview = nil; retainedReleases = nil; proposal = nil; proposalNotice = nil
        }
    }
    private func check(_ version: Int) throws { try runtime.check(); try Task.checkCancellation(); guard epoch == version else { throw CancellationError() } }

    private func runRead(kind: String, _ request: (RecoveryExtensionClient) async throws -> MaintenanceOperation) async throws -> MaintenanceOperation {
        guard let client else { throw RPCFailure.configuration }
        let version = epoch
        try await waitForSupervisionIdle?(); try check(version)
        let before = try await client.status(); try check(version)
        guard !before.closing, !before.operations.contains(where: { $0.resourcesPending }) else { throw RPCFailure.configuration }
        if currentScope != before.scope { proposal = nil; proposalNotice = nil }
        currentScope = before.scope; readOperation = nil; readAwaitingSettlement = true
        unconfirmedRead = UnconfirmedRead(kind: kind, scope: before.scope, previousIDs: Set(before.operations.map(\.id)))
        var row: MaintenanceOperation
        do { row = try await request(client) }
        catch { if !MaintenanceResponsePolicy.submissionMayBeUnconfirmed(error) { readAwaitingSettlement = false; unconfirmedRead = nil }; throw error }
        try check(version)
        guard row.kind == kind, row.scope.profileID == before.scope.profileID else { throw RPCFailure.invalidResponse }
        readOperation = row; unconfirmedRead = nil
        for _ in 0..<maxPolls {
            if !row.resourcesPending || row.cleanupOwnerPending && !row.workerPending { break }
            try await pause(); try check(version)
            let next = try await client.operation(row.id); try check(version)
            guard next.follows(row) else { throw RPCFailure.invalidResponse }; row = next; readOperation = row
        }
        readAwaitingSettlement = row.resourcesPending
        guard !row.resourcesPending else { throw RPCFailure.unavailable }
        readOperation = nil
        guard row.success else { throw RPCFailure.remote(-32040, row.errorCode ?? "recovery_review_failed") }
        let latest = try await client.status(); try check(version)
        guard latest.scope.profileID == before.scope.profileID else {
            discardReleaseReadings()
            throw RPCFailure.invalidResponse
        }
        if currentScope != latest.scope { proposal = nil; proposalNotice = nil }
        currentScope = latest.scope
        hostResourcesPending = latest.operations.contains { $0.resourcesPending }
        if latest.operations.contains(where: { $0.workerPending }) { beginPolling() }
        return row
    }
    private func prepare(kind: String, _ request: (RecoveryExtensionClient) async throws -> MaintenanceOperation, validate: (RecoveryExtensionReview) throws -> Void) async {
        guard mayPrepare else { return }; let version = epoch; isRequesting = true; readSequence += 1; preview = nil
        if kind.hasPrefix("release.") { discardReleaseReadings() }
        else { retainedReleases = nil }
        defer { if epoch == version { isRequesting = false; discardHiddenPreview() } }
        do {
            let row = try await runRead(kind: kind, request); try check(version)
            try MaintenanceValidation.keys(row.result, ["review"])
            let review = try RecoveryExtensionReview(row.result["review"])
            guard review.scope == currentScope else { throw RPCFailure.invalidResponse }; try validate(review)
            preview = review; errorMessage = nil
        } catch { if epoch == version { errorMessage = RecoveryExtensionPresentation.error(error) } }
    }
    public func prepareWorkspaceBackup(entries: [RecoveryWorkspaceEntry], parent: String, name: String) async {
        await prepare(kind: "workspace.backup.review", { try await $0.workspaceBackup(entries: entries, parent: parent, name: name) }) { review in
            guard let detail = review.workspace, detail.isBackup, detail.destinationParent == parent, detail.destinationName == name, detail.selection == entries else { throw RPCFailure.invalidResponse }
        }
    }
    public func prepareWorkspaceRestore(archive: String, hash: String, parent: String, name: String) async {
        await prepare(kind: "workspace.restore.review", { try await $0.workspaceRestore(archive: archive, expectedHash: hash.isEmpty ? nil : hash, parent: parent, name: name) }) { review in
            guard let detail = review.workspace, !detail.isBackup, detail.sourcePath == archive, detail.destinationParent == parent, detail.destinationName == name, hash.isEmpty || detail.summary.manifestSHA == hash else { throw RPCFailure.invalidResponse }
        }
    }
    public func prepareRepair(role: String, kind: String, parent: String, name: String) async {
        await prepare(kind: "doctor.repair.review", { try await $0.repair(role: role, kind: kind, parent: parent, name: name) }) { review in
            guard let detail = review.repair, detail.role == role, detail.repairKind == kind, detail.destinationParent == parent, detail.destinationName == name else { throw RPCFailure.invalidResponse }
        }
    }
    // The selected chat supplies only the correlation from its verified action
    // receipt. Paths and the backup always come from the recovery panel.
    public func setProposalContext(sessionID: String?, runID: String?, requestID: String?, action: String?) {
        let next: ProposalContext?
        if let sessionID, let runID, let requestID, let action,
           ManagementValidation.identifier(sessionID), ManagementValidation.identifier(runID),
           ManagementValidation.identifier(requestID), ["update_local", "rollback_local"].contains(action) {
            next = ProposalContext(sessionID: sessionID, runID: runID, requestID: requestID, action: action)
        } else { next = nil }
        guard next != proposalContext else { return }
        proposalSelection += 1
        proposalContext = next
        proposal = nil
        proposalNotice = nil
        if preview?.release?.proposal != nil { preview = nil }
        // A submitted operation still needs supervision, even from another
        // tab. Its approval is usable only in its exact original context.
    }
    private func matchesProposalContext(_ review: RecoveryExtensionReview) -> Bool {
        guard let ticket = review.release?.proposal else { return true }
        return proposalContext?.matches(ticket) == true
    }
    public func loadProposal() async {
        guard !hasReviewedProposal else { return }
        await consultOrDismiss(nil)
    }
    public func dismissProposal(_ ticket: RecoveryReleaseProposal) async {
        guard proposal == ticket, currentScope == ticket.scope else { return }
        await consultOrDismiss(ticket)
    }
    private func consultOrDismiss(_ dismissing: RecoveryReleaseProposal?) async {
        guard mayPrepare, let client, let context = proposalContext, preview == nil,
              !visibleViews.isEmpty else { return }
        let version = epoch, selection = proposalSelection
        isRequesting = true; readSequence += 1
        proposal = nil; proposalNotice = nil; errorMessage = nil
        defer { if epoch == version { isRequesting = false; discardHiddenPreview() } }
        func current() throws {
            try check(version)
            guard selection == proposalSelection, !visibleViews.isEmpty else { throw CancellationError() }
        }
        do {
            try await waitForSupervisionIdle?(); try current()
            let snapshot = try await client.status(); try current()
            guard !snapshot.closing, !snapshot.operations.contains(where: { $0.resourcesPending })
            else { throw RPCFailure.configuration }
            currentScope = snapshot.scope
            if let dismissing {
                guard snapshot.scope == dismissing.scope, context.matches(dismissing)
                else { throw RPCFailure.remote(-32042, "release_proposal_stale") }
                try await client.dismissReleaseProposal(dismissing); try current()
                proposalNotice = "Propuesta descartada. La instalación sigue igual."
            } else {
                let result = try await client.releaseProposal(sessionID: context.sessionID,
                    runID: context.runID, scope: snapshot.scope)
                try current()
                if let result {
                    guard context.matches(result) else { throw RPCFailure.invalidResponse }
                    proposal = result
                } else {
                    proposalNotice = "Este turno no tiene una propuesta pendiente."
                }
            }
        } catch {
            if selection == proposalSelection, version == epoch {
                errorMessage = RecoveryExtensionPresentation.error(error)
            }
        }
    }
    public func prepareProposal(_ ticket: RecoveryReleaseProposal, artifact: String?, installation: String,
                                verification: MaintenanceVerification) async {
        guard mayPrepare, proposal == ticket, preview == nil, currentScope == ticket.scope,
              proposalContext?.matches(ticket) == true, !visibleViews.isEmpty,
              ticket.isRollback == (artifact == nil) else { return }
        let selection = proposalSelection
        // Never replay a review automatically after an uncertain response.
        proposal = nil; proposalNotice = nil
        await prepare(kind: ticket.reviewKind, { client in
            guard selection == self.proposalSelection, !self.visibleViews.isEmpty,
                  self.currentScope == ticket.scope else {
                throw RPCFailure.remote(-32042, "release_proposal_stale")
            }
            return try await client.reviewReleaseProposal(ticket, artifact: artifact,
                installation: installation, verificationID: verification.id)
        }) { review in
            guard selection == self.proposalSelection, !self.visibleViews.isEmpty
            else { throw RPCFailure.configuration }
            try ticket.validate(review, artifact: artifact, installation: installation, verification: verification)
            self.lastReviewedProposal = ticket
        }
    }
    public func prepareRelease(artifact: String, installation: String, verificationID: String) async {
        await prepare(kind: "release.review", { try await $0.release(artifact: artifact, installation: installation, verificationID: verificationID) }) { review in
            guard review.kind == "release.update.apply", let release = review.release, release.proposal == nil,
                  release.artifactPath.utf8.elementsEqual(artifact.utf8), release.installRoot.utf8.elementsEqual(installation.utf8)
            else { throw RPCFailure.invalidResponse }
        }
    }
    public func prepareRollback(installation: String, verificationID: String) async {
        await prepare(kind: "release.rollback.review", { try await $0.rollback(installation: installation, verificationID: verificationID) }) { review in
            guard review.kind == "release.rollback.apply", let release = review.release, release.proposal == nil,
                  release.installRoot.utf8.elementsEqual(installation.utf8) else { throw RPCFailure.invalidResponse }
        }
    }
    private func readInstallation(
        kind: String, request: (RecoveryExtensionClient) async throws -> MaintenanceOperation,
        publish: (MaintenanceOperation) throws -> Void
    ) async {
        guard mayPrepare else { return }
        discardReleaseReadings()
        let version = epoch, selection = releaseSelection, plan = launchSelection
        func stillSelected() -> Bool {
            epoch == version && selection == releaseSelection
                && (kind != "release.resolve_launch" || plan == launchSelection)
        }
        isRequesting = true; readSequence += 1; errorMessage = nil
        defer { if epoch == version { isRequesting = false; discardHiddenPreview() } }
        do {
            let row = try await runRead(kind: kind, request)
            try check(version)
            guard stillSelected(), row.scope == currentScope else { return }
            try publish(row)
        } catch {
            if stillSelected() { errorMessage = RecoveryExtensionPresentation.error(error) }
        }
    }
    public func loadRetained(installation: String) async {
        guard preview == nil else { return }
        await readInstallation(kind: "release.retained", request: { try await $0.retained(installation: installation) }) { row in
            let inventory = try RecoveryRetainedReleases(row.result)
            guard inventory.installRoot.utf8.elementsEqual(installation.utf8) else { throw RPCFailure.invalidResponse }
            retainedReleases = inventory
        }
    }
    public func prepareRetirement(_ candidate: RecoveryRetainedReleases.Candidate,
                                  installation: String, verificationID: String) async {
        guard mayPrepare, preview == nil, let inventory = retainedReleases,
              inventory.installRoot.utf8.elementsEqual(installation.utf8), inventory.canRetire(candidate) else { return }
        await prepare(kind: "release.retire.review", {
            try await $0.retire(candidate, from: inventory, verificationID: verificationID)
        }) { review in
            try inventory.validate(review, selecting: candidate)
        }
    }
    public func inspectRelease(installation: String) async {
        await readInstallation(kind: "release.inspect", request: { try await $0.inspect(installation: installation) }) { row in
            installationNotice = try RecoveryInstallationSummary(row.result).notice
        }
    }
    public func resolveLaunch(installation: String, verificationID: String, expectedCurrent: String) async {
        await readInstallation(kind: "release.resolve_launch", request: {
            try await $0.launchPlan(installation: installation, verificationID: verificationID,
                                    expectedCurrent: expectedCurrent.isEmpty ? nil : expectedCurrent)
        }) { row in
            let plan = try RecoveryLaunchPlan(row.result)
            guard plan.installRoot.utf8.elementsEqual(installation.utf8), plan.scope == row.scope,
                  expectedCurrent.isEmpty || expectedCurrent == plan.currentSHA else { throw RPCFailure.invalidResponse }
            launchPlan = plan
        }
    }
    public func submit() async {
        guard let client, let review = preview, maySubmit else { return }; let version = epoch
        if review.release != nil { discardReleaseReadings() }
        isRequesting = true; readSequence += 1; effectReview = review; preview = nil; operation = nil; approval = nil
        defer { if epoch == version { isRequesting = false; discardHiddenPreview() } }
        do { let row = try await client.submit(review); try check(version); operation = row; errorMessage = nil; beginPolling() }
        catch { if epoch == version { responseUnconfirmed = MaintenanceResponsePolicy.submissionMayBeUnconfirmed(error); errorMessage = responseUnconfirmed ? "No se confirmó la solicitud. No se reenviará; consulta su estado exacto." : RecoveryExtensionPresentation.error(error) } }
    }
    private var awaitingLocalSettlement: Bool {
        responseUnconfirmed || readAwaitingSettlement || operation?.resourcesPending == true
            || readOperation?.resourcesPending == true
    }
    public func refresh() async {
        let version = epoch
        let workerActive = await refreshStatus()
        guard version == epoch, !Task.isCancelled, !awaitingLocalSettlement else { return }
        if workerActive { beginPolling() }
        else if !hostResourcesPending && errorMessage == nil { pollingPaused = false }
    }
    // A concurrent host read can outlive our own effect. Follow its worker
    // without adopting its operation, result or approval.
    private func refreshStatus() async -> Bool {
        guard let client, !isRequesting, !isRefreshing else { return false }
        let version = epoch, sequence = readSequence; isRefreshing = true
        defer { if epoch == version { isRefreshing = false } }
        func current() throws { try check(version); guard sequence == readSequence, !isRequesting else { throw CancellationError() } }
        do {
            let snapshot = try await client.status(); try current()
            let pending = try await client.pending(); try current()
            guard snapshot.scope == pending.scope else {
                discardReleaseReadings()
                throw RPCFailure.invalidResponse
            }
            if currentScope != snapshot.scope { proposal = nil; proposalNotice = nil }
            currentScope = snapshot.scope; hostResourcesPending = snapshot.operations.contains { $0.resourcesPending }
            if let expected = unconfirmedRead, readOperation == nil {
                let candidates = snapshot.operations.filter {
                    !expected.previousIDs.contains($0.id) && $0.kind == expected.kind && $0.scope.profileID == expected.scope.profileID && $0.scope.generation >= expected.scope.generation
                }
                guard candidates.count <= 1 else { throw RPCFailure.invalidResponse }
                if let row = candidates.first {
                    // Adopt custody only, never its review/result or permission.
                    readOperation = row.resourcesPending ? row : nil; readAwaitingSettlement = row.resourcesPending; unconfirmedRead = nil
                } else if !hostResourcesPending { readAwaitingSettlement = false; unconfirmedRead = nil }
            }
            if let old = readOperation {
                if let row = snapshot.operations.first(where: { $0.id == old.id }) {
                    guard row.follows(old) else { throw RPCFailure.invalidResponse }
                    readOperation = row.resourcesPending ? row : nil; readAwaitingSettlement = row.resourcesPending
                } else if old.resourcesPending { readAwaitingSettlement = true }
            } else if readAwaitingSettlement && !hostResourcesPending { readAwaitingSettlement = false }
            var ticket: MaintenanceApproval?
            if let review = effectReview {
                let matches = snapshot.operations.filter { review.matches($0) }
                guard matches.count <= 1 else { throw RPCFailure.invalidResponse }
                if let row = matches.first {
                    if let old = operation { guard row.follows(old) else { throw RPCFailure.invalidResponse } }
                    try review.validateResult(row)
                    operation = row; responseUnconfirmed = false
                } else if operation?.resourcesPending == true { responseUnconfirmed = true }
                if let operation, snapshot.scope == review.scope {
                    let tickets = pending.approvals.filter { review.matches($0, operation: operation) }
                    guard tickets.count <= 1 else { throw RPCFailure.invalidResponse }; ticket = tickets.first
                }
            }
            if let preview, preview.scope != snapshot.scope { self.preview = nil }
            if !OwnerDecisionTicketPolicy.same(approval, ticket) { approval = ticket }
            errorMessage = operation?.errorCode.map(RecoveryExtensionPresentation.code)
            return snapshot.operations.contains { $0.workerPending }
        } catch {
            if version == epoch, sequence == readSequence, !isRequesting, !Task.isCancelled {
                if approval != nil || operation?.settled == false { responseUnconfirmed = true }
                approval = nil
                errorMessage = RecoveryExtensionPresentation.error(error)
            }
            return false
        }
    }
    public func decide(allow: Bool, ticket: MaintenanceApproval) async {
        guard let client, let review = effectReview, let operation, canDecide, approval?.params == ticket.params, approval?.reviewMetadata == ticket.reviewMetadata, review.matches(ticket, operation: operation) else { return }
        guard !allow || !review.protectsRunningBundle else { return }
        let version = epoch; isRequesting = true; readSequence += 1; approval = nil
        defer { if epoch == version { isRequesting = false } }
        do { let accepted = try await client.decide(ticket, review: review, operation: operation, allow: allow); try check(version); errorMessage = accepted ? nil : "La decisión caducó o cambió. No se concedió otra autorización."; beginPolling() }
        catch { if epoch == version { errorMessage = RecoveryExtensionPresentation.error(error) } }
    }
    public func cancel() async {
        guard let client, !isRequesting, let captured = readOperation?.resourcesPending == true ? readOperation : operation, !captured.settled else { return }
        let version = epoch; isRequesting = true; readSequence += 1; approval = nil
        defer { if epoch == version { isRequesting = false } }
        do {
            let row = try await client.cancel(captured); try check(version)
            if captured.id == readOperation?.id { readOperation = row }
            else { try effectReview?.validateResult(row); operation = row }
            errorMessage = nil; beginPolling()
        }
        catch { if epoch == version { errorMessage = RecoveryExtensionPresentation.error(error) } }
    }
    public func cleanup() async {
        guard let client, !isRequesting, !isRefreshing, let captured = cleanupOperation else { return }; let version = epoch
        isRequesting = true; readSequence += 1
        defer { if epoch == version { isRequesting = false } }
        do {
            let row = try await client.cleanup(captured); try check(version)
            if captured.id == readOperation?.id { readOperation = row.resourcesPending ? row : nil; readAwaitingSettlement = row.resourcesPending }
            else { try effectReview?.validateResult(row); operation = row }
            hostResourcesPending = row.resourcesPending; errorMessage = nil; beginPolling()
        }
        catch { if epoch == version { errorMessage = RecoveryExtensionPresentation.error(error) } }
    }
    public func acknowledgeUnconfirmedLocally() {
        guard responseUnconfirmed, operation == nil, !isRequesting, !readAwaitingSettlement, !hostResourcesPending else { return }
        responseUnconfirmed = false; effectReview = nil; approval = nil; errorMessage = "Sólo se descartó la espera local. No acredita rollback ni permite repetir la solicitud anterior."
    }
    public func resumePolling() { beginPolling() }
    private func beginPolling() {
        polling?.cancel(); pollingPaused = false; let version = epoch
        polling = Task { [weak self] in
            guard let self else { return }
            for _ in 0..<self.maxPolls {
                guard !Task.isCancelled, self.epoch == version else { return }
                // An in-flight request is not evidence that the host is idle.
                if self.isRequesting || self.isRefreshing {
                    do { try await self.pause() } catch { return }
                    continue
                }
                let workerActive = await self.refreshStatus()
                guard !Task.isCancelled, self.epoch == version else { return }
                if self.cleanupOperation != nil || (!workerActive && !self.awaitingLocalSettlement) { return }
                if self.errorMessage != nil && !workerActive { self.pollingPaused = true; return }
                do { try await self.pause() } catch { return }
            }
            self.pollingPaused = true
        }
    }
}
