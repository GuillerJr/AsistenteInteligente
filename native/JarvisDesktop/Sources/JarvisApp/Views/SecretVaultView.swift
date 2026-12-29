import DesktopCore
import SwiftUI

@MainActor
struct SecretVaultView: View {
    let chat: ChatStore
    let isPresented: @MainActor () -> Bool
    @State private var store = SecretVaultStore()

    private struct Context: Hashable {
        let runtime: UUID
        let directory: String
        let device: String
        let inode: String
    }

    private var context: Context? {
        guard isPresented(), chat.ready, !chat.isRecoveryOnly, !chat.isShuttingDown,
              !chat.handoffPreparing, chat.runtime.isActive, let options = chat.launchOptions,
              let identity = chat.localProfileStatus?.identity else { return nil }
        return Context(runtime: chat.runtime.id, directory: options.state, device: identity.device, inode: identity.inode)
    }

    var body: some View {
        Form {
            Section("Almacén de secretos") {
                Text("Guarda credenciales cifradas en este perfil. Cada referencia queda ligada a un adaptador y un destino.")
                    .font(.callout).foregroundStyle(.secondary)
                if let status = store.status, context != nil {
                    LabeledContent("Estado", value: stateTitle(status.state))
                    if status.cleanupPending {
                        Label("Hay un cierre pendiente. Las referencias afectadas ya no autorizan conexiones.", systemImage: "exclamationmark.circle")
                            .font(.callout).foregroundStyle(.orange)
                    }
                    if status.state == .unlocked || status.cleanupPending {
                        Button(status.cleanupPending ? "Completar cierre…" : "Bloquear almacén…") {
                            Task { if await store.lock() { await refreshAdapters() } }
                        }.disabled(store.isBusy)
                    }
                } else if store.isBusy {
                    ProgressView("Consultando el almacén…").controlSize(.small)
                } else {
                    Text("Estado sin confirmar. Actualiza para consultar este perfil.")
                        .font(.callout).foregroundStyle(.secondary)
                }
                Button("Actualizar estado") { Task { await store.refresh() } }
                    .disabled(context == nil || store.isBusy)
                if let error = store.errorMessage {
                    Label(error, systemImage: "exclamationmark.circle")
                        .font(.callout).foregroundStyle(.orange)
                } else if let notice = store.notice {
                    Text(notice).font(.callout).foregroundStyle(.secondary)
                }
            }

            if let status = store.status, context != nil, !status.cleanupPending {
                if status.state == .unlocked {
                    SecretReferencesSection(
                        references: status.references,
                        canChange: canChange && !store.isBusy,
                        canRevoke: !store.isBusy,
                        perform: submit
                    )
                    SecretVaultNewReferenceSection(enabled: canChange && !store.isBusy,
                                                   agents: chat.management.agents) { target, value in
                        submit(.put(target), value)
                    }
                } else {
                    SecretVaultUnlockSection(create: status.state == .unconfigured, enabled: canChange && !store.isBusy) { passphrase in
                        Task { await store.open(create: status.state == .unconfigured, passphrase: passphrase, canChange: { canChange }) }
                    }.id(status.state.rawValue)
                }
            }
        }
        .formStyle(.grouped)
        .task(id: context) { if let context { await observe(context) } }
        .onDisappear { store.disconnect() }
    }

    private var canChange: Bool { context != nil && chat.canChangeSession }

    private func stateTitle(_ state: SecretVaultStatus.State) -> String {
        switch state {
        case .unconfigured: "Sin configurar"
        case .locked: "Bloqueado"
        case .unlocked: "Desbloqueado"
        }
    }

    private func submit(_ action: SecretVaultAction, _ value: String?) {
        Task {
            let changed = await store.change(action, value: value, canChange: {
                if case .revoke = action { return context != nil }
                return canChange
            })
            if changed, !isCreation(action) { await refreshAdapters() }
        }
    }

    private func isCreation(_ action: SecretVaultAction) -> Bool {
        if case .put = action { return true }
        return false
    }

    private func refreshAdapters() async {
        guard context != nil else { return }
        await chat.productProjects.refresh()
        guard context != nil else { return }
        await chat.telegram.refreshFromUI()
    }

    private func observe(_ selection: Context) async {
        let current: @MainActor () -> Bool = { context == selection }
        guard current(), !Task.isCancelled else { return }
        let transport = LocalRPCClient(stateDirectory: selection.directory, runtime: chat.runtime)
        let connection = store.connect(SecretVaultClient(transport: transport), isCurrent: current)
        while current(), !Task.isCancelled {
            await store.refresh(clearError: false)
            do { try await Task.sleep(for: .seconds(5)) } catch { break }
        }
        store.disconnect(connection)
        await transport.close()
    }
}

@MainActor
private struct SecretVaultUnlockSection: View {
    let create: Bool
    let enabled: Bool
    let submit: (String) -> Void
    @State private var passphrase = ""
    @State private var confirmation = ""
    @FocusState private var focus: Field?

    private enum Field: Hashable { case passphrase, confirmation }

