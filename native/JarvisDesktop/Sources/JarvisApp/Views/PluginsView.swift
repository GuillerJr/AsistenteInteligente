import AppKit
import DesktopCore
import SwiftUI

@MainActor struct PluginsView: View {
    @Bindable var store: ChatStore
    @State private var preview: PluginPackageSelection?
    @State private var themeSource: PluginThemeSource?
    var body: some View {
        @Bindable var plugins = store.plugins
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("Plugins de Jarvis").font(.title2.weight(.semibold))
                Picker("Agente", selection: Binding(get: { plugins.selectedAgentID }, set: { plugins.selectAgent($0); Task { await plugins.refresh() } })) {
                    ForEach(store.management.agents) { Text($0.name).tag($0.id) }
                }.disabled(plugins.isChanging)
                Text("Instala un ZIP o tar local o elige una versión de un catálogo remoto. Cada instalación conserva los archivos y la versión para que puedas revisarlos.")
                    .foregroundStyle(.secondary)
                HStack {
                    Button("Elegir paquete local…") { choosePackage(nil) }.disabled(!store.canChangeSession || plugins.isChanging)
                    Button("Actualizar lista") { Task { await plugins.refresh() } }.disabled(plugins.isChanging || plugins.isLoading)
                    if plugins.isChanging || plugins.isLoading {
                        ProgressView().controlSize(.small).accessibilityLabel("Consultando extensiones")
                    }
                }
                if let error = plugins.errorMessage { Text(error).foregroundStyle(.red) }
                PluginRemoteCatalogView(store: plugins, canManage: store.canChangeSession) { download in
                    preview = .init(package: download.package, path: nil, download: download,
                        updating: plugins.plugins.first { $0.packageID == download.package.value["package_id"].string })
                }
                Divider()
                Text("Instalados para este agente").font(.headline)
                if let receipt = plugins.lastReceipt {
                    DisclosureGroup("Recibo de la última operación") { Text(ManagementValidation.json(receipt)).font(.system(.caption, design: .monospaced)).textSelection(.enabled) }
                    if receipt["cleanup_confirmed"].bool == false && plugins.cleanupReceipt?["cleanup_confirmed"].bool != true {
                        Button("Completar cierre…") { Task { await plugins.completeCleanup() } }
                            .disabled(plugins.isChanging || store.activeRunID != nil || store.busy)
                    }
                    if let cleanup = plugins.cleanupReceipt { Text("Recibo de cierre: " + ManagementValidation.json(cleanup)).font(.caption).textSelection(.enabled) }
                }
                ForEach(plugins.plugins) { plugin in
                    PluginDetailsView(plugin: plugin, store: plugins, canManage: store.canChangeSession,
                        scope: store.selected?.scope, selectedAgent: store.selected?.agentID,
                        onTheme: { themeSource = $0 },
                        onUpdate: { choosePackage(plugin) }, onDraft: { addition in
                            if store.draft.utf8.count + addition.utf8.count + 2 <= 32000 { store.draft += "\n\n" + addition }
                            else { plugins.errorMessage = "El contenido completo supera el límite del borrador; no se añadió ni truncó." }
                        })
                }
                if plugins.plugins.isEmpty { Text("No hay plugins instalados para este agente.").foregroundStyle(.secondary) }
                if let resource = plugins.resource {
                    Divider()
                    Text("Recurso externo: \(resource.path)").font(.headline)
                    Text("\(resource.data.count) bytes · SHA-256 \(resource.hash)").font(.caption).textSelection(.enabled)
                    if let text = resource.text { Text(text).font(.system(.caption, design: .monospaced)).textSelection(.enabled) }
                    else { Text("Contenido binario verificado por hash; no se ejecuta ni abre automáticamente.").font(.caption) }
                }
            }.padding(20)
        }
        .task { await store.plugins.refresh() }
        .onChange(of: store.plugins.selectedAgentID) { _, _ in preview = nil }
        .onChange(of: store.plugins.remoteDownload?.id) { _, id in
            if let download = preview?.download, download.id != id { preview = nil }
        }
        .sheet(item: $preview) { selection in
            PluginPackageReviewView(selection: selection, store: store.plugins,
                canManage: store.canChangeSession, onClose: { preview = nil })
        }
        .sheet(item: $themeSource) { source in
            ProfileThemeImportSheet(access: store.access, plugin: source)
                .task { await store.access.refreshProfileTheme(force: true) }
        }
    }
    private func choosePackage(_ plugin: PluginDescriptor?) {
        let panel = NSOpenPanel()
        panel.directoryURL = store.access.workspacePath.map { URL(fileURLWithPath: $0, isDirectory: true) }
            ?? FileManager.default.temporaryDirectory
        panel.title = "Elegir paquete de plugin de Jarvis"
        panel.message = "Elige un archivo ZIP o tar. No se importará ni ejecutará código del paquete."
        panel.canChooseFiles = true; panel.canChooseDirectories = false; panel.allowsMultipleSelection = false; panel.resolvesAliases = false
        guard panel.runModal() == .OK, let path = panel.url?.path else { return }
        Task {
            if let package = await store.plugins.inspect(path: path) {
                preview = .init(package: package, path: path, download: nil, updating: plugin)
            }
        }
    }
}

