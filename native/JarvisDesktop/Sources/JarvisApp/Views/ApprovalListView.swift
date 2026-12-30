import AppKit
import DesktopCore
import Foundation
import SwiftUI

struct ApprovalListView: View {
    @Bindable var access: AccessStore
    let clientID: String?

    var body: some View {
        if !access.approvals.isEmpty {
            let needsReviewSpace = access.approvals.contains {
                $0.toolName == WorkspacePatchReview.toolName || $0.toolName == "automations"
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    ForEach(access.approvals) { operation in
                        ApprovalCard(operation: operation, access: access, clientID: clientID)
                    }
                }.padding(16)
            }
            // Keep the permission controls with the hashes at the default window size.
            // The list can still scroll in small panes or with expanded arguments.
            .frame(maxHeight: 350)
            .layoutPriority(needsReviewSpace ? 1 : 0)
            .scrollIndicators(needsReviewSpace ? .visible : .automatic, axes: .vertical)
        }
    }
}

private struct ApprovalCard: View {
    let operation: ApprovalOperation
    @Bindable var access: AccessStore
    let clientID: String?
    @Environment(\.profilePalette) private var palette

    private var secondary: Color { palette?.color(.secondaryForeground) ?? .secondary }

    var body: some View {
        let sequence = DesktopSequenceReview(operation)
        let schedule = operation.toolName == "automations"
            ? ScheduleActionReview(argumentsJSON: operation.argumentsJSON) : nil
        let github = operation.githubReview
        let portal = operation.toolName == PortalToolReview.toolName
            ? PortalToolReview(argumentsJSON: operation.argumentsJSON) : nil
        let screen = operation.toolName == ScreenLayoutRequest.toolName
            ? ScreenLayoutRequest(argumentsJSON: operation.argumentsJSON) : nil
        let patch = operation.toolName == WorkspacePatchReview.toolName
            ? WorkspacePatchReview(argumentsJSON: operation.argumentsJSON) : nil
        let send = operation.sessionSendReview
        let handoff = operation.sessionYieldReview
        let workshop = operation.skillWorkshopReview
        let subagent = operation.subagentControlReview
        let speech = operation.localSpeechReview
        let search = operation.webSearchReview
        let theme = access.themePreview(operation)
        let sessionActionTitle = handoff?.mode.title ?? send?.mode.title
        let isPDFDownload = operation.toolName == PDFDownloadReview.toolName
        let surfaceTitle = patch?.title ?? portal?.title ?? screen?.title ?? operation.sessionsReview?.title
        let gatewayReview = GatewayActionReview(operation)
        let reviewedTitle = sequence?.title ?? github?.title ?? gatewayReview?.title ?? surfaceTitle
        let reviewTitle = reviewedTitle ?? telegramMessageTitle ?? operation.nodeDestination.map { NodeApprovalDetails.title($0.command) }
            ?? (isPDFDownload ? "Descargar un PDF público" : fallbackTitle)
        let canApprove = DesktopSequenceReview.supports(operation.toolName)
            ? sequence != nil : access.mayApprove(operation)
        let waitsForTelegram = operation.telegramDestination?.timeoutSeconds != nil
        let actionButton = github?.upload != nil ? "Subir archivo a GitHub" : (patch?.approvalButtonTitle ?? gatewayReview?.requestButton)
        let standardButtonTitle = actionButton ?? (waitsForTelegram ? "Enviar y esperar respuesta"
            : (sequence?.isReplay == true ? "Reproducir secuencia"
                : isPDFDownload ? "Descargar PDF" : "Permitir esta operación"))
        let otherButtonTitle = subagent?.action.buttonTitle ?? workshop?.action.buttonTitle
            ?? handoff?.mode.buttonTitle ?? send?.mode.buttonTitle ?? standardButtonTitle
        let buttonTitle = search.map { "Buscar en \($0.provider.title)" }
            ?? (speech != nil ? "Generar WAV" : theme?.approvalButtonTitle ?? otherButtonTitle)
        let otherTitle = subagent?.action.title ?? workshop?.action.title ?? sessionActionTitle ?? reviewTitle
        let displayedTitle = schedule?.title ?? theme?.approvalTitle ?? otherTitle
        TimelineView(.periodic(from: .now, by: 1)) { timeline in
            let expired = operation.isExpired(at: timeline.date)
            let oneTime = access.requiresFreshApproval(operation)
            VStack(alignment: .leading, spacing: 10) {
                Label("Tu aprobación es necesaria", systemImage: "hand.raised")
                    .font(.headline)
                if github?.upload != nil {
                    GitHubUploadHeading(title: displayedTitle, approvalID: operation.id)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    Text(waitsForTelegram ? "Intercambio en Telegram" : displayedTitle)
                        .font(.callout.weight(.semibold))
                }
                if let schedule { ScheduleActionExplanation(review: schedule) }
                if let allocation = operation.delegationAllocation {
                    BudgetAllocationLabel(title: "Reserva total para las tareas", amount: allocation)
                        .font(.callout)
                }
                if let github {
                    Text(verbatim: github.target).font(.caption).foregroundStyle(secondary).textSelection(.enabled)
                    if let upload = github.upload {
                        GitHubEvidenceDetails(upload: upload)
                    }
                }
                if let gatewayReview {
                    Text(gatewayReview.detail).font(.caption).foregroundStyle(secondary)
                }
                if let requester = operation.requesterClientID {
                    ClientAttributionLine(role: "Solicita", identity: requester, localClientID: clientID)
                } else {
                    Text("Cliente solicitante no informado").font(.caption).foregroundStyle(secondary)
                }
                if let destination = operation.telegramDestination {
                    TelegramApprovalDetails(destination: destination)
                } else if let destination = operation.nodeDestination {
                    NodeApprovalDetails(destination: destination)
                } else if let detail = access.mediaApprovalDetails[operation.id] {
                    Text(verbatim: detail.text).font(.caption).textSelection(.enabled)
                } else if !canApprove {
                    Text(unavailableReview)
                        .font(.caption).foregroundStyle(.red)
                }
                if operation.toolName == "dashboard",
                   let fields = try? JSONDecoder().decode(RPCValue.self, from: Data(operation.argumentsJSON.utf8)),
                   fields["action"].string == "widget_import" {
                    Text("El panel conservará una copia de los datos de la extensión aunque la desactives. Revisa el contenido, la pestaña y las huellas antes de autorizar.")
                        .font(.callout)
                }
                if operation.toolName == "browser_upload" {
                    Text("Al seleccionar el archivo, la página recibe sus bytes y puede enviarlos de inmediato.")
                        .font(.callout)
                }
                if let sequence { DesktopSequencePlanView(review: sequence) }
                if github?.upload != nil {
                    DisclosureGroup("Identificadores y argumentos exactos") { exactArguments }.font(.caption)
                } else if let portal {
                    Text(verbatim: portal.detail).font(.caption).textSelection(.enabled)
                } else if let screen {
                    Text(verbatim: screen.detail(source: operation.scope))
                        .font(.caption).textSelection(.enabled)
                    DisclosureGroup("Argumentos exactos") { exactArguments }.font(.caption)
                } else if operation.toolName == WorkspacePatchReview.toolName {
                    // Invalid patches must not fall through to the raw payload.
                    if let patch {
                        Text(verbatim: patch.detail).font(.caption).textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                        if patch.isText { exactArguments }
                        else { DisclosureGroup("Argumentos exactos") { exactArguments }.font(.caption) }
                    }
                } else if let review = operation.sessionsReview {
                    SessionApprovalDetails(review: review, source: operation.scope)
                    DisclosureGroup("Argumentos exactos") { exactArguments }.font(.caption)
                } else if let send {
                    SessionSendApprovalDetails(review: send, source: operation.scope)
                } else if let handoff {
                    SessionYieldApprovalDetails(review: handoff, origin: operation.scope)
                } else if let workshop {
                    SkillWorkshopApprovalDetails(review: workshop)
                } else if let subagent {
                    SubagentApprovalDetails(review: subagent)
                    DisclosureGroup("Identificadores y argumentos exactos") { exactArguments }
                        .font(.caption)
                } else if let theme {
                    ProfileThemeApprovalDetails(preview: theme)
                    DisclosureGroup("Argumentos exactos") { exactArguments }.font(.caption)
                } else if let speech {
                    LabeledContent("Idioma de la voz", value: speech.locale).font(.caption)
                    Text("Texto exacto para la voz local").font(.caption).foregroundStyle(secondary)
                    ScrollView {
                        Text(verbatim: speech.displayText).textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }.frame(maxHeight: 110)
                    Text("Jarvis adjuntará un WAV de hasta 2 MiB y 45 s a esta conversación. Podrás abrirlo o guardarlo después.")
                        .font(.caption)
                } else if let search {
                    WebSearchApprovalDetails(review: search, secondary: secondary)
                } else if operation.pdfDownloadReview != nil {
                    Text("URL exacta de descarga").font(.caption).foregroundStyle(.secondary)
                    exactArguments
                    Text("Jarvis descargará hasta 16 MiB por HTTPS desde esta dirección y adjuntará el PDF a este chat. Para inspeccionarlo pedirá otra aprobación.")
                        .font(.caption)
                } else if sequence?.isReplay == true || operation.nodeDestination != nil {
                    DisclosureGroup("Identidad y argumentos exactos") { exactArguments }
                        .font(.caption)
                } else if !isPDFDownload && ![SessionsToolReview.toolName, SessionSendReview.toolName,
                                               SessionYieldReview.toolName,
                                               SkillWorkshopReview.toolName,
                                               SubagentControlReview.toolName,
                                               ProfileThemeReview.toolName,
                                               LocalSpeechReview.toolName,
                                               WebSearchReview.toolName].contains(operation.toolName) {
                    Text(telegramText == nil
                         ? "Argumentos exactos de la operación" : "Texto exacto que recibirá el chat")
                        .font(.caption).foregroundStyle(secondary)
                    exactArguments
                }
                if oneTime && !expired {
                    Text("Tu permiso solo se aplica a esta operación.")
                        .font(.caption).foregroundStyle(secondary)
                }
                HStack {
                    Text(expired ? "Solicitud caducada" : "Válida hasta \(operation.expiresAt.formatted(date: .omitted, time: .standard))")
                        .font(.caption2).foregroundStyle(secondary)
                    Spacer()
                    decisionButtons(buttonTitle, canAllow: !expired && canApprove)
                    if !oneTime {
                        Menu("Recordar permiso…") {
                            Button("En esta conversación") { Task { await access.decide(operation, allow: true, remember: "session") } }
                            if !operation.scope.temporary {
                                Button("Siempre para este destino") { Task { await access.decide(operation, allow: true, remember: "always") } }
                            }
                        }.disabled(expired || !canApprove || access.decidingIDs.contains(operation.id))
                    }
                }
            }
            .padding(14).modifier(ProfileThemePanel(cornerRadius: 12))
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("jarvis.approval.\(operation.id)")
        }
    }

