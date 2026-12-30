import AppKit
import DesktopCore
import Foundation
import SwiftUI
import XCTest
@testable import JarvisApp

@MainActor
final class NativeScreenIntegrationTests: XCTestCase {
    func testSignedScreenActionsRenderInTheExactKeyWindow() async throws {
        let service = try NativeSessionTestService()
        addTeardownBlock { try await service.close() }
        try await service.start()
        let client = service.client
        let rows = try await client.call("fixture.screen.sessions")
        let first = try XCTUnwrap(ChatSession(rows["first"]))
        let second = try XCTUnwrap(ChatSession(rows["second"]))
        let third = try XCTUnwrap(ChatSession(rows["third"]))
        let fourth = try XCTUnwrap(ChatSession(rows["fourth"]))
        let fifth = try XCTUnwrap(ChatSession(rows["fifth"]))
        let store = ChatStore(request: { method, params in
            guard method != "portal.link" else {
                XCTFail("Destacar el portal no permite obtener su enlace.")
                throw RPCFailure.invalidResponse
            }
            return try await client.call(method, params: params)
        })
        store.sessions = [first, second, third, fourth, fifth]
        XCTAssertEqual(Set(store.sessions.map(\.id)).count, 5)
        store.selectedID = first.id
        store.messages = [ChatMessage(id: "first-message", role: "assistant", text: "Transcripción de A")]
        store.ready = true
        store.automation.configure(service.worker)
        addTeardownBlock {
            let stopped = await store.automation.stop()
            XCTAssertTrue(stopped, "El trabajador debe confirmar su cierre.")
            await MainActor.run { store.runtime.retire() }
        }
        await store.automation.start()
        XCTAssertTrue(store.automation.connected, store.automation.errorMessage ?? "Trabajador desconectado.")

        let application = NSApplication.shared
        let previousPolicy = application.activationPolicy()
        XCTAssertTrue(application.setActivationPolicy(.regular))
        // XCTest drives the main run loop without entering NSApplication.run().
        // Finish AppKit launch before ordering a window in that process.
        if !NSRunningApplication.current.isFinishedLaunching {
            application.finishLaunching()
        }
        let hosting = NSHostingView(rootView: ContentView(store: store))
        let window = Self.makeWindow(title: "Jarvis · conversación de prueba", content: hosting)
        let other = Self.makeWindow(title: "Jarvis · ventana de control", content: NSView())
        defer {
            other.orderOut(nil)
            other.contentView = nil
            other.close()
            window.orderOut(nil)
            window.contentView = nil
            window.close()
            application.setActivationPolicy(previousPolicy)
        }
        try await present(window, in: application, store: store, description: "ventana de conversación activa") {
            store.screen.isCurrentWindow && store.screen.primary == first.scope
        }

        let status = try await invoke(client, source: first.scope, args: ["action": .string("status")])
        let viewID = try XCTUnwrap(store.screen.viewID)
        assertLayout(status, viewID: viewID, revision: store.screen.revision, primary: first.scope,
                     secondary: nil, focused: .primary)
        try await waitFor("una transcripción en la ventana original") {
            Self.transcriptFrames(in: hosting).count == 1
        }

        let split = try await invoke(client, source: first.scope, args: command("split_down", screen: store.screen,
            fields: ["target_session_id": .string(second.id), "target_temporary": .bool(second.temporary)]))
        assertLayout(split, viewID: viewID, revision: store.screen.revision, primary: first.scope,
                     secondary: second.scope, focused: .secondary)
        XCTAssertEqual(store.screen.secondary?.messages.map(\.text), ["Transcripción de B"])
        try await waitFor("dos transcripciones apiladas en la ventana original") {
            Self.hasStackedTranscripts(in: hosting)
        }

        let focus = try command("focus", screen: store.screen, fields: ["pane": .string("primary")])
        try await present(other, in: application, store: store, description: "ventana ajena activa") {
            window.isVisible && !store.screen.isCurrentWindow
        }
        let rejected = try await invoke(client, source: first.scope, args: focus, error: "screen_window_unavailable")
        XCTAssertEqual(rejected, .null)
        XCTAssertEqual(store.screen.focusedPane, .secondary)
        XCTAssertEqual(store.screen.viewID, viewID)
        XCTAssertEqual(store.screen.revision, focus["expected_revision"]?.integer)

        try await present(window, in: application, store: store, description: "restauración de la ventana exacta") {
            store.screen.isCurrentWindow
        }
        let focused = try await invoke(client, source: first.scope, args: focus)
        assertLayout(focused, viewID: viewID, revision: store.screen.revision, primary: first.scope,
                     secondary: second.scope, focused: .primary)
        XCTAssertEqual(store.screen.focusedPane, .primary)

        let primary = try await invoke(client, source: first.scope, args: command("navigate", screen: store.screen,
            fields: ["pane": .string("primary"), "target_session_id": .string(second.id),
                     "target_temporary": .bool(second.temporary)]))
        assertLayout(primary, viewID: viewID, revision: store.screen.revision, primary: second.scope,
                     secondary: second.scope, focused: .primary)
        XCTAssertEqual(store.selected?.scope, second.scope)
        XCTAssertEqual(store.messages.map(\.text), ["Transcripción de B"])

        let secondary = try await invoke(client, source: second.scope, args: command("navigate", screen: store.screen,
            fields: ["pane": .string("secondary"), "target_session_id": .string(first.id),
                     "target_temporary": .bool(first.temporary)]))
        assertLayout(secondary, viewID: viewID, revision: store.screen.revision, primary: second.scope,
                     secondary: first.scope, focused: .secondary)
        XCTAssertEqual(store.screen.secondary?.messages.first?.text, "Transcripción de A")
        XCTAssertEqual(store.selected?.scope, second.scope)
        try await waitFor("ambas transcripciones después de cambiar de chat") {
            Self.hasStackedTranscripts(in: hosting)
        }

        try await exerciseFourPanes(client, store: store, hosting: hosting, viewID: viewID,
                                    source: second.scope, other: first.scope,
                                    third: third.scope, fourth: fourth.scope,
                                    fifth: fifth.scope, controlWindow: other)
        let closed = try await invoke(client, source: second.scope, args: command("close_pane", screen: store.screen,
            fields: ["pane": .string("secondary")]))
        assertLayout(closed, viewID: viewID, revision: store.screen.revision, primary: second.scope,
                     secondary: nil, focused: .primary)
        try await waitFor("una sola transcripción después del cierre") {
            Self.transcriptFrames(in: hosting).count == 1
        }
        try await exercisePortalSelection(client, store: store, hosting: hosting, source: second.scope)
    }

