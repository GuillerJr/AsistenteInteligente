import AppKit
import DesktopCore
import Foundation
import Observation

enum GatewayActionReview: String {
    case restart, cleanup
    case restartService = "restart_service"
    case updateLocal = "update_local"
    case rollbackLocal = "rollback_local"

    init?(_ operation: ApprovalOperation) {
        guard operation.toolName == "gateway",
              let arguments = try? JSONDecoder().decode(RPCValue.self, from: Data(operation.argumentsJSON.utf8)),
              arguments.object?.count == 2, let action = arguments["action"].string,
              let generation = arguments["expected_generation"].string,
              ManagementValidation.identifier(generation), let review = Self(rawValue: action) else { return nil }
        if review == .restartService || review.isReleaseProposal {
            guard !operation.scope.temporary, operation.requesterClientID != nil else { return nil }
        }
        if review.isReleaseProposal && !operation.requiresFreshApproval { return nil }
        self = review
    }

    var isReleaseProposal: Bool { self == .updateLocal || self == .rollbackLocal }

    var requestButton: String? {
        switch self {
        case .restartService: "Crear solicitud de reinicio"
        case .updateLocal, .rollbackLocal: "Crear propuesta"
        default: nil
        }
    }

    var title: String {
        switch self {
        case .restart: "Reiniciar acceso remoto de este perfil"
        case .cleanup: "Limpiar acceso remoto de este perfil"
        case .restartService: "Solicitar el reinicio del servicio local"
        case .updateLocal: "Proponer una actualización local"
        case .rollbackLocal: "Proponer volver a la versión anterior"
        }
    }

    var detail: String {
        switch self {
        case .restart: "Interrumpirá las conexiones de nodos y volverá a abrir el mismo destino."
        case .cleanup: "Intentará cerrar el recurso de red retenido. El acceso seguirá apagado."
        case .restartService:
            "Esta aprobación solo crea una solicitud que caduca en cinco minutos. Cuando termine el turno, mantén seleccionado este chat y abre Ajustes → Servicio → Consultar solicitud. Reiniciar requiere otra confirmación y perderás las conexiones y credenciales en memoria."
        case .updateLocal, .rollbackLocal:
            "La propuesta caduca en cinco minutos. Al terminar el turno, abre Ajustes → Recuperación desde este chat. Allí eliges los archivos y revisas el respaldo. Cambiar de versión requiere otra aprobación."
        }
    }
}

@MainActor @Observable
final class AccessStore {
    var tools: [ToolDescriptor] = []
    var approvals: [ApprovalOperation] = []
    struct MediaApprovalDetail: Equatable {
        let text: String
        let isPublicPDFInspection: Bool
        var githubAttachment: MediaAttachment?
    }
    private(set) var mediaApprovalDetails: [String: MediaApprovalDetail] = [:]
    private(set) var profileTheme: ProfileThemeStatus?
    var workspacePath: String?
    var workspacePrivateDefault = false
    var workspaceAvailable = false
    var workspaceError: String?
    var documents: [MemoryDocument] = []
    var matches: [MemoryMatch] = []
    var memoryQuery = "" {
        didSet {
            if memoryQuery != oldValue {
                matches = []; verifiedCitations = []; memorySearchHasMore = false
                memorySearchHasResponse = false; errorMessage = nil
            }
        }
    }
    var memoryMode = ""
    var memoryQueryMode = MemoryRecallMode.lexical {
        didSet {
            if memoryQueryMode != oldValue {
                memoryGeneration += 1; matches = []; verifiedCitations = []
                memorySearchHasMore = false; isLoadingMemory = false; errorMessage = nil
                memorySearchHasResponse = false
            }
        }
    }
    var memorySearchHasMore = false
    var memorySearchHasResponse = false
    var verifiedCitations: Set<String> = []
    var errorMessage: String?
    var isLoadingMemory = false
    var isChangingWorkspace = false
    var decidingIDs: Set<String> = []
    var hasMoreDocuments = false
    var memoryEnabled = false
    var toolsEnabled = false

    @ObservationIgnored private var client: LocalRPCClient?
    @ObservationIgnored private var request: MaintenanceClient.Request?
    @ObservationIgnored private var context: SessionScope?
    @ObservationIgnored private var documentOffset = 0
    @ObservationIgnored private var memoryGeneration = 0
    @ObservationIgnored private var contextGeneration = 0
    @ObservationIgnored private var themeConnectionGeneration = 0
    @ObservationIgnored private var themeReadsInFlight = 0
    @ObservationIgnored private var themeReadAfter = ContinuousClock.now