    private func decisionButtons(_ title: String, canAllow: Bool) -> some View {
        let isSchedule = operation.toolName == "automations"
        let deciding = access.decidingIDs.contains(operation.id)
        func decide(_ allow: Bool) {
            Task { await access.decide(operation, allow: allow) }
        }
        return Group {
            Button("Rechazar") { decide(false) }
                .modifier(ScheduleDecisionFocus(enabled: isSchedule, action: { decide(false) }))
                .disabled(deciding)
            Button { decide(true) } label: {
                Text(title).modifier(ProfileThemeAccentLabel())
            }
            .buttonStyle(.borderedProminent)
            .modifier(ScheduleDecisionFocus(enabled: isSchedule, action: { decide(true) }))
            .disabled(!canAllow || deciding)
        }
    }

    private var fallbackTitle: String {
        switch operation.toolName {
        case WorkspacePatchReview.toolName: "Revisar parche"
        case "github_pull_request": pullRequestReadTitle
        case "agents_delegate": operation.isBackgroundDelegation
            ? "Delegar en segundo plano" : "Delegar tareas"
        case SessionsToolReview.toolName: "Gestionar conversaciones"
        case SessionSendReview.toolName: "Comunicar conversaciones"
        case SessionYieldReview.toolName: "Gestionar la cesión del turno"
        case SkillWorkshopReview.toolName: "Gestionar habilidades del agente"
        case SubagentControlReview.toolName: "Controlar una tarea delegada"
        case ProfileThemeReview.toolName: "Cambiar apariencia del perfil"
        case LocalSpeechReview.toolName: "Convertir texto en audio local"
        case WebSearchReview.toolName: "Buscar fuentes en la web"
        default: operation.toolName
        }
    }