    private func exercisePortalSelection(_ client: LocalRPCClient, store: ChatStore, hosting: NSView,
                                         source: SessionScope) async throws {
        let portals = PortalClient(transport: client)
        // Both reviews describe the same WebSocket endpoint. Select the second by its ID.
        let target = try XCTUnwrap(PortalTarget(label: "Portal QA", port: 8181, path: "/qa",
                                                lifetimeSeconds: 120, websocket: true))
        var opened: [PortalDescriptor] = []
        for _ in 0..<2 {
            let review = try await portals.review(scope: source, action: .open(target))
            guard case .opened(let row) = try await portals.decide(review, allow: true) else {
                return XCTFail("No se pudo crear el portal de prueba.")
            }
            opened.append(row)
        }
        let listed = try await portals.list(scope: source)
        XCTAssertEqual(listed, opened)
        let first = try XCTUnwrap(opened.first)
        let selected = try XCTUnwrap(opened.last)
        XCTAssertNotEqual(first.id, selected.id)
        let args = try command("show_surface", screen: store.screen, fields: [
            "surface": .string("portal"), "portal_id": .string(selected.id), "placement": .string("right")
        ])
        let layout = try await invoke(client, source: source, args: args)
        XCTAssertEqual(layout["portal_id"], .string(selected.id))
        XCTAssertEqual(layout["surface"], .string("portal"))
        XCTAssertEqual(layout["primary"], .object(source.params))
        XCTAssertEqual(store.screen.selectedPortal, selected)
        do {
            try await waitFor("una sola marca en el portal elegido de la ventana activa") {
                Self.portalMarkers(in: hosting) == ["jarvis.portal.selected." + selected.id]
            }
        } catch {
            let count = Self.portalMarkers(in: hosting).count
            XCTFail("Etiquetas de portal visibles: \(count). Ventana activa: \(hosting.window?.isKeyWindow == true).")
            throw error
        }
        let hidden = try await invoke(client, source: source, args: command("hide_surface", screen: store.screen,
            fields: ["surface": .string("portal")]))
        XCTAssertNil(hidden.object?["portal_id"])
        XCTAssertNil(store.screen.selectedPortal)
        for row in opened {
            let review = try await portals.review(scope: source, action: .close(row))
            let closed = try await portals.decide(review, allow: true)
            XCTAssertEqual(closed, .closed)
        }
    }

