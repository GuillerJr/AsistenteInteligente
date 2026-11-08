import AppKit
import ColorSync
import CoreGraphics
import CryptoKit
import Foundation
import ScreenCaptureKit

public struct MacDeviceSurface: Identifiable, Equatable, Sendable {
    public enum Kind: Equatable, Sendable { case display, window }
    public let id: String
    public let title: String
    public let kind: Kind
}

public enum MacDeviceFailure: Error, LocalizedError, Equatable {
    case targetChanged, permission, unavailable, oversized, contentChanged, deliveryUnconfirmed

    public var errorDescription: String? {
        switch self {
        case .targetChanged: return "La selección cambió. Elige de nuevo el destino."
        case .permission: return "El permiso de macOS no está concedido o se retiró."
        case .unavailable: return "Esta operación no está disponible en el Mac."
        case .oversized: return "El resultado supera el límite de 96 KiB."
        case .contentChanged: return "El archivo cambió después de seleccionarlo."
        case .deliveryUnconfirmed: return "No se pudo confirmar el efecto. No se repetirá automáticamente."
        }
    }
}

/// An owner-selected surface keeps an ephemeral ticket. The native identity is
/// checked again after awaits, so another window or display cannot replace it.
@MainActor public final class MacDeviceSurfaces {
    private struct DisplayBinding: Equatable {
        let id: CGDirectDisplayID
        let hardwareID: String
        let bounds: CGRect
    }
    private enum Binding {
        case display(DisplayBinding)
        case window(MacAutomationTarget, String)
    }
    private let driver: MacAutomationAXDriver
    private var bindings: [String: Binding] = [:]
    public private(set) var items: [MacDeviceSurface] = []

    public init() { driver = MacAutomationAXDriver() }

    private static func displayBinding(_ id: CGDirectDisplayID) -> DisplayBinding? {
        guard CGDisplayIsActive(id) != 0, let value = CGDisplayCreateUUIDFromDisplayID(id) else { return nil }
        let uuid = CFUUIDCreateString(nil, value.takeRetainedValue()) as String
        let bounds = CGDisplayBounds(id)
        guard !bounds.isEmpty else { return nil }
        return DisplayBinding(id: id, hardwareID: uuid, bounds: bounds)
    }

    private static func displayID(_ screen: NSScreen) -> CGDirectDisplayID? {
        (screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value
    }

    public func reloadDisplays() {
        bindings.removeAll()
        items.removeAll()
        driver.reset()
        for screen in NSScreen.screens.prefix(16) {
            guard let id = Self.displayID(screen), let display = Self.displayBinding(id) else { continue }
            add(title: "\(screen.localizedName) · \(Int(display.bounds.width)) × \(Int(display.bounds.height)) · \(id)",
                kind: .display, binding: .display(display))
        }
    }

    public func loadWindows(bundleID: String) throws {
        reloadDisplays()
        for target in try driver.resolve(bundleID: bundleID).prefix(4) {
            for (index, window) in try driver.windows(target).enumerated() {
                let title = window.title.isEmpty ? "Ventana \(index + 1)" : window.title
                add(title: "\(title) · PID \(target.pid) · \(index + 1)", kind: .window,
                    binding: .window(target, window.id))
            }
        }
    }

    private func add(title: String, kind: MacDeviceSurface.Kind, binding: Binding) {
        let id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        bindings[id] = binding
        items.append(MacDeviceSurface(id: id, title: title, kind: kind))
    }

    public func contains(_ id: String) -> Bool { bindings[id] != nil }

    public func bringForward(_ id: String) async throws -> Bool {
        guard case let .window(target, reference)? = bindings[id] else { throw MacDeviceFailure.targetChanged }
        let result = try await driver.raiseSelectedWindow(target, windowID: reference)
        guard bindings[id] != nil else { throw MacDeviceFailure.deliveryUnconfirmed }
        return result
    }

    public func panelDestination(_ id: String) throws -> NSRect {
        guard case let .display(display)? = bindings[id],
              Self.displayBinding(display.id) == display,
              let screen = NSScreen.screens.first(where: { Self.displayID($0) == display.id })
        else { throw MacDeviceFailure.targetChanged }
        return screen.visibleFrame
    }

    public func snapshot(_ id: String) async throws -> Data {
        guard let binding = bindings[id] else { throw MacDeviceFailure.targetChanged }
        guard CGPreflightScreenCaptureAccess() else { throw MacDeviceFailure.permission }
        try Task.checkCancellation()
        let bytes: Data
        switch binding {
        case .window(let target, let reference):
            let frame = try await driver.frame(target, windowID: reference)
            let prefix = "data:image/jpeg;base64,"
            guard let url = frame["data_url"].string, url.hasPrefix(prefix),
                  let decoded = Data(base64Encoded: String(url.dropFirst(prefix.count)))
            else { throw MacDeviceFailure.unavailable }
            bytes = decoded
        case .display(let display):
            guard Self.displayBinding(display.id) == display else { throw MacDeviceFailure.targetChanged }
            let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: true)
            try Task.checkCancellation()
            guard bindings[id] != nil, Self.displayBinding(display.id) == display,
                  let source = content.displays.first(where: { $0.displayID == display.id }),
                  source.frame == display.bounds else { throw MacDeviceFailure.targetChanged }
            guard CGPreflightScreenCaptureAccess() else { throw MacDeviceFailure.permission }
            let filter = SCContentFilter(display: source, excludingWindows: [])
            let configuration = SCStreamConfiguration()
            let scale = min(1, 960 / max(display.bounds.width, display.bounds.height))
            configuration.width = max(1, Int(display.bounds.width * scale))
            configuration.height = max(1, Int(display.bounds.height * scale))
            configuration.showsCursor = false
            configuration.capturesAudio = false
            configuration.scalesToFit = true
            configuration.preservesAspectRatio = true
            let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: configuration)
            guard Self.displayBinding(display.id) == display else { throw MacDeviceFailure.targetChanged }
            bytes = try MacAutomationAXDriver.encodeFrame(image)
        }
        try Task.checkCancellation()
        guard bindings[id] != nil else { throw MacDeviceFailure.targetChanged }
        guard CGPreflightScreenCaptureAccess() else { throw MacDeviceFailure.permission }
        return bytes
    }
}