    private var pullRequestReadTitle: String {
        guard let fields = try? JSONDecoder().decode(RPCValue.self, from: Data(operation.argumentsJSON.utf8)),
              let owner = fields["owner"].string, let repository = fields["repository"].string,
              ProductProjectValidation.repository(owner: owner, name: repository),
              let number = fields["number"].integer, number > 0 else { return "Consultar pull request" }
        let target = "\(owner)/\(repository) #\(number)"
        return fields["purpose"].string == "upload_evidence"
            ? "Comprobar el destino \(target) sin subir archivos"
            : "Consultar \(target) con archivos y controles de CI"
    }

    private var unavailableReview: String {
        if operation.toolName == WorkspacePatchReview.toolName {
            return "No se pudo validar el parche. Rechaza esta solicitud y pide una nueva."
        }
        if operation.toolName == "github_publish" {
            return "No se pudo verificar el origen o el destino de la publicación. Rechaza la solicitud y pide otra."
        }
        if operation.toolName == "gateway" {
            return "No se pudo validar la solicitud del servicio. Pide otra en un chat local guardado."
        }
        if DesktopSequenceReview.supports(operation.toolName) {
            return "La solicitud de escritorio no se puede verificar. Recházala y vuelve a pedir el plan."
        }
        if operation.toolName == "nodes" {
            return "El nodo, la sesión o el archivo cambiaron o ya no están disponibles. Revisa una solicitud nueva."
        }
        if operation.toolName == PDFDownloadReview.toolName {
            return "La URL de descarga no se puede confirmar. Pide una solicitud nueva con una dirección HTTPS pública."
        }
        if operation.toolName == PortalToolReview.toolName {
            return "No se pudo confirmar el destino o la duración del enlace. Solicita una revisión nueva."
        }
        if operation.toolName == ScreenLayoutRequest.toolName {
            return "No se pudo confirmar el panel y el destino de la operación. Solicita una revisión nueva."
        }
        if operation.toolName == SessionsToolReview.toolName {
            return "No se pudo confirmar la solicitud de conversaciones. Pide una revisión nueva."
        }
        if operation.toolName == SessionSendReview.toolName {
            return "No se pudo confirmar la solicitud de envío entre conversaciones. Pide una revisión nueva."
        }
        if operation.toolName == SessionYieldReview.toolName {
            return "No se pudo confirmar la cesión ni la conversación autorizada. Pide una revisión nueva."
        }
        if operation.toolName == SkillWorkshopReview.toolName {
            return "No se pudo confirmar el cambio o la consulta de la habilidad. Pide una revisión nueva."
        }
        if operation.toolName == SubagentControlReview.toolName {
            return "No se pudo confirmar el objetivo o la tarea. Pide una revisión nueva."
        }
        if operation.toolName == ProfileThemeReview.toolName {
            return "El tema o su revisión ya no están disponibles. Pide una solicitud nueva."
        }
        if operation.toolName == LocalSpeechReview.toolName {
            return "El texto o el idioma de la síntesis no es válido. Pide una solicitud nueva."
        }
        if operation.toolName == WebSearchReview.toolName {
            return "No se pudo confirmar la consulta. Pide una solicitud nueva."
        }
        return "Archivo o destino sin confirmar. La autorización sigue desactivada."
    }

