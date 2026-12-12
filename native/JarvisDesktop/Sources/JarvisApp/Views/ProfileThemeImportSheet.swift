import DesktopCore
import SwiftUI
import UniformTypeIdentifiers

struct ProfileThemeImportSheet: View {
    let access: AccessStore
    var plugin: PluginThemeSource? = nil
    @Environment(\.dismiss) private var dismiss
    @State private var address = ""
    @State private var mode: ProfileThemeMode?
    @State private var chooseFile = false
    @State private var review: ProfileThemeImport?
    @State private var busy = false
    @State private var error: String?
    @State private var request: Task<Void, Never>?

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(review?.preview?.approvalTitle ?? (review == nil ? "Importar un tema" : "Revisar descarga"))
                .font(.title2.bold())
            if let plugin {
                VStack(alignment: .leading, spacing: 4) {
                    Text(verbatim: "\(plugin.plugin.packageID) · \(plugin.plugin.version)")
                        .font(.headline)
                    Text(verbatim: "\(plugin.plugin.agentID) · \(plugin.file.path)")
                        .font(.caption.monospaced()).textSelection(.enabled)
                    Text("Se guardará una copia en el perfil. El tema se conservará si retiras la extensión.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            if let review {
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        if let url = review.url {
                            Text(verbatim: url).font(.callout.monospaced()).textSelection(.enabled)
                        }
                        if let preview = review.preview, let hash = review.hash, let bytes = review.bytes {
                            ProfileThemeApprovalDetails(preview: preview)
                            Text("SHA-256 · \(bytes) bytes").font(.caption.bold())
                            Text(verbatim: hash).font(.caption.monospaced()).textSelection(.enabled)
                        } else {
                            Text("Jarvis leerá hasta 16 KiB de esta dirección pública, sin cookies ni redirecciones. Podrás ver ambas paletas y decidir si guardas el tema.")
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }.frame(maxWidth: .infinity, alignment: .leading)
                }.frame(height: review.preview == nil ? 132 : 355)
            } else {
                sources.disabled(busy)
            }
            if let error {
                Label(error, systemImage: "exclamationmark.triangle").foregroundStyle(.red)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Divider()
            HStack {
                if busy { ProgressView().controlSize(.small) }
                if let review {
                    TimelineView(.periodic(from: .now, by: 1)) { timeline in
                        let stale = review.expires <= timeline.date || access.profileTheme?.revision != review.revision
                        HStack {
                            Text(stale ? "Revisión caducada" : "Válida hasta \(review.expires.formatted(date: .omitted, time: .standard))")
                                .font(.caption).foregroundStyle(.secondary)
                            Spacer()
                            Button("Rechazar") { decide(review, allow: false) }.keyboardShortcut(.cancelAction)
                            Button(review.preview?.approvalButtonTitle ?? "Descargar para revisar") {
                                decide(review, allow: true)
                            }.buttonStyle(.borderedProminent).disabled(stale)
                        }
                    }
                } else {
                    Spacer()
                    Button("Cancelar") { dismiss() }.keyboardShortcut(.cancelAction)
                }
            }.disabled(busy)
        }
        .padding(22).frame(width: 490)
        .interactiveDismissDisabled(review != nil || busy)
        .onDisappear { request?.cancel() }
        .fileImporter(isPresented: $chooseFile, allowedContentTypes: [.json]) { result in
            switch result {
            case .success(let url):
                perform {
                    let file = try await Task.detached(priority: .userInitiated) {
                        let granted = url.startAccessingSecurityScopedResource()
                        defer { if granted { url.stopAccessingSecurityScopedResource() } }
                        return try MacDeviceFile(url: url, mode: .read).read()
                    }.value
                    try Task.checkCancellation()
                    return try await access.prepareThemeImport(file: file, mode: mode)
                }
            case .failure: error = "No se pudo abrir el archivo elegido."
            }
        }
    }

    private var sources: some View {
        VStack(alignment: .leading, spacing: 14) {
            if plugin == nil {
                Text("Elige un JSON de Jarvis de hasta 16 KiB con identificador y paletas clara y oscura. Podrás revisar los colores antes de guardarlo.")
                    .fixedSize(horizontal: false, vertical: true)
            }
            Picker("Al importar", selection: $mode) {
                Text("Guardar sin aplicar").tag(nil as ProfileThemeMode?)
                ForEach([ProfileThemeMode.system, .light, .dark], id: \.rawValue) {
                    Text("Aplicar · \($0.title)").tag(Optional($0))
                }
            }
            if let plugin {
                Button("Revisar tema del plugin…") {
                    perform { try await access.prepareThemeImport(plugin: plugin, mode: mode) }
                }
            } else {
                Button("Elegir archivo JSON…", systemImage: "doc") { chooseFile = true }
                Divider()
                Text("Desde una dirección pública").font(.headline)
                TextField("https://ejemplo.org/tema.json", text: $address)
                    .accessibilityLabel("Dirección HTTPS pública del tema")
                Button("Revisar dirección…") {
                    perform { try await access.prepareThemeImport(url: address, mode: mode) }
                }.disabled(address.isEmpty || address.utf8.count > 2048)
            }
        }
    }

    private func decide(_ ticket: ProfileThemeImport, allow: Bool) {
        perform { try await access.decideThemeImport(ticket, allow: allow) }
    }

    private func perform(_ work: @escaping @MainActor () async throws -> ProfileThemeImport?) {
        guard !busy else { return }
        busy = true
        error = nil
        request = Task { @MainActor in
            defer { busy = false }
            do {
                let next = try await work()
                try Task.checkCancellation()
                if let next { review = next }
                else { dismiss() }
            } catch is CancellationError {
                review = nil
                self.error = "La conexión cambió. Vuelve a elegir el tema."
            } catch {
                review = nil
                self.error = (error as? RPCFailure)?.localizedDescription
                    ?? "Elige un JSON local de tu cuenta. Los enlaces y archivos compartidos quedan excluidos."
                await access.refreshProfileTheme(force: true)
            }
        }
    }
}
