@preconcurrency import AVFoundation
import AppKit
import CoreLocation
import Foundation
import ImageIO
import Observation
import UserNotifications

public struct MacDeviceCameraChoice: Identifiable, Equatable {
    public let id: String
    public let name: String
}

@MainActor @Observable public final class MacDeviceSensors {
    @ObservationIgnored private lazy var locationPermission = MacDeviceLocation(manager: CLLocationManager())
    public private(set) var locationPromptPending = false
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

    /// Checking settings never starts a location request. The global setting can
    /// block on the system service, so only consult it away from the UI thread.
    public func locationAccess() async -> MacLocationAccess {
        guard Self.hasPurpose("NSLocationUsageDescription") else { return .missingPurpose }
        let enabled = await Task.detached { CLLocationManager.locationServicesEnabled() }.value
        return locationPermission.access(servicesEnabled: enabled)
    }

    public func requestLocationPermission() {
        guard !locationPromptPending, Self.hasPurpose("NSLocationUsageDescription") else { return }
        locationPromptPending = true
        locationPermission.requestPermission { [weak self] in
            self?.locationPromptPending = false
        }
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
        guard Self.hasPurpose("NSLocationUsageDescription") else { throw MacLocationFailure.access(.missingPurpose) }
        return try await MacDeviceLocation(manager: CLLocationManager()).read()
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