    private static func portalMarkers(in hosting: NSView) -> [String] {
        guard let window = hosting.window, window.isKeyWindow else { return [] }
        hosting.layoutSubtreeIfNeeded()
        var pending = [hosting]
        var markers: [String] = []
        while let view = pending.popLast() {
            guard !view.isHidden, view.alphaValue > 0 else { continue }
            pending.append(contentsOf: view.subviews)
            guard let label = view as? NSTextField, label.window === window,
                  let id = label.identifier?.rawValue, id.hasPrefix("jarvis.portal.selected."),
                  label.accessibilityIdentifier() == id, label.stringValue == "Enlace seleccionado",
                  !label.visibleRect.isEmpty else { continue }
            markers.append(id)
        }
        return markers
    }

    private func exerciseFourPanes(_ client: LocalRPCClient, store: ChatStore, hosting: NSView,
                                   viewID: String, source: SessionScope, other: SessionScope,
                                   third: SessionScope, fourth: SessionScope,
                                   fifth: SessionScope, controlWindow: NSWindow) async throws {
        @MainActor func apply(_ action: String, _ pane: ScreenPane,
                              target: SessionScope? = nil) async throws -> RPCValue {
            var fields: [String: RPCValue] = ["pane": .string(pane.rawValue)]
            if let target {
                fields["target_session_id"] = .string(target.sessionID)
                fields["target_temporary"] = .bool(target.temporary)
            }
            let args = try command(action, screen: store.screen, fields: fields)
            let state = try await invoke(client, source: source, args: args)
            XCTAssertEqual(state["view_id"].string, viewID)
            XCTAssertEqual(state["revision"].integer, try XCTUnwrap(args["expected_revision"]?.integer) + 1)
            XCTAssertEqual(state["primary"], .object(source.params))
            XCTAssertEqual(state["secondary"], .object(other.params))
            XCTAssertEqual(store.selected?.scope, source)
            XCTAssertEqual(store.screen.focusedPane.rawValue, state["focused_pane"].string)
            return state
        }
        _ = try await apply("split_right", .tertiary, target: third)
        let opened = try await apply("split_down", .quaternary, target: fourth)
        XCTAssertEqual(opened["additional_panes"]["tertiary"]["scope"], .object(third.params))
        XCTAssertEqual(opened["additional_panes"]["quaternary"]["scope"], .object(fourth.params))
        XCTAssertEqual(opened["focused_pane"].string, "quaternary")
        XCTAssertTrue(fourth.temporary)
        XCTAssertEqual(store.messages.first?.text, "Transcripción de B")
        XCTAssertEqual(store.screen.secondary?.messages.first?.text, "Transcripción de A")
        XCTAssertEqual(store.screen.references[.tertiary]?.reference.messages.map(\.text), ["Transcripción de C"])
        XCTAssertEqual(store.screen.references[.quaternary]?.reference.messages.map(\.text), ["Transcripción de D"])
        do {
            try await waitFor("cuatro regiones de conversación en la ventana vinculada") {
                Self.hasFourTranscripts(in: hosting)
            }
        } catch {
            print("Regiones de prueba", Self.regions(in: hosting), "ventana", hosting.bounds)
            throw error
        }
        // Even after focus returns to its original pane, a prior revision is stale.
        let stale = try command("close_pane", screen: store.screen, fields: ["pane": .string("quaternary")])
        let original = store.screen.references
        for pane in ScreenPane.allCases {
            let request = store.screen.focusRequest
            let focused = try await apply("focus", pane)
            XCTAssertEqual(store.screen.focusRequest, request + 1)
            XCTAssertEqual(focused["focused_pane"].string, pane.rawValue)
            XCTAssertEqual(focused["additional_panes"], opened["additional_panes"])
        }
        let revision = store.screen.revision
        let beforeRejection = store.screen.focusRequest
        let rejected = try await invoke(client, source: source, args: stale, error: "screen_context_changed")
        XCTAssertEqual(rejected, .null)
        XCTAssertEqual(store.screen.focusRequest, beforeRejection)
        XCTAssertEqual(store.screen.revision, revision)
        XCTAssertEqual(store.screen.references, original)
        XCTAssertEqual(store.screen.focusedPane, .quaternary)
        // A bare NSHostingView in XCTest can have no keyboard responder even
        // while key. Check the focus requests sent to the view here. The app's
        // actual keyboard target is measured via Accessibility in native QA.
        let focused = try await apply("focus", .tertiary)
        XCTAssertEqual(focused["focused_pane"].string, "tertiary")
        XCTAssertEqual(store.screen.focusRequest, beforeRejection + 1)
        let changed = try await apply("navigate", .quaternary, target: fifth)
        let requested = store.screen.focusRequest
        XCTAssertEqual(requested, beforeRejection + 2)
        XCTAssertEqual(changed["focused_pane"].string, "quaternary")
        XCTAssertEqual(changed["additional_panes"]["quaternary"]["scope"], .object(fifth.params))
        XCTAssertEqual(changed["additional_panes"]["tertiary"], opened["additional_panes"]["tertiary"])
        XCTAssertEqual(store.screen.references[.tertiary], original[.tertiary])
        XCTAssertEqual(store.screen.references[.secondary], original[.secondary])
        XCTAssertEqual(store.screen.references[.quaternary]?.reference.scope, fifth)
        XCTAssertEqual(store.screen.references[.quaternary]?.reference.messages.first?.text, "Transcripción de E")
        try await waitFor("cuatro transcripciones tras navegar solo en el cuarto panel") {
            Self.hasFourTranscripts(in: hosting)
        }
        let window = try XCTUnwrap(hosting.window)
        let navigated = store.screen.references
        try await present(controlWindow, in: NSApplication.shared, store: store,
                          description: "ventana de control tras navegar") {
            window.isVisible && !store.screen.isCurrentWindow
        }
        try await present(window, in: NSApplication.shared, store: store,
                          description: "la misma ventana con los cuatro chats") {
            store.screen.isCurrentWindow && Self.hasFourTranscripts(in: hosting)
        }
        let restored = try await invoke(client, source: source, args: ["action": .string("status")])
        XCTAssertEqual(restored, changed, "Recuperar la ventana no debe devolver el foco a C ni consumir revisión.")
        XCTAssertEqual(store.screen.references, navigated)
        XCTAssertEqual(store.screen.focusedPane, .quaternary)
        XCTAssertEqual(store.screen.focusRequest, requested, "Reactivar la ventana no debe emitir otra orden de foco.")
        XCTAssertEqual(store.messages.first?.text, "Transcripción de B")
        let docked = try await apply("dock_right", .quaternary)
        XCTAssertEqual(docked["additional_panes"]["quaternary"]["split"].string, "right")
        let middle = try await apply("close_pane", .tertiary)
        XCTAssertNil(middle["additional_panes"].object?["tertiary"])
        XCTAssertEqual(middle["additional_panes"]["quaternary"]["scope"], .object(fifth.params))
        XCTAssertEqual(middle["focused_pane"].string, "quaternary")
        let remaining = try await apply("close_pane", .quaternary)
        XCTAssertEqual(remaining["additional_panes"], .object([:]))
        XCTAssertEqual(remaining["focused_pane"].string, "primary")
    }

