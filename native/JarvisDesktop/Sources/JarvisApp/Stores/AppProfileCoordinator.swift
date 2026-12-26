import DesktopCore
import Foundation
import Observation

@MainActor
final class ProfileSession {
    let store: ChatStore
    var runtimeID: UUID { store.runtime.id }
    init(options: LaunchOptions? = nil, target: ProfileOpenTarget? = nil, service: ServiceProcess? = nil) {
        store = ChatStore(options: options, target: target, service: service)
    }
}

struct ServiceRestartReview: Equatable {
    let source: ServiceRestartSource
    let request: ServiceRestartRequest

    init?(source: ServiceRestartSource, request: ServiceRestartRequest) {
        guard source.accepts(request) else { return nil }
        self.source = source
        self.request = request
    }

    func detail(dismissing: Bool) -> String {
        let effect = dismissing
            ? "Se descartará únicamente esta solicitud. El servicio seguirá en ejecución."
            : """
              Se cerrará el servicio local de este perfil. Jarvis iniciará otro en la misma carpeta solo si confirma el cierre del anterior.

              Se cerrarán las conexiones y se borrarán las credenciales en memoria. La sesión de Codex puede seguir guardada. Se conservarán los borradores de chats guardados y no se reenviarán mensajes.
              """
        return """
        \(effect)

        Chat · \(request.sessionID)
        Turno · \(request.runID)
        Servicio · PID \(request.predecessor.processIdentifier)
        Perfil · \(request.scope.profileID)
        Generación · \(request.scope.generation)
        Solicitud · \(request.requestID)
        """
    }
}

/// App-wide owner of the one active profile, including retained Settings scenes.
@MainActor @Observable
final class AppProfileCoordinator {
    private(set) var active = ProfileSession()
    private(set) var isOpening = false
    var notice: String?
    private(set) var restartNotice: String?
    private var restartReview: ServiceRestartReview?
    @ObservationIgnored private var pendingRestartDrafts: SessionDrafts?
    @ObservationIgnored private var terminating = false
    @ObservationIgnored private let gate = ProfileHandoffGate()
    @ObservationIgnored private let drafts = ProfileDraftArchive()
    func start() async { guard !terminating else { return }; await active.store.start() }
    func open(_ target: ProfileOpenTarget, from runtimeID: UUID) async {
        guard (try? active.store.runtime.check(expectedID: runtimeID)) != nil else { return }
        guard !terminating, !isOpening, active.store.mayHandoff else { notice = "Termina el trabajo o la decisión pendiente antes de cambiar de perfil."; return }
        let old = active
        restartNotice = nil; restartReview = nil
        isOpening = true; old.store.handoffPreparing = true
        defer { isOpening = false; old.store.handoffPreparing = false }
        do {
            let source = try await old.store.readLocalStatus()
            guard let options = old.store.launchOptions, let predecessor = old.store.serviceOwner,
                  active === old, target.identity != source.identity else { throw RPCFailure.configuration }
            try drafts.archive(old.store.durableDraftSnapshot, origin: source.identity)
            notice = "Cerrando el perfil actual antes de abrir el restaurado…"
            try await gate.open(target: target, source: options, origin: source.identity, predecessor: predecessor,
                retireAndStop: { await old.store.stopForHandoff() }, start: { [self] options in
                    guard !terminating else { throw CancellationError() }
                    let candidate = ProfileSession(options: options, target: target)
                    // Retain the new owner even if bootstrap fails or its wait is
                    // cancelled. Termination and supervision now target it.
                    active = candidate
                    notice = "Iniciando el perfil restaurado con conexiones nuevas…"
                    await candidate.store.start()
                    if let local = candidate.store.localProfileStatus, local.scope.profileID == source.scope.profileID {
                        _ = await candidate.store.shutdown()
                        notice = "Se rechazó el nuevo perfil porque su identidad de autoridad no era nueva."
                        return
                    }
                    guard let local = candidate.store.localProfileStatus, local.matches(target),
                          local.scope.profileID != source.scope.profileID, candidate.store.ready else {
                        notice = "El arranque del nuevo perfil no está confirmado. Jarvis conserva su supervisión; no se iniciará otro servicio."
                        return
                    }
                    notice = "Perfil restaurado abierto. La carpeta de trabajo es nueva y vacía; conecta tu cuenta sólo cuando lo elijas. Los borradores duraderos anteriores quedan aislados sólo en memoria durante esta sesión; aún no hay un selector para recuperarlos. Los chats y borradores temporales no se trasladan."
                })
        } catch {
            if active === old, error as? RPCFailure == .oversized {
                notice = "No se cambió de perfil: el archivo de borradores de esta sesión llegó a su límite de memoria. Conserva tus textos antes de cerrar la app."
                return
            }
            if active === old {
                notice = "No se abrió el perfil restaurado: el cierre anterior o la selección exacta no pudieron confirmarse. No se inició otro servicio."
            } else {
                notice = "No se confirmó la apertura. El nuevo servicio conserva su propietario y no se repetirá el inicio automáticamente."
            }
        }
    }
    func shutdown() async -> Bool { terminating = true; return await active.store.shutdown() }
    var shutdownWarning: String? { active.store.shutdownWarning }

