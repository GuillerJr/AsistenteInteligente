import AppKit
import DesktopCore
import SwiftUI

@MainActor
struct SessionPortalsView: View {
    let chat: ChatStore
    let ownsScreen: Bool
    let isPresented: @MainActor () -> Bool

    var body: some View {
        if let selection = PortalSelection(chat) {
            // A draft, its pending review and its transport belong to one chat and runtime.
            ScopedPortalsView(chat: chat, selection: selection, ownsScreen: ownsScreen, isPresented: isPresented)
                .id(selection)
        } else {
            Text("Selecciona un chat activo para gestionar sus enlaces.")
                .font(.callout).foregroundStyle(.secondary).padding()
        }
    }
}

private struct PortalSelection: Hashable {
    let scope: SessionScope
    let contextKey: String

    @MainActor init?(_ chat: ChatStore) {
        guard chat.ready, !chat.isRecoveryOnly, !chat.isShuttingDown, !chat.handoffPreparing,
              chat.runtime.isActive, let selected = chat.selected, !selected.archived else { return nil }
        scope = selected.scope
        contextKey = chat.mcpSelectionKey
    }
}

@MainActor
private struct ScopedPortalsView: View {
    let chat: ChatStore
    let selection: PortalSelection
    let ownsScreen: Bool
    let isPresented: @MainActor () -> Bool
    @State private var store = PortalStore()

    private var focused: PortalDescriptor? {
        guard ownsScreen, let target = chat.screen.selectedPortal, target.scope == selection.scope else { return nil }
        return target
    }

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    Text("Portales del chat").font(.title3.weight(.semibold))
                        .id("portal-top")
                    if store.scope == selection.scope {
                        PortalLinksView(store: store, focused: focused,
                            onRefresh: { Task { await refresh() } },
                            onExpire: { chat.screen.clearPortalSelection($0) },
                            onClose: { row in Task { await close(row) } })
                        Divider()
                        PortalCreationView(canCreate: chat.canChangeSession && !store.isBusy) { target in
                            Task { await store.change(.open(target), canChange: { chat.canChangeSession }) }
                        }
                        if let error = store.errorMessage {
                            Label(error, systemImage: "exclamationmark.circle")
                                .font(.callout).foregroundStyle(.orange)
                        }
                    } else {
                        ProgressView("Consultando enlaces…").controlSize(.small)
                    }
                }.padding()
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .onChange(of: ownsScreen ? chat.screen.portalFocusRequest : nil, initial: true) {
                guard focused != nil else { return }
                proxy.scrollTo("portal-top", anchor: .top)
                if store.hasLoaded { Task { await refresh() } }
            }
        }
        .task { await observe() }
        .onDisappear { store.disconnect() }
    }

    private func refresh() async {
        let request = chat.screen.portalFocusRequest
        let target = focused
        if await store.refresh(), let target, request == chat.screen.portalFocusRequest,
           !store.rows.contains(target) {
            chat.screen.clearPortalSelection(target)
        }
    }

    private func close(_ row: PortalDescriptor) async {
        await store.change(.close(row))
        if row == focused, store.scope == selection.scope, !store.rows.contains(row) {
            chat.screen.clearPortalSelection(row)
        }
    }

    private func observe() async {
        let chat = chat, isPresented = isPresented, selection = selection
        let current: @MainActor () -> Bool = {
            isPresented() && PortalSelection(chat) == selection
        }
        guard current(), !Task.isCancelled else { return }
        let identity = store.connect(chat.portalClient(), scope: selection.scope, isCurrent: current)
        while current(), !Task.isCancelled {
            await refresh()
            do { try await Task.sleep(for: .seconds(5)) }
            catch { break }
        }
        store.disconnect(identity)
    }
}