    private var exactArguments: some View {
        ScrollView([.horizontal, .vertical]) {
            Text(verbatim: operation.pdfDownloadReview?.url ?? telegramText ?? operation.argumentsJSON)
                .font(.system(.caption, design: .monospaced))
                .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
        }.frame(maxHeight: 130)
    }

    private var telegramText: String? {
        guard let destination = operation.telegramDestination, destination.action == nil else { return nil }
        return destination.text
    }

    private var telegramMessageTitle: String? {
        switch operation.telegramDestination?.action {
        case "send": "Enviar mensaje"
        case "send_attachment", "send_tts":
            operation.telegramDestination?.speechSHA256 == nil ? "Enviar archivo" : "Enviar audio WAV a Telegram"
        case "reply": "Responder a un mensaje"
        case "poll": "Publicar encuesta anónima"
        case "edit": "Editar mensaje"
        case "delete": "Borrar mensaje"
        case "react": "Cambiar reacción"
        case "pin": "Fijar mensaje sin notificar"
        case "unpin": "Desfijar mensaje"
        default: nil
        }
    }
}

private struct WebSearchApprovalDetails: View {
    let review: WebSearchReview
    let secondary: Color

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(verbatim: review.destination).font(.caption).textSelection(.enabled)
            LabeledContent("Máximo de resultados", value: review.limit.formatted()).font(.caption)
            Text("Consulta exacta").font(.caption).foregroundStyle(secondary)
            ScrollView {
                Text(verbatim: review.query).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }.frame(maxHeight: 100)
            Text("Jarvis enviará la consulta a \(review.provider.title) para buscar fuentes públicas. La búsqueda no requiere una clave.")
                .font(.caption)
        }.accessibilityElement(children: .contain)
    }
}

