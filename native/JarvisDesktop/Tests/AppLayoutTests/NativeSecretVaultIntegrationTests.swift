import AppKit
import DesktopCore
import SwiftUI
import XCTest
@testable import JarvisApp

@MainActor
final class NativeSecretVaultIntegrationTests: XCTestCase {
    func testRestartShowsLockedVaultAndBothNativeInputsProtectSyntheticValues() async throws {
        let fixture = try NativeVaultProfile()
        addTeardownBlock { try await fixture.close() }
        try await fixture.start()
        let initialOwner = try XCTUnwrap(fixture.chat?.serviceOwner)
        let initialIdentity = try XCTUnwrap(fixture.chat?.localProfileStatus?.identity)
        let target = try XCTUnwrap(SecretTarget(label: "Referencia sintética de QA", destination: .tavilySearch))
        let passphrase = "Frase-sintetica-\(UUID().uuidString)"
        let seededValue = "tvly-fixture-\(UUID().uuidString)"
        try await fixture.seed(target, passphrase: passphrase, value: seededValue)

        try await fixture.stop()
        try await fixture.start()
        let restarted = try XCTUnwrap(fixture.chat)
        let restartedOwner = try XCTUnwrap(restarted.serviceOwner)
        XCTAssertNotEqual(initialOwner, restartedOwner, "El perfil debe arrancar con otro proceso propio.")
        XCTAssertEqual(restarted.localProfileStatus?.identity, initialIdentity)
        let locked = try await fixture.vault.status()
        XCTAssertEqual(locked.state, .locked)
        XCTAssertTrue(locked.references.isEmpty)

        let presentation = NativeVaultWindow(chat: restarted)
        defer { presentation.close() }
        let passphraseField = try await presentation.waitFor("campo de desbloqueo protegido") { elements in
            guard elements.contains(where: { presentation.describes($0, text: "Bloqueado") }) else { return nil }
            return presentation.input(in: elements, label: "Frase del almacén")
        }
        XCTAssertFalse(presentation.elements().contains { presentation.describes($0, text: target.label) })
        let unlock = try await presentation.waitFor("botón Desbloquear") { elements in
            presentation.button(in: elements, title: "Desbloquear")
        }
        XCTAssertFalse(unlock.isAccessibilityEnabled(), "El campo vacío no debe permitir desbloquear.")

        try presentation.enter(passphrase, in: passphraseField)
        let enabledUnlock = try await presentation.waitFor("botón habilitado por la frase sintética") { elements in
            let button = presentation.button(in: elements, title: "Desbloquear")
            return button?.isAccessibilityEnabled() == true ? button : nil
        }
        presentation.assertPrivate(passphrase)
        if !enabledUnlock.accessibilityPerformPress() { try presentation.click(enabledUnlock) }

        _ = try await presentation.waitFor("referencia conservada después de desbloquear") { elements in
            guard elements.contains(where: { presentation.describes($0, text: "Desbloqueado") }) else { return nil }
            return elements.first(where: { presentation.describes($0, text: target.label) })
        }
        let opened = try await fixture.vault.status()
        XCTAssertEqual(opened.state, .unlocked)
        XCTAssertEqual(opened.references.map(\.target), [target])

        let disclosure = try await presentation.waitFor("selector Agregar referencia") { elements in
            elements.first { node in
                (node.accessibilityRole() == .disclosureTriangle || node.accessibilityRole() == .button)
                    && presentation.describes(node, text: "Agregar referencia")
            }
        }
        if !disclosure.accessibilityPerformPress() { try presentation.click(disclosure) }
        let credentialField = try await presentation.waitFor("campo de credencial protegido") { elements in
            presentation.input(in: elements, label: "Credencial")
        }
        let draft = "Credencial-sintetica-\(UUID().uuidString)"
        try presentation.enter(draft, in: credentialField)
        presentation.assertPrivate(passphrase)
        presentation.assertPrivate(seededValue)
        presentation.assertPrivate(draft)
    }
}

@MainActor
private final class NativeVaultWindow {
    private let app: NSApplication
    private let previousPolicy: NSApplication.ActivationPolicy
    private let window: NSWindow