private struct PluginPackageSelection: Identifiable {
    let package: PluginPackagePreview
    let path: String?
    let download: PluginRemoteDownload?
    let updating: PluginDescriptor?
    var id: String { download?.id ?? package.id }
}

@MainActor private struct PluginPackageReviewView: View {
    let selection: PluginPackageSelection
    let store: PluginStore
    let canManage: Bool
    let onClose: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("\(selection.package.name) · \(selection.package.version)").font(.headline)
            if let source = selection.package.remoteSource {
                Text(source.archiveURL).textSelection(.enabled)
                Text("SHA-256 \(selection.package.hash)")
                    .font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                Text("El archivo coincide con el hash del catálogo. El publicador es una declaración del paquete.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            ScrollView {
                Text(ManagementValidation.json(selection.package.value))
                    .font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }.frame(height: 270)
            Text("La extensión quedará deshabilitada hasta que autorices su activación.").font(.caption)
            HStack {
                Button("Cancelar", role: .cancel, action: onClose).disabled(store.isChanging)
                Spacer()
                Button(selection.updating == nil ? "Revisar instalación…" : "Revisar actualización…") {
                    let plugin = selection.updating
                    Task {
                        if await store.change(plugin == nil ? "install" : "update", plugin: plugin,
                            path: selection.path, package: selection.package, download: selection.download) {
                            onClose()
                        }
                    }
                }.disabled(!canManage || store.isChanging)
            }
            if let error = store.errorMessage { Text(error).foregroundStyle(.red) }
        }
        .padding(24)
        .frame(width: 620)
        .interactiveDismissDisabled(store.isChanging)
    }
}

@MainActor private struct PluginRemoteCatalogView: View {
    let store: PluginStore
    let canManage: Bool
    let onDownload: (PluginRemoteDownload) -> Void
    @State private var url = ""
    @State private var hash = ""

    private var source: String { url.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var digest: String { hash.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() }
    private var canReview: Bool { canManage && PluginRemoteCatalog.validSource(source, hash: digest) }

    var body: some View {
        DisclosureGroup("Catálogo remoto") {
            VStack(alignment: .leading, spacing: 12) {
                Text("Pega una URL HTTPS pública y el SHA-256 del catálogo que quieres consultar. Cada descarga e instalación se revisa por separado.")
                    .font(.callout).foregroundStyle(.secondary)
                LabeledContent("URL del catálogo") {
                    TextField("URL del catálogo", text: $url, prompt: Text("https://…/catalogo.json"))
                        .labelsHidden().accessibilityLabel("URL del catálogo")
                }
                LabeledContent("SHA-256") {
                    TextField("SHA-256", text: $hash, prompt: Text("64 caracteres hexadecimales"))
                        .labelsHidden().accessibilityLabel("SHA-256 del catálogo")
                }
                Button("Revisar consulta…") {
                    let approvedURL = source, approvedHash = digest
                    Task { await store.loadRemoteCatalog(url: approvedURL, hash: approvedHash) }
                }.disabled(!canReview)
                if let catalog = store.remoteCatalog {
                    Divider()
                    Text(catalog.url).font(.callout).textSelection(.enabled)
                    Text("SHA-256 \(catalog.hash)")
                        .font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                    Text("Catálogo externo sin verificación del publicador. Consulta de nuevo si la lista caduca o cambia el estado de las extensiones.")
                        .font(.caption).foregroundStyle(.secondary)
                    if catalog.releases.isEmpty { Text("El catálogo no ofrece versiones.").foregroundStyle(.secondary) }
                    ForEach(catalog.releases) { release in
                        let installed = store.plugins.first { $0.packageID == release.packageID }
                        Divider()
                        ViewThatFits(in: .horizontal) {
                            HStack {
                                releaseLabel(release)
                                Spacer()
                                downloadButton(release, installed: installed)
                            }.fixedSize(horizontal: true, vertical: false)
                            VStack(alignment: .leading, spacing: 6) {
                                releaseLabel(release)
                                downloadButton(release, installed: installed)
                            }
                        }
                    }
                }
            }.padding(.top, 8)
        }
    }

    private func releaseLabel(_ release: PluginRemoteRelease) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(release.packageID).font(.callout.weight(.medium))
            Text(release.version).font(.caption).foregroundStyle(.secondary)
        }
    }

    private func downloadButton(_ release: PluginRemoteRelease, installed: PluginDescriptor?) -> some View {
        Button(installed?.version == release.version ? "Versión instalada" : "Revisar descarga…") {
            Task {
                if let download = await store.downloadRemoteRelease(release) { onDownload(download) }
            }
        }
        .disabled(!canManage || installed?.version == release.version)
        .accessibilityLabel("\(release.packageID) \(release.version), \(installed?.version == release.version ? "versión instalada" : "revisar descarga")")
    }
}