private struct SubagentApprovalDetails: View {
    let review: SubagentControlReview

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(verbatim: review.detail).font(.caption)
            Text("Objetivo \(review.goalID.prefix(12))").font(.caption.monospaced())
                .help(review.goalID)
            if let child = review.childRunID {
                Text("Tarea \(child.prefix(12))").font(.caption.monospaced())
                    .help(child)
            }
            if let message = review.displayMessage {
                Text("Texto de la corrección").font(.caption.weight(.semibold))
                ScrollView {
                    Text(verbatim: message).font(.callout).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }.frame(maxHeight: 110)
            }
        }.accessibilityElement(children: .contain)
    }
}

private struct SessionApprovalDetails: View {
    let review: SessionsToolReview
    let source: SessionScope

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(verbatim: review.effect).font(.callout)
            Text("Conversación de origen · \(source.sessionID)")
                .font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
            Text(verbatim: review.fields.joined(separator: "\n"))
                .font(.caption).textSelection(.enabled)
            ForEach(review.targets) { target in
                VStack(alignment: .leading, spacing: 2) {
                    Text(verbatim: target.displayTitle).font(.caption.weight(.semibold))
                    Text("\(target.id) · revisión \(target.revision)")
                        .font(.caption.monospaced()).foregroundStyle(.secondary)
                }
                .textSelection(.enabled)
                .accessibilityElement(children: .combine)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityElement(children: .contain)
    }
}

private struct SessionSendApprovalDetails: View {
    let review: SessionSendReview
    let source: SessionScope

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(verbatim: review.mode.effect).font(.callout)
            Text("Conversación de origen · \(source.sessionID)")
                .font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
            if let destination = review.destination {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Destino · \(destination.displayTitle)").font(.caption.weight(.semibold))
                    Text(verbatim: destination.id).font(.caption.monospaced())
                    if let binding = destination.binding {
                        Text("Carpeta · \(binding.workspaceID)")
                        Text("Revisión de sesión \(binding.revision) · generación de seguridad \(binding.generation) · revisión de agente \(binding.agentRevision)")
                    }
                }
                .font(.caption).textSelection(.enabled)
                .accessibilityElement(children: .combine)
            }
            if let runID = review.expectedRunID {
                Text("Turno activo de destino · \(runID)")
                    .font(.caption).textSelection(.enabled)
            }
            if let link = review.link {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Turno de origen del envío · \(link.sourceRunID)")
                    Text("Envío vinculado · \(link.sendID)")
                }
                .font(.caption).textSelection(.enabled)
                .accessibilityElement(children: .combine)
            }
            if let seconds = review.timeoutSeconds {
                Text("Plazo máximo · \(seconds) segundos").font(.caption).foregroundStyle(.secondary)
            }
            if let message = review.displayMessage {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Texto exacto que se enviará").font(.caption.weight(.semibold))
                    Text(verbatim: message).font(.callout).textSelection(.enabled)
                }
                .accessibilityElement(children: .contain)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityElement(children: .contain)
    }
}