    init(request: MaintenanceClient.Request? = nil) { self.request = request }
    func configure(client: LocalRPCClient) {
        resetThemeConnection()
        self.client = client
    }

    func close() async {
        resetThemeConnection()
        let closing = client
        client = nil
        await closing?.close()
    }

    private func resetThemeConnection() {
        themeConnectionGeneration += 1
        themeReadsInFlight = 0
        themeReadAfter = .now
        profileTheme = nil
    }

    private func readProfileTheme() async throws -> ProfileThemeStatus {
        let generation = themeConnectionGeneration
        let theme = try await ProfileThemeStatus(rpc("themes.status"))
        guard generation == themeConnectionGeneration, !Task.isCancelled else { throw CancellationError() }
        if let previous = profileTheme {
            guard theme.revision > previous.revision || theme == previous else {
                throw RPCFailure.invalidResponse
            }
        }
        if profileTheme != theme { profileTheme = theme }
        return theme
    }

    func refreshProfileTheme(force: Bool = false) async {
        if !force {
            guard themeReadsInFlight == 0, ContinuousClock.now >= themeReadAfter else { return }
        }
        let generation = themeConnectionGeneration
        themeReadsInFlight += 1
        themeReadAfter = .now.advanced(by: .seconds(8))
        defer { if generation == themeConnectionGeneration { themeReadsInFlight -= 1 } }
        _ = try? await readProfileTheme()
    }

    func themePreview(_ operation: ApprovalOperation) -> ProfileThemeReview.Preview? {
        guard let profileTheme, operation.scope == context else { return nil }
        return operation.profileThemeReview?.preview(in: profileTheme)
    }

    func prepareThemeImport(file: Data? = nil, url: String? = nil,
                            plugin: PluginThemeSource? = nil, mode: ProfileThemeMode?) async throws -> ProfileThemeImport {
        guard let status = profileTheme, [file != nil, url != nil, plugin != nil].filter({ $0 }).count == 1
        else { throw RPCFailure.unavailable }
        let generation = themeConnectionGeneration
        var params: [String: RPCValue] = ["expected_revision": .number(Double(status.revision)),
            "mode": mode.map { .string($0.rawValue) } ?? .null]
        if let file {
            guard (1...ProfileThemeImport.limit).contains(file.count) else { throw RPCFailure.oversized }
            params["file_base64"] = .string(file.base64EncodedString())
        }
        if let url { params["url"] = .string(url) }
        if let plugin { params["plugin"] = plugin.parameters }
        let response = try await rpc("themes.import.review", params)
        guard generation == themeConnectionGeneration, status == profileTheme, !Task.isCancelled
        else { throw CancellationError() }
        return try ProfileThemeImport(response["review"], status: status, url: url, mode: mode,
                                      fileHash: file.map(MacDeviceFile.digest), plugin: plugin)
    }

    func decideThemeImport(_ review: ProfileThemeImport, allow: Bool) async throws -> ProfileThemeImport? {
        let generation = themeConnectionGeneration
        guard let status = profileTheme, !Task.isCancelled,
              !allow || (review.revision == status.revision && review.expires > Date())
        else { throw RPCFailure.remote(-32011, "Vuelve a revisar el tema antes de continuar.") }
        let result = try await rpc("themes.import.decide", review.decision(allow: allow))
        guard generation == themeConnectionGeneration, !Task.isCancelled else { throw CancellationError() }
        if !allow {
            guard result["denied"].bool == true else { throw RPCFailure.invalidResponse }
            return nil
        }
        guard let preview = review.preview else {
            guard status == profileTheme else { throw RPCFailure.invalidResponse }
            return try ProfileThemeImport(result["review"], status: status, url: review.url,
                                          mode: review.mode, afterDownload: true)
        }
        let current = try await readProfileTheme()
        guard let id = preview.id, result["saved"].bool == true, result["id"].string == id,
              result["sha256"].string == review.hash, current.revision == status.revision + 1,
              result["revision"].integer == current.revision, current.themes[id] == preview.definition,
              current.selectedID == (preview.apply ? id : status.selectedID),
              current.mode == (review.mode ?? status.mode)
        else { throw RPCFailure.remote(-32011, "Comprueba la apariencia actual antes de volver a importar.") }
        return nil
    }

