import DesktopCore
import Foundation
import Observation

@MainActor @Observable
final class SecretVaultStore {
    typealias Confirmation = @MainActor (String, String, String, () -> Bool) -> Bool

    private(set) var status: SecretVaultStatus?
    private(set) var isBusy = false
    private(set) var errorMessage: String?
    private(set) var notice: String?

    private struct Connection {
        let id: UUID
        let client: SecretVaultClient
        let isCurrent: @MainActor () -> Bool
    }
    @ObservationIgnored private var connection: Connection?
    @ObservationIgnored private let confirm: Confirmation
    @ObservationIgnored private let now: @MainActor () -> Date

    init(confirm: @escaping Confirmation = { title, action, detail, current in
        OwnerManagementReview.confirm(title: title, action: action, detail: detail, isCurrent: current)
    }, now: @escaping @MainActor () -> Date = { Date() }) {
        self.confirm = confirm
        self.now = now
    }

    func connect(_ client: SecretVaultClient, isCurrent: @escaping @MainActor () -> Bool) -> UUID {
        disconnect()
        let id = UUID()
        connection = Connection(id: id, client: client, isCurrent: isCurrent)
        return id
    }

    func disconnect(_ id: UUID? = nil) {
        guard id == nil || connection?.id == id else { return }
        connection = nil
        status = nil
        isBusy = false
        errorMessage = nil
        notice = nil
    }

    func refresh(clearError: Bool = true) async {
        guard let connection = begin() else { return }
        defer { finish(connection) }
        do {
            let updated = try await connection.client.status()
            guard current(connection) else { return }
            status = updated
            if clearError { errorMessage = nil }
        } catch {
            guard current(connection) else { return }
            status = nil
            errorMessage = "No se pudo consultar el almacén de este perfil."
        }
    }

    func open(create: Bool, passphrase: String, canChange: @escaping @MainActor () -> Bool) async {
        let expected: SecretVaultStatus.State = create ? .unconfigured : .locked
        guard status?.state == expected, status?.cleanupPending == false,
              SecretVaultClient.acceptsPassphrase(passphrase),
              canChange(), let connection = begin() else { return }
        defer { finish(connection) }
        let reviewCurrent = { self.current(connection) && self.status?.state == expected && canChange() }
        if create {
            guard confirm("Crear almacén de secretos", "Crear este almacén",
                          "El almacén cifrado pertenecerá al perfil abierto. Necesitarás esta frase para volver a desbloquearlo tras reiniciar el servicio.",
                          reviewCurrent) else { return }
        }
        guard reviewCurrent() else { return }
        notice = nil
        do {
            let updated = try await connection.client.open(create: create, passphrase: passphrase)
            guard current(connection) else { return }
            status = updated
            notice = create ? "Almacén creado." : "Almacén desbloqueado."
            errorMessage = nil
        } catch {
            guard current(connection) else { return }
            errorMessage = create
                ? "No se pudo confirmar la creación. Actualiza el estado antes de intentarlo de nuevo."
                : "No se pudo desbloquear el almacén. Comprueba la frase y el perfil."
        }
    }

    func lock() async -> Bool {
        guard let snapshot = status, snapshot.state == .unlocked || snapshot.cleanupPending,
              let connection = begin() else { return false }
        defer { finish(connection) }
        let reviewCurrent = { self.current(connection) && self.status == snapshot }
        guard confirm("Bloquear almacén de secretos", "Bloquear el almacén",
                      "Se retirarán las conexiones de Jarvis que usan estas referencias. Podrás desbloquear el almacén con tu frase.",
                      reviewCurrent), reviewCurrent() else { return false }
        notice = nil
        do {
            let updated = try await connection.client.lock()
            guard current(connection) else { return false }
            status = updated
            if updated.cleanupPending { notice = "Queda un cierre por completar." }
            else { notice = updated.state == .locked ? "Almacén bloqueado." : "Cierre completado." }
            errorMessage = nil
            return true
        } catch {
            guard current(connection) else { return false }
            status = nil
            errorMessage = "No se pudo confirmar el bloqueo. Actualiza el estado del almacén."
            return false
        }
    }