    func currentRestart(for store: ChatStore) -> ServiceRestartReview? {
        guard !terminating, !isOpening, active.store === store, store.mayHandoff,
              let restartReview, store.restartSource == restartReview.source else { return nil }
        return restartReview
    }

    func consultRestart(from runtimeID: UUID) async {
        let old = active
        let store = old.store
        guard !terminating, !isOpening, old.runtimeID == runtimeID, store.mayHandoff,
              let initial = store.restartSource else { return }
        restartReview = nil
        restartNotice = "Consultando la solicitud del chat actual…"
        isOpening = true
        defer { store.handoffPreparing = false; isOpening = false }
        do {
            let local = try await store.reserveRestart(initial, consulting: true)
            guard !terminating, active === old, let source = store.restartSource else { throw CancellationError() }
            let request = try await store.serviceRestartClient.status(
                sessionID: source.sessionID, origin: local, predecessor: source.owner)
            guard !terminating, active === old, store.restartSource == source else { throw CancellationError() }
            guard let request else {
                restartNotice = "Este chat no tiene una solicitud de reinicio pendiente y vigente."
                return
            }
            guard let review = ServiceRestartReview(source: source, request: request) else {
                throw RPCFailure.invalidResponse
            }
            restartReview = review
            restartNotice = nil
        } catch {
            restartNotice = "No se pudo verificar la solicitud. Comprueba que el turno terminó y vuelve a consultar."
        }
    }

    func decideRestart(_ review: ServiceRestartReview, dismissing: Bool) async {
        let old = active
        let store = old.store
        guard currentRestart(for: store) == review, let options = store.launchOptions,
              OwnerManagementReview.confirm(
                  title: dismissing ? "¿Descartar la solicitud?" : "¿Reiniciar el servicio local de Jarvis?",
                  action: dismissing ? "Descartar solicitud" : "Reiniciar el servicio",
                  detail: review.detail(dismissing: dismissing),
                  isCurrent: { self.currentRestart(for: store) == review }
              ), !Task.isCancelled else { return }

        isOpening = true
        restartReview = nil
        restartNotice = "Verificando el servicio de este perfil…"
        defer { store.handoffPreparing = false; isOpening = false }
        var claiming = false
        do {
            let local = try await store.reserveRestart(review.source)
            guard !terminating, active === old, store.restartSource == review.source else { throw CancellationError() }
            if dismissing {
                try await store.serviceRestartClient.dismiss(review.request)
                restartNotice = "Solicitud descartada. El servicio no se ha reiniciado."
                return
            }
            claiming = true
            let ack = try await store.serviceRestartClient.claim(review.request)
            guard !terminating, active === old, store.restartSource == review.source else { throw CancellationError() }
            pendingRestartDrafts = store.durableDraftSnapshot
            restartNotice = "Cerrando el servicio local…"
            try await gate.restart(acknowledgment: ack, source: options, origin: local, service: store.restartService,
                retireAndStop: { [self] in
                    guard !terminating, active === old, store.restartSource == review.source else { return nil }
                    store.preventAutomaticRestart()
                    return await store.stopForHandoff()
                }, start: { [self] options, successor in
                    guard !terminating, active === old else { throw CancellationError() }
                    let candidate = ProfileSession(options: options, target: store.restartTarget, service: successor)
                    active = candidate
                    restartNotice = "Verificando el nuevo servicio en el mismo perfil…"
                    return try await candidate.store.startRestartSuccessor()
                })
            guard !terminating, active !== old, let snapshot = pendingRestartDrafts else { throw CancellationError() }
            try await active.store.finishServiceRestart(origin: review.source, snapshot: snapshot)
            pendingRestartDrafts = nil
            restartNotice = "Servicio reiniciado. Tus borradores siguen disponibles. Para continuar en la app, revisa la conexión con ChatGPT en General."
        } catch RPCFailure.remote(-32037, "profile_not_quiescent") where claiming && active === old {
            restartNotice = "El servicio aún tiene trabajo pendiente. Espera a que termine y vuelve a consultar."
        } catch RPCFailure.remote(-32041, _) where active === old && pendingRestartDrafts == nil {
            restartNotice = "La solicitud caducó o ya no coincide. Si quieres reiniciar, pide una nueva en el chat."
        } catch {
            if claiming {
                if active === old { pendingRestartDrafts = nil; store.preventAutomaticRestart() }
                else { active.store.markRestartUnconfirmed() }
                restartNotice = "No se pudo confirmar el reinicio. Jarvis no repetirá el arranque ni reenviará mensajes."
            } else {
                restartNotice = "No se pudo confirmar la decisión. Consulta de nuevo el estado de la solicitud."
            }
        }
    }
}