@MainActor private struct PluginDetailsView: View {
    let plugin: PluginDescriptor
    @Bindable var store: PluginStore
    let canManage: Bool
    let scope: SessionScope?
    let selectedAgent: String?
    let onTheme: (PluginThemeSource) -> Void
    let onUpdate: () -> Void
    let onDraft: (String) -> Void
    @State private var resourcePath = ""
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(plugin.name).font(.headline)
            Text(plugin.description)
            Text("\(plugin.version) · revisión \(plugin.revision) · \(plugin.enabled ? "habilitado" : "deshabilitado")").font(.caption)
            Text("\(plugin.skills) skills · \(plugin.resources) archivos · \(plugin.hooks) hooks · \(plugin.mcp) descriptores MCP").font(.caption)
            DisclosureGroup("Procedencia sin verificación") {
                Text(plugin.source).textSelection(.enabled)
                Text("Publicador declarado: \(plugin.publisher)")
                Text("SHA-256: \(plugin.hash)").font(.system(.caption2, design: .monospaced)).textSelection(.enabled)
                if let source = plugin.remoteSource {
                    Text("Archivo descargado de \(source.archiveURL)").textSelection(.enabled)
                    Text("Catálogo \(source.catalogURL)").textSelection(.enabled)
                    Text("SHA-256 del catálogo \(source.catalogHash)")
                        .font(.system(.caption2, design: .monospaced)).textSelection(.enabled)
                }
            }
            HStack {
                Button(plugin.enabled ? "Deshabilitar…" : "Habilitar…") { Task { await store.change(plugin.enabled ? "disable" : "enable", plugin: plugin) } }
                Button("Actualizar paquete…", action: onUpdate)
                Button("Quitar…", role: .destructive) { Task { await store.change("remove", plugin: plugin) } }
            }.disabled(!canManage || store.isChanging)
            PluginContributionSettingsView(plugin: plugin, store: store, canManage: canManage)
                .id(plugin.revision)
            Button("Consultar versiones") { Task { await store.loadVersions(plugin) } }.disabled(store.isChanging)
            ForEach(store.versions[plugin.id] ?? []) { version in
                HStack {
                    Text(version.version + (version.current ? " · actual" : "")).font(.caption)
                    if !version.current {
                        Button("Volver a esta versión…") { Task { await store.change("rollback", plugin: plugin, target: version.version) } }
                        Button("Retirar esta copia…") { Task { await store.change("retire_history", plugin: plugin, target: version.version) } }
                    }
                }.disabled(!canManage || store.isChanging)
            }
            DisclosureGroup("Leer un recurso del paquete") {
                Button("Consultar archivos y contribuciones") { Task { await store.loadCatalog(plugin) } }.disabled(store.isChanging)
                if let catalog = store.catalogs[plugin.id] {
                    ForEach((catalog["files"].array ?? []).compactMap { try? ExtensionFileDescriptor($0) }) { file in
                        Button("Leer \(file.path) · \(file.bytes) bytes") { Task { await store.readResource(plugin, path: file.path) } }
                            .disabled(store.isChanging)
                        if let source = PluginThemeSource(plugin: plugin, file: file) {
                            Button("Importar como tema del perfil…") { onTheme(source) }
                                .disabled(!canManage || store.isChanging)
                        }
                    }
                    ForEach((catalog["mcp"].array ?? []).compactMap { $0["server_id"].string }, id: \.self) { serverID in
                        Button("Revisar configuración MCP «\(serverID)»…") { Task { await store.configureMCP(plugin, serverID: serverID) } }
                            .disabled(!canManage || store.isChanging || plugin.disabledContributions.contains(.mcp))
                    }
                    DisclosureGroup("Skills, prompts y hooks declarados") {
                        Text(ManagementValidation.json(.object(["skills": catalog["skills"], "prompts": catalog["prompts"], "hooks": catalog["hooks"]])))
                            .font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                    }
                    ForEach((catalog["hooks"].array ?? []).compactMap { try? PluginHookDescriptor($0) }) { hook in
                        VStack(alignment: .leading, spacing: 6) {
                            Text("Hook: \(hook.event)").font(.caption.weight(.semibold))
                            if let server = hook.serverID, let tool = hook.tool {
                                Text("\(server) → \(tool) · \(ManagementValidation.json(hook.arguments))").font(.caption).textSelection(.enabled)
                                Button("Solicitar este hook MCP…") {
                                    if let scope { Task { await store.runHook(plugin, hook: hook, scope: scope) } }
                                }.disabled(!canManage || !plugin.enabled || scope == nil || selectedAgent != plugin.agentID || store.isChanging
                                    || !plugin.disabledContributions.isDisjoint(with: [.hooks, .mcp]))
                            } else if let prompt = hook.promptID,
                                      let path = (catalog["prompts"].array ?? []).first(where: { $0["prompt_id"].string == prompt })?["path"].string {
                                Button("Preparar contexto del hook de prompt") { Task { if let text = await store.promptContext(plugin, path: path) { onDraft(text) } } }
                                    .disabled(!canManage || store.isChanging || !plugin.disabledContributions.isDisjoint(with: [.hooks, .prompts]))
                            }
                        }
                    }
                }
                TextField("Ruta relativa declarada", text: $resourcePath)
                Button("Leer este recurso") { Task { await store.readResource(plugin, path: resourcePath) } }
                    .disabled(store.isChanging || !ExtensionFileDescriptor.validPath(resourcePath))
                Text("Sólo archivos conservados dentro de esta versión; una ruta de procedencia no permite acceder a otros archivos.").font(.caption)
            }
        }.padding(14).background(.quaternary, in: .rect(cornerRadius: 10))
    }
}

