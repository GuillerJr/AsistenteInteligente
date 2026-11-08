@preconcurrency import AVFoundation
import AppKit
import CoreLocation
import Foundation
import ImageIO
import UserNotifications

public struct MacDeviceCameraChoice: Identifiable, Equatable {
    public let id: String
    public let name: String
}

@MainActor public final class MacDeviceSensors {
    private lazy var locationPermission = MacDeviceLocation()
    public init() {}

    public static var hasAppBundle: Bool { Bundle.main.bundleURL.pathExtension == "app" }
    private static func hasPurpose(_ key: String) -> Bool {
        hasAppBundle && (Bundle.main.object(forInfoDictionaryKey: key) as? String)?.isEmpty == false
    }

    private static func cameras() -> [AVCaptureDevice] {
        AVCaptureDevice.DiscoverySession(deviceTypes: [.builtInWideAngleCamera, .external],
                                         mediaType: .video, position: .unspecified).devices
    }

    public func cameraChoices() -> [MacDeviceCameraChoice] {
        Self.cameras().prefix(16).map { device in
            MacDeviceCameraChoice(id: MacDeviceFile.digest(Data(device.uniqueID.utf8)), name: device.localizedName)
        }
    }

    public func requestCameraPermission() async -> Bool {
        guard Self.hasPurpose("NSCameraUsageDescription") else { return false }
        return await AVCaptureDevice.requestAccess(for: .video)
    }

    public func requestLocationPermission() {
        guard Self.hasPurpose("NSLocationUsageDescription") else { return }
        locationPermission.requestPermission()
    }

    public func requestNotificationPermission() async throws -> Bool {
        guard Self.hasAppBundle else { throw MacDeviceFailure.unavailable }
        return try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert])
    }

    public func photograph(_ cameraID: String) async throws -> Data {
        guard Self.hasPurpose("NSCameraUsageDescription"),
              AVCaptureDevice.authorizationStatus(for: .video) == .authorized else { throw MacDeviceFailure.permission }
        let matching = Self.cameras().filter { MacDeviceFile.digest(Data($0.uniqueID.utf8)) == cameraID }
        guard matching.count == 1, let camera = matching.first, camera.isConnected else {
            throw MacDeviceFailure.targetChanged
        }
        let bytes = try await MacDevicePhoto(camera: camera).capture()
        guard camera.isConnected else { throw MacDeviceFailure.targetChanged }
        guard AVCaptureDevice.authorizationStatus(for: .video) == .authorized else { throw MacDeviceFailure.permission }
        return bytes
    }

    public func currentLocation() async throws -> CLLocation {
        guard Self.hasPurpose("NSLocationUsageDescription") else { throw MacDeviceFailure.unavailable }
        return try await MacDeviceLocation().read()
    }

    public func notify(title: String, body: String) async throws {
        guard Self.hasAppBundle else { throw MacDeviceFailure.unavailable }
        let center = UNUserNotificationCenter.current()
        let settings = await center.notificationSettings()
        guard settings.authorizationStatus == .authorized, settings.alertSetting == .enabled else {
            throw MacDeviceFailure.permission
        }
        try Task.checkCancellation()
        let content = UNMutableNotificationContent()
        content.title = title; content.body = body
        let id = "jarvis.device." + UUID().uuidString.lowercased()
        try await center.add(UNNotificationRequest(identifier: id, content: content, trigger: nil))
        for _ in 0..<10 {
            if await center.deliveredNotifications().contains(where: { $0.request.identifier == id }) { return }
            do { try await Task.sleep(for: .milliseconds(200)) }
            catch { throw MacDeviceFailure.deliveryUnconfirmed }
        }
        throw MacDeviceFailure.deliveryUnconfirmed
    }
}

private final class MacDevicePhoto: NSObject, AVCapturePhotoCaptureDelegate, @unchecked Sendable {
    private let queue = DispatchQueue(label: "jarvis.device-photo", qos: .userInitiated)
    private let camera: AVCaptureDevice
    private let session = AVCaptureSession()
    private let lock = NSLock()
    private var cancelled = false
    // Owned by queue. Only the winning completion may resume the continuation.
    private var pending: CheckedContinuation<Data, Error>?

    init(camera: AVCaptureDevice) { self.camera = camera }

