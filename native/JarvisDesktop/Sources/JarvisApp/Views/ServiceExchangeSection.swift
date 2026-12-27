import AppKit
import DesktopCore
import SwiftUI

@MainActor struct ServiceExchangeSection: View {
    let store: ServiceExchangeStore
    let canManage: Bool

    var body: some View {
        Section("Intercambio entre perfiles de Jarvis") {
            Text("Conecta esta conversación con otra de este Mac. Ambos perfiles aprueban el enlace. Tú revisas cada envío y el texto queda fuera del modelo.")
                .font(.callout).foregroundStyle(.secondary)
            HStack {
                Button(store.status == nil ? "Consultar este perfil" : "Actualizar intercambio",
                       systemImage: "arrow.clockwise") { Task { await store.refresh() } }
                    .disabled(!canManage || store.isLoading || store.review != nil)
                if store.isChanging { ProgressView().controlSize(.small) }
            }
            if let notice = store.notice { Text(notice).font(.callout) }
            if let error = store.errorMessage {
                Label(error, systemImage: "exclamationmark.triangle").foregroundStyle(.red)
            }
            if let status = store.status {
                ExchangeControls(status: status, enabled: canManage && !store.isLoading && store.review == nil) { action in
                    Task { await store.prepare(action, from: status) }
                }
                .id([status.local.fingerprint, status.peer?.fingerprint ?? "", status.runID ?? "",
                     store.lastSubmissionID ?? ""])
            }
        }
        .task(id: store.generation) { await store.pollWhileVisible() }
        .sheet(item: Binding(get: { store.review }, set: { _ in })) { review in
            ServiceExchangeSheet(review: review, canApprove: canManage && store.review?.id == review.id) { allow in
                Task { await store.decide(review, allow: allow) }
            }
            .interactiveDismissDisabled()
        }
    }
}

private struct ExchangeControls: View {
    let status: ServiceExchangeStatus
    let enabled: Bool
    let prepare: (ServiceExchangeAction) -> Void
    @State private var code = ""
    @State private var copyResult: String?
    @State private var text = ""
    @State private var timeout = 180
    @State private var replyTo: ServiceExchangeItem?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ContactDetails(title: "Este perfil", contact: status.local)
            Button("Copiar mi ficha", systemImage: "doc.on.doc") {
                let clipboard = NSPasteboard.general
                clipboard.prepareForNewContents(with: .currentHostOnly)
                copyResult = clipboard.setString(status.local.code, forType: .string)
                    ? "Ficha copiada para pegar en el otro perfil." : "No se pudo copiar la ficha."
            }.disabled(!enabled)
            if let copyResult { Text(copyResult).font(.caption) }
            Text("Al reiniciar el servicio o revocar el enlace se retiran los mensajes de este perfil.")
                .font(.caption).foregroundStyle(.secondary)
        }
        if let peer = status.peer {
            VStack(alignment: .leading, spacing: 8) {
                ContactDetails(title: "Perfil autorizado", contact: peer)
                Button("Revisar revocación…", role: .destructive) { prepare(.revoke) }.disabled(!enabled)
            }
            if status.items.isEmpty {
                Text("Aún no hay intercambios. Comprueba que el otro perfil también haya autorizado el enlace.")
                    .foregroundStyle(.secondary)
            }
            ForEach(status.items) { item in
                ExchangeMessage(item: item) {
                    replyTo = item
                    text = ""
                }.disabled(!enabled || replyTo != nil || !text.isEmpty)
                if replyTo?.id == item.id { compose }
            }
            if !status.items.contains(where: { $0.id == replyTo?.id }) { compose }
        } else {
            pairing
        }
    }

    private var pairing: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Abre este panel en el otro perfil, intercambia las fichas y compara las huellas antes de autorizar en cada lado.")
            TextField("Pega la ficha del otro perfil", text: $code)
                .textFieldStyle(.roundedBorder).autocorrectionDisabled()
            if !code.isEmpty && (!ServiceContact.accepts(code) || code == status.local.code) {
                Text("Usa la ficha completa de un perfil distinto.").font(.caption)
            }
            Button("Revisar enlace…") { prepare(.pair(code: code)) }
                .disabled(!enabled || !ServiceContact.accepts(code) || code == status.local.code)
        }
    }

    @ViewBuilder private var compose: some View {
        if let parent = replyTo {
            VStack(alignment: .leading, spacing: 8) {
                Text("Responder a \(parent.id.prefix(8))").font(.headline)
                Text(verbatim: parent.question).textSelection(.enabled)
                if status.items.contains(where: {
                    $0.id == parent.id && $0.runID == parent.runID && $0.canReply &&
                    $0.question.utf8.elementsEqual(parent.question.utf8)
                }) {
                    messageEditor
                    Button("Revisar respuesta…") { prepare(.reply(text: text, parentID: parent.id)) }
                        .disabled(!enabled || !ServiceExchangeAction.accepts(text))
                } else {
                    Text("Esta pregunta ya no admite respuestas.")
                }
                Button("Cancelar respuesta") { replyTo = nil; text = "" }
            }
        } else if let run = status.runID {
            VStack(alignment: .leading, spacing: 8) {
                Text("Pregunta sobre el último turno completado · \(run.prefix(8))").font(.headline)
                messageEditor
                Stepper("Plazo de respuesta · \(timeout) s", value: $timeout, in: 1...300)
                Button("Revisar pregunta…") { prepare(.ask(text: text, timeoutSeconds: timeout)) }
                    .disabled(!enabled || !ServiceExchangeAction.accepts(text))
            }
        } else {
            Text("Completa un turno en esta conversación para enviar una pregunta.").foregroundStyle(.secondary)
        }
    }

    private var messageEditor: some View {
        VStack(alignment: .leading, spacing: 4) {
            TextEditor(text: $text).frame(minHeight: 68, maxHeight: 160)
                .accessibilityLabel(replyTo == nil ? "Pregunta para el otro perfil" : "Respuesta para el otro perfil")
            Text("\(text.utf8.count) / 4000 bytes").font(.caption).foregroundStyle(.secondary)
            if !text.isEmpty && !ServiceExchangeAction.accepts(text) {
                Text("Escribe texto sin comandos ni caracteres de control y respeta el límite.").font(.caption)
            }
        }
    }
}

