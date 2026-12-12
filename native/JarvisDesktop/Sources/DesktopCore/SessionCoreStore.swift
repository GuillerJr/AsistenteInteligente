import Foundation
import Observation

@MainActor @Observable public final class SessionCoreStore {
    public private(set) var scope: SessionScope?
    public private(set) var snapshot: SessionContextSnapshot?
    public private(set) var result: SessionCoreOperation?
    public private(set) var operations: [SessionCoreOperation] = []
    public private(set) var hasMoreOperations = false
    public private(set) var isRequesting = false
    public private(set) var responseUnconfirmed = false
    public private(set) var errorMessage: String?
    public private(set) var pendingOperationID: String?
    public private(set) var pendingKind: String?
    public private(set) var summaryPlan: SessionSummaryPlan?
    public private(set) var activeSummary: SessionSummaryPlan?
    public private(set) var summaryResult: SessionSummaryResult?
    public private(set) var isSummarizing = false
    @ObservationIgnored private var client: SessionCoreClient?
    @ObservationIgnored private var version = 0
    @ObservationIgnored private var lastPreview: SessionCompactPreview?
    @ObservationIgnored private var planningID: String?
    @ObservationIgnored private var summaryTask: Task<SessionSummaryResult, Error>?
    @ObservationIgnored private var expiryTask: Task<Void, Never>?
    @ObservationIgnored private var reviewDeadline: ContinuousClock.Instant?
    private let planTimeout: Duration
    private let summaryTimeout: Duration
    private let reviewTimeout: Duration
    public var blocksInteraction: Bool { isRequesting || responseUnconfirmed }
    public convenience init() { self.init(summaryTimeout: .seconds(65), reviewTimeout: .seconds(300)) }
    init(summaryTimeout: Duration, reviewTimeout: Duration, planTimeout: Duration = .seconds(300)) {
        self.planTimeout = planTimeout
        self.summaryTimeout = summaryTimeout
        self.reviewTimeout = reviewTimeout
    }

    public func configure(_ transport: LocalRPCClient) { configure(SessionCoreClient(transport: transport)) }
    public func configure(_ client: SessionCoreClient) {
        abandonSummary()
        lastPreview = nil
        version += 1; self.client = client; scope = nil; snapshot = nil; result = nil
        operations = []; hasMoreOperations = false; isRequesting = false; responseUnconfirmed = false; errorMessage = nil
        pendingOperationID = nil; pendingKind = nil
    }
    public func setScope(_ scope: SessionScope?) {
        guard self.scope != scope, !blocksInteraction || isSummarizing || planningID != nil else { return }
        abandonSummary()
        lastPreview = nil
        version += 1; self.scope = scope; snapshot = nil; result = nil; operations = []; hasMoreOperations = false; errorMessage = nil
        pendingOperationID = nil; pendingKind = nil
    }
    public func close() async {
        let plan = clearSummary()
        let closing = client
        lastPreview = nil
        version += 1
        client = nil; isRequesting = false
        if let plan { try? await closing?.cancelSummary(plan) }
        await closing?.close()
    }
    public func refresh() async {
        guard let client, let scope, !isRequesting else { return }
        abandonSummary()
        lastPreview = nil
        let current = version; isRequesting = true
        defer { if current == version { isRequesting = false } }
        do {
            if responseUnconfirmed, let id = pendingOperationID, let kind = pendingKind {
                let observed = try await client.operation(scope, id: id, kind: kind)
                guard current == version, !Task.isCancelled else { return }
                if let observed { result = observed; responseUnconfirmed = false }
            }
            let observed = try await client.context(scope)
            guard current == version, !Task.isCancelled else { return }
            let page = try await client.operations(scope)
            guard current == version, !Task.isCancelled else { return }
            operations = page.operations; hasMoreOperations = page.hasMore
            snapshot = observed; errorMessage = responseUnconfirmed
                ? "No se encontró el recibo de esta operación. Se conserva sin confirmar; no se repetirá automáticamente."
                : nil
        } catch { if current == version { errorMessage = MaintenancePresentation.error(error) } }
    }
    public func loadMoreOperations() async {
        guard let client, let scope, !isRequesting, hasMoreOperations else { return }
        let current = version; isRequesting = true
        defer { if current == version { isRequesting = false } }
        do {
            let page = try await client.operations(scope, offset: operations.count)
            guard current == version, !Task.isCancelled else { return }
            guard Set((operations + page.operations).map(\.id)).count == operations.count + page.operations.count else { throw RPCFailure.invalidResponse }
            operations += page.operations; hasMoreOperations = page.hasMore
        } catch { if current == version { errorMessage = MaintenancePresentation.error(error) } }
    }
    public func inspect(_ operation: SessionCoreOperation) async {
        guard let client, let scope, !blocksInteraction, operations.contains(where: { $0.id == operation.id }) else { return }
        let current = version; isRequesting = true
        defer { if current == version { isRequesting = false } }
        do {
            let observed = try await client.operation(scope, id: operation.id, kind: operation.kind)
            guard current == version, !Task.isCancelled else { return }
            guard let observed else { throw RPCFailure.invalidResponse }; result = observed; errorMessage = nil
        } catch { if current == version { errorMessage = MaintenancePresentation.error(error) } }
    }
    public func previewCompact(decisions: [String], budget: Int = 12000,
                               keepRecent: Int = 12) async -> SessionCompactPreview? {
        guard let client, let scope, let snapshot, snapshot.revision > 0, !blocksInteraction else { return nil }
        abandonSummary()
        let id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        let current = version
        lastPreview = nil
        isRequesting = true
        defer { if current == version { isRequesting = false } }
        do {
            let choice = try await client.previewCompact(scope, revision: snapshot.revision, operationID: id,
                                                        budget: budget, keepRecent: keepRecent, decisions: decisions)
            guard current == version, !Task.isCancelled else { return nil }
            lastPreview = choice
            errorMessage = nil
            return choice
        } catch {
            if current == version { errorMessage = MaintenancePresentation.error(error) }
            return nil
        }
    }

