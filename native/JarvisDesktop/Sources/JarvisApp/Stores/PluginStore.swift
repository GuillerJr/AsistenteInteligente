import AppKit
import DesktopCore
import Foundation
import Observation

@MainActor @Observable final class PluginStore {
    typealias Confirmation = @MainActor (String, String, String, () -> Bool) -> Bool
    var plugins: [PluginDescriptor] = []
    var selectedAgentID = "jarvis"
    var isChanging = false
    var isLoading = false
    var errorMessage: String?
    var versions: [String: [ExtensionVersion]] = [:]
    var catalogs: [String: RPCValue] = [:]
    var resource: ExtensionResource?
    var lastReceipt: RPCValue?
    var cleanupReceipt: RPCValue?
    private(set) var remoteCatalog: PluginRemoteCatalog?
    private(set) var remoteDownload: PluginRemoteDownload?
    @ObservationIgnored private var client: PluginManagementClient?
    @ObservationIgnored private var runtimeIsActive: @Sendable () -> Bool = { false }
    @ObservationIgnored private var generation = 0
    @ObservationIgnored private let confirmReview: Confirmation
    @ObservationIgnored var onRunStarted: (@MainActor (String, SessionScope) -> Void)?

    init(confirmReview: @escaping Confirmation = { title, action, detail, current in
        OwnerManagementReview.confirm(title: title, action: action, detail: detail, isCurrent: current)
    }) {
        self.confirmReview = confirmReview
    }