@MainActor
private struct PortalLinksView: View {
    let store: PortalStore
    let focused: PortalDescriptor?
    let onRefresh: () -> Void
    let onExpire: (PortalDescriptor) -> Void
    let onClose: (PortalDescriptor) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Enlaces activos").font(.headline)
                Spacer()
                Button(action: onRefresh) { Image(systemName: "arrow.clockwise") }
                    .disabled(store.isBusy)
                    .accessibilityLabel("Actualizar enlaces activos")
                    .help("Actualizar enlaces activos")
            }
            TimelineView(.periodic(from: .now, by: 1)) { timeline in
                let active = store.activeRows(prioritizing: focused, at: timeline.date)
                VStack(alignment: .leading, spacing: 10) {
                    if !active.isEmpty {
                        ForEach(active) { row in
                            PortalLinkRow(row: row, isFocused: row == focused, canInteract: !store.isBusy,
                                onOpen: { Task { await store.openLink(row, open: { NSWorkspace.shared.open($0) }) } },
                                onClose: { onClose(row) })
                        }
                    } else if store.hasLoaded {
                        Text("Este chat no tiene enlaces activos.").font(.callout).foregroundStyle(.secondary)
                    } else if store.isBusy {
                        ProgressView("Consultando enlaces…").controlSize(.small)
                    }
                }
                .onChange(of: focused.map { $0.expiresAt <= timeline.date }, initial: true) {
                    if let focused, focused.expiresAt <= timeline.date { onExpire(focused) }
                }
            }
        }
    }
}

/// Keep the visible label and its accessibility identity on the same native
/// view, even when SwiftUI groups or reorders the surrounding controls.
@MainActor
private struct SelectedPortalLabel: NSViewRepresentable {
    let portalID: String

    func makeNSView(context: Context) -> NSTextField {
        let label = NSTextField(labelWithString: "Enlace seleccionado")
        label.font = NSFont.systemFont(ofSize: NSFont.smallSystemFontSize, weight: .semibold)
        label.textColor = .labelColor
        return label
    }

    func updateNSView(_ label: NSTextField, context: Context) {
        let identifier = "jarvis.portal.selected." + portalID
        label.identifier = NSUserInterfaceItemIdentifier(identifier)
        label.setAccessibilityIdentifier(identifier)
    }
}

private struct PortalLinkRow: View {
    let row: PortalDescriptor
    let isFocused: Bool
    let canInteract: Bool
    let onOpen: () -> Void
    let onClose: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if isFocused {
                HStack(spacing: 4) {
                    Image(systemName: "scope").foregroundStyle(.tint).accessibilityHidden(true)
                    SelectedPortalLabel(portalID: row.id).fixedSize()
                }
            }
            Text(verbatim: row.label).font(.subheadline.weight(.semibold))
            if row.websocket {
                Text("WebSocket de solo lectura").font(.caption).foregroundStyle(.secondary)
            }
            Text(verbatim: "\(row.websocket ? "ws" : "http")://127.0.0.1:\(row.port)\(row.path)")
                .font(.caption.monospaced()).lineLimit(2).truncationMode(.middle)
            Text(verbatim: "ID · \(row.id)")
                .font(.caption.monospaced()).foregroundStyle(.secondary)
                .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            if !row.redirects.isEmpty {
                DisclosureGroup("Redirecciones en orden (\(row.redirects.count))") {
                    Text(verbatim: row.redirects.joined(separator: "\n"))
                        .font(.caption.monospaced()).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            if !row.subresources.isEmpty {
                DisclosureGroup("Recursos aprobados (\(row.subresources.count))") {
                    Text(verbatim: row.subresources.joined(separator: "\n"))
                        .font(.caption.monospaced()).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            Text("Caduca a las \(row.expiresAt, format: .dateTime.hour().minute().second())")
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Button("Abrir enlace", systemImage: "arrow.up.right.square", action: onOpen)
                    .accessibilityLabel("Abrir enlace \(row.label)")
                Button("Cerrar enlace…", role: .destructive, action: onClose)
                    .accessibilityLabel("Cerrar enlace \(row.label)")
            }.disabled(!canInteract)
        }
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(isFocused ? .isSelected : [])
        .padding(.vertical, 4)
    }
}

private struct PortalCreationView: View {
    let canCreate: Bool
    let onReview: (PortalTarget) -> Void
    @State private var label = ""
    @State private var port = ""
    @State private var path = "/"
    @State private var lifetime = "300"
    @State private var websocket = false
    @State private var resourceList = ""
    @State private var redirectList = ""