    private func command(_ action: String, screen: ScreenPresentation,
                         fields: [String: RPCValue]) throws -> [String: RPCValue] {
        var args = fields
        args["action"] = .string(action)
        args["view_id"] = .string(try XCTUnwrap(screen.viewID))
        args["expected_revision"] = .number(Double(screen.revision))
        return args
    }

    private func invoke(_ client: LocalRPCClient, source: SessionScope, args: [String: RPCValue],
                        error: String? = nil) async throws -> RPCValue {
        let message = String(decoding: try JSONEncoder().encode(RPCValue.object(args)), as: UTF8.self)
        var start = source.params
        start["message"] = .string(message)
        let started = try await client.call("runs.start", params: start)
        var query = source.params
        query["run_id"] = .string(try XCTUnwrap(started["run_id"].string))
        let approval = try await poll("revisión de screen") {
            let value = try await client.call("approvals.list", params: query)
            return value["approvals"].array?.first
        }
        XCTAssertEqual(approval["tool_name"].string, "screen")
        XCTAssertEqual(approval["arguments"], .object(args))
        var decision = source.params
        decision["approval_id"] = approval["approval_id"]
        decision["digest"] = approval["digest"]
        decision["allow"] = .bool(true)
        let approved = try await client.call("approvals.decide", params: decision)
        XCTAssertEqual(approved["accepted"], .bool(true))
        let receipt: RPCValue = try await poll("recibo asentado de screen") {
            let value = try await client.call("runs.get", params: query)
            let run = value["run"]
            guard ["completed", "failed", "cancelled", "interrupted"].contains(run["status"].string ?? "")
            else { return nil }
            return try XCTUnwrap(run["action_receipts"].array?.first)
        }
        XCTAssertEqual(receipt["succeeded"], .bool(error == nil))
        XCTAssertEqual(receipt["verified"], .bool(error == nil))
        XCTAssertEqual(receipt["effect_status"], .string("known"))
        XCTAssertEqual(receipt["error"].string, error)
        let operation = try XCTUnwrap(receipt["operation_id"].string)
        let trace = try await client.call("fixture.screen.receipt", params: ["operation_id": .string(operation)])
        XCTAssertEqual(trace["ack"]["accepted"], .bool(true))
        XCTAssertEqual(trace["ack"]["operation_id"], .string(operation))
        XCTAssertEqual(trace["ack"]["permits_replay"], .bool(false))
        XCTAssertEqual(trace["ack"]["result_sha256"], trace["result_sha256"])
        XCTAssertTrue(ManagementValidation.hash(trace["result_sha256"].string ?? ""))
        if error == nil {
            XCTAssertEqual(trace["result"]["action"], args["action"])
            XCTAssertEqual(trace["result"]["schema"].string, args["portal_id"] == nil
                           ? "jarvis.screen.v3" : "jarvis.screen.v4")
            let returned = try XCTUnwrap(trace["peer_output"].string)
            XCTAssertEqual(receipt["output_sha256"], .string(ManagementValidation.digest(returned)))
            let output = try JSONDecoder().decode(RPCValue.self, from: Data(returned.utf8))
            XCTAssertEqual(output["screen"], trace["result"]["screen"])
        } else {
            XCTAssertEqual(trace["result"]["error"].string, error)
        }
        return trace["result"]["screen"]
    }