private struct SessionYieldApprovalDetails: View {
    let review: SessionYieldReview
    let origin: SessionScope

    var body: some View {
        let continuesHandoff = review.reference != nil
        let isYield = review.mode == .yield || review.mode == .yieldChild
        let currentRole = continuesHandoff ? "Esta conversación autorizada" : "Esta conversación"
        let otherRole = continuesHandoff ? "Conversación que cedió" :
            (review.mode == .yieldChild ? "Tarea hija" : isYield ? "Conversación autorizada" : "Conversación consultada")
        VStack(alignment: .leading, spacing: 8) {
            Text(verbatim: review.mode.effect).font(.callout)
            Text("\(currentRole) · \(origin.sessionID)")
                .font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
            VStack(alignment: .leading, spacing: 2) {
                Text("\(otherRole) · \(review.endpoint.displayTitle)").fontWeight(.semibold)
                Text(verbatim: review.endpoint.id).monospaced()
                if let goal = review.goalID, let child = review.childRunID {
                    Text("Delegación · \(goal)")
                    Text("Turno de la tarea · \(child)")
                }
                if let binding = review.endpoint.binding {
                    Text("Carpeta · \(binding.workspaceID)")
                    Text("Revisión de sesión \(binding.revision) · generación de seguridad \(binding.generation) · revisión de agente \(binding.agentRevision)")
                }
            }.font(.caption).textSelection(.enabled).accessibilityElement(children: .combine)
            if let reference = review.reference {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Turno cedido · \(reference.sourceRunID)")
                    Text("Cesión · \(reference.yieldID)")
                }.font(.caption).textSelection(.enabled).accessibilityElement(children: .combine)
            }
            if let seconds = review.seconds {
                Text(isYield ? "Vigencia de la cesión · \(seconds) segundos"
                     : "Plazo máximo del turno · \(seconds) segundos")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if let text = review.displayText {
                VStack(alignment: .leading, spacing: 4) {
                    Text(isYield ? "Contexto privado para la continuación"
                         : "Texto exacto de la continuación").font(.caption.weight(.semibold))
                    Text(verbatim: text).font(.callout).textSelection(.enabled)
                }.accessibilityElement(children: .contain)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
        .accessibilityElement(children: .contain)
    }
}

extension ScreenLayoutRequest {
    var title: String {
        switch action {
        case .status: "Consultar disposición de Jarvis"
        case .splitRight: "Dividir hacia la derecha"
        case .splitDown: "Dividir hacia abajo"
        case .dockRight: "Acoplar a la derecha"
        case .dockDown: "Acoplar abajo"
        case .focus: "Enfocar panel"
        case .closePane: "Cerrar panel de lectura"
        case .navigate: "Cambiar de conversación"
        case .showSurface: portalID == nil ? "Mostrar superficie" : "Destacar un portal de este chat"
        case .hideSurface: "Ocultar superficie"
        }
    }

    func detail(source: SessionScope) -> String {
        var lines = ["Origen · \(Self.chat(source))"]
        if let pane { lines.append(pane.label) }
        if let surface {
            lines.append(surface.label)
            if let placement { lines.append(placement.label) }
            if let portalID {
                lines.append("Portal · \(portalID)")
                lines.append("Jarvis destacará el enlace en esta ventana sin abrirlo ni compartir su dirección.")
                lines.append("El recibo incluirá la disposición y el identificador del portal.")
            } else if action == .showSurface && surface != .sidebar {
                lines.append("El panel puede mostrar datos privados en esta ventana. Se devolverá solo la disposición.")
            }
        }
        if let target { lines.append("Destino · \(Self.chat(target))") }
        if action == .splitRight || action == .splitDown {
            if target == nil { lines.append("Destino · chat de origen") }
            lines.append("Si el panel ya está abierto, se sustituirá su vista de lectura.")
        }
        if action == .status { lines.append("Devuelve sólo la distribución y las identidades de los paneles.") }
        if let viewID, let expectedRevision {
            lines.append("Ventana \(viewID) · revisión \(expectedRevision)")
        }
        return lines.joined(separator: "\n")
    }

    private static func chat(_ scope: SessionScope) -> String {
        "\(scope.sessionID) · \(scope.temporary ? "temporal" : "guardado")"
    }
}

private extension PortalToolReview {
    var title: String {
        switch self {
        case .open: return "Crear enlace temporal"
        case .close: return "Cerrar enlace temporal"
        }
    }

    var detail: String {
        switch self {
        case .open(let target):
            return target.reviewDetail
        case .close(let id):
            return "Enlace \(id)\nEl servicio local seguirá en marcha."
        }
    }
}

struct TelegramApprovalDetails: View {
    let destination: TelegramApprovalDestination

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text("Telegram · \(destination.chatType) · chat \(destination.chatID)")
                .font(.callout)
            Text("Bot \(destination.botUsername.map { "@" + $0 } ?? String(destination.botID)) · tema \(destination.threadID.map(String.init) ?? "sin tema")")
                .font(.caption).foregroundStyle(.secondary)
            if let messageID = destination.messageID {
                Text("Mensaje de Telegram \(messageID)").font(.caption).monospacedDigit()
            }
            if let name = destination.attachmentName, let bytes = destination.attachmentBytes {
                Text("Archivo \(name) · \(bytes.formatted()) bytes")
                    .font(.caption).textSelection(.enabled)
            }
            if let hash = destination.speechSHA256 {
                Text("Se enviará el WAV generado en este chat una sola vez a este destino.")
                    .font(.caption)
                Text("SHA-256 \(hash)").font(.caption.monospaced()).textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let seconds = destination.timeoutSeconds {
                Text("Espera de hasta \(seconds) segundos tras el envío. Una respuesta directa de un remitente autorizado volverá a este turno.")
                    .font(.caption)
            }
        }.accessibilityElement(children: .contain)
    }
}

struct NodeApprovalDetails: View {
    let destination: NodeApprovalDestination