    func setContext(_ scope: SessionScope?) {
        if scope != context {
            contextGeneration += 1
            context = scope
            approvals = []; mediaApprovalDetails = [:]; documents = []; matches = []; verifiedCitations = []
            documentOffset = 0; memoryGeneration += 1
            isLoadingMemory = false; hasMoreDocuments = false
            memoryQuery = ""; memoryQueryMode = .lexical; memorySearchHasMore = false; memorySearchHasResponse = false; errorMessage = nil
            workspacePath = nil; workspaceAvailable = false; workspacePrivateDefault = false; workspaceError = nil
        }
    }

    private func rpc(_ method: String, _ params: [String: RPCValue] = [:]) async throws -> RPCValue {
        if let request { return try await request(method, params) }
        guard let client else { throw RPCFailure.unavailable }
        return try await client.call(method, params: params)
    }

    func refreshCapabilities(_ capabilities: RPCValue) {
        toolsEnabled = capabilities["tools"].bool == true
        memoryEnabled = capabilities["memory"].bool == true
    }

    func refreshCatalog() async throws {
        let generation = contextGeneration, selected = context
        let result = try await rpc("tools.list")
        guard let values = result["tools"].array else { throw RPCFailure.invalidResponse }
        let descriptions = try values.map(ToolDescriptor.init)
        guard Set(descriptions.map(\.name)).count == descriptions.count else { throw RPCFailure.invalidResponse }
        let workspace = try await rpc("workspace.get", selected?.params ?? [:])
        guard workspace["workspace"].object != nil else { throw RPCFailure.invalidResponse }
        let path: String?
        if case .null = workspace["workspace"]["path"] { path = nil }
        else if let value = workspace["workspace"]["path"].string, value.hasPrefix("/") { path = value }
        else { throw RPCFailure.invalidResponse }
        guard let available = workspace["workspace"]["available"].bool,
              let privateDefault = workspace["workspace"]["private_default"].bool else { throw RPCFailure.invalidResponse }
        guard generation == contextGeneration, context == selected, !Task.isCancelled else { return }
        tools = descriptions
        workspaceAvailable = available; workspacePrivateDefault = privateDefault
        workspaceError = workspace["workspace"]["error"].string
        if path != workspacePath {
            documents = []; matches = []; verifiedCitations = []; memoryQuery = ""
            documentOffset = 0; memoryGeneration += 1; isLoadingMemory = false
            memoryQueryMode = .lexical; memorySearchHasMore = false; memorySearchHasResponse = false
        }
        workspacePath = path
    }

    func refreshApprovals(runID: String?) async throws {
        guard let scope = context, toolsEnabled else { approvals = []; return }
        let generation = contextGeneration
        var parameters = scope.params
        if let runID { parameters["run_id"] = .string(runID) }
        let result = try await rpc("approvals.list", parameters)
        guard let values = result["approvals"].array else { throw RPCFailure.invalidResponse }
        let operations = try values.map { try ApprovalOperation($0, expectedScope: scope, expectedRunID: runID) }
        guard Set(operations.map(\.id)).count == operations.count else { throw RPCFailure.invalidResponse }
        var details: [String: MediaApprovalDetail] = [:]
        for operation in operations where ["media_inspect", "telegram_send_attachment"].contains(operation.toolName)
            || operation.githubReview?.upload?.attachmentID != nil {
            if let detail = try? await attachmentApprovalDetail(operation) { details[operation.id] = detail }
        }
        if operations.contains(where: { $0.profileThemeReview != nil }) {
            await refreshProfileTheme()
        }
        if context == scope, generation == contextGeneration, !Task.isCancelled {
            approvals = operations; mediaApprovalDetails = details
        }
    }

    func hasGitHubRequest(scope: SessionScope?, runID: String?, now: Date) -> Bool {
        guard let scope, scope == context, let runID else { return false }
        return approvals.contains { operation in
            operation.scope == scope && operation.runID == runID
                && ["github_pull_request", "github_publish", "github_repository_review"].contains(operation.toolName)
                && !decidingIDs.contains(operation.id) && !operation.isExpired(at: now)
        }
    }