    private func assertLayout(_ layout: RPCValue, viewID: String, revision: Int, primary: SessionScope,
                              secondary: SessionScope?, focused: ScreenPane,
                              file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertEqual(layout["view_id"].string, viewID, file: file, line: line)
        XCTAssertEqual(layout["revision"].integer, revision, file: file, line: line)
        XCTAssertEqual(layout["primary"], .object(primary.params), file: file, line: line)
        XCTAssertEqual(layout["secondary"], secondary.map { .object($0.params) } ?? .null, file: file, line: line)
        XCTAssertEqual(layout["split"], secondary == nil ? .null : .string("down"), file: file, line: line)
        XCTAssertEqual(layout["focused_pane"].string, focused.rawValue, file: file, line: line)
    }

    private func waitFor(_ description: String, condition: () -> Bool) async throws {
        _ = try await poll(description) { condition() ? true : nil }
    }

    private func present(_ window: NSWindow, in application: NSApplication, store: ChatStore,
                         description: String, condition: () -> Bool) async throws {
        window.contentView?.layoutSubtreeIfNeeded()
        window.makeKeyAndOrderFront(nil)
        var nextActivation = ContinuousClock.now
        let deadline = ContinuousClock.now.advanced(by: .seconds(8))
        while ContinuousClock.now < deadline {
            // Dispatch AppKit events for this test process, which has no call to run().
            for _ in 0..<16 {
                guard let event = application.nextEvent(matching: .appKitDefined, until: .distantPast,
                                                         inMode: .default, dequeue: true) else { break }
                application.sendEvent(event)
            }
            // A preceding fixture can leave a policy change in the event queue.
            // Retry activation only after draining it, within the original deadline.
            if !application.isActive, window.isVisible, ContinuousClock.now >= nextActivation {
                application.activate(ignoringOtherApps: true)
                nextActivation = ContinuousClock.now.advanced(by: .milliseconds(500))
            }
            if application.isActive, window.isVisible, application.keyWindow !== window { window.makeKey() }
            if application.isActive, application.keyWindow === window, window.isKeyWindow, condition() { return }
            window.contentView?.layoutSubtreeIfNeeded()
            try await Task.sleep(for: .milliseconds(25))
        }
        let running = NSRunningApplication.current
        let detail = "launch=\(running.isFinishedLaunching) active=\(application.isActive) "
            + "runningActive=\(running.isActive) key=\(window.isKeyWindow) appKeyMatches=\(application.keyWindow === window) "
            + "visible=\(window.isVisible) miniaturized=\(window.isMiniaturized) "
            + "viewBound=\(store.screen.viewID != nil) primaryMatches=\(store.screen.primary == store.selected?.scope) "
            + "focusRequest=\(store.screen.focusRequest) focusedPane=\(store.screen.focusedPane.rawValue)"
        XCTFail("No se observó \(description). \(detail)")
        throw RPCFailure.unavailable
    }

