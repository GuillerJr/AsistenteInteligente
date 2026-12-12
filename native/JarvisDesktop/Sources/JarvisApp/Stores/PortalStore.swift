import DesktopCore
import Foundation
import Observation

@MainActor @Observable
final class PortalStore {
    typealias Confirmation = @MainActor (String, String, String, () -> Bool) -> Bool

    private(set) var scope: SessionScope?
    private(set) var rows: [PortalDescriptor] = []
    private(set) var isBusy = false
    private(set) var isRefreshing = false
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
        isRefreshing = false
        hasLoaded = false
        errorMessage = nil
    }

    func activeRows(prioritizing selection: PortalDescriptor?, at date: Date) -> [PortalDescriptor] {
        var visible = rows.filter { $0.scope == scope && $0.expiresAt > date }
        guard let selection, selection.scope == scope, selection.expiresAt > date else { return visible }
        if isRefreshing {
            // Screen just checked this descriptor. Show it while the panel fetches its
            // own list, but never add it to the rows that permit opening or closing.
            visible.removeAll { $0.id == selection.id }
            visible.insert(selection, at: 0)
        } else if let index = visible.firstIndex(of: selection), index != 0 {
            visible.remove(at: index)
            visible.insert(selection, at: 0)
        }
        return visible
    }

    @discardableResult
    func refresh() async -> Bool {
        guard let connection = begin() else { return false }
        isRefreshing = true
        defer { finish(connection) }
        do {
            let list = try await connection.client.list(scope: connection.scope)
            guard current(connection) else { return false }
            rows = list.filter { $0.expiresAt > now() }
            hasLoaded = true
            errorMessage = nil
            return true
        } catch {
            guard current(connection) else { return false }
            rows = []
            hasLoaded = false
            errorMessage = "No se pudo consultar la lista de enlaces de este chat."
            return false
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
                    target.reviewDetail, reviewCurrent)
            case .close(let row):
                approved = confirm("Cerrar enlace temporal", "Cerrar este enlace",
                    "\(row.reviewDetail)\nEl enlace dejará de funcionar. El servicio local seguirá en marcha.", reviewCurrent)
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
        if self.connection?.id == connection.id {
            isBusy = false
            isRefreshing = false
        }
    }
}