    func capture() async throws -> Data {
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                queue.async { [self] in
                    pending = continuation
                    start()
                }
            }
        } onCancel: {
            self.lock.lock(); self.cancelled = true; self.lock.unlock()
            self.queue.async { [self] in finish(.failure(CancellationError())) }
        }
    }

    private var mayCapture: Bool {
        lock.lock(); defer { lock.unlock() }
        return !cancelled && camera.isConnected && AVCaptureDevice.authorizationStatus(for: .video) == .authorized
    }

    private func start() {
        do {
            guard mayCapture else { throw MacDeviceFailure.permission }
            let input = try AVCaptureDeviceInput(device: camera)
            let output = AVCapturePhotoOutput()
            guard session.canAddInput(input), session.canAddOutput(output) else { throw MacDeviceFailure.unavailable }
            session.addInput(input); session.addOutput(output)
            session.startRunning()
            guard session.isRunning, mayCapture else { throw MacDeviceFailure.unavailable }
            output.capturePhoto(with: AVCapturePhotoSettings(), delegate: self)
            queue.asyncAfter(deadline: .now() + 8) { [weak self] in
                self?.finish(.failure(MacDeviceFailure.unavailable))
            }
        } catch { finish(.failure(error)) }
    }

    private func finish(_ result: Result<Data, Error>) {
        guard let continuation = pending else { return }
        pending = nil
        if session.isRunning { session.stopRunning() }
        continuation.resume(with: result)
    }

    func photoOutput(_ output: AVCapturePhotoOutput, didFinishProcessingPhoto photo: AVCapturePhoto, error: Error?) {
        let bytes = error == nil ? photo.fileDataRepresentation() : nil
        queue.async { [self] in
            guard pending != nil else { return }
            do {
                guard mayCapture, let bytes, let source = CGImageSourceCreateWithData(bytes as CFData, nil),
                      let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [
                        kCGImageSourceCreateThumbnailFromImageAlways: true,
                        kCGImageSourceCreateThumbnailWithTransform: true,
                        kCGImageSourceThumbnailMaxPixelSize: 960
                      ] as CFDictionary) else { throw MacDeviceFailure.unavailable }
                // Redrawing the JPEG strips EXIF and other camera metadata.
                finish(.success(try MacAutomationAXDriver.encodeFrame(image)))
            } catch { finish(.failure(error)) }
        }
    }
}

@MainActor private final class MacDeviceLocation: NSObject, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    private var pending: CheckedContinuation<CLLocation, Error>?
    private var timeout: Task<Void, Never>?

    private var permitted: Bool {
        // The SDK exposes one authorized status for macOS. Its .authorized
        // synonym shares this raw value, even after the in-use request below.
        manager.authorizationStatus == .authorizedAlways
    }

    func requestPermission() {
        guard manager.authorizationStatus == .notDetermined else { return }
        manager.delegate = self
        manager.requestWhenInUseAuthorization()
        // On macOS the explicit permission flow may need an attempted fix to
        // show the system prompt. With no pending continuation it is discarded.
        manager.requestLocation()
    }

    func read() async throws -> CLLocation {
        guard permitted else { throw MacDeviceFailure.permission }
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyHundredMeters
        let location = try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                pending = continuation
                if Task.isCancelled {
                    finish(.failure(CancellationError()))
                    return
                }
                manager.requestLocation()
                timeout = Task { [weak self] in
                    do { try await Task.sleep(for: .seconds(8)) }
                    catch { return }
                    self?.finish(.failure(MacDeviceFailure.unavailable))
                }
            }
        } onCancel: {
            Task { @MainActor [weak self] in self?.finish(.failure(CancellationError())) }
        }
        guard permitted else { throw MacDeviceFailure.permission }
        return location
    }

    private func finish(_ result: Result<CLLocation, Error>) {
        guard let continuation = pending else { return }
        pending = nil; timeout?.cancel(); timeout = nil
        manager.stopUpdatingLocation()
        manager.delegate = nil
        continuation.resume(with: result)
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        Task { @MainActor in
            let fresh = locations.last(where: {
                CLLocationCoordinate2DIsValid($0.coordinate) && $0.horizontalAccuracy.isFinite
                    && (0...100_000).contains($0.horizontalAccuracy) && abs($0.timestamp.timeIntervalSinceNow) <= 30
            })
            finish(fresh.map(Result.success) ?? .failure(MacDeviceFailure.unavailable))
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        Task { @MainActor in finish(.failure(MacDeviceFailure.unavailable)) }
    }

    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        Task { @MainActor in
            if !permitted { finish(.failure(MacDeviceFailure.permission)) }
        }
    }
}