    private func poll<T>(_ description: String, value: () async throws -> T?) async throws -> T {
        let deadline = ContinuousClock.now.advanced(by: .seconds(8))
        while ContinuousClock.now < deadline {
            if let current = try await value() { return current }
            try await Task.sleep(for: .milliseconds(25))
        }
        throw ScreenObservationTimeout(description: "No se observó \(description).")
    }

    private struct ScreenObservationTimeout: Error, CustomStringConvertible {
        let description: String
    }

    private static func makeWindow(title: String, content: NSView) -> NSWindow {
        let window = NSWindow(contentRect: NSRect(x: 45, y: 65, width: 1040, height: 720),
            styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: true)
        window.isReleasedWhenClosed = false
        window.title = title
        window.contentView = content
        return window
    }

    private static func transcriptFrames(in root: NSView) -> [NSRect] {
        root.layoutSubtreeIfNeeded()
        var pending = [root]
        var result: [NSRect] = []
        while let view = pending.popLast() {
            guard !view.isHidden else { continue }
            if let scroll = view as? NSScrollView {
                let frame = root.convert(scroll.bounds, from: scroll)
                // The sidebar and composer are narrower or shorter than a transcript.
                if frame.width > root.bounds.width * 0.55 && frame.height > 120 {
                    result.append(frame)
                }
            }
            pending.append(contentsOf: view.subviews)
        }
        return result
    }