    func mayApprove(_ operation: ApprovalOperation) -> Bool {
        if operation.toolName == "github_publish" {
            guard let review = operation.githubReview else { return false }
            guard let upload = review.upload, upload.attachmentID != nil else { return true }
            guard let file = mediaApprovalDetails[operation.id]?.githubAttachment else { return false }
            return file.scope == operation.scope && upload.matches(file)
        }
        if operation.toolName == "gateway" { return GatewayActionReview(operation) != nil }
        if operation.isTelegramConversation { return operation.telegramDestination != nil }
        if operation.toolName == "nodes" { return operation.nodeDestination != nil }
        if operation.toolName == PDFDownloadReview.toolName { return operation.pdfDownloadReview != nil }
        if operation.toolName == SessionsToolReview.toolName { return operation.sessionsReview != nil }
        if operation.toolName == SessionSendReview.toolName { return operation.sessionSendReview != nil }
        if operation.toolName == SessionYieldReview.toolName { return operation.sessionYieldReview != nil }
        if operation.toolName == SkillWorkshopReview.toolName { return operation.skillWorkshopReview != nil }
        if operation.toolName == SubagentControlReview.toolName { return operation.subagentControlReview != nil }
        if operation.toolName == ProfileThemeReview.toolName { return themePreview(operation) != nil }
        if operation.toolName == LocalSpeechReview.toolName { return operation.localSpeechReview != nil }
        if operation.toolName == WebSearchReview.toolName { return operation.webSearchReview != nil }
        if operation.toolName == PortalToolReview.toolName {
            return PortalToolReview(argumentsJSON: operation.argumentsJSON) != nil
        }
        if operation.toolName == ScreenLayoutRequest.toolName {
            return ScreenLayoutRequest(argumentsJSON: operation.argumentsJSON) != nil
        }
        if operation.toolName == WorkspacePatchReview.toolName {
            return WorkspacePatchReview(argumentsJSON: operation.argumentsJSON) != nil
        }
        if DesktopSequenceReview.supports(operation.toolName) { return DesktopSequenceReview(operation) != nil }
        return !["media_inspect", "telegram_send_attachment"].contains(operation.toolName)
            || mediaApprovalDetails[operation.id] != nil
    }

    private func attachmentApprovalDetail(_ operation: ApprovalOperation) async throws -> MediaApprovalDetail {
        let args = try JSONDecoder().decode(RPCValue.self, from: Data(operation.argumentsJSON.utf8))
        guard let id = args["attachment_id"].string, let hash = args["sha256"].string else { throw RPCFailure.invalidResponse }
        let response = try await rpc("media.list", operation.scope.params)
        guard let rows = response["attachments"].array else { throw RPCFailure.invalidResponse }
        let attachments = try rows.map(MediaAttachment.init)
        guard let file = attachments.first(where: { $0.id == id && $0.sha256 == hash && $0.scope == operation.scope && !$0.revoked }) else { throw RPCFailure.invalidResponse }
        if operation.toolName == "github_publish" {
            guard operation.githubReview?.upload?.matches(file) == true,
                  attachments.filter({ $0.id == id }).count == 1 else { throw RPCFailure.invalidResponse }
            return MediaApprovalDetail(text: "Adjunto comprobado en este chat.", isPublicPDFInspection: false,
                                       githubAttachment: file)
        }
        var detail = "Archivo: \(file.name) · \(file.bytes) bytes\nSHA-256: \(file.sha256)"
        if let source = file.sourceURL { detail += "\nDescargado de \(source)" }
        if operation.toolName == "telegram_send_attachment" {
            guard let arguments = args.object,
                  Set(arguments.keys).isSubset(of: ["attachment_id", "sha256", "caption", "delivery"]),
                  ManagementValidation.identifier(id), ManagementValidation.hash(hash) else { throw RPCFailure.invalidResponse }
            let delivery: String
            if let value = arguments["delivery"] {
                guard let mode = value.string, ["document", "voice"].contains(mode) else { throw RPCFailure.invalidResponse }
                delivery = mode
            } else { delivery = "document" }
            let caption: String
            if let value = arguments["caption"] {
                guard let text = value.string, !text.contains("\0"), text.utf8.count <= 4096,
                      text.utf16.count <= 1024 else { throw RPCFailure.invalidResponse }
                caption = text
            } else { caption = "" }
            guard delivery != "voice" || (file.kind == "audio" && file.mime == "audio/ogg") else { throw RPCFailure.invalidResponse }
            let target = try await rpc("telegram.destination", ["session_id": .string(operation.scope.sessionID), "run_id": .string(operation.runID)])
            guard target["session_id"] == .string(operation.scope.sessionID), target["run_id"] == .string(operation.runID),
                  let chat = target["chat_id"].integer, chat != 0,
                  let kind = target["chat_type"].string, ["private", "group", "supergroup"].contains(kind),
                  let message = target["message_id"].integer, message > 0,
                  target["maximum_attachment_bytes"].integer == 5 * 1024 * 1024,
                  file.bytes <= 5 * 1024 * 1024 else { throw RPCFailure.invalidResponse }
            let thread = target["message_thread_id"].integer.map(String.init) ?? "sin tema"
            detail += "\nFormato de envío: \(delivery == "voice" ? "nota de voz Ogg/Opus" : "archivo")."
            if delivery == "voice" { detail += "\nAntes del envío se comprobará Opus y el límite de 120 segundos; si no cumple, no se enviará." }
            detail += caption.isEmpty ? "\nTexto adjunto: sin texto." : "\nTexto adjunto literal: «\(caption)»"
            detail += "\nDestino fijado: Telegram \(kind), chat \(chat), tema \(thread), respuesta al mensaje \(message).\nSe enviarán los bytes de este archivo; una respuesta de Telegram no acredita su lectura por el destinatario."
        } else {
            detail += "\nJarvis prepara el archivo en este Mac. El texto embebido y las vistas de páginas, imágenes o fotogramas podrán enviarse a Codex para su interpretación. No usa OCR local ni envía audio para transcribir. No ejecuta macros o enlaces ni verifica la veracidad del contenido."
        }
        return MediaApprovalDetail(text: detail,
                                   isPublicPDFInspection: operation.toolName == "media_inspect" && file.sourceURL != nil)
    }

