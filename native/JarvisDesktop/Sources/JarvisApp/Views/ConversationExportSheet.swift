import AppKit
import DesktopCore
import SwiftUI

struct ConversationExportAction {
    let enabled: Bool
    let run: () -> Void
}

private struct ConversationExportKey: FocusedValueKey {
    typealias Value = ConversationExportAction
}

extension FocusedValues {
    var conversationExport: ConversationExportAction? {
        get { self[ConversationExportKey.self] }
        set { self[ConversationExportKey.self] = newValue }
    }
}

@MainActor struct ConversationExportSheet: View {
    @Bindable var flow: ConversationExport
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            VStack(alignment: .leading, spacing: 4) {
                Text(heading).font(.title2.weight(.semibold))
                if !flow.decided, flow.current, let review = flow.review {
                    Text(verbatim: review.title).lineLimit(2).foregroundStyle(.secondary)
                }
            }
            if let review = flow.review {
                if flow.current { reviewDetails(review) }
            } else {
                fileEditor
            }
            if let error = flow.errorMessage {
                Label(error, systemImage: "exclamationmark.triangle").fixedSize(horizontal: false, vertical: true)
            }
            if flow.busy {
                ProgressView(flow.decided ? "Registrando la decisión…" : "Preparando la revisión…")
                    .controlSize(.small)
            } else if flow.decided {
                if flow.outcome == .uncertain {
                    Text("Comprueba el archivo y su huella en la carpeta antes de volver a exportar. Jarvis no repetirá la operación.")
                }
                closeButton
            } else if !flow.current {
                Text("La conversación o su espacio de trabajo cambió. Vuelve a abrir la exportación.")
                closeButton
            } else if flow.review != nil {
                TimelineView(.periodic(from: .now, by: 1)) { _ in
                    if flow.expired {
                        Text("La revisión caducó. Cierra esta ventana para preparar otra.")
                        closeButton
                    } else {
                        decisionButtons
                    }
                }
            } else {
                HStack {
                    Spacer()
                    Button("Cancelar") { dismiss() }.keyboardShortcut(.cancelAction)
                    Button("Revisar exportación…") { Task { await flow.prepare() } }
                        .disabled(!flow.canPrepare)
                        .keyboardShortcut(.defaultAction)
                }
            }
        }
        .padding(22)
        .frame(width: 520, alignment: .leading)
        .interactiveDismissDisabled(flow.busy || (flow.review != nil && !flow.decided))
    }

    private var heading: String {
        switch flow.outcome {
        case .exported: return "Conversación exportada"
        case .uncertain: return "No se pudo confirmar el guardado"
        case .denied: return "Exportación descartada"
        case nil: return flow.review == nil ? "Exportar conversación" : "Revisar exportación"
        }
    }

    private var fileEditor: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Nombre del archivo").font(.headline)
            TextField("Conversación.md", text: $flow.filename)
                .accessibilityLabel("Nombre del archivo Markdown")
                .disabled(flow.busy)
            if flow.validName {
                Text("Jarvis creará un archivo nuevo en la carpeta de trabajo del chat activo.")
            } else {
                Text("Usa un nombre .md de hasta 180 bytes, sin rutas, punto inicial ni espacios exteriores. AGENTS.md, CLAUDE.md y SKILL.md están reservados.")
            }
        }
    }

    private func reviewDetails(_ review: ConversationExportReview) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            ScrollView {
                VStack(alignment: .leading, spacing: 6) {
                    Text(verbatim: review.filename).font(.headline)
                    Text(verbatim: review.workspace)
                    Text("Revisión \(review.revision) · \(review.messageCount) mensajes · \(review.attachmentCount) adjuntos · \(review.bytes) bytes")
                    Text("SHA-256").font(.caption).foregroundStyle(.secondary)
                    Text(verbatim: review.sha256).font(.system(.callout, design: .monospaced))
                    if flow.decided {
                        Text("Operación \(review.id)").font(.caption)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .textSelection(.enabled)
            }
            .frame(height: 164)
            if !flow.decided {
                Text("Quien tenga acceso a esta carpeta podría leer los mensajes y sus referencias. Los adjuntos se citan sin copiar su contenido.")
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var decisionButtons: some View {
        HStack {
            Spacer()
            ExportDecisionButton(allow: false) {
                Task {
                    await flow.decide(allow: false)
                    if flow.outcome == .denied { dismiss() }
                }
            }.fixedSize()
            ExportDecisionButton(allow: true) { Task { await flow.decide(allow: true) } }
                .fixedSize()
        }
        .disabled(!flow.canDecide)
    }

    private var closeButton: some View {
        HStack {
            Spacer()
            Button("Cerrar") { dismiss() }.keyboardShortcut(.cancelAction)
        }
    }
}

/// Keep each decision addressable and keyboard accessible across timeline
/// updates. Return in the filename editor must never authorize a write.
private struct ExportDecisionButton: NSViewRepresentable {
    let allow: Bool
    let action: () -> Void

    @MainActor final class Coordinator: NSObject {
        var action: (() -> Void)?
        @objc func choose() { action?() }
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> NSButton {
        let title = allow ? "Guardar Markdown" : "Descartar"
        let button = NSButton(title: title, target: context.coordinator,
                              action: #selector(Coordinator.choose))
        button.setAccessibilityIdentifier(allow ? "jarvis.export.save" : "jarvis.export.discard")
        button.setAccessibilityLabel(title)
        button.setAccessibilityHelp(allow ? "Guarda un archivo nuevo en la carpeta revisada."
                                         : "Cierra la revisión sin guardar el archivo.")
        if allow {
            button.bezelColor = .controlAccentColor
        } else {
            button.keyEquivalent = "\u{1b}"
            button.keyEquivalentModifierMask = []
        }
        return button
    }

    func updateNSView(_ button: NSButton, context: Context) {
        context.coordinator.action = action
        button.isEnabled = context.environment.isEnabled
    }
}