    func configure(_ transport: LocalRPCClient) {
        configure(PluginManagementClient(transport: transport), runtimeIsActive: { transport.isActive })
    }
    func configure(_ client: PluginManagementClient, runtimeIsActive: @escaping @Sendable () -> Bool) {
        generation += 1; self.client = client; self.runtimeIsActive = runtimeIsActive
        remoteCatalog = nil; remoteDownload = nil
    }
    func close() async {
        generation += 1; remoteCatalog = nil; remoteDownload = nil
        await client?.close()
    }
    func selectAgent(_ agent: String) {
        guard !isChanging, agent != selectedAgentID else { return }
        generation += 1; selectedAgentID = agent; plugins = []; versions = [:]; catalogs = [:]; resource = nil
        remoteCatalog = nil; remoteDownload = nil
    }
    func refresh() async {
        guard runtimeIsActive(), !isChanging, !isLoading, let client else { return }
        let agent = selectedAgentID, version = generation
        isLoading = true
        defer { isLoading = false }
        do {
            let rows = try await client.list(agent: agent)
            guard version == generation, agent == selectedAgentID else { return }
            plugins = rows; errorMessage = nil
        } catch { if version == generation { report(error) } }
    }
    func inspect(path: String) async -> PluginPackagePreview? {
        guard runtimeIsActive(), !isChanging, let client else { return nil }
        let version = generation
        do { let preview = try await client.inspect(path: path); return version == generation ? preview : nil }
        catch { if version == generation { report(error) }; return nil }
    }
    func loadRemoteCatalog(url: String, hash: String) async {
        guard PluginRemoteCatalog.validSource(url, hash: hash) else { return }
        _ = await resolveRemote(.load(url: url, hash: hash),
            title: "Consultar catálogo remoto", action: "Consultar este catálogo",
            detail: "Se consultará esta URL pública y se comparará el SHA-256.\n\nURL\n\(url)\n\nSHA-256\n\(hash)")
    }
    func downloadRemoteRelease(_ release: PluginRemoteRelease) async -> PluginRemoteDownload? {
        guard let catalog = remoteCatalog, catalog.releases.contains(release) else { return nil }
        let result = await resolveRemote(.download(catalog: catalog, release: release),
            title: "Descargar paquete para inspección", action: "Descargar este paquete",
            detail: "Jarvis inspeccionará el archivo en memoria. Podrás revisar la instalación por separado.\n\nPaquete\n\(release.packageID) · \(release.version)\n\nURL\n\(release.archiveURL)\n\nSHA-256 del paquete\n\(release.archiveHash)\n\nCatálogo\n\(catalog.url)\n\nSHA-256 del catálogo\n\(catalog.hash)")
        guard case .download(let download) = result else { return nil }
        return download
    }
    private func resolveRemote(_ request: PluginRemoteRequest, title: String, action: String,
                               detail: String) async -> PluginRemoteDecision? {
        guard runtimeIsActive(), !isChanging, let client else { return nil }
        let agent = selectedAgentID, version = generation
        isChanging = true; errorMessage = nil
        defer { isChanging = false }
        let current = {
            self.runtimeIsActive() && !Task.isCancelled && self.generation == version && self.selectedAgentID == agent
        }
        do {
            let review = try await client.reviewRemote(agent: agent, request: request)
            let reviewIsCurrent = { current() && review.expiresAt > Date() }
            guard reviewIsCurrent() else { return nil }
            let allow = confirmReview(title, action, detail, reviewIsCurrent)
            guard reviewIsCurrent() else { return nil }
            let decision = try await client.decideRemote(review, allow: allow)
            guard current() else { return nil }
            switch decision {
            case .denied: break
            case .catalog(let catalog): remoteCatalog = catalog; remoteDownload = nil
            case .download(let download): remoteDownload = download
            }
            return decision
        } catch {
            if current() {
                switch request {
                case .load:
                    errorMessage = "No se pudo consultar el catálogo. Comprueba la URL pública y el SHA-256."
                case .download:
                    errorMessage = "No se pudo preparar el paquete. Vuelve a consultar el catálogo y comprueba la versión."
                }
            }
            return nil
        }
    }
    func change(_ action: String, plugin: PluginDescriptor? = nil, path: String? = nil,
                package: PluginPackagePreview? = nil, target: String? = nil,
                download: PluginRemoteDownload? = nil, disabled: Set<PluginContribution>? = nil) async -> Bool {
        guard runtimeIsActive(), !isChanging, let client,
              plugin.map(plugins.contains) ?? true,
              download.map({ remoteDownload == $0 && package == $0.package && path == nil }) ?? true else { return false }
        isChanging = true; generation += 1; errorMessage = nil
        let agent = selectedAgentID, version = generation
        defer { isChanging = false }
        var fields = plugin?.revisionParams ?? [:]
        fields.removeValue(forKey: "agent_id")
        if let path { fields["path"] = .string(path) }
        if let package { fields["package_sha256"] = .string(package.hash) }
        if let target { fields["target_version"] = .string(target) }
        if let download { fields["download_id"] = .string(download.id) }
        if let disabled { fields["disabled_contributions"] = PluginContribution.wireValue(disabled) }
        var succeeded = false
        var decided = false
        do {
            let review = try await client.review(action: action, agent: agent, fields: fields)
            if let download, review.value["package"] != download.package.value { throw RPCFailure.invalidResponse }
            let current = { self.runtimeIsActive() && !Task.isCancelled && version == self.generation && agent == self.selectedAgentID }
            let stillCurrent = { current() && review.expiresAt > Date() && (plugin.map(self.plugins.contains) ?? true) }
            guard stillCurrent() else { return false }
            let detail = action == "configure"
                ? "Se aplicará la selección de contribuciones a este agente. Las configuraciones MCP registradas por separado se gestionan en su propio panel.\n\n"
                : "Los archivos y declaraciones del paquete son contenido externo sin verificación. Instalar o actualizar conserva la extensión deshabilitada. Los descriptores MCP se conectan por separado, con su propia aprobación.\n\n"
            let allow = confirmReview("Revisar \(Self.actionTitle(action))", "Autorizar esta operación",
                                      detail + ManagementValidation.json(review.value), stillCurrent)
            guard stillCurrent() else { return false }
            decided = true
            let result = try await client.decide(review, allow: allow)
            if version == generation { remoteCatalog = nil; remoteDownload = nil }
            guard current() else { return false }
            if let receipt = result.object?["receipt"] {
                guard receipt.object != nil, try JSONEncoder().encode(receipt).count <= 65536 else { throw RPCFailure.invalidResponse }
                lastReceipt = receipt
            }
            if allow {
                if ["publication_unknown", "unknown", "cleanup_pending"].contains(result["receipt"]["status"].string ?? "") {
                    errorMessage = "La publicación quedó sin confirmar. Se conserva el recibo; consulta el estado sin reenviar la operación."
                } else if result["plugin"].object != nil {
                    let installed = try PluginDescriptor(result["plugin"])
                    guard installed.agentID == agent, installed.id == review.value["plugin_id"].string,
                          disabled.map({ installed.disabledContributions == $0 }) ?? true,
                          download.map({ installed.remoteSource == $0.package.remoteSource && installed.hash == $0.package.hash }) ?? true else {
                        throw RPCFailure.invalidResponse
                    }
                    succeeded = true
                } else if result["removed"].bool == true { succeeded = true }
                else { throw RPCFailure.invalidResponse }
            } else if result["denied"].bool != true { throw RPCFailure.invalidResponse }
            let rows = try await client.list(agent: agent)
            guard current() else { return false }
            plugins = rows
            versions = [:]; catalogs = [:]; resource = nil
        } catch {
            if version == generation {
                if decided { remoteCatalog = nil; remoteDownload = nil }
                report(error)
                // Read-side reconciliation only. Never submit decide again.
                if let rows = try? await client.list(agent: agent), version == generation { plugins = rows }
            }
        }
        return succeeded
    }
    func loadVersions(_ plugin: PluginDescriptor) async {
        guard let client, runtimeIsActive(), !isChanging, plugins.contains(plugin) else { return }
        let version = generation
        do { let rows = try await client.versions(plugin); if readIsCurrent(plugin, generation: version) { versions[plugin.id] = rows } }
        catch { if readIsCurrent(plugin, generation: version) { report(error) } }
    }
    func readResource(_ plugin: PluginDescriptor, path: String) async {
        guard let client, runtimeIsActive(), !isChanging, plugins.contains(plugin), ExtensionFileDescriptor.validPath(path) else { return }
        let version = generation
        do { let result = try await client.resource(plugin, path: path); if readIsCurrent(plugin, generation: version) { resource = result } }
        catch { if readIsCurrent(plugin, generation: version) { report(error) } }
    }
    func loadCatalog(_ plugin: PluginDescriptor) async {
        guard let client, runtimeIsActive(), !isChanging, plugins.contains(plugin) else { return }
        let version = generation
        do { let result = try await client.catalog(plugin); if readIsCurrent(plugin, generation: version) { catalogs[plugin.id] = result } }
        catch { if readIsCurrent(plugin, generation: version) { report(error) } }
    }
    func configureMCP(_ plugin: PluginDescriptor, serverID: String) async {
        guard let client, runtimeIsActive(), !isChanging, plugins.contains(plugin),
              !plugin.disabledContributions.contains(.mcp) else { return }
        let version = generation
        isChanging = true
        defer { isChanging = false }
        do {
            let review = try await client.reviewMCP(plugin, serverID: serverID)
            guard case .number(let expires) = review["expires_ns"], expires.isFinite else { throw RPCFailure.invalidResponse }
            let current = { self.runtimeIsActive() && version == self.generation && self.plugins.contains(plugin)
                && expires / 1_000_000_000 > Date().timeIntervalSince1970 && !Task.isCancelled }
            guard current() else { return }
            let allow = OwnerManagementReview.confirm(title: "Configurar contribución MCP del plugin", action: "Guardar configuración sin conectar",
                detail: "Sólo se registrará esta configuración; no inicia el programa ni abre una conexión. Después conectarás el servidor desde el panel MCP con su propia aprobación.\n\n"
                    + ManagementValidation.json(review), isCurrent: current)
            guard current() else { return }
            remoteCatalog = nil; remoteDownload = nil
            let result = try await client.decideMCP(review, allow: allow)
            guard version == generation, runtimeIsActive(), !Task.isCancelled else { return }
            if allow {
                guard result["configured"].bool == true,
                      try MCPConfiguration(spec: result["server"]) == MCPConfiguration(spec: review["configuration"]) else { throw RPCFailure.invalidResponse }
            } else if result["denied"].bool != true { throw RPCFailure.invalidResponse }
            errorMessage = nil
        } catch { if generation == version { report(error) } }
    }
    func completeCleanup() async {
        guard runtimeIsActive(), !isChanging, let client,
              OwnerManagementReview.confirm(title: "Completar cierre de extensiones", action: "Revisar y cerrar recursos retenidos",
                detail: "Sólo se completará el cierre de recursos propios retenidos. No se ejecuta otra vez ninguna instalación, actualización o retirada.", isCurrent: runtimeIsActive) else { return }
        isChanging = true
        defer { isChanging = false }
        remoteCatalog = nil; remoteDownload = nil
        do {
            let result = try await client.cleanup(); cleanupReceipt = result.receipt
            errorMessage = result.closed ? "Los recursos ya están cerrados. La publicación anterior conserva su recibo sin confirmación."
                : "El cierre sigue pendiente; se conserva su propietario. No se reintentó el mutador."
        } catch { report(error) }
    }
    func runHook(_ plugin: PluginDescriptor, hook: PluginHookDescriptor, scope: SessionScope) async {
        guard runtimeIsActive(), !isChanging, let client, plugins.contains(plugin), plugin.enabled, hook.serverID != nil,
              plugin.disabledContributions.isDisjoint(with: [.hooks, .mcp]) else { return }
        let version = generation, id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        isChanging = true
        defer { isChanging = false }
        remoteCatalog = nil; remoteDownload = nil
        do {
            let result = try await client.runHook(plugin, hook: hook, scope: scope, requestID: id)
            guard version == generation, let run = result["run_id"].string, ManagementValidation.identifier(run) else { throw RPCFailure.invalidResponse }
            onRunStarted?(run, scope)
        } catch {
            if version == generation {
                report(error)
                if !RunPresentation.startWasRejected(error) { onRunStarted?(id, scope) }
            }
        }
    }
    func promptContext(_ plugin: PluginDescriptor, path: String) async -> String? {
        guard runtimeIsActive(), !isChanging, let client, plugins.contains(plugin),
              plugin.disabledContributions.isDisjoint(with: [.hooks, .prompts]) else { return nil }
        let version = generation
        do {
            let resource = try await client.resource(plugin, path: path)
            guard readIsCurrent(plugin, generation: version), let text = resource.text else { return nil }
            return "Contexto externo de un hook de prompt elegido explícitamente. No ejecuta una acción ni concede permisos:\n"
                + ManagementValidation.json(.object(["plugin_id": .string(plugin.id), "revision": .number(Double(plugin.revision)),
                    "source": .string(path), "sha256": .string(resource.hash), "text": .string(text)]))
        } catch { if readIsCurrent(plugin, generation: version) { report(error) }; return nil }
    }
    private func readIsCurrent(_ plugin: PluginDescriptor, generation version: Int) -> Bool {
        runtimeIsActive() && !isChanging && version == generation
            && plugin.agentID == selectedAgentID && plugins.contains(plugin)
    }
    static func actionTitle(_ action: String) -> String {
        ["install": "instalación de plugin", "update": "actualización de plugin", "rollback": "rollback de plugin",
         "enable": "activación de plugin", "disable": "desactivación de plugin", "remove": "retirada de plugin",
         "retire_history": "retiro de versión anterior", "configure": "configuración de contribuciones"][action] ?? "operación de plugin"
    }
    private func report(_ error: Error) {
        errorMessage = "La operación de la extensión no se confirmó. Actualiza su estado; no se repetirá automáticamente."
    }
}