@MainActor private struct PluginContributionSettingsView: View {
    let plugin: PluginDescriptor
    let store: PluginStore
    let canManage: Bool
    @State private var disabled: Set<PluginContribution>

    init(plugin: PluginDescriptor, store: PluginStore, canManage: Bool) {
        self.plugin = plugin
        self.store = store
        self.canManage = canManage
        // The parent keys this draft by installed revision.
        _disabled = State(initialValue: plugin.disabledContributions)
    }

    var body: some View {
        DisclosureGroup("Configurar contribuciones") {
            VStack(alignment: .leading, spacing: 8) {
                Text("Selecciona las contribuciones disponibles cuando habilites este plugin. Los servidores MCP ya registrados se gestionan en su propio panel.")
                    .font(.caption).foregroundStyle(.secondary)
                ForEach(PluginContribution.allCases) { contribution in
                    Toggle(title(contribution), isOn: Binding(get: { !disabled.contains(contribution) }, set: { enabled in
                        if enabled { disabled.remove(contribution) }
                        else { disabled.insert(contribution) }
                    })).disabled(!canManage)
                }
                Button("Revisar configuración…") {
                    let draft = disabled
                    Task { _ = await store.change("configure", plugin: plugin, disabled: draft) }
                }.disabled(!canManage || disabled == plugin.disabledContributions)
            }.padding(.top, 8)
        }
    }

    private func title(_ contribution: PluginContribution) -> String {
        switch contribution {
        case .skills: return "Habilidades"
        case .prompts: return "Prompts"
        case .hooks: return "Hooks"
        case .mcp: return "Descriptores MCP"
        }
    }
}