    init(chat: ChatStore) {
        let app = NSApplication.shared
        self.app = app
        previousPolicy = app.activationPolicy()
        XCTAssertTrue(app.setActivationPolicy(.regular))
        // XCTest owns the main run loop. Complete AppKit launch before presenting the window.
        if !NSRunningApplication.current.isFinishedLaunching { app.finishLaunching() }
        window = NSWindow(contentRect: NSRect(x: 45, y: 65, width: 760, height: 780),
            styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        window.title = "Jarvis · bóveda sintética"
        window.isReleasedWhenClosed = false
        window.contentView = NSHostingView(rootView: SecretVaultView(chat: chat, isPresented: { true })
            .environment(\.accessibilityEnabled, true))
        window.makeKeyAndOrderFront(nil)
        if !app.isActive { app.activate(ignoringOtherApps: true) }
    }

    func close() {
        window.orderOut(nil)
        window.contentView = nil
        window.close()
        app.setActivationPolicy(previousPolicy)
    }

    func elements() -> [any NSAccessibilityProtocol] {
        var pending: [AnyObject] = [window]
        if let content = window.contentView { pending.append(content) }
        var visited = Set<ObjectIdentifier>()
        var result: [any NSAccessibilityProtocol] = []
        // Traverse AppKit's tree for this fixture only. Do not query another application or TCC.
        while let object = pending.popLast(), visited.count < 2_000 {
            guard visited.insert(ObjectIdentifier(object)).inserted,
                  let owner = object as? any NSObjectProtocol else { continue }
            if let view = object as? NSView {
                guard view.window === window, !view.isHiddenOrHasHiddenAncestor else { continue }
                pending.append(contentsOf: view.subviews)
            }
            if let node = object as? any NSAccessibilityProtocol, node.isAccessibilityElement() {
                result.append(node)
            }
            // SwiftUI may return AppKit proxies even from the typed navigation array.
            // Keep the NSArray intact and enumerate objects without bridging its element type.
            for getter in ["accessibilityChildren", "accessibilityVisibleChildren", "accessibilityChildrenInNavigationOrder"] {
                guard let children = read(owner, getter) as? NSArray else { continue }
                for index in 0..<min(children.count, 2_000) {
                    pending.append(children.object(at: index) as AnyObject)
                }
            }
        }
        return result
    }

    private func read(_ node: any NSObjectProtocol, _ name: String) -> AnyObject? {
        let getter = NSSelectorFromString(name)
        guard node.responds(to: getter) else { return nil }
        return node.perform(getter)?.takeUnretainedValue()
    }

    func describes(_ node: any NSAccessibilityProtocol, text: String) -> Bool {
        [node.accessibilityLabel(), node.accessibilityTitle(), node.accessibilityValue() as? String,
         node.accessibilityPlaceholderValue()].compactMap { $0 }.contains { value in
            value == text || value.hasSuffix(", \(text)") || value.hasSuffix(": \(text)")
        }
    }

    func input(in elements: [any NSAccessibilityProtocol], label: String) -> (any NSAccessibilityProtocol)? {
        elements.first { node in
            node.accessibilityRole() == .textField && node.accessibilitySubrole() == .secureTextField
                && describes(node, text: label)
        }
    }

    func button(in elements: [any NSAccessibilityProtocol], title: String) -> (any NSAccessibilityProtocol)? {
        elements.first { $0.accessibilityRole() == .button && describes($0, text: title) }
    }

    func enter(_ marker: String, in input: any NSAccessibilityProtocol) throws {
        if let field = input as? NSTextField { XCTAssertTrue(window.makeFirstResponder(field)) }
        else { try click(input) }
        let editor = try XCTUnwrap(window.firstResponder as? NSTextView)
        XCTAssertTrue(editor.isFieldEditor && editor.window === window)
        editor.insertText(marker, replacementRange: editor.selectedRange())
        XCTAssertTrue(editor.string == marker, "El editor nativo debe recibir el marcador sintético.")
    }

    func click(_ element: any NSAccessibilityProtocol) throws {
        let frame = element.accessibilityFrame()
        let point = NSPoint(x: frame.midX, y: frame.midY)
        guard !frame.isEmpty, window.frame.contains(point) else {
            XCTFail("El control debe estar dentro de la ventana de prueba.")
            throw RPCFailure.unavailable
        }
        func event(_ kind: NSEvent.EventType) throws -> NSEvent {
            try XCTUnwrap(NSEvent.mouseEvent(with: kind, location: window.convertPoint(fromScreen: point),
                modifierFlags: [], timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: window.windowNumber,
                context: nil, eventNumber: 0, clickCount: 1, pressure: 1))
        }
        let down = try event(.leftMouseDown)
        let up = try event(.leftMouseUp)
        // AppKit control tracking can synchronously wait for the matching release.
        app.postEvent(up, atStart: true)
        window.sendEvent(down)
        if let remaining = app.nextEvent(matching: .leftMouseUp, until: .distantPast, inMode: .default, dequeue: true),
           remaining.windowNumber == window.windowNumber { window.sendEvent(remaining) }
    }

    func assertPrivate(_ marker: String, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertFalse(elements().contains { node in
            [node.accessibilityLabel(), node.accessibilityTitle(), node.accessibilityValue() as? String,
             node.accessibilityValueDescription(), node.accessibilitySelectedText()].compactMap { $0 }
                .contains { $0.contains(marker) }
        }, "El árbol AX local no debe exponer el valor sintético.", file: file, line: line)
    }

    func waitFor(_ description: String, locate: ([any NSAccessibilityProtocol]) -> (any NSAccessibilityProtocol)?)
        async throws -> any NSAccessibilityProtocol {
        let deadline = ContinuousClock.now.advanced(by: .seconds(6))
        var roles: [String: Int] = [:]
        var indicators: [String] = []
        while ContinuousClock.now < deadline {
            for _ in 0..<16 {
                guard let event = app.nextEvent(matching: .appKitDefined, until: .distantPast,
                                                inMode: .default, dequeue: true) else { break }
                app.sendEvent(event)
            }
            if app.isActive, window.isVisible, app.keyWindow !== window { window.makeKey() }
            window.contentView?.layoutSubtreeIfNeeded()
            let current = elements()
            if app.isActive, app.keyWindow === window, window.isKeyWindow, let found = locate(current) { return found }
            roles = current.reduce(into: [:]) { counts, node in
                let role = node.accessibilityRole()?.rawValue ?? "unknown"
                let subrole = node.accessibilitySubrole()?.rawValue
                counts[subrole.map { "\(role)/\($0)" } ?? role, default: 0] += 1
            }
            indicators = ["Bloqueado", "Frase del almacén", "Desbloquear", "Desbloqueado", "Agregar referencia", "Credencial"]
                .filter { text in current.contains { describes($0, text: text) } }
            try await Task.sleep(for: .milliseconds(35))
        }
        XCTFail("No se observó \(description). Activa=\(app.isActive), clave=\(app.keyWindow === window), controles=\(indicators), roles=\(roles)")
        throw RPCFailure.unavailable
    }
}

@MainActor
private final class NativeVaultProfile {
    private let root: URL
    private let options: LaunchOptions
    private let transport: LocalRPCClient
    private(set) var chat: ChatStore?

