import CoreLocation
import Foundation

public enum MacLocationAccess: Equatable, Sendable {
    case notRequested, denied, restricted, granted, disabled, missingPurpose

    static func resolve(_ status: CLAuthorizationStatus, servicesEnabled: Bool) -> Self {
        guard servicesEnabled else { return .disabled }
        switch status {
        case .notDetermined: return .notRequested
        case .denied: return .denied
        case .restricted: return .restricted
        // The macOS SDK uses this status even after an in-use request.
        case .authorizedAlways: return .granted
        @unknown default: return .restricted
        }
    }

    public var explanation: String {
        switch self {
        case .notRequested: return "Solicita permiso de ubicación en este Mac antes de consultar."
        case .denied: return "Jarvis no tiene permiso. Revisa Ajustes del Sistema → Privacidad y seguridad → Localización."
        case .restricted: return "El acceso a la ubicación está restringido en este Mac."
        case .granted: return "Permiso de ubicación concedido. Cada consulta requiere tu aprobación."
        case .disabled: return "La localización del Mac está desactivada. Revísala en Ajustes del Sistema → Privacidad y seguridad."
        case .missingPurpose: return "Esta copia de Jarvis no incluye la declaración de uso de la ubicación."
        }
    }
}

/// Local only. Never include coordinates, a system error description or its userInfo.
enum MacLocationFailure: LocalizedError, Equatable {
    case access(MacLocationAccess), timeout, invalidSample, staleSample, network, unknownPosition, service

    static func classify(_ error: Error) -> Self {
        let failure = error as NSError
        guard failure.domain == kCLErrorDomain else { return .service }
        switch CLError.Code(rawValue: failure.code) {
        case .denied: return .access(.denied)
        case .network: return .network
        case .locationUnknown: return .unknownPosition
        default: return .service
        }
    }

    var errorDescription: String? {
        switch self {
        case .access(let state): return state.explanation
        case .timeout: return "El Mac no obtuvo una ubicación en 8 segundos."
        case .invalidSample: return "El Mac descartó la ubicación porque los datos o la precisión no eran válidos."
        case .staleSample: return "El Mac descartó la ubicación porque su hora difiere en más de 30 segundos."
        case .network: return "Core Location informó de un problema de red al consultar la ubicación."
        case .unknownPosition: return "Core Location no pudo determinar la posición de este Mac."
        case .service: return "Core Location no pudo completar la consulta de ubicación."
        }
    }
}

@MainActor protocol MacLocationManaging: AnyObject {
    var authorizationStatus: CLAuthorizationStatus { get }
    var delegate: CLLocationManagerDelegate? { get set }
    var desiredAccuracy: CLLocationAccuracy { get set }
    func requestLocation()
    func stopUpdatingLocation()
    func requestWhenInUseAuthorization()
}

extension CLLocationManager: MacLocationManaging {}

/// One manager per approved read. The permission prompt uses a separate manager
/// and has no continuation to which it could deliver a position.
@MainActor final class MacDeviceLocation: NSObject, CLLocationManagerDelegate {
    private let manager: any MacLocationManaging
    private let deadline: Duration
    private var pending: CheckedContinuation<CLLocation, Error>?
    private var timer: Task<Void, Never>?
    private var permissionDecision: (() -> Void)?
    private var started = false

    init(manager: any MacLocationManaging, timeout: Duration = .seconds(8)) {
        self.manager = manager
        self.deadline = timeout
    }

    func access(servicesEnabled: Bool = true) -> MacLocationAccess {
        .resolve(manager.authorizationStatus, servicesEnabled: servicesEnabled)
    }

    func requestPermission(wait: Duration = .seconds(45), onDecision: @escaping () -> Void) {
        guard access() == .notRequested else { onDecision(); return }
        guard permissionDecision == nil, !started else { return }
        permissionDecision = onDecision
        // macOS can dismiss the prompt without a status change. Release the
        // UI in that case, without deciding the prompt or asking again.
        timer = Task { [weak self] in
            do { try await Task.sleep(for: wait) }
            catch { return }
            self?.finishPrompt()
        }
        manager.delegate = self
        manager.requestWhenInUseAuthorization()
        // macOS may require an attempted fix to present the explicit prompt.
        if access() == .notRequested, permissionDecision != nil { manager.requestLocation() }
        else { authorizationChanged() }
    }

    private func finishPrompt() {
        guard let decision = permissionDecision else { return }
        permissionDecision = nil
        timer?.cancel()
        timer = nil
        manager.delegate = nil
        manager.stopUpdatingLocation()
        decision()
    }

    private func requirePermission() throws {
        let state = access()
        guard state == .granted else { throw MacLocationFailure.access(state) }
    }

    func read() async throws -> CLLocation {
        try Task.checkCancellation()
        try requirePermission()
        guard !started, permissionDecision == nil else { throw MacLocationFailure.service }
        started = true
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyHundredMeters
        let location: CLLocation = try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                pending = continuation
                if Task.isCancelled {
                    finish(.failure(CancellationError()))
                    return
                }
                timer = Task { [weak self, deadline] in
                    do { try await Task.sleep(for: deadline) }
                    catch { return }
                    self?.fail(.timeout)
                }
                manager.requestLocation()
            }
        } onCancel: {
            Task { @MainActor [weak self] in self?.finish(.failure(CancellationError())) }
        }
        try Task.checkCancellation()
        try requirePermission()
        return location
    }

    private func finish(_ result: Result<CLLocation, Error>) {
        guard let continuation = pending else { return }
        pending = nil
        timer?.cancel()
        timer = nil
        manager.stopUpdatingLocation()
        manager.delegate = nil
        continuation.resume(with: result)
    }

    func receive(_ locations: [CLLocation], now: Date = Date()) {
        guard pending != nil else { return }
        let state = access()
        guard state == .granted else { finish(.failure(MacLocationFailure.access(state))); return }
        var failure = MacLocationFailure.invalidSample
        for location in locations.reversed() {
            let age = location.timestamp.timeIntervalSince(now)
            guard CLLocationCoordinate2DIsValid(location.coordinate), age.isFinite,
                  (0...100_000).contains(location.horizontalAccuracy) else { continue }
            guard abs(age) <= 30 else { failure = .staleSample; continue }
            finish(.success(location))
            return
        }
        finish(.failure(failure))
    }

    func fail(_ cause: MacLocationFailure) {
        guard pending != nil else { return }
        let state = access()
        finish(.failure(state == .granted ? cause : .access(state)))
    }

    func authorizationChanged() {
        let state = access()
        if state != .notRequested { finishPrompt() }
        if state != .granted { finish(.failure(MacLocationFailure.access(state))) }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        Task { @MainActor in receive(locations) }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        let failure = MacLocationFailure.classify(error)
        Task { @MainActor in fail(failure) }
    }

    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        Task { @MainActor in authorizationChanged() }
    }
}