    private static func regions(in hosting: NSView) -> [ScreenPane: [NSRect]] {
        hosting.layoutSubtreeIfNeeded()
        var pending = [hosting]
        var result: [ScreenPane: [NSRect]] = [:]
        while let view = pending.popLast() {
            guard !view.isHidden, view.alphaValue > 0 else { continue }
            pending.append(contentsOf: view.subviews)
            guard let region = view as? ScreenTranscriptRegion.RegionView,
                  region.window === hosting.window,
                  let pane = ScreenPane.allCases.first(where: {
                      region.identifier?.rawValue == "jarvis.transcript." + $0.rawValue
                  }) else { continue }
            let rect = region.transcriptFrame.intersection(CGRect(origin: .zero, size: hosting.bounds.size))
            if !rect.isEmpty { result[pane, default: []].append(rect) }
        }
        return result
    }

    private static func hasFourTranscripts(in hosting: NSView) -> Bool {
        // Measure the displayed transcripts themselves. A scroll view may also
        // belong to the sidebar, composer, receipts or the whole workspace.
        let frames = regions(in: hosting)
        guard let window = hosting.window, window.isKeyWindow,
              frames.values.allSatisfy({ $0.count == 1 }),
              let primary = frames[.primary]?.first, let right = frames[.tertiary]?.first,
              let leftBottom = frames[.secondary]?.first,
              let rightBottom = frames[.quaternary]?.first else { return false }
        func above(_ upper: NSRect, _ lower: NSRect) -> Bool {
            // GeometryReader uses a top-left origin on both flipped and unflipped hosts.
            upper.maxY <= lower.minY + 1
        }
        return primary.maxX <= right.minX + 1 && leftBottom.maxX <= rightBottom.minX + 1
            && [primary, right].allSatisfy { above($0, leftBottom) && above($0, rightBottom) }
    }

    private static func hasStackedTranscripts(in hosting: NSView) -> Bool {
        let frames = transcriptFrames(in: hosting).sorted { $0.minY < $1.minY }
        guard frames.count == 2 else { return false }
        return abs(frames[0].minX - frames[1].minX) < 3
            && abs(frames[0].width - frames[1].width) < 3
            && frames[0].maxY <= frames[1].minY + 1
    }
}

@MainActor
final class NativeSessionTestService {
    let client: LocalRPCClient
    let worker: LocalRPCClient
    private let process = Process()
    private let directory: URL
    private let state: String
    var workspace: URL { URL(fileURLWithPath: state, isDirectory: true).appendingPathComponent("workspace") }
    private var launched = false

