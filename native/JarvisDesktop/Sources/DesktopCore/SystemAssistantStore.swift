import Foundation
import Observation

@MainActor @Observable
public final class SystemAssistantStore {
    public private(set) var status: SystemAssistantStatus?
    public private(set) var review: SystemWorkspaceReview?
    public private(set) var result: SystemWorkspaceResult?
    public private(set) var errorMessage: String?
    public private(set) var isRequesting = false
    public private(set) var decisionSent = false
    public private(set) var context = UUID()
    @ObservationIgnored private var client: MaintenanceClient?
    @ObservationIgnored private let pause: @Sendable () async throws -> Void
    @ObservationIgnored private let maxPolls: Int
    private var visibleViews = Set<UUID>()

    public init(maxPolls: Int = 60, pause: @escaping @Sendable () async throws -> Void = {
        try await Task.sleep(for: .milliseconds(500))
    }) {
        self.maxPolls = min(60, max(1, maxPolls)); self.pause = pause
    }

    public var awaitingResult: Bool { decisionSent && result?.state.settled != true }
    public var blocksInteraction: Bool { isRequesting || awaitingResult || (hasLiveReview && !visibleViews.isEmpty) }
    private var hasLiveReview: Bool { !decisionSent && review.map { $0.expiresAt > .now } == true }

    func configure(_ client: MaintenanceClient?) {
        context = UUID(); self.client = client
        status = nil; review = nil; result = nil; errorMessage = nil
        isRequesting = false; decisionSent = false
    }

    func setVisible(_ id: UUID, visible: Bool) {
        if visible { visibleViews.insert(id) } else { visibleViews.remove(id) }
    }

    public func discardReview() {
        guard !isRequesting, !decisionSent, !hasLiveReview else { return }
        review = nil; errorMessage = nil
    }

    public func refreshStatus() async {
        guard let client, !isRequesting else { return }
        let version = context
        isRequesting = true
        defer { finish(version) }
        do {
            let current = try await client.systemAssistantStatus()
            try check(version)
            status = current
            if !awaitingResult { errorMessage = nil }
        } catch { report(error, version: version) }
    }

    public func prepareWorkspace(selection: URL) async {
        guard client != nil, !blocksInteraction, !visibleViews.isEmpty else { return }
        // Foundation can spell a physical path through an alias such as /tmp.
        // The service reviews the canonical path with descriptor-based checks.
        guard selection.isFileURL,
              let path = try? ManagementValidation.physicalPath(selection.path) else {
            errorMessage = "No se pudo acceder a la carpeta seleccionada. Elígela de nuevo."
            return
        }
        await prepareWorkspace(path: path)
    }

    func prepareWorkspace(path: String) async {
        guard let client, !blocksInteraction, !hasLiveReview, !visibleViews.isEmpty else { return }
        let version = context
        isRequesting = true; decisionSent = false; review = nil; result = nil; errorMessage = nil
        defer { finish(version) }
        do {
            let current = try await client.systemAssistantStatus()
            try check(version)
            status = current
            guard !current.maintenanceBlocked else {
                errorMessage = "El perfil está ocupado. Termina la operación pendiente y vuelve a revisar la carpeta."
                return
            }
            let proposed = try await client.reviewSystemWorkspace(path: path)
            try check(version)
            guard proposed.scope == current.scope, proposed.expiresAt > .now else {
                throw RPCFailure.invalidResponse
            }
            review = proposed
        } catch { report(error, version: version) }
    }

    public func canDecide(_ captured: SystemWorkspaceReview, at now: Date = .now) -> Bool {
        captured == review && captured.scope == status?.scope && captured.expiresAt > now
            && !isRequesting && !decisionSent && !visibleViews.isEmpty
    }

    public func decide(_ captured: SystemWorkspaceReview, allow: Bool) async {
        guard let client, canDecide(captured) else { return }
        let version = context
        decisionSent = true; isRequesting = true; errorMessage = nil
        defer { finish(version) }
        do {
            _ = try await client.decideSystemWorkspace(captured, allow: allow)
            try check(version)
        } catch {
            guard version == context, !Task.isCancelled else { return }
            errorMessage = "La decisión no se confirmó. Consulta el resultado de esta revisión."
        }
        do { try await follow(captured, client: client, version: version, polls: maxPolls) }
        catch { reportResultError(version) }
    }

    public func refreshResult() async {
        guard let client, let review, awaitingResult, !isRequesting else { return }
        let version = context
        isRequesting = true
        defer { finish(version) }
        do { try await follow(review, client: client, version: version, polls: 1) }
        catch { reportResultError(version) }
    }

    private func follow(_ captured: SystemWorkspaceReview, client: MaintenanceClient,
                        version: UUID, polls: Int) async throws {
        for index in 0..<polls {
            try check(version)
            let current = try await client.systemWorkspaceResult(captured)
            try check(version)
            guard result?.state != .applying || current.state != .pending else {
                throw RPCFailure.invalidResponse
            }
            result = current; errorMessage = nil
            if current.state.settled {
                if let snapshot = try? await client.systemAssistantStatus(),
                   version == context, !Task.isCancelled, snapshot.scope.profileID == captured.scope.profileID {
                    status = snapshot
                }
                return
            }
            if index + 1 < polls { try await pause() }
        }
    }

    private func check(_ version: UUID) throws {
        try Task.checkCancellation()
        guard version == context else { throw CancellationError() }
    }

    private func finish(_ version: UUID) {
        guard version == context else { return }
        isRequesting = false
    }

    private func report(_ error: Error, version: UUID) {
        guard version == context, !Task.isCancelled else { return }
        switch error {
        case RPCFailure.remote(-32046, "setup_workspace_review_in_progress"):
            errorMessage = "Hay una revisión pendiente. Espera a que caduque antes de elegir otra carpeta."
        case RPCFailure.remote(-32046, "setup_workspace_already_selected"):
            errorMessage = "Esa carpeta ya es la predeterminada."
        case RPCFailure.remote(-32046, "setup_workspace_outcome_unknown"):
            errorMessage = "Una revisión anterior quedó sin confirmar. Reinicia Jarvis y comprueba la carpeta predeterminada."
        default:
            errorMessage = MaintenancePresentation.error(error)
        }
    }

    private func reportResultError(_ version: UUID) {
        guard version == context, !Task.isCancelled else { return }
        errorMessage = "El resultado de esta revisión sigue sin confirmar. La decisión no se enviará otra vez."
    }
}