    static func requiresFreshApproval(_ name: String) -> Bool {
        if [WorkspacePatchReview.toolName, PDFDownloadReview.toolName,
            PortalToolReview.toolName, ScreenLayoutRequest.toolName,
            SessionsToolReview.toolName, SessionSendReview.toolName,
            SessionYieldReview.toolName, SkillWorkshopReview.toolName,
            SubagentControlReview.toolName, ProfileThemeReview.toolName,
            LocalSpeechReview.toolName, WebSearchReview.toolName].contains(name) { return true }
        return ["telegram_send_attachment", "conversations_send", "conversations_turn", "message", "node_notify", "sessions_create",
         "personal_instructions", "create_goal", "update_goal", "automations",
         "browser_attach_relay", "browser_navigate", "browser_download",
         "browser_upload", "browser_dialog", "browser_action_batch", "nodes", "canvas", "dashboard", "gateway", "github_publish",
         "desktop_sequence", "desktop_record_action",
         "terminal_open", "terminal_input", "terminal_resize", "terminal_close"].contains(name)
    }

    func requiresFreshApproval(_ operation: ApprovalOperation) -> Bool {
        operation.requiresFreshApproval || operation.isBackgroundDelegation
            || Self.requiresFreshApproval(operation.toolName)
            || mediaApprovalDetails[operation.id]?.isPublicPDFInspection == true
    }

