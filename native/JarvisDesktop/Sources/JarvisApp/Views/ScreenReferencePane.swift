import DesktopCore
import SwiftUI

@MainActor struct ScreenReferencePane: View {
    let reference: ScreenReference
    let sessions: [ChatSession]
    let isFocused: Bool
    let canNavigate: Bool
    let navigate: (SessionScope) -> Void
    let close: () -> Void
    @Environment(\.profilePalette) private var palette

    private var secondary: Color { palette?.color(.secondaryForeground) ?? .secondary }

    var body: some View {
        VStack(spacing: 0) {
            HStack(alignment: .center, spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(verbatim: reference.title)
                        .font(.callout.weight(.semibold)).lineLimit(1)
                        .accessibilityAddTraits(.isHeader)
                    Text(isFocused ? "Sólo lectura · Panel activo" : "Sólo lectura")
                        .font(.caption).foregroundStyle(secondary)
                }
                Spacer(minLength: 4)
                Menu {
                    ForEach(sessions.filter { !$0.archived }) { session in
                        Button {
                            navigate(session.scope)
                        } label: {
                            Label(session.title, systemImage: session.temporary ? "clock" : "bubble.left")
                        }
                        .disabled(session.scope == reference.scope)
                    }
                } label: {
                    Image(systemName: "bubble.left.and.bubble.right")
                }
                .menuStyle(.borderlessButton)
                .fixedSize()
                .help("Cambiar la conversación del panel secundario")
                .accessibilityLabel("Cambiar la conversación del panel secundario")
                .disabled(!canNavigate)
                Button("Cerrar panel secundario", systemImage: "xmark", action: close)
                    .labelStyle(.iconOnly)
                    .help("Cerrar panel secundario")
            }.padding(12)
            Divider()
            if reference.truncated {
                Text("Vista parcial de la conversación")
                    .font(.caption).foregroundStyle(secondary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 14).padding(.top, 8)
            }
            if reference.messages.isEmpty {
                ContentUnavailableView("Sin mensajes", systemImage: "bubble.left",
                    description: Text("Elige otra conversación en este panel para consultar sus mensajes."))
            } else {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 16) {
                        ForEach(reference.messages) { message in
                            VStack(alignment: .leading, spacing: 4) {
                                Text(message.role == "user" ? "Tú" : message.role == "assistant" ? "Jarvis" : "Sistema")
                                    .font(.caption.weight(.semibold)).foregroundStyle(secondary)
                                Text(verbatim: message.text)
                                    .font(.callout).textSelection(.enabled)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                        }
                    }.padding(14)
                }.id(reference.scope)
            }
        }
        .background {
            if let palette { palette.color(.background) }
            else { Rectangle().fill(.background) }
        }
        .foregroundStyle(palette?.color(.foreground) ?? .primary)
        .overlay(alignment: .top) {
            if isFocused { Rectangle().fill(palette?.color(.accent) ?? .accentColor).frame(height: 2).allowsHitTesting(false) }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Panel secundario")
        .accessibilityIdentifier("jarvis.screen.secondary")
        .privacySensitive()
    }
}

@MainActor struct ScreenBrowserStatusView: View {
    let host: NativeAutomationHost

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("Pestañas del navegador").font(.headline)
                if let tabs = host.browserStatus["tabs"].array {
                    let managed = tabs.filter { $0["mode"].string == "managed" }.count
                    let attached = tabs.filter { $0["mode"].string == "attached" }.count
                    LabeledContent("Administradas por Jarvis", value: managed.formatted())
                    LabeledContent("Adjuntas", value: attached.formatted())
                    if tabs.isEmpty {
                        Text("Cuando una operación aprobada abra o adjunte una pestaña, aparecerá en el recuento.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                } else {
                    Text("Estado del navegador sin confirmar.").font(.callout).foregroundStyle(.secondary)
                }
                Button("Actualizar estado") { Task { await host.refreshLocalStatus() } }
                    .disabled(!host.connected || host.lifecycleBusy)
            }.padding()
        }.task { await host.refreshLocalStatus() }
    }
}