    func change(_ action: SecretVaultAction, value: String? = nil,
                canChange: @escaping @MainActor () -> Bool) async -> Bool {
        guard let snapshot = status, permits(action, snapshot),
              action.requiresValue
                ? value.map({ action.target.destination.accepts($0) && !action.target.label.contains($0) }) == true
                : value == nil,
              canChange(), let connection = begin() else { return false }
        defer { finish(connection) }
        var decided = false
        notice = nil
        do {
            let review = try await connection.client.review(action, revision: snapshot.revision)
            let reviewCurrent = {
                self.current(connection) && canChange() && self.status == snapshot && review.expiresAt > self.now()
            }
            guard reviewCurrent() else { return false }
            let presentation = presentation(for: action)
            let allow = confirm(presentation.title, presentation.button, presentation.detail, reviewCurrent)
            guard reviewCurrent() else { return false }
            decided = true
            let outcome = try await connection.client.decide(review, allow: allow, value: allow ? value : nil)
            guard current(connection) else { return false }
            errorMessage = nil
            switch outcome {
            case .denied:
                return false
            case .updated(let updated):
                status = updated
                notice = updated.cleanupPending
                    ? "\(presentation.notice) Queda un cierre por completar."
                    : presentation.notice
            case .connected(let updated, let adapter):
                status = updated
                notice = adapter == .github ? "GitHub conectado para este repositorio."
                    : "Bot conectado. Gestiona su enlace y activación en Telegram."
            case .configured(let updated):
                status = updated
                notice = "Referencia seleccionada para búsquedas con Tavily. Cada consulta requiere aprobación."
            }
            return true
        } catch {
            guard current(connection) else { return false }
            if decided { status = nil }
            errorMessage = decided
                ? "El resultado quedó sin confirmar. Actualiza el estado antes de repetir la operación."
                : "La revisión ya no está disponible. Actualiza las referencias y vuelve a prepararla."
            return false
        }
    }

    private func presentation(for action: SecretVaultAction) -> (title: String, button: String, detail: String, notice: String) {
        let target = action.target
        let destination = "\(target.label)\n\(target.destination.adapter.title)\n\(target.destination.address)"
        switch action {
        case .put:
            return ("Guardar credencial", "Guardar esta referencia",
                    "\(destination)\n\nEl valor se guardará cifrado en este perfil.", "Referencia guardada.")
        case .rotate:
            return ("Rotar credencial", "Guardar el valor nuevo",
                    "\(destination)\n\nSe reemplazará el valor y se retirará la conexión anterior de esta referencia.",
                    "Credencial rotada.")
        case .revoke:
            return ("Revocar referencia", "Revocar esta referencia",
                    "\(destination)\n\nSe retirarán el valor guardado y su conexión en Jarvis.", "Referencia revocada.")
        case .use:
            if target.destination.adapter == .tavily {
                return ("Elegir clave para búsquedas", "Usar esta referencia",
                        "\(destination)\n\nJarvis seleccionará la referencia para este perfil. El envío y el uso de cuota se revisan en cada búsqueda.", "")
            }
            let note = target.destination.adapter == .github
                ? "El adaptador comprobará la cuenta y el repositorio elegidos."
                : "El adaptador comprobará el bot. El enlace y la activación del canal se gestionan por separado."
            return ("Conectar con la referencia", "Conectar este destino", "\(destination)\n\n\(note)", "")
        }
    }

    private func permits(_ action: SecretVaultAction, _ snapshot: SecretVaultStatus) -> Bool {
        guard snapshot.state == .unlocked, !snapshot.cleanupPending else { return false }
        switch action {
        case .put: return true
        case .rotate(let row), .revoke(let row), .use(let row): return snapshot.references.contains(row)
        }
    }

    private func begin() -> Connection? {
        guard !isBusy, let connection, current(connection) else { return nil }
        isBusy = true
        return connection
    }

    private func current(_ connection: Connection) -> Bool {
        self.connection?.id == connection.id && !Task.isCancelled && connection.isCurrent()
    }

    private func finish(_ connection: Connection) {
        if self.connection?.id == connection.id { isBusy = false }
    }
}
