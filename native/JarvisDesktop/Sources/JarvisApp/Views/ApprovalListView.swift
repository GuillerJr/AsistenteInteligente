import DesktopCore
import Foundation
import SwiftUI

struct ApprovalListView: View {
    @Bindable var access: AccessStore

    var body: some View {
        if !access.approvals.isEmpty {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    ForEach(access.approvals) { operation in
                        ApprovalCard(operation: operation, access: access)
                    }
                }.padding(16)
            }.frame(maxHeight: 350)
        }
    }
}

private struct ApprovalCard: View {
    let operation: ApprovalOperation
    @Bindable var access: AccessStore

    var body: some View {
        let sequence = DesktopSequenceReview(operation)
        let github = operation.toolName == "github_publish"
            ? GitHubPublicationReview(argumentsJSON: operation.argumentsJSON) : nil
        let reviewTitle = sequence?.title ?? github?.title ?? gatewayReview?.title
            ?? telegramMessageTitle ?? operation.toolName
        let canApprove = DesktopSequenceReview.supports(operation.toolName)
            ? sequence != nil : access.mayApprove(operation)
        let waitsForTelegram = operation.telegramDestination?.timeoutSeconds != nil
        let buttonTitle = waitsForTelegram ? "Enviar y esperar respuesta"
            : (sequence?.isReplay == true ? "Reproducir secuencia" : "Permitir esta operación")
        TimelineView(.periodic(from: .now, by: 1)) { timeline in
            let expired = operation.isExpired(at: timeline.date)
            VStack(alignment: .leading, spacing: 10) {
                Label("Tu aprobación es necesaria", systemImage: "hand.raised")
                    .font(.headline)
                Text(waitsForTelegram ? "Intercambio en Telegram" : reviewTitle)
                    .font(.callout.weight(.semibold))
                if let github { Text(verbatim: github.target).font(.caption).foregroundStyle(.secondary) }
                if let gatewayReview {
                    Text(gatewayReview.detail).font(.caption).foregroundStyle(.secondary)
                }
                if let requester = operation.requesterClientID {
                    Text("Cliente solicitante: \(requester.prefix(12))…")
                        .font(.caption.monospaced()).foregroundStyle(.secondary)
                        .help(requester).accessibilityLabel("Cliente solicitante: \(requester)")
                } else {
                    Text("Cliente solicitante no informado").font(.caption).foregroundStyle(.secondary)
                }
                if let destination = operation.telegramDestination {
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
                    if let seconds = destination.timeoutSeconds {
                        Text("Espera de hasta \(seconds) segundos tras el envío. Una respuesta directa de un remitente autorizado volverá a este turno.")
                            .font(.caption)
                    }
                } else if let detail = access.mediaApprovalDetails[operation.id] {
                    Text(detail).font(.caption).textSelection(.enabled)
                } else if !canApprove {
                    Text(DesktopSequenceReview.supports(operation.toolName)
                         ? "La solicitud de escritorio no se puede verificar. Recházala y vuelve a pedir el plan."
                         : "Archivo o destino sin confirmar. La autorización sigue desactivada.")
                        .font(.caption).foregroundStyle(.red)
                }
                if operation.toolName == "browser_upload" {
                    Text("Al seleccionar el archivo, la página recibe sus bytes y puede enviarlos de inmediato.")
                        .font(.callout)
                }
                if let sequence { DesktopSequencePlanView(review: sequence) }
                if sequence?.isReplay == true {
                    DisclosureGroup("Identidad y argumentos exactos") { exactArguments }
                        .font(.caption)
                } else {
                    Text(telegramText == nil
                         ? "Argumentos exactos de la operación" : "Texto exacto que recibirá el chat")
                        .font(.caption).foregroundStyle(.secondary)
                    exactArguments
                }
                HStack {
                    Text(expired ? "Solicitud caducada" : "Válida hasta \(operation.expiresAt.formatted(date: .omitted, time: .standard))")
                        .font(.caption2).foregroundStyle(.secondary)
                    Spacer()
                    Button("Rechazar") { Task { await access.decide(operation, allow: false) } }
                        .disabled(access.decidingIDs.contains(operation.id))
                    Button(buttonTitle) {
                        Task { await access.decide(operation, allow: true) }
                    }
                        .buttonStyle(.borderedProminent)
                        .disabled(expired || !canApprove || access.decidingIDs.contains(operation.id))
                    Menu("Recordar permiso…") {
                        Button("En esta conversación") { Task { await access.decide(operation, allow: true, remember: "session") } }
                        if !operation.scope.temporary {
                            Button("Siempre para este destino") { Task { await access.decide(operation, allow: true, remember: "always") } }
                        }
                    }.disabled(expired || AccessStore.requiresFreshApproval(operation.toolName)
                        || !canApprove || access.decidingIDs.contains(operation.id))
                }
            }
            .padding(14).background(.quaternary, in: .rect(cornerRadius: 12))
            .accessibilityElement(children: .contain)
            .accessibilityIdentifier("jarvis.approval.\(operation.id)")
        }
    }

    private var gatewayReview: (title: String, detail: String)? {
        guard operation.toolName == "gateway",
              let arguments = try? JSONDecoder().decode(RPCValue.self, from: Data(operation.argumentsJSON.utf8))
        else { return nil }
        switch arguments["action"].string {
        case "restart":
            return ("Reiniciar acceso remoto de este perfil",
                    "Interrumpirá las conexiones de nodos y volverá a abrir el mismo destino.")
        case "cleanup":
            return ("Limpiar acceso remoto de este perfil",
                    "Intentará cerrar el recurso de red retenido. El acceso seguirá apagado.")
        default: return nil
        }
    }

    private var exactArguments: some View {
        ScrollView([.horizontal, .vertical]) {
            Text(telegramText ?? operation.argumentsJSON)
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
        case "send_attachment": "Enviar archivo"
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

struct GitHubPublicationReview {
    let title: String
    let target: String

    init?(argumentsJSON: String) {
        guard let fields = try? JSONDecoder().decode(RPCValue.self, from: Data(argumentsJSON.utf8)),
              let owner = fields["owner"].string, let repository = fields["repository"].string,
              !owner.isEmpty, !repository.isEmpty else { return nil }
        let action = fields["action"].string ?? "create_pr"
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