    func decide(_ operation: ApprovalOperation, allow: Bool, remember: String = "operation") async {
        guard context == operation.scope, !decidingIDs.contains(operation.id) else { return }
        if allow && (operation.isTelegramConversation || operation.toolName == "nodes" || operation.toolName == "gateway"
                     || operation.toolName == "github_publish"
                     || operation.toolName == PDFDownloadReview.toolName
                     || operation.toolName == SessionsToolReview.toolName
                     || operation.toolName == SessionSendReview.toolName
                     || operation.toolName == SessionYieldReview.toolName
                     || operation.toolName == SkillWorkshopReview.toolName
                     || operation.toolName == SubagentControlReview.toolName
                     || operation.toolName == ProfileThemeReview.toolName
                     || operation.toolName == LocalSpeechReview.toolName
                     || operation.toolName == WebSearchReview.toolName
                     || operation.toolName == PortalToolReview.toolName
                     || operation.toolName == ScreenLayoutRequest.toolName
                     || operation.toolName == WorkspacePatchReview.toolName
                     || DesktopSequenceReview.supports(operation.toolName))
            && !mayApprove(operation) { return }
        if allow && ["media_inspect", "telegram_send_attachment"].contains(operation.toolName) {
            let reviewed = mediaApprovalDetails[operation.id]
            guard let detail = try? await attachmentApprovalDetail(operation),
                  context == operation.scope, approvals.contains(operation) else {
                errorMessage = "No se pudo confirmar el archivo o destino actual. No se autorizó la operación."; return
            }
            mediaApprovalDetails[operation.id] = detail
            if (detail.isPublicPDFInspection || reviewed?.isPublicPDFInspection == true), reviewed != detail {
                errorMessage = "Cambió la información del PDF. Revisa el origen que muestra la solicitud."
                return
            }
        }
        if requiresFreshApproval(operation) && remember != "operation" { return }
        guard approvals.contains(operation) else {
            errorMessage = "La solicitud cambió o ya no está pendiente. No se envió la decisión."
            return
        }
        if allow && operation.isExpired(at: Date()) {
            errorMessage = "La solicitud ha caducado. Espera una solicitud nueva."
            return
        }
        guard ["operation", "session", "always"].contains(remember),
              allow || remember == "operation", !(operation.scope.temporary && remember == "always") else { return }
        if remember != "operation" {
            let native = ["desktop_action", "browser_action"].contains(operation.toolName)
            guard OwnerManagementReview.confirm(title: "Recordar permiso de herramienta",
                action: remember == "always" ? "Permitir y guardar este permiso" : "Permitir durante este chat",
                detail: "Herramienta: \(operation.toolName)\n\n\(operation.argumentsJSON)\n\n" +
                    (native ? "Este permiso admite nuevos textos de hasta 4096 bytes y referencias vigentes dentro del mismo destino y tipo de acción. No permite otra app, ventana, pestaña u origen."
                            : "Se recordarán únicamente estos argumentos exactos; su contenido no se duplicará en el registro del permiso.") +
                    (remember == "always" ? "\nSe conservará para este cliente, agente y carpeta hasta que lo retires en Mac y navegador. No se incluye en respaldos."
                                          : "\nSólo permanece en memoria durante esta conversación."),
                isCurrent: { context == operation.scope && approvals.contains(operation) && !operation.isExpired(at: Date()) }) else { return }
        }
        decidingIDs.insert(operation.id)
        defer { decidingIDs.remove(operation.id) }
        if allow && operation.githubReview?.upload?.attachmentID != nil {
            let generation = contextGeneration
            let reviewed = mediaApprovalDetails[operation.id]
            guard let reviewed, let current = try? await attachmentApprovalDetail(operation),
                  context == operation.scope, generation == contextGeneration, approvals.contains(operation),
                  !Task.isCancelled, !operation.isExpired(at: Date()), current == reviewed,
                  mediaApprovalDetails[operation.id] == reviewed else {
                if generation == contextGeneration {
                    mediaApprovalDetails[operation.id] = nil
                    errorMessage = "No se pudo confirmar el adjunto de este turno. Pide una nueva solicitud para subirlo."
                }
                return
            }
        }
        if allow && operation.toolName == ProfileThemeReview.toolName {
            let reviewed = themePreview(operation)
            let generation = contextGeneration
            guard let status = try? await readProfileTheme(), let reviewed,
                  context == operation.scope, contextGeneration == generation,
                  approvals.contains(operation), !operation.isExpired(at: Date()),
                  operation.profileThemeReview?.preview(in: status) == reviewed else {
                errorMessage = "Cambió el tema o su revisión ya no está disponible. Pide una solicitud nueva."
                return
            }
        }
        do {
            let result = try await rpc("approvals.decide", operation.decision(allow: allow, remember: remember))
            guard let accepted = result["accepted"].bool else { throw RPCFailure.invalidResponse }
            if !accepted { errorMessage = "La solicitud ya no está vigente; no se autorizó ninguna acción nueva." }
            try await refreshApprovals(runID: operation.runID)
        } catch { report(error) }
    }

    func revokePending() async {
        guard let scope = context else { return }
        do {
            let result = try await rpc("approvals.revoke", scope.params)
            guard result["revoked"].bool == true else { throw RPCFailure.invalidResponse }
            approvals = []
        } catch { report(error) }
    }