    static func title(_ command: MacDeviceCommand) -> String {
        switch command {
        case .read: "Recibir un archivo del Mac"
        case .write: "Enviar un archivo al Mac"
        default: command.title
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            Text("Mac \(destination.nodeLabel) · \(destination.nodeID.prefix(8))").font(.callout)
            Text("Sesión \(destination.sessionLabel) · \(destination.sessionID)")
                .font(.caption).foregroundStyle(.secondary)
            if let selection = destination.selection {
                Text("Código de selección \(selection)")
                    .font(.caption).textSelection(.enabled)
            }
            if let file = destination.attachment {
                Text("Archivo «\(file.name)» · \(file.bytes.formatted()) bytes").font(.caption)
                Text("SHA-256 \(file.sha256)")
                    .font(.caption.monospaced()).textSelection(.enabled)
            }
            Text(outcome).font(.caption)
            Text("El Mac destinatario también debe autorizar esta operación.")
                .font(.caption).foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .contain)
    }

    private var outcome: String {
        switch destination.command {
        case .camera:
            "Toma una foto de la cámara elegida y la adjunta a este chat. Analizarla exige otra aprobación."
        case .screen:
            "Adjunta un cuadro de la superficie elegida a este chat. Analizarlo exige otra aprobación."
        case .location:
            "Consulta la ubicación una vez. Codex recibirá las coordenadas y el margen de precisión."
        case .read:
            "Recibe el archivo del nodo. Puedes guardarlo en Administrar dispositivos con el identificador del recibo."
        case .write:
            "Envía el adjunto al nombre nuevo que el dueño eligió en el Mac destinatario."
        default: destination.command.title
        }
    }
}

/// Keep the visible heading and accessibility identity bound to the same
/// request even when the chat replaces its layout after closing the inspector.
private struct GitHubUploadHeading: NSViewRepresentable {
    let title: String
    let approvalID: String
    @Environment(\.profilePalette) private var palette