    var vault: SecretVaultClient {
        SecretVaultClient(transport: transport)
    }

    init() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let work = environment["JARVIS_TEST_GUARD_RUN_ROOT"],
              let python = environment["JARVIS_DESKTOP_PYTHON"], let source = environment["JARVIS_DESKTOP_SOURCE"],
              let dependencies = environment["JARVIS_DESKTOP_DEPENDENCIES"] else {
            throw XCTSkip("Ejecuta script/test_desktop.sh con el supervisor para preparar el perfil aislado.")
        }
        let root = URL(fileURLWithPath: work, isDirectory: true)
            .appendingPathComponent("vault-" + UUID().uuidString.prefix(8), isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        self.root = root
        let state = root.appendingPathComponent("profile").path
        options = LaunchOptions(python: python, source: source, dependencies: dependencies,
                                state: state, codex: root.appendingPathComponent("codex-ausente").path)
        transport = LocalRPCClient(stateDirectory: state, timeout: 4)
    }

    func start() async throws {
        let next = ChatStore(options: options)
        chat = next
        await next.start()
        guard next.ready, next.residentServiceRunning, !next.connected, next.localProfileStatus != nil else {
            XCTFail("No arrancó el servicio del perfil sintético. \(next.statusText)")
            throw RPCFailure.unavailable
        }
    }

    func seed(_ target: SecretTarget, passphrase: String, value: String) async throws {
        let opened = try await vault.open(create: true, passphrase: passphrase)
        let review = try await vault.review(.put(target), revision: opened.revision)
        guard case .updated(let updated) = try await vault.decide(review, allow: true, value: value),
              updated.references.map(\.target) == [target] else { throw RPCFailure.invalidResponse }
    }

    func stop() async throws {
        await transport.close()
        guard let chat else { return }
        guard await chat.shutdown(), !chat.residentServiceRunning else {
            XCTFail("El servicio del perfil sintético no confirmó su cierre.")
            throw RPCFailure.unavailable
        }
        self.chat = nil
    }

    func close() async throws {
        try await stop()
        try FileManager.default.removeItem(at: root)
    }
}