    func chooseWorkspace() async {
        guard client?.isActive == true, !isChangingWorkspace else { return }
        let selected = context, generation = contextGeneration
        isChangingWorkspace = true
        defer { isChangingWorkspace = false }
        let panel = NSOpenPanel()
        panel.title = "Elegir carpeta de trabajo de Jarvis"
        panel.message = "Jarvis podrá proponer herramientas sobre esta carpeta. Las escrituras requerirán tu aprobación."
        panel.prompt = "Usar esta carpeta"
        panel.canChooseDirectories = true; panel.canChooseFiles = false
        panel.allowsMultipleSelection = false; panel.resolvesAliases = false
        guard panel.runModal() == .OK, client?.isActive == true, let url = panel.url else { return }
        do {
            // The chooser is the owner's explicit selection. Send its physical
            // directory so macOS aliases such as /tmp do not become a second root.
            let chosenPath = url.resolvingSymlinksInPath().path
            var parameters = selected?.params ?? [:]; parameters["path"] = .string(chosenPath)
            let result = try await rpc("workspace.set", parameters)
            guard let path = result["workspace"]["path"].string, path.hasPrefix("/") else { throw RPCFailure.invalidResponse }
            guard generation == contextGeneration, selected == context else { return }
            workspacePath = path; documents = []; matches = []; verifiedCitations = []
            memoryQueryMode = .lexical; memorySearchHasMore = false; memorySearchHasResponse = false
            documentOffset = 0; memoryGeneration += 1
            isLoadingMemory = false
            try await refreshCatalog()
        } catch { report(error) }
    }

    func loadDocuments(reset: Bool = true) async {
        guard let scope = context, memoryEnabled, !isLoadingMemory else { return }
        let generation = memoryGeneration
        isLoadingMemory = true
        defer { if generation == memoryGeneration { isLoadingMemory = false } }
        do {
            var parameters = scope.params
            parameters["offset"] = .number(Double(reset ? 0 : documentOffset))
            let result = try await rpc("memory.list", parameters)
            guard let values = result["documents"].array,
                  let next = result["next_offset"].integer,
                  let more = result["has_more"].bool,
                  next >= (reset ? 0 : documentOffset),
                  !more || next > (reset ? 0 : documentOffset) else { throw RPCFailure.invalidResponse }
            let page = try values.map(MemoryDocument.init)
            guard context == scope, generation == memoryGeneration else { return }
            let combined = reset ? page : documents + page
            guard Set(combined.map(\.id)).count == combined.count else { throw RPCFailure.invalidResponse }
            documents = combined
            documentOffset = next; hasMoreDocuments = more
        } catch { if context == scope, generation == memoryGeneration { report(error) } }
    }

    func searchMemory() async {
        guard let scope = context, memoryEnabled, !isLoadingMemory else { return }
        let query = memoryQuery.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty else { matches = []; memorySearchHasMore = false; memorySearchHasResponse = false; return }
        guard query.utf8.count <= 512 else { errorMessage = MemoryManualSearchPresentation.queryTooLarge; return }
        let requestedMode = memoryQueryMode
        let generation = memoryGeneration
        let workspace = workspacePath
        isLoadingMemory = true
        memorySearchHasMore = false; memorySearchHasResponse = false; errorMessage = nil
        defer { if generation == memoryGeneration { isLoadingMemory = false } }
        do {
            let request = try MemoryManualSearchRequest(scope: scope, query: query, mode: requestedMode)
            let result = try await MemoryManualSearchResponse(rpc("memory.search", request.params), requested: requestedMode)
            guard context == scope, generation == memoryGeneration, workspacePath == workspace,
                  memoryQueryMode == requestedMode, memoryQuery.trimmingCharacters(in: .whitespacesAndNewlines) == query else { return }
            matches = result.matches; memoryMode = result.mode; verifiedCitations = []
            memorySearchHasMore = result.hasMore; memorySearchHasResponse = true
        } catch {
            if context == scope, generation == memoryGeneration, workspacePath == workspace,
               memoryQueryMode == requestedMode, memoryQuery.trimmingCharacters(in: .whitespacesAndNewlines) == query {
                errorMessage = MemoryManualSearchPresentation.error(error)
            }
        }
    }

    func verifyCitation(_ match: MemoryMatch) async {
        guard let scope = context else { return }
        let generation = memoryGeneration
        do {
            var parameters = scope.params
            parameters["citation"] = match.citation
            let result = try await rpc("memory.resolve", parameters)
            guard result["verified"].bool == true, result["excerpt"].string == match.excerpt else {
                throw RPCFailure.invalidResponse
            }
            if context == scope, generation == memoryGeneration { verifiedCitations.insert(match.id) }
        } catch { if context == scope, generation == memoryGeneration { report(error) } }
    }

    private func report(_ error: Error) {
        errorMessage = CapabilityPresentation.errorMessage(error)
    }
}
