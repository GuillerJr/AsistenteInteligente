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
                Text(waitsForTelegram ? "Intercambio en Telegram" : (sequence?.title ?? gatewayReview?.title ?? operation.toolName))
                    .font(.callout.weight(.semibold))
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
                    Text(operation.telegramDestination == nil
                         ? "Argumentos exactos de la operación"
                         : "Texto exacto que recibirá el chat")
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
            Text(operation.telegramDestination?.text ?? operation.argumentsJSON)
                .font(.system(.caption, design: .monospaced))
                .textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
        }.frame(maxHeight: 130)
    }
}