    public func discardPreview() { lastPreview = nil }

    public func compact(decisions: [String], preview: SessionCompactPreview? = nil) async {
        await applyCompact(decisions: decisions, preview: preview, summary: nil)
    }

    public func compact(decisions: [String], summary: SessionSummaryResult) async {
        await applyCompact(decisions: decisions, preview: summary.preview, summary: summary)
    }

    private func applyCompact(decisions: [String], preview: SessionCompactPreview?, summary: SessionSummaryResult?) async {
        guard let client, let scope, let snapshot, snapshot.revision > 0, !blocksInteraction else { return }
        if let preview {
            let approved = summary == nil ? lastPreview : summaryResult?.preview
            guard preview == approved, preview.scope == scope, preview.revision == snapshot.revision,
                  preview.decisions.elementsEqual(decisions, by: { $0.utf8.elementsEqual($1.utf8) }) else {
                errorMessage = "La conversación o las decisiones cambiaron. Revisa la compactación otra vez."
                return
            }
        }
        if let summary {
            guard summary == summaryResult, let reviewDeadline, ContinuousClock.now < reviewDeadline else {
                errorMessage = "La síntesis ya no está disponible. Prepara otra revisión."
                return
            }
            // Consume the exact review before suspending. Never cancel a commit in flight.
            _ = clearSummary()
        }
        let id = preview?.operationID ?? UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        let current = begin(id: id, kind: "compact")
        defer { if current == version { isRequesting = false } }
        do {
            let observed = try await client.compact(scope, revision: snapshot.revision, operationID: id,
                                                    budget: preview?.budget ?? 12000, keepRecent: preview?.keepRecent ?? 12,
                                                    decisions: decisions, preview: preview, summary: summary)
            guard current == version else { return }
            self.snapshot = observed.context; result = observed; errorMessage = nil
        } catch { failed(error, version: current) }
    }
    public func rewind(until: Int, title: String) async {
        guard let client, let scope, let snapshot, !blocksInteraction else { return }
        let id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        let current = begin(id: id, kind: "rewind")
        defer { if current == version { isRequesting = false } }
        do {
            let observed = try await client.rewind(scope, revision: snapshot.revision, until: until, operationID: id, title: title)
            guard current == version else { return }
            result = observed; errorMessage = nil; self.snapshot = nil
        } catch { failed(error, version: current) }
    }
    public func fork(title: String) async {
        guard let client, let scope, let snapshot, !blocksInteraction else { return }
        let id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        let current = begin(id: id, kind: "fork")
        defer { if current == version { isRequesting = false } }
        do {
            let observed = try await client.fork(scope, revision: snapshot.revision, operationID: id, title: title)
            guard current == version else { return }
            result = observed; errorMessage = nil; self.snapshot = nil
        } catch { failed(error, version: current) }
    }
    /// This only retires a local uncertainty warning after an explicit choice.
    /// It neither sends another mutation nor claims the original acknowledgement.
    public func retainUnconfirmed() {
        guard !isRequesting, responseUnconfirmed else { return }
        responseUnconfirmed = false; snapshot = nil
        errorMessage = "Resultado conservado sin confirmar. La operación anterior no se reenviará."
    }
    private func begin(id: String, kind: String) -> Int {
        abandonSummary()
        lastPreview = nil
        isRequesting = true; result = nil; errorMessage = nil
        pendingOperationID = id; pendingKind = kind
        return version
    }
    private func failed(_ error: Error, version current: Int) {
        guard current == version else { return }
        snapshot = nil
        responseUnconfirmed = MaintenanceResponsePolicy.submissionMayBeUnconfirmed(error)
        errorMessage = MaintenancePresentation.error(error)
    }
}