    private func paths(_ text: String) -> [String] {
        text.components(separatedBy: .newlines)
            .map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
    }

    private var resources: [String] { websocket ? [] : paths(resourceList) }
    private var redirects: [String] { websocket ? [] : paths(redirectList) }

    private var target: PortalTarget? {
        guard let port = Int(port), let seconds = Int(lifetime) else { return nil }
        return PortalTarget(label: label.trimmingCharacters(in: .whitespaces), port: port,
                            path: path, lifetimeSeconds: seconds, subresources: resources, redirects: redirects,
                            websocket: websocket)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text("Nuevo enlace").font(.headline)
            Picker("Vista", selection: $websocket) {
                Text("Página HTTP").tag(false)
                Text("Texto en vivo (WebSocket)").tag(true)
            }
            if websocket {
                Text("Solo lectura desde este equipo. \(PortalTarget.websocketLimits)")
                    .font(.callout).foregroundStyle(.secondary)
            } else {
                Text("Elige el puerto local y la ruta exacta del servicio.")
                    .font(.callout).foregroundStyle(.secondary)
            }
            LabeledContent("Nombre") {
                TextField("Ej. Vista del servicio", text: $label).accessibilityLabel("Nombre del enlace")
            }
            LabeledContent("Puerto") {
                TextField("1024–65535", text: $port).accessibilityLabel("Puerto local del servicio")
            }
            LabeledContent("Ruta") {
                TextField("/", text: $path).accessibilityLabel("Ruta del servicio")
            }
            if !websocket { httpRoutes }
            LabeledContent("Duración en segundos") {
                TextField("15–900", text: $lifetime).accessibilityLabel("Duración de 15 a 900 segundos")
            }
            Text("Usa una ruta que empiece por /, sin parámetros. Duración de 15 a 900 segundos.")
                .font(.caption).foregroundStyle(.secondary)
            Button("Revisar creación…") {
                if let target { onReview(target) }
            }.disabled(target == nil)
        }
        .textFieldStyle(.roundedBorder)
        .disabled(!canCreate)
    }

    private var httpRoutes: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text("Redirecciones opcionales").font(.subheadline.weight(.medium))
            TextField("/inicio", text: $redirectList, axis: .vertical)
                .lineLimit(1...4)
                .accessibilityLabel("Destinos de redirección en orden, uno por línea")
            if PortalTarget.validRedirects(redirects, path: path, resources: resources) {
                Text("Si el servicio redirige, indica hasta 4 destinos del mismo puerto, uno por línea. Si cambia el orden se cancela la carga.")
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                Label("Usa hasta 4 rutas distintas que empiecen por /, con un máximo de 160 caracteres. Omite la ruta inicial y los recursos.", systemImage: "exclamationmark.circle")
                    .font(.caption).foregroundStyle(.orange)
            }
            Text("Estilos e imágenes opcionales").font(.subheadline.weight(.medium))
            TextField("/estilos.css", text: $resourceList, axis: .vertical)
                .lineLimit(2...8)
                .accessibilityLabel("Rutas de estilos e imágenes, una por línea")
            if PortalTarget.validResources(resources, path: path) {
                Text("Para páginas HTML, añade hasta 8 rutas del mismo puerto, una por línea. Se admiten CSS, PNG y JPEG.")
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                Label("Revisa las rutas. Usa hasta 8 distintas de la página, sin repetir, de 160 caracteres como máximo. Empieza con / y termina en .css, .png, .jpg o .jpeg.", systemImage: "exclamationmark.circle")
                    .font(.caption).foregroundStyle(.orange)
            }
        }
    }
}
