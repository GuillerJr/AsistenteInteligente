import DesktopCore
import Foundation
import Observation

@MainActor @Observable
final class PortalStore {
    typealias Confirmation = @MainActor (String, String, String, () -> Bool) -> Bool

    private(set) var scope: SessionScope?
    private(set) var rows: [PortalDescriptor] = []
    private(set) var isBusy = false
    private(set) var hasLoaded = false
    private(set) var errorMessage: String?

    private struct Connection {
        let id: UUID
        let scope: SessionScope
        let client: PortalClient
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

    func connect(_ client: PortalClient, scope: SessionScope,
                 isCurrent: @escaping @MainActor () -> Bool) -> UUID {
        disconnect()
        let id = UUID()
        connection = Connection(id: id, scope: scope, client: client, isCurrent: isCurrent)
        self.scope = scope
        return id
    }

    func disconnect(_ id: UUID? = nil) {
        guard id == nil || connection?.id == id else { return }
        connection = nil
        scope = nil
        rows = []
        isBusy = false
        hasLoaded = false
        errorMessage = nil
    }

    func refresh() async {
        guard let connection = begin() else { return }
        defer { finish(connection) }
        do {
            let list = try await connection.client.list(scope: connection.scope)
            guard current(connection) else { return }
            rows = list.filter { $0.expiresAt > now() }
            hasLoaded = true
            errorMessage = nil
        } catch {
            guard current(connection) else { return }
            rows = []
            hasLoaded = false
            errorMessage = "No se pudo consultar la lista de enlaces de este chat."
        }
    }

    func change(_ action: PortalAction, canChange: @escaping @MainActor () -> Bool = { true }) async {
        guard canChange(), permits(action), let connection = begin() else { return }
        defer { finish(connection) }
        var decided = false
        do {
            let review = try await connection.client.review(scope: connection.scope, action: action)
            let reviewCurrent = {
                self.current(connection) && canChange() && self.permits(action) && review.expiresAt > self.now()
            }
            guard reviewCurrent() else { return }
            let approved: Bool
            switch action {
            case .open(let target):
                approved = confirm("Revisar enlace temporal", "Crear este enlace",
                    "\(target.label)\nGET http://127.0.0.1:\(target.port)\(target.path)\nDuración de \(target.lifetimeSeconds) segundos\n\nEl enlace sólo funciona en este equipo. Abrirlo permite leer la ruta exacta del servicio.", reviewCurrent)
            case .close(let row):
                approved = confirm("Cerrar enlace temporal", "Cerrar este enlace",
                    "\(row.label)\nGET http://127.0.0.1:\(row.port)\(row.path)\n\nEl enlace dejará de funcionar. El servicio local seguirá en marcha.", reviewCurrent)
            }
            guard reviewCurrent() else { return }
            decided = true
            let outcome = try await connection.client.decide(review, allow: approved)
            guard current(connection) else { return }
            switch outcome {
            case .denied: break
            case .opened(let row):
                rows.removeAll { $0.id == row.id || $0.expiresAt <= now() }
                if row.expiresAt > now() { rows.append(row) }
            case .closed:
                if case .close(let row) = action { rows.removeAll { $0.id == row.id } }
            }
            errorMessage = nil
        } catch {
            guard current(connection) else { return }
            errorMessage = decided
                ? "La operación quedó sin confirmar. Comprueba la lista antes de repetirla."
                : "No se pudo preparar la revisión de este enlace."
        }
    }

    func openLink(_ row: PortalDescriptor, open: @escaping @MainActor (URL) -> Bool) async {
        guard isActive(row), let connection = begin() else { return }
        defer { finish(connection) }
        do {
            let url = try await connection.client.link(for: row)
            guard current(connection), isActive(row) else { return }
            errorMessage = open(url) ? nil : "No se pudo abrir el enlace en el navegador."
        } catch {
            guard current(connection) else { return }
            errorMessage = "El enlace dejó de estar disponible o no se pudo verificar."
        }
    }

    private func permits(_ action: PortalAction) -> Bool {
        if case .close(let row) = action { return isActive(row) }
        return true
    }

    private func isActive(_ row: PortalDescriptor) -> Bool {
        scope == row.scope && rows.contains(row) && row.expiresAt > now()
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
