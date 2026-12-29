import DesktopCore
import SwiftUI

enum SessionContextCounts {
    static func references(decisions: Int, receipts: Int) -> String {
        let decisionText = decisions == 1 ? "1 decisión" : "\(decisions) decisiones"
        let receiptText = receipts == 1 ? "1 recibo" : "\(receipts) recibos"
        return "\(decisionText) · \(receiptText)"
    }

    static func messages(kept: Int, omitted: Int) -> String {
        let keptText = kept == 1 ? "1 mensaje conservado" : "\(kept) mensajes conservados"
        return "\(keptText) · \(omitted) fuera del contexto"
    }
}

struct SessionCoreView: View {
    @Bindable var store: ChatStore
    @State private var decisions = ""
    @State private var budget = 12000
    @State private var keepRecent = 12
    @State private var branchTitle = "Rama de conversación"
    @State private var rewindPoint = 0

    private var points: [ChatMessage] { store.messages.filter { $0.sequence != nil && $0.role != "system" } }
    private var mayChange: Bool {
        store.canChangeSession && store.sessionCore.scope == store.selected?.scope
            && store.sessionCore.snapshot != nil && !store.contextNeedsRefresh
    }
    private var reviewingSummary: Bool {
        summarySelection != nil
    }
    private var summarySelection: SessionSummaryPlan? {
        guard store.sessionCore.scope == store.selected?.scope else { return nil }
        return store.sessionCore.summaryPlan ?? store.sessionCore.activeSummary ?? store.sessionCore.summaryResult?.plan
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                Text("Contexto y ramas").font(.title3.bold())
                Text("Revisa el contexto que continuará el modelo. El historial y los registros de acciones conservan su identidad.")
                    .font(.callout).foregroundStyle(.secondary)
                Button("Consultar contexto", systemImage: "arrow.clockwise") {
                    Task { await store.refreshSessionContext() }
                }.disabled(!store.ready || store.busy || store.sessionCore.isRequesting || reviewingSummary)
                if store.sessionCore.isRequesting && !store.sessionCore.isSummarizing {
                    ProgressView("Consultando o publicando…")
                }
                if let snapshot = store.sessionCore.snapshot, store.sessionCore.scope == store.selected?.scope {
                    if store.contextNeedsRefresh && !reviewingSummary {
                        Text("Hay mensajes nuevos. Vuelve a consultar el contexto antes de continuar.")
                            .font(.callout).foregroundStyle(.secondary)
                    }
                    LabeledContent("Revisión", value: String(snapshot.revision))
                    LabeledContent("Mensajes y registros", value: String(snapshot.messageCount))
                    if let checkpoint = snapshot.checkpoint {
                        Text("Última compactación · \(checkpoint.byteLength) bytes")
                            .font(.callout)
                        Text(SessionContextCounts.messages(kept: checkpoint.keptMessages, omitted: checkpoint.omittedMessages))
                            .font(.callout)
                        Text(SessionContextCounts.references(decisions: checkpoint.decisions, receipts: checkpoint.receipts))
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    Divider()
                    Text("Decisiones que añadir al contexto").font(.headline)
                    Text("Una por línea, hasta 16 en total. Si lo dejas vacío, conserva las anteriores. Son datos de contexto y no autorizaciones de herramientas.")
                        .font(.caption).foregroundStyle(.secondary)
                    TextEditor(text: $decisions).frame(minHeight: 90).border(.quaternary)
                        .disabled(store.sessionCore.blocksInteraction || reviewingSummary)
                        .accessibilityLabel("Decisiones para conservar en el contexto")
                    VStack(alignment: .leading, spacing: 10) {
                        Picker("Límite de historial", selection: $budget) {
                            ForEach([4096, 8000, 12000, 16000], id: \.self) { count in
                                Text("\(count) bytes").tag(count)
                            }
                        }
                        Stepper("Mensajes recientes · hasta \(keepRecent)", value: $keepRecent, in: 1...40)
                        Text("Jarvis calcula la compactación en este Mac. Puedes revisarla sin enviar nada a un proveedor.")
                            .font(.caption).foregroundStyle(.secondary)
                        Button("Revisar compactación…") {
                            guard let scope = store.selected?.scope else { return }
                            Task { [decisions, budget, keepRecent] in
                                await store.compactSession(decisions: decisions, budget: budget,
                                    keepRecent: keepRecent, scope: scope, revision: snapshot.revision)
                            }
                        }
                    }
                    .disabled(!mayChange || snapshot.revision == 0 || reviewingSummary)
                    summaryControls(snapshot)
                    Divider()
                    Text("Continuar desde un punto anterior").font(.headline)
                    Text("Crea otra conversación. Los efectos ya ejecutados se conservan.")
                        .font(.caption).foregroundStyle(.secondary)
                    Picker("Último mensaje de la rama", selection: $rewindPoint) {
                        Text("Selecciona un punto").tag(0)
                        ForEach(points) { message in
                            Text("\(message.sequence ?? 0) · \(message.role == "user" ? "Tú" : "Jarvis") · \(message.text.prefix(50))")
                                .tag(message.sequence ?? 0)
                        }
                    }
                    TextField("Título de la rama", text: $branchTitle)
                    Button("Revisar creación de rama…") {
                        Task { await store.rewindSession(until: rewindPoint, title: branchTitle) }
                    }.disabled(!mayChange || reviewingSummary || rewindPoint == 0 || branchTitle.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
                if let result = store.sessionCore.result {
                    Text(result.isHistoricalObservation ? "Registro local consultado; no confirma la recepción original ni repite la operación." : "Operación registrada en Jarvis.")
                        .font(.callout)
                    Text(result.id).font(.caption.monospaced()).textSelection(.enabled)
                    if let branch = result.branch {
                        Button("Abrir rama creada") { Task { await store.openSessionBranch(branch) } }
                            .disabled(!store.canChangeSession)
                    }
                }
                if !store.sessionCore.operations.isEmpty {
                    Divider()
                    Text("Registros de esta conversación").font(.headline)
                    Text("Consultar un registro recupera su resultado local sin ejecutar de nuevo la operación.")
                        .font(.caption).foregroundStyle(.secondary)
                    ForEach(store.sessionCore.operations, id: \.id) { operation in
                        Button("\(operation.kind == "compact" ? "Compactación" : "Rama") · \(operation.id.prefix(12))") {
                            Task { await store.sessionCore.inspect(operation) }
                        }.disabled(store.sessionCore.blocksInteraction || reviewingSummary)
                    }
                    if store.sessionCore.hasMoreOperations {
                        Button("Consultar más registros") { Task { await store.sessionCore.loadMoreOperations() } }
                            .disabled(store.sessionCore.isRequesting || reviewingSummary)
                    }
                }
                if let error = store.sessionCore.errorMessage {
                    Text(error).foregroundStyle(.orange).font(.callout).textSelection(.enabled)
                }
                if store.sessionCore.responseUnconfirmed {
                    Text("La respuesta se perdió. Consulta el recibo con el mismo identificador antes de continuar.")
                        .font(.callout)
                    Button("Conservar resultado sin confirmar") { store.sessionCore.retainUnconfirmed() }
                        .disabled(store.sessionCore.isRequesting)
                }
            }.padding(20)
        }
        .task(id: store.selected?.scope) {
            rewindPoint = 0
            if !reviewingSummary {
                decisions = ""
                await store.refreshSessionContext()
            }
        }
        .onChange(of: summarySelection, initial: true) {
            // Reopening the inspector must show the exact choices that produced the preview.
            guard let plan = summarySelection else { return }
            decisions = plan.decisions.joined(separator: "\n")
            budget = plan.budget
            keepRecent = plan.keepRecent
        }
    }

    @ViewBuilder private func summaryControls(_ snapshot: SessionContextSnapshot) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Síntesis opcional con Codex").font(.headline)
            if let active = store.sessionCore.activeSummary {
                ProgressView("Preparando la síntesis…").controlSize(.small)
                Text("Codex tiene 60 segundos para responder. Si cambias de chat, Jarvis cancela la solicitud. Los mensajes ya enviados no se pueden retirar.")
                    .font(.callout).foregroundStyle(.secondary)
                Button("Cancelar síntesis") {
                    Task {
                        guard summarySelection == active else { return }
                        await store.sessionCore.cancelSummary()
                    }
                }
            } else if let result = store.sessionCore.summaryResult, result.plan.scope == store.selected?.scope {
                SessionSummaryReviewView(result: result, canApply: store.canApplyContextSummary(result),
                    apply: { Task { await store.applyContextSummary(result) } },
                    discard: {
                        Task {
                            guard store.sessionCore.summaryResult == result else { return }
                            await store.sessionCore.cancelSummary()
                        }
                    })
                    .disabled(store.sessionCore.blocksInteraction)
            } else {
                Text("Con tu permiso, Codex con ChatGPT resumirá mensajes completados que quedarían fuera del contexto. Revisa el envío de hasta 80 mensajes (24 000 bytes) a un hilo temporal sin herramientas.")
                    .font(.callout).foregroundStyle(.secondary)
                Button("Revisar envío a Codex…") {
                    guard let scope = store.selected?.scope else { return }
                    Task { [decisions, budget, keepRecent] in
                        await store.requestContextSummary(decisions: decisions, budget: budget,
                            keepRecent: keepRecent, scope: scope, revision: snapshot.revision)
                    }
                }.disabled(!mayChange || snapshot.revision == 0 || !store.connected || reviewingSummary)
                if !store.connected {
                    Text("Conecta ChatGPT en Ajustes para solicitar la síntesis.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
        }
    }
}

struct SessionSummaryReviewView: View {
    let result: SessionSummaryResult
    let canApply: Bool
    let apply: () -> Void
    let discard: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            GroupBox {
                Text(verbatim: result.visibleSummary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            } label: {
                Label("Texto de Codex · No fiable", systemImage: "exclamationmark.triangle")
                    .font(.callout.bold())
            }
            Text("Comprueba la síntesis antes de aplicarla. Solo se usará como contexto histórico. Las decisiones y los recibos se conservan por separado.")
                .font(.callout).foregroundStyle(.secondary)
            Text("Contexto tras compactar").font(.subheadline.bold())
            Text(SessionContextCounts.messages(kept: result.preview.keptMessages, omitted: result.preview.omittedMessages))
            let references = SessionContextCounts.references(decisions: result.preview.decisionCount, receipts: result.preview.receipts)
            Text("\(result.preview.byteLength) de \(result.preview.budget) bytes · \(references)")
            if canApply {
                Text("Tienes cinco minutos desde que se generó la propuesta. Puedes descartarla sin cambiar el chat.")
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                Text("Esta propuesta ya no se puede aplicar. Descártala y vuelve a consultar el contexto.")
                    .font(.callout).foregroundStyle(.secondary)
            }
            ViewThatFits(in: .horizontal) {
                HStack { actions }
                VStack(alignment: .leading) { actions }
            }
        }.font(.callout)
    }

    @ViewBuilder private var actions: some View {
        Button("Revisar y aplicar…", action: apply).disabled(!canApply)
        Button("Descartar síntesis", action: discard)
    }
}