private struct ContactDetails: View {
    let title: String
    let contact: ServiceContact

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text("\(title) · \(contact.agentID)").font(.headline)
            Text("Conversación \(contact.sessionID)").font(.caption).textSelection(.enabled)
            Text("Huella de la ficha").font(.caption).foregroundStyle(.secondary)
            Text(verbatim: contact.fingerprint).font(.caption.monospaced()).textSelection(.enabled)
        }.fixedSize(horizontal: false, vertical: true)
    }
}

private struct ExchangeMessage: View {
    let item: ServiceExchangeItem
    let reply: () -> Void

    private var state: String {
        switch item.state {
        case .pending: return "Pendiente · \(item.remainingSeconds) s"
        case .answered: return "Respondida"
        case .expired: return "Vencida"
        case .uncertain: return "Entrega sin confirmar"
        case .sending: return "Enviando…"
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(item.incoming ? "Pregunta recibida" : "Pregunta enviada").font(.headline)
            Text("Pregunta \(item.id.prefix(8)) · Turno \(item.runID.prefix(8))").font(.caption)
            Text(verbatim: item.question).textSelection(.enabled)
            if let answer = item.answer {
                Text(item.incoming ? "Tu respuesta" : "Respuesta recibida").font(.subheadline.bold())
                Text(verbatim: answer).textSelection(.enabled)
            }
            Text(state).font(.caption).foregroundStyle(.secondary)
            if item.canReply { Button("Responder a \(item.id.prefix(8))", action: reply) }
        }
    }
}

struct ServiceExchangeSheet: View {
    let review: ServiceExchangeReview
    let canApprove: Bool
    let decide: (Bool) -> Void
    @State private var compared = false

    private var approval: String {
        switch review.action {
        case .pair: return "Autorizar este perfil"
        case .ask: return "Enviar pregunta"
        case .reply: return "Enviar respuesta"
        case .revoke: return "Revocar enlace"
        }
    }
    private var pairing: Bool { if case .pair = review.action { return true }; return false }
    private var removing: Bool { if case .revoke = review.action { return true }; return false }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(approval).font(.title2.weight(.semibold))
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    ContactDetails(title: "Este perfil", contact: review.local)
                    ContactDetails(title: "Otro perfil", contact: review.peer)
                    Divider()
                    details
                }.frame(maxWidth: .infinity, alignment: .leading)
            }
            if pairing {
                Toggle("La huella de cada ficha coincide con la que muestra su perfil", isOn: $compared)
            }
            TimelineView(.periodic(from: .now, by: 1)) { timeline in
                let expired = timeline.date >= review.expires
                HStack {
                    if expired {
                        Text("Revisión vencida")
                    } else {
                        Text("Quedan \(max(1, Int(ceil(review.expires.timeIntervalSince(timeline.date))))) s")
                            .font(.callout.monospacedDigit())
                    }
                    Spacer()
                    Button(expired ? "Cerrar" : "Rechazar") { decide(false) }.keyboardShortcut(.cancelAction)
                    if !expired {
                        Button(approval, role: removing ? .destructive : nil) { decide(true) }
                            .disabled(!canApprove || (pairing && !compared))
                    }
                }
            }
        }
        .padding(22)
        .frame(width: 530, height: 490)
    }

    @ViewBuilder private var details: some View {
        if pairing {
            Text("Compara cada huella con la ficha que muestra el perfil correspondiente. Ambos perfiles deben autorizarse para intercambiar mensajes.")
        } else if removing {
            Text("Este perfil dejará de aceptar envíos del otro. Se retirarán los mensajes del enlace, también los pendientes.")
        } else {
            if let run = review.runID {
                Text("Turno de origen \(run)").font(.callout).textSelection(.enabled)
            }
            if let parent = review.parent {
                Text("Pregunta \(parent.id)").font(.callout).textSelection(.enabled)
                Text(verbatim: parent.question).textSelection(.enabled)
            }
            if case .ask(_, let timeout) = review.action {
                Text("La respuesta se aceptará durante \(timeout) segundos.")
            }
            if let message = review.message {
                Text("Texto que vas a enviar").font(.headline)
                Text(verbatim: message).textSelection(.enabled)
            }
        }
    }
}
