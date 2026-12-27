import Foundation
import Observation

/// The contact and its inbox only belong to the selected persistent conversation.
/// Nothing from this channel enters the conversation draft, agent or model.
@MainActor @Observable public final class ServiceExchangeStore {
    public private(set) var status: ServiceExchangeStatus?
    public private(set) var review: ServiceExchangeReview?
    public private(set) var notice: String?
    public private(set) var errorMessage: String?
    public private(set) var isChanging = false
    public private(set) var isLoading = false
    public private(set) var generation = 0
    public private(set) var lastSubmissionID: String?
    @ObservationIgnored private var request: MaintenanceClient.Request?
    @ObservationIgnored private var context: ProductInteractionBinding?
    @ObservationIgnored private var ownerID: String?

    func bind(_ snapshot: ProductCoordinationSnapshot?, request: MaintenanceClient.Request?) {
        let eligible = snapshot?.isOwner == true && snapshot?.binding.scope.temporary == false && request != nil
        let next = eligible ? snapshot?.context : nil
        let owner = eligible ? snapshot?.clientID : nil
        guard context != next || ownerID != owner else { return }
        generation += 1
        self.request = eligible ? request : nil
        context = next
        ownerID = owner
        isChanging = false
        isLoading = false
        status = nil
        review = nil
        lastSubmissionID = nil
        notice = nil
        errorMessage = nil
    }

    /// Read on explicit open. Periodic refresh only reads when the user has
    /// already opened the exchange and this panel remains on screen.
    public func refresh() async {
        guard let request, let context, !isChanging, !isLoading, review == nil, !Task.isCancelled else { return }
        let current = generation
        isLoading = true
        defer { if generation == current { isLoading = false } }
        do {
            let started = Date()
            let result = try await request("a2a.status", context.scope.params)
            guard current == generation, !Task.isCancelled else { return }
            status = try ServiceExchangeStatus(result, context: context, observedAt: started)
            errorMessage = nil
        } catch {
            guard current == generation, !Task.isCancelled else { return }
            status = nil
            errorMessage = "No se pudo consultar el intercambio. Comprueba el perfil y vuelve a actualizar."
        }
    }

    public func pollWhileVisible() async {
        let current = generation
        while current == generation, !Task.isCancelled {
            do { try await Task.sleep(for: .seconds(2)) } catch { return }
            guard current == generation else { return }
            if status?.peer != nil { await refresh() }
        }
    }

    public func prepare(_ action: ServiceExchangeAction, from observed: ServiceExchangeStatus) async {
        guard let request, let context, !isChanging, !isLoading, review == nil, !Task.isCancelled,
              let status, status.local == observed.local, status.peer == observed.peer,
              observed.runID == status.runID else { return }
        let current = generation
        isChanging = true
        errorMessage = nil
        notice = nil
        defer { if current == generation { isChanging = false } }
        do {
            let params = try context.scope.params.merging(action.parameters(for: status)) { existing, _ in existing }
            let started = Date()
            if case .reply(_, let id) = action {
                guard try status.replyDeadline(id, displayed: observed) > started else {
                    throw RPCFailure.configuration
                }
            }
            let value = try await request("a2a.review", params)
            guard current == generation, !Task.isCancelled else { return }
            review = try ServiceExchangeReview(value, action: action, status: status, started: started,
                                               displayed: observed)
        } catch {
            guard current == generation, !Task.isCancelled else { return }
            self.status = nil
            errorMessage = "No se pudo verificar la operación. Actualiza el intercambio y revisa el destino y el plazo."
        }
    }

    public func decide(_ proposed: ServiceExchangeReview, allow: Bool, now: Date = Date()) async {
        guard let request, let context, !isChanging, !isLoading, !Task.isCancelled,
              let review, review.id == proposed.id, review.digest == proposed.digest,
              review.local == status?.local, context.scope.sessionID == review.local.sessionID else { return }
        self.review = nil // consume before suspension, even on a lost receipt
        if now >= review.expires {
            notice = "La revisión caducó. Prepara otra si todavía quieres continuar."
            await refresh()
            return
        }
        var params = context.scope.params
        params["review_id"] = .string(review.id)
        params["review_digest"] = .string(review.digest)
        params["allow"] = .bool(allow)
        if allow { lastSubmissionID = review.id }
        let current = generation
        isChanging = true
        do {
            let value = try await request("a2a.decide", params)
            guard current == generation else { return }
            notice = try review.receipt(value, allow: allow)
        } catch {
            guard current == generation else { return }
            notice = allow && MaintenanceResponsePolicy.submissionMayBeUnconfirmed(error)
                ? "El resultado quedó sin confirmar. Comprueba el estado antes de continuar. Jarvis no repetirá el envío."
                : "No se pudo completar la operación. Comprueba el enlace y el plazo."
        }
        isChanging = false
        if allow { status = nil }
        await refresh()
    }
}
