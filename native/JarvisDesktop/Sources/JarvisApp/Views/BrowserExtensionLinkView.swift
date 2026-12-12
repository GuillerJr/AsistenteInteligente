import AppKit
import DesktopCore
import SwiftUI

struct BrowserExtensionLinkView: View {
    @Bindable var store: ChatStore

    var body: some View {
        let host = store.automation
        let relay = host.extensionRelay
        let ownsLink = host.relaySessionID == store.selected?.id
        VStack(alignment: .leading, spacing: 8) {
            Text("Pestaña de Chrome").font(.subheadline.bold())
            if let target = relay.targetID, ownsLink {
                Label("Pestaña vinculada a este chat", systemImage: "link")
                Text("Pasa al chat esta referencia y el origen de la página. Cada acción del navegador conserva su revisión habitual.")
                    .font(.caption).foregroundStyle(.secondary)
                LabeledContent("Referencia") {
                    Text(target).font(.caption.monospaced()).textSelection(.enabled)
                }
            } else if let port = relay.port, let code = relay.code, ownsLink {
                Text("En la pestaña elegida, abre la extensión Jarvis e introduce el puerto y el código. El código dura dos minutos y no se comparte en el chat.")
                    .font(.caption).foregroundStyle(.secondary)
                LabeledContent("Puerto") {
                    Text(String(port)).font(.body.monospacedDigit()).textSelection(.enabled)
                }
                LabeledContent("Código de enlace") {
                    Text(code).font(.caption.monospaced()).textSelection(.enabled).privacySensitive()
                }
                Button("Copiar código de enlace") {
                    guard relay.code == code else { return }
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(code, forType: .string)
                }
            } else if relay.port != nil && ownsLink {
                Text("Confirmando la conexión con Chrome…")
                    .font(.caption).foregroundStyle(.secondary)
            } else if relay.port != nil {
                Text("Hay un enlace reservado para otro chat.")
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                Text("Sólo se vincula la pestaña que elijas. Jarvis puede navegar dentro del mismo origen con tu aprobación. El acceso termina si navegas por tu cuenta, cierras la pestaña o revocas el enlace.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if relay.port != nil {
                Button("Revocar enlace de Chrome", role: .destructive) { host.endBrowserExtensionLink() }
            } else {
                Button(host.relayLinkStarting ? "Preparando enlace…" : "Preparar enlace con Chrome…") {
                    guard let session = store.selected, !session.archived,
                          OwnerManagementReview.confirm(title: "Vincular una pestaña de Chrome",
                            action: "Preparar para este chat",
                            detail: "Jarvis abrirá una invitación local temporal. Tú eliges la pestaña desde la extensión. La conexión se revoca en cualquiera de las dos aplicaciones.",
                            isCurrent: { host.connected && !host.lifecycleBusy && store.selected?.id == session.id })
                    else { return }
                    Task { await host.beginBrowserExtensionLink(sessionID: session.id) }
                }
                .disabled(!host.connected || host.lifecycleBusy || host.relayLinkStarting
                          || store.selected == nil || store.selected?.archived == true)
            }
        }
    }
}