    var body: some View {
        Section(create ? "Crear almacén" : "Desbloquear almacén") {
            SecureField("Frase del almacén", text: $passphrase)
                .privacySensitive().focused($focus, equals: .passphrase)
            if create {
                SecureField("Repetir frase", text: $confirmation)
                    .privacySensitive().focused($focus, equals: .confirmation)
                Text("Usa una frase de al menos 12 bytes. La necesitarás para desbloquear el almacén después de reiniciar el servicio.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Button(create ? "Revisar creación…" : "Desbloquear") {
                let value = passphrase
                clear()
                submit(value)
            }.disabled(!SecretVaultClient.acceptsPassphrase(passphrase)
                        || (create && !passphrase.utf8.elementsEqual(confirmation.utf8)))
        }
        .disabled(!enabled)
        .onDisappear(perform: clear)
    }

    private func clear() {
        passphrase = ""
        confirmation = ""
        focus = nil
    }
}

@MainActor
private struct SecretReferencesSection: View {
    let references: [SecretReference]
    let canChange: Bool
    let canRevoke: Bool
    let perform: (SecretVaultAction, String?) -> Void
    @State private var rotation: SecretReference?

    var body: some View {
        Section("Referencias guardadas") {
            if references.isEmpty {
                Text("Agrega una referencia para guardar una credencial de GitHub o Telegram.")
                    .font(.callout).foregroundStyle(.secondary)
            }
            ForEach(references) { row in
                VStack(alignment: .leading, spacing: 8) {
                    Text(verbatim: row.target.label).font(.headline)
                    if row.target.destination.adapter == .github {
                        LabeledContent("Agente", value: row.target.agentID)
                            .font(.callout).textSelection(.enabled)
                    }
                    Text(verbatim: row.target.destination.address)
                        .font(.callout).foregroundStyle(.secondary)
                        .accessibilityLabel("Destino \(row.target.destination.address)")
                    if row.target.destination.adapter.isRetired {
                        Text("Referencia anterior. Las búsquedas web ya funcionan sin clave.")
                            .font(.callout).foregroundStyle(.secondary)
                    }
                    HStack {
                        if !row.target.destination.adapter.isRetired {
                            Button("Conectar…") { perform(.use(row), nil) }
                                .disabled(!canChange)
                            Button("Rotar…") { rotation = row }
                                .disabled(!canChange || rotation == row)
                        }
                        Button("Revocar…", role: .destructive) { perform(.revoke(row), nil) }
                            .disabled(!canRevoke)
                    }
                    if rotation == row {
                        SecretVaultRotationForm(row: row, submit: { value in
                            rotation = nil
                            perform(.rotate(row), value)
                        }, cancel: { rotation = nil })
                        .id(row.id).disabled(!canChange)
                    }
                }.accessibilityElement(children: .contain)
            }
        }.onChange(of: references) { _, current in
            if let rotation, !current.contains(rotation) { self.rotation = nil }
        }
    }
}

@MainActor
private struct SecretVaultRotationForm: View {
    let row: SecretReference
    let submit: (String) -> Void
    let cancel: () -> Void
    @State private var value = ""

    var body: some View {
        SecureField("Nueva credencial", text: $value).privacySensitive()
        HStack {
            Button("Revisar rotación…") {
                let submitted = value
                value = ""
                submit(submitted)
            }.disabled(!row.target.destination.accepts(value) || row.target.label.contains(value))
            Button("Cancelar") { value = ""; cancel() }
        }.onDisappear { value = "" }
    }
}

@MainActor
private struct SecretVaultNewReferenceSection: View {
    let enabled: Bool
    let agents: [AgentDescriptor]
    let submit: (SecretTarget, String) -> Void
    @State private var expanded = false
    @State private var adapter: SecretAdapter = .github
    @State private var agentID = "jarvis"
    @State private var label = ""
    @State private var owner = ""
    @State private var repository = ""
    @State private var botID = ""
    @State private var value = ""

    private var target: SecretTarget? {
        let destination: SecretDestination?
        switch adapter {
        case .github: destination = SecretDestination(githubOwner: owner, repository: repository)
        case .telegram: destination = SecretDestination(telegramBotID: botID)
        case .tavily: destination = nil
        }
        guard let destination else { return nil }
        if adapter == .github && agentID != "jarvis" && !agents.contains(where: { $0.id == agentID }) {
            return nil
        }
        return SecretTarget(label: label, destination: destination, agentID: adapter == .github ? agentID : "jarvis")
    }

    var body: some View {
        Section {
            DisclosureGroup("Agregar referencia", isExpanded: $expanded) {
                Picker("Adaptador", selection: $adapter) {
                    ForEach(SecretAdapter.allCases.filter { !$0.isRetired }) { adapter in
                        Text(adapter.title).tag(adapter)
                    }
                }
                TextField("Nombre de la referencia", text: $label)
                switch adapter {
                case .github:
                    Picker("Agente autorizado", selection: $agentID) {
                        if !agents.contains(where: { $0.id == "jarvis" }) { Text("Jarvis").tag("jarvis") }
                        ForEach(agents) { agent in Text(verbatim: agent.name).tag(agent.id) }
                    }
                    Text("Solo el agente \(agentID) podrá usar esta referencia de GitHub.")
                        .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    TextField("Dueño u organización", text: $owner)
                    TextField("Repositorio", text: $repository)
                case .telegram:
                    TextField("ID del bot", text: $botID)
                    Text("El ID son los dígitos anteriores a los dos puntos en el token del bot.")
                        .font(.caption).foregroundStyle(.secondary)
                case .tavily: EmptyView()
                }
                SecureField("Credencial", text: $value).privacySensitive()
                Button("Revisar referencia…") {
                    guard let target else { return }
                    let submitted = value
                    value = ""
                    expanded = false
                    submit(target, submitted)
                }.disabled(target?.destination.accepts(value) != true || label.contains(value))
            }
        }
        .disabled(!enabled)
        .onChange(of: adapter) { value = ""; agentID = "jarvis" }
        .onChange(of: agentID) { value = "" }
        .onChange(of: expanded) { if !expanded { value = "" } }
        .onDisappear { value = "" }
    }
}
