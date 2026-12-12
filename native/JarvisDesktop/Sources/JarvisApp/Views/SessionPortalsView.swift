import AppKit
import DesktopCore
import SwiftUI

@MainActor
struct SessionPortalsView: View {
    let chat: ChatStore
    let isPresented: @MainActor () -> Bool
    @State private var store = PortalStore()

    private struct Selection: Hashable {
        let scope: SessionScope
        let contextKey: String
        let directory: String
    }

    private var selection: Selection? {
        guard chat.ready, !chat.isRecoveryOnly, !chat.isShuttingDown, !chat.handoffPreparing,
              chat.runtime.isActive, let selected = chat.selected, !selected.archived,
              let options = chat.launchOptions else { return nil }
        return Selection(scope: selected.scope, contextKey: chat.mcpSelectionKey, directory: options.state)
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Portales del chat").font(.title3.weight(.semibold))
                    Text("Abre una vista temporal de una ruta HTTP en este equipo.")
                        .font(.callout).foregroundStyle(.secondary)
                }

                if let selection {
                    if store.scope == selection.scope {
                        PortalLinksView(store: store, onOpen: { row in
                            Task { await store.openLink(row, open: openInBrowser) }
                        })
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
                } else {
                    Text("Selecciona un chat activo para gestionar sus enlaces.")
                        .font(.callout).foregroundStyle(.secondary)
                }
            }.padding()
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .task(id: selection) {
            if let selection { await observe(selection) }
        }
        .onDisappear { store.disconnect() }
    }

    private func openInBrowser(_ url: URL) -> Bool {
        NSWorkspace.shared.open(url)
    }

    private func observe(_ selection: Selection) async {
        let chat = chat, isPresented = isPresented
        let current: @MainActor () -> Bool = {
            isPresented() && chat.ready && chat.runtime.isActive && !chat.isShuttingDown
                && !chat.handoffPreparing && chat.selected?.scope == selection.scope
                && chat.selected?.archived == false && chat.mcpSelectionKey == selection.contextKey
        }
        guard current(), !Task.isCancelled else { return }
        let transport = LocalRPCClient(stateDirectory: selection.directory, runtime: chat.runtime)
        let identity = store.connect(PortalClient(transport: transport), scope: selection.scope, isCurrent: current)
        while current(), !Task.isCancelled {
            await store.refresh()
            do { try await Task.sleep(for: .seconds(5)) }
            catch { break }
        }
        store.disconnect(identity)
        await transport.close()
    }
}

@MainActor
private struct PortalLinksView: View {
    let store: PortalStore
    let onOpen: (PortalDescriptor) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Enlaces activos").font(.headline)
                Spacer()
                Button {
                    Task { await store.refresh() }
                } label: { Image(systemName: "arrow.clockwise") }
                    .disabled(store.isBusy)
                    .accessibilityLabel("Actualizar enlaces activos")
                    .help("Actualizar enlaces activos")
            }
            TimelineView(.periodic(from: .now, by: 1)) { timeline in
                let active = store.rows.filter { $0.expiresAt > timeline.date }
                if !active.isEmpty {
                    ForEach(active) { row in
                        PortalLinkRow(row: row, canInteract: !store.isBusy,
                            onOpen: { onOpen(row) }, onClose: { Task { await store.change(.close(row)) } })
                    }
                } else if store.hasLoaded {
                    Text("Este chat no tiene enlaces activos.").font(.callout).foregroundStyle(.secondary)
                } else if store.isBusy {
                    ProgressView("Consultando enlaces…").controlSize(.small)
                }
            }
        }
    }
}

private struct PortalLinkRow: View {
    let row: PortalDescriptor
    let canInteract: Bool
    let onOpen: () -> Void
    let onClose: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(verbatim: row.label).font(.subheadline.weight(.semibold))
            Text(verbatim: "127.0.0.1:\(row.port)\(row.path)")
                .font(.caption.monospaced()).lineLimit(2).truncationMode(.middle)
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
    @State private var resourceList = ""
    @State private var redirectList = ""

    private func paths(_ text: String) -> [String] {
        text.components(separatedBy: .newlines)
            .map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
    }

    private var resources: [String] { paths(resourceList) }
    private var redirects: [String] { paths(redirectList) }

    private var target: PortalTarget? {
        guard let port = Int(port), let seconds = Int(lifetime) else { return nil }
        return PortalTarget(label: label.trimmingCharacters(in: .whitespaces), port: port,
                            path: path, lifetimeSeconds: seconds, subresources: resources, redirects: redirects)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text("Nuevo enlace").font(.headline)
            Text("Elige el puerto local y la ruta exacta del servicio.")
                .font(.callout).foregroundStyle(.secondary)
            LabeledContent("Nombre") {
                TextField("Ej. Vista del servicio", text: $label).accessibilityLabel("Nombre del enlace")
            }
            LabeledContent("Puerto") {
                TextField("1024–65535", text: $port).accessibilityLabel("Puerto local del servicio")
            }
            LabeledContent("Ruta") {
                TextField("/", text: $path).accessibilityLabel("Ruta del servicio")
            }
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
}