    func makeNSView(context: Context) -> NSTextField {
        let label = NSTextField(wrappingLabelWithString: title)
        let size = NSFont.preferredFont(forTextStyle: .callout, options: [:]).pointSize
        label.font = .systemFont(ofSize: size, weight: .semibold)
        return label
    }

    func updateNSView(_ label: NSTextField, context: Context) {
        label.stringValue = title
        label.textColor = palette.map { NSColor($0.color(.surfaceForeground)) } ?? .labelColor
        label.setAccessibilityIdentifier("jarvis.github.upload.\(approvalID)")
    }
}

private struct GitHubEvidenceDetails: View {
    let upload: GitHubEvidenceReview

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(verbatim: "\(upload.source) · \(upload.bytes) bytes · \(upload.mime)")
            Text(verbatim: upload.path).font(.callout.weight(.medium))
            Text(verbatim: "SHA-256 · \(upload.digest)").font(.caption.monospaced())
        }
        .font(.caption)
        .fixedSize(horizontal: false, vertical: true)
        .textSelection(.enabled)
        Text(GitHubEvidenceReview.scopeNotice).font(.callout)
    }
}

struct GitHubPublicationReview {
    let title: String
    let target: String
    private(set) var upload: GitHubEvidenceReview?

    init?(argumentsJSON: String) {
        guard let fields = try? JSONDecoder().decode(RPCValue.self, from: Data(argumentsJSON.utf8)),
              let owner = fields["owner"].string, let repository = fields["repository"].string,
              !owner.isEmpty, !repository.isEmpty else { return nil }
        if let action = fields.object?["action"], action.string == nil { return nil }
        let action = fields["action"].string ?? "create_pr"
        if action == "upload_evidence" {
            guard let upload = GitHubEvidenceReview(fields) else { return nil }
            title = "Subir un archivo a GitHub"
            target = upload.destination
            self.upload = upload
            return
        }
        guard let keys = fields.object?.keys,
              Set(keys).isDisjoint(with: ["attachment_id", "evidence_source", "byte_length", "sha256"])
        else { return nil }
        if action == "adopt_workspace" {
            guard let branch = fields["head"].string, let number = fields["number"].integer,
                  let head = fields["expected_head_sha"].string, head.count == 40,
                  let revision = fields["expected_binding_revision"].integer else { return nil }
            title = revision == 0 ? "Vincular la PR a la carpeta de este chat"
                : "Sustituir el vínculo de este chat con una PR"
            target = "\(owner)/\(repository) · \(branch) · PR #\(number) · \(head.prefix(12))\n"
                + "Se guarda una referencia local. La carpeta y los archivos se conservan. "
                + "Publicar requiere otra aprobación."
            return
        }
        let titles = [
            "create_pr": "Abrir una PR", "create_branch": "Crear una rama remota",
            "publish_branch": "Publicar archivos seleccionados", "update_branch": "Actualizar la rama de la PR",
            "change_base": "Cambiar la base de la PR", "edit": "Editar la PR",
            "request_review": "Pedir revisión de la PR", "attach_evidence": "Enlazar evidencia en la PR",
            "ready": "Marcar la PR como lista", "close": "Cerrar la PR", "merge": "Fusionar la PR",
        ]
        guard let title = titles[action] else { return nil }
        self.title = title
        let repo = "\(owner)/\(repository)"
        if let branch = fields["head"].string, let number = fields["number"].integer {
            target = "\(repo) · \(branch) · PR #\(number)"
        } else if let branch = fields["head"].string {
            target = "\(repo) · \(branch)"
        } else if let number = fields["number"].integer {
            target = "\(repo) · PR #\(number)"
        } else {
            return nil
        }
    }
}
