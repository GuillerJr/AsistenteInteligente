import DesktopCore
import SwiftUI

struct ProductCredentialRequestView: View {
    let store: ProductInteractionStore
    let request: ProductCredentialRequest
    @State private var token = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label("Verificar credencial de GitHub", systemImage: "lock.shield")
                .font(.headline)
            Text("Jarvis comprobará el token una vez en api.github.com/user. El chat sólo recibe el resultado.")
                .font(.callout).foregroundStyle(.secondary)
            SecureField("Token de GitHub", text: $token)
                .accessibilityIdentifier("jarvis.product.credential.github")
                .privacySensitive()
                .disabled(store.blocksInteraction)
            HStack {
                Button("No verificar") {
                    token = ""
                    Task { await store.decideCredential(request, token: nil) }
                }
                Spacer()
                Button("Verificar en GitHub") {
                    let value = token
                    token = ""
                    Task { await store.decideCredential(request, token: value) }
                }.buttonStyle(.borderedProminent)
                    .disabled(token.isEmpty || token.utf8.count > 512)
            }.disabled(store.blocksInteraction)
        }
        .padding(.horizontal, 24).padding(.vertical, 12)
        .background(.quaternary)
        .onDisappear { token = "" }
    }
}
