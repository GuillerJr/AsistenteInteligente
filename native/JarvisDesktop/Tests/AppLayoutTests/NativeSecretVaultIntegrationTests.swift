import AppKit
import DesktopCore
import SwiftUI
import XCTest
@testable import JarvisApp

@MainActor
final class NativeSecretVaultIntegrationTests: XCTestCase {
    func testRestartShowsLockedVaultAndMasksNativePassphraseField() async throws {
        let fixture = try NativeVaultProfile()
        addTeardownBlock { try await fixture.close() }
        try await fixture.start()
        let initialOwner = try XCTUnwrap(fixture.chat?.serviceOwner)
        let initialIdentity = try XCTUnwrap(fixture.chat?.localProfileStatus?.identity)
        let destination = try XCTUnwrap(SecretDestination(githubOwner: "Jarvis", repository: "qa-sintetica"))
        let target = try XCTUnwrap(SecretTarget(label: "Referencia sintética de QA", destination: destination))
        let passphrase = "Frase-sintetica-\(UUID().uuidString)"
        let seededValue = "github-qa-fixture-\(UUID().uuidString)"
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

        let presentation = NativeTestWindow(title: "Jarvis · bóveda sintética",
            content: SecretVaultView(chat: restarted, isPresented: { true }))
        defer { presentation.close() }
        let passphraseField: NSTextField = try await presentation.waitFor("campo de desbloqueo protegido") { elements in
            guard elements.contains(where: { presentation.describes($0, text: "Bloqueado") }) else { return nil }
            return presentation.secureInput(in: elements)
        }
        XCTAssertFalse(presentation.elements().contains { presentation.describes($0, text: target.label) })
        try presentation.assertMaskedInput(passphrase, field: passphraseField)
        presentation.assertPrivate(seededValue)
        let afterProbe = try await fixture.vault.status()
        XCTAssertEqual(afterProbe.state, .locked)

        let opened = try await fixture.vault.open(create: false, passphrase: passphrase)
        XCTAssertEqual(opened.state, .unlocked)
        XCTAssertEqual(opened.references.map(\.target), [target])
    }
}

@MainActor
final class NativeTestWindow {
    private let app: NSApplication
    private let previousPolicy: NSApplication.ActivationPolicy
    private let window: NSWindow

    init<Content: View>(title: String, width: CGFloat = 760, content: Content) {
        let app = NSApplication.shared
        self.app = app
        previousPolicy = app.activationPolicy()
        XCTAssertTrue(app.setActivationPolicy(.regular))
        // XCTest owns the main run loop. Complete AppKit launch before presenting the window.
        if !NSRunningApplication.current.isFinishedLaunching { app.finishLaunching() }
        window = NSWindow(contentRect: NSRect(x: 45, y: 65, width: width, height: 780),
            styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        window.title = title
        window.isReleasedWhenClosed = false
        window.contentView = NSHostingView(rootView: content.environment(\.accessibilityEnabled, true))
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

    func secureInput(in elements: [any NSAccessibilityProtocol]) -> NSTextField? {
        let secure = elements.filter {
            $0.accessibilityRole() == .textField && $0.accessibilitySubrole() == .secureTextField
        }
        let controls = nativeFields().filter { $0.cell is NSSecureTextFieldCell }
        if let named = secure.first(where: { describes($0, text: "Frase del almacén") }) as? NSTextField,
           controls.contains(where: { $0 === named }) {
            return named
        }
        guard !secure.isEmpty else { return nil }
        if let named = controls.first(where: { $0.placeholderString == "Frase del almacén" }) { return named }
        // The locked form has one input. SwiftUI can expose its caption in a separate node.
        return secure.count == 1 && controls.count == 1 ? controls.first : nil
    }

    private func nativeFields() -> [NSTextField] {
        nativeViews(NSTextField.self).filter { $0.isEditable }
    }

    func nativeViews<T: NSView>(_ type: T.Type) -> [T] {
        guard let root = window.contentView else { return [] }
        var pending = [root]
        var views: [T] = []
        var visited = 0
        while let view = pending.popLast(), visited < 2_000 {
            visited += 1
            guard view.window === window, !view.isHiddenOrHasHiddenAncestor else { continue }
            if let matching = view as? T { views.append(matching) }
            pending.append(contentsOf: view.subviews)
        }
        return views
    }

    func assertMaskedInput(_ marker: String, field: NSTextField) throws {
        let cell = try XCTUnwrap(field.cell as? NSSecureTextFieldCell)
        XCTAssertTrue(cell.echosBullets, "El campo nativo debe ocultar el texto con puntos.")
        XCTAssertTrue(field.stringValue.isEmpty, "La frase no debe reaparecer después del reinicio.")
        // Set the value on this owned AppKit control. No keyboard, clipboard, or form submission.
        defer { field.stringValue = "" }
        field.stringValue = marker
        XCTAssertTrue(field.stringValue == marker, "El campo debe recibir un valor no vacío para probar su ocultación.")
        XCTAssertFalse((field.accessibilityValue() as? String)?.contains(marker) == true)
        assertPrivate(marker)
    }

    func assertPrivate(_ marker: String, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertFalse(elements().contains { node in
            [node.accessibilityLabel(), node.accessibilityTitle(), node.accessibilityValue() as? String,
             node.accessibilityValueDescription(), node.accessibilitySelectedText()].compactMap { $0 }
                .contains { $0.contains(marker) }
        }, "El árbol AX local no debe exponer el valor sintético.", file: file, line: line)
    }

    func waitFor<T>(_ description: String, inspectAX: Bool = true, file: StaticString = #filePath,
                    line: UInt = #line, locate: ([any NSAccessibilityProtocol]) -> T?) async throws -> T {
        let deadline = ContinuousClock.now.advanced(by: .seconds(6))
        var nextActivation = ContinuousClock.now.advanced(by: .milliseconds(500))
        var roles: [String: Int] = [:]
        var indicators: [String] = []
        while ContinuousClock.now < deadline {
            for _ in 0..<16 {
                guard let event = app.nextEvent(matching: .appKitDefined, until: .distantPast,
                                                inMode: .default, dequeue: true) else { break }
                app.sendEvent(event)
            }
            if !app.isActive, window.isVisible, ContinuousClock.now >= nextActivation {
                app.activate(ignoringOtherApps: true)
                nextActivation = ContinuousClock.now.advanced(by: .milliseconds(500))
            }
            if app.isActive, window.isVisible, app.keyWindow !== window { window.makeKey() }
            window.contentView?.layoutSubtreeIfNeeded()
            let current = inspectAX ? elements() : []
            if window.isVisible, let found = locate(current) { return found }
            roles = current.reduce(into: [:]) { counts, node in
                let role = node.accessibilityRole()?.rawValue ?? "unknown"
                let subrole = node.accessibilitySubrole()?.rawValue
                counts[subrole.map { "\(role)/\($0)" } ?? role, default: 0] += 1
            }
            indicators = ["Bloqueado", "Frase del almacén", "Desbloquear", "Desbloqueado", "Agregar referencia", "Credencial"]
                .filter { text in current.contains { describes($0, text: text) } }
            try await Task.sleep(for: .milliseconds(35))
        }
        let native = nativeFields()
        XCTFail("No se observó \(description). Visible=\(window.isVisible), controles=\(indicators), roles=\(roles), campos nativos=\(native.count), celdas seguras=\(native.filter { $0.cell is NSSecureTextFieldCell }.count)", file: file, line: line)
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
