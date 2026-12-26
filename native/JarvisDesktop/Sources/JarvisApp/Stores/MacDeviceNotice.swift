import DesktopCore
import Foundation
import UserNotifications

enum MacNoticeAccess: Equatable {
    case unavailable, notRequested, denied, alertsOff, allowed

    init(authorization: UNAuthorizationStatus, alerts: UNNotificationSetting) {
        switch authorization {
        case .notDetermined: self = .notRequested
        case .authorized: self = alerts == .enabled ? .allowed : .alertsOff
        default: self = .denied
        }
    }

    var explanation: String {
        switch self {
        case .unavailable: return "Los avisos requieren abrir Jarvis como aplicación del Mac."
        case .notRequested: return "Solicita permiso en este Mac antes de mostrar un aviso."
        case .denied: return "Revisa el permiso de Jarvis en Ajustes del Sistema → Notificaciones."
        case .alertsOff: return "Activa las alertas de Jarvis en Ajustes del Sistema → Notificaciones."
        case .allowed: return "Avisos permitidos. Cada envío requiere tu aprobación en este Mac."
        }
    }
}

enum MacNoticeFailure: LocalizedError, Equatable {
    case cannotSend(MacNoticeAccess)
    case submissionUnconfirmed
    case deliveryUnconfirmed

    var uncertain: Bool {
        if case .cannotSend = self { return false }
        return true
    }

    var errorDescription: String? {
        switch self {
        case .cannotSend(let access): return access.explanation
        case .submissionUnconfirmed: return "No se pudo confirmar si macOS aceptó el aviso. No se reenviará."
        case .deliveryUnconfirmed: return "macOS aceptó el aviso, pero no se confirmó su entrega. No se reenviará."
        }
    }
}

/// This boundary can check settings but cannot request permission. Only the
/// explicit button in the device panel can start that separate operation.
@MainActor protocol MacDeviceNoticeCenter: AnyObject {
    func noticeAccess() async -> MacNoticeAccess
    func submitNotice(identifier: String, title: String, body: String) async throws
    func deliveredNoticeIDs() async -> Set<String>
    func withdrawPendingNotice(identifier: String)
}

@MainActor struct MacDeviceNotice {
    static let prefix = "jarvis.device."
    let center: any MacDeviceNoticeCenter
    let pause: @MainActor () async throws -> Void

    init(center: any MacDeviceNoticeCenter,
         pause: @escaping @MainActor () async throws -> Void = { try await Task.sleep(for: .milliseconds(200)) }) {
        self.center = center
        self.pause = pause
    }

    func send(title: String, body: String, check: @MainActor () async throws -> Void,
              current: @MainActor () -> Bool) async throws {
        func ensureCurrent() throws {
            try Task.checkCancellation()
            guard current() else { throw CancellationError() }
        }
        func requirePermission() async throws {
            let access = await center.noticeAccess()
            try ensureCurrent()
            guard access == .allowed else { throw MacNoticeFailure.cannotSend(access) }
        }

        try MacDeviceCommand.notification.validate(["title": .string(title), "body": .string(body)])
        try ensureCurrent()
        try await requirePermission()
        try await check()
        try ensureCurrent()
        try await requirePermission()
        let id = Self.prefix + UUID().uuidString.lowercased()
        do {
            try await center.submitNotice(identifier: id, title: title, body: body)
        } catch {
            center.withdrawPendingNotice(identifier: id)
            throw MacNoticeFailure.submissionUnconfirmed
        }

        // An accepted request is not yet a delivery. Never resubmit on timeout.
        let deadline = ContinuousClock.now.advanced(by: .seconds(2))
        do {
            for attempt in 0..<10 {
                try ensureCurrent()
                guard ContinuousClock.now < deadline else { break }
                let delivered = await center.deliveredNoticeIDs()
                try ensureCurrent()
                guard ContinuousClock.now < deadline else { break }
                if delivered.contains(id) {
                    try await requirePermission()
                    return
                }
                if attempt < 9 { try await pause() }
            }
        } catch {
            // After submission every failed check has an uncertain outcome.
        }
        center.withdrawPendingNotice(identifier: id)
        throw MacNoticeFailure.deliveryUnconfirmed
    }
}