    init() throws {
        let environment = ProcessInfo.processInfo.environment
        guard let python = environment["JARVIS_DESKTOP_PYTHON"],
              let source = environment["JARVIS_DESKTOP_SOURCE"],
              let publicKey = environment["JARVIS_RPC_BOOTSTRAP_PUBLIC_KEY"],
              environment["JARVIS_RPC_CLIENT_KEY_FILE"] != nil else {
            throw XCTSkip("Ejecuta el caso con el supervisor Swift y su identidad sintética.")
        }
        directory = URL(fileURLWithPath: "/private/tmp", isDirectory: true)
            .appendingPathComponent("jarvis-screen-" + UUID().uuidString.prefix(8), isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false,
            attributes: [.posixPermissions: 0o700])
        state = directory.appendingPathComponent("profile").path
        client = LocalRPCClient(stateDirectory: state, timeout: 4)
        worker = LocalRPCClient(stateDirectory: state, timeout: 4)
        process.executableURL = URL(fileURLWithPath: python)
        process.arguments = ["-c", Self.script, state]
        process.environment = [
            "PATH": "/usr/bin:/bin", "HOME": directory.path, "TMPDIR": directory.path,
            "PYTHONPATH": [source, environment["JARVIS_DESKTOP_DEPENDENCIES"]].compactMap { $0 }.joined(separator: ":"),
            "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
            "JARVIS_RPC_BOOTSTRAP_PUBLIC_KEY": publicKey,
        ]
    }

    func start() async throws {
        try process.run()
        launched = true
        try await ServiceBootstrap.waitForHealth(stateDirectory: state, timeout: 8) { process.isRunning }
    }

    func close() async throws {
        await client.close()
        await worker.close()
        if launched {
            if process.isRunning { process.terminate() }
            let deadline = ContinuousClock.now.advanced(by: .seconds(5))
            while process.isRunning, ContinuousClock.now < deadline {
                try await Task.sleep(for: .milliseconds(25))
            }
            guard !process.isRunning else {
                XCTFail("El servicio sintético no confirmó su cierre.")
                return
            }
            XCTAssertEqual(process.terminationStatus, 0)
        }
        try FileManager.default.removeItem(at: directory)
    }

    private static let script = #"""
import asyncio
import hashlib
import json
import pathlib
import signal
import sys
from uuid import uuid4

from jarvis_core.service import JarvisService
from jarvis_core.tools import canonical_arguments


class ScreenPeer:
    def __init__(self):
        self.output = {}

    async def account_status(self):
        return {"connected": True, "mode": "chatgpt"}

    async def chat(self, message, *, on_tool_call, on_thread, **options):
        on_thread(options.get("thread_id") or "screen_test_" + uuid4().hex)
        result = await on_tool_call("screen", json.loads(message))
        receipt = json.loads(result["contentItems"][0]["text"])
        if receipt["succeeded"]:
            self.output[receipt["operation_id"]] = receipt["output"]
        return {"answer": "Acción de pantalla de prueba"}

    async def aclose(self):
        pass


async def main():
    peer = ScreenPeer()
    service = JarvisService(pathlib.Path(sys.argv[1]), peer)
    chats = {}
    for key, marker in zip(("first", "second", "third", "fourth", "fifth"), "ABCDE", strict=True):
        chat = service.store.create_session(f"Conversación de prueba {marker}", temporary=key == "fourth")
        service.store.append_message(chat.ref, "assistant", f"Transcripción de {marker}")
        chats[key] = {"session_id": chat.ref.session_id, "temporary": chat.ref.temporary,
                      "title": chat.title, "agent_id": chat.agent_id}
    completed = {}
    handler = service.server._handlers["automation.complete"]

    async def sessions(_):
        return chats

    async def complete(value):
        ack = await handler(value)
        result = value["result"]
        completed[value["operation_id"]] = {
            "ack": ack,
            "result": result,
            "result_sha256": hashlib.sha256(canonical_arguments(result).encode()).hexdigest(),
        }
        return ack

    async def receipt(value):
        operation = value["operation_id"]
        return {**completed[operation], "peer_output": peer.output.get(operation)}

    service.server._handlers.update({
        "automation.complete": complete,
        "fixture.screen.sessions": sessions,
        "fixture.screen.receipt": receipt,
    })
    done = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, done.set)
    try:
        await service.start()
        await done.wait()
    finally:
        await service.aclose()


asyncio.run(main())
"""#
}