extension SessionCoreStore {
    public func planSummary(decisions: [String], budget: Int = 12000,
                            keepRecent: Int = 12) async -> SessionSummaryPlan? {
        guard let client, let scope, let snapshot, snapshot.revision > 0, !blocksInteraction,
              !Task.isCancelled else { return nil }
        abandonSummary()
        lastPreview = nil
        let id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        planningID = id
        isRequesting = true
        errorMessage = nil
        defer {
            if planningID == id {
                planningID = nil
                isRequesting = false
            }
        }
        do {
            let plan = try await client.planSummary(scope, revision: snapshot.revision, operationID: id,
                                                    budget: budget, keepRecent: keepRecent, decisions: decisions)
            guard planningID == id, !Task.isCancelled else {
                Task { try? await client.cancelSummary(plan) }
                return nil
            }
            summaryPlan = plan
            let expires = ContinuousClock.now.advanced(by: planTimeout)
            reviewDeadline = expires
            expireSummary(plan, at: expires)
            return plan
        } catch {
            if planningID == id { errorMessage = MaintenancePresentation.error(error) }
            return nil
        }
    }

    public func startSummary(_ plan: SessionSummaryPlan) async -> SessionSummaryResult? {
        guard let client, !blocksInteraction, !Task.isCancelled, summaryPlan == plan,
              scope == plan.scope, snapshot?.revision == plan.revision else { return nil }
        guard let expires = reviewDeadline, ContinuousClock.now < expires else {
            abandonSummary()
            errorMessage = "La revisión del envío caducó. Prepara otra selección."
            return nil
        }
        expiryTask?.cancel()
        reviewDeadline = nil
        summaryPlan = nil
        activeSummary = plan
        isSummarizing = true
        isRequesting = true
        errorMessage = nil
        let deadline = ContinuousClock.now.advanced(by: summaryTimeout)
        let task = Task { try await client.waitForSummary(plan, until: deadline) }
        summaryTask = task
        expireSummary(plan, at: deadline)
        do {
            let proposal = try await withTaskCancellationHandler {
                try await task.value
            } onCancel: {
                task.cancel()
            }
            guard activeSummary == plan else { return nil }
            try Task.checkCancellation()
            guard ContinuousClock.now < deadline else { throw SessionSummaryFailure.expired }
            _ = clearSummary()
            summaryResult = proposal
            let expires = ContinuousClock.now.advanced(by: reviewTimeout)
            reviewDeadline = expires
            expireSummary(plan, at: expires)
            return proposal
        } catch {
            guard activeSummary == plan else { return nil }
            switch error {
            case SessionSummaryFailure.failed(let code):
                _ = clearSummary()
                errorMessage = SessionSummaryFailure.message(for: code)
            case SessionSummaryFailure.cancelled:
                _ = clearSummary()
                errorMessage = "Se canceló la síntesis. El contexto se conserva."
            case SessionSummaryFailure.expired:
                abandonSummary()
                errorMessage = "Venció el plazo de la síntesis. El contexto se conserva."
            default:
                abandonSummary()
                errorMessage = "No se pudo confirmar la síntesis. No se repetirá el envío."
            }
            return nil
        }
    }

    public func cancelSummary() async {
        guard let plan = clearSummary(), let client else { return }
        let current = version
        do {
            try await client.cancelSummary(plan)
        } catch {
            if version == current, !isRequesting, summaryPlan == nil, summaryResult == nil {
                errorMessage = "La propuesta se descartó aquí. No se pudo confirmar la cancelación en el servicio."
            }
        }
    }

    private func expireSummary(_ plan: SessionSummaryPlan, at deadline: ContinuousClock.Instant) {
        expiryTask = Task { [weak self] in
            do { try await Task.sleep(until: deadline, clock: .continuous) } catch { return }
            guard let self, !Task.isCancelled,
                  summaryPlan == plan || activeSummary == plan || summaryResult?.plan == plan else { return }
            let wasPlanned = summaryPlan != nil
            let wasRunning = isSummarizing
            abandonSummary()
            if wasPlanned { errorMessage = "La revisión del envío caducó. Prepara otra selección." }
            else if wasRunning { errorMessage = "Venció el plazo de la síntesis. El contexto se conserva." }
            else { errorMessage = "La propuesta de síntesis caducó. El contexto se conserva." }
        }
    }

    /// Invalidate synchronously before switching chats or transports. A late reply
    /// can never install a proposal, even on returning to the same session.
    private func clearSummary() -> SessionSummaryPlan? {
        let pending = activeSummary ?? summaryResult?.plan ?? summaryPlan
        if planningID != nil || isSummarizing { isRequesting = false }
        summaryTask?.cancel()
        expiryTask?.cancel()
        summaryTask = nil
        expiryTask = nil
        planningID = nil
        activeSummary = nil
        reviewDeadline = nil
        isSummarizing = false
        summaryPlan = nil
        summaryResult = nil
        return pending
    }

    private func abandonSummary() {
        guard let plan = clearSummary(), let client else { return }
        Task { try? await client.cancelSummary(plan) }
    }
}
