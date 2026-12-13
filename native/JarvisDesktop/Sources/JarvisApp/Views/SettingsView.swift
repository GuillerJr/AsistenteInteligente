import DesktopCore
import SwiftUI

@MainActor struct SettingsView: View {
    let store: ChatStore
    let delegate: AppDelegate
    let profiles: AppProfileCoordinator
    @AppStorage("jarvis.openShortcut") private var shortcut = "commandShiftJ"
    @State private var windowVisible = false
    @State private var maintenanceViewID = UUID()
    @State private var visibilityDelivery = WindowVisibilityDelivery()
    private var navigation: SettingsOwnerNavigation { delegate.settingsNavigation }
    private var selectedTab: String { navigation.selectedTab }
    private var notices: [OwnerDecisionNotice] { delegate.ownerDecisionNotices }

    var body: some View {
        VStack(spacing: 0) {
            if let notice = navigation.attention(in: notices) { OwnerDecisionBanner(notice: notice, navigation: navigation) }
        TabView(selection: Binding(get: { navigation.selectedTab }, set: { navigation.select($0) })) {
        Group {
        Form {
            Section("Escritorio") {
                Picker("Abrir Jarvis", selection: $shortcut) {
                    Text("⌘⇧J").tag("commandShiftJ")
                    Text("⌥Espacio").tag("optionSpace")
                    Text("Desactivado").tag("disabled")
                }
                .onChange(of: shortcut) { _, value in delegate.installShortcut(value) }
                if let error = delegate.shortcutError { Text(error).foregroundStyle(.red) }
                Text("Cerrar la ventana mantiene Jarvis en la barra de menús. Usa «Salir de Jarvis» para cerrar también el servicio.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if !store.isRecoveryOnly {
                ProfileThemeSettingsSection(status: store.access.profileTheme, access: store.access)
                    .disabled(!store.ready || store.coreBlocksHost || store.maintenance.blocksInteraction
                              || store.recovery.blocksInteraction || profiles.isOpening)
            }
            Section("Cuenta de ChatGPT") {
                Text(store.statusText)
                HStack {
                    Button("Abrir inicio de sesión") { Task { await store.login() } }.disabled(store.isRecoveryOnly || !store.ready || store.coreBlocksHost || store.maintenance.blocksInteraction || store.channelRestoration.blocksInteraction || store.memoryRestoration.blocksInteraction || store.recovery.blocksInteraction || store.restored.blocksInteraction || profiles.isOpening)
                    Button("Cerrar sesión") { Task { await store.logout() } }
                        .disabled(store.isRecoveryOnly || !store.connected || store.activeRunID != nil || store.coreBlocksHost || store.maintenance.blocksInteraction || store.channelRestoration.blocksInteraction || store.memoryRestoration.blocksInteraction || store.recovery.blocksInteraction || store.restored.blocksInteraction || profiles.isOpening)
                }
                Button(store.providerModelsLoading ? "Consultando modelos…" : "Ver modelos disponibles") {
                    Task { await store.loadProviderModels() }
                }.disabled(store.isRecoveryOnly || !store.connected || store.providerModelsLoading || profiles.isOpening)
                ForEach(store.connected ? store.providerModels : []) { model in
                    HStack {
                        Text(model.displayName)
                        if model.isDefault { Text("Predeterminado").font(.caption).foregroundStyle(.secondary) }
                        if !model.acceptsImages { Text("Sin imágenes").font(.caption).foregroundStyle(.secondary) }
                    }
                }
                if store.connected && !store.providerModels.isEmpty {
                    Text("Catálogo de tu cuenta oficial. Jarvis usa el modelo predeterminado de Codex; elegir otro modelo aún no está disponible.")
                        .font(.caption).foregroundStyle(.secondary)
                }
                Button(store.providerLimitsLoading ? "Consultando límites…" : "Ver límites de uso") {
                    Task { await store.loadProviderLimits() }
                }.disabled(store.isRecoveryOnly || !store.connected || store.providerLimitsLoading || profiles.isOpening)
                ForEach(store.connected ? store.providerLimits : []) { limit in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(limit.name ?? (limit.id == "codex" ? "Codex" : limit.id))
                        if let plan = limit.plan { Text("Plan: \(plan)").font(.caption).foregroundStyle(.secondary) }
                        if let window = limit.primary { Text(ProviderLimit.describe(window)).font(.caption) }
                        if let window = limit.secondary { Text(ProviderLimit.describe(window)).font(.caption) }
                        if limit.reached != nil { Text("Límite alcanzado").font(.caption).foregroundStyle(.orange) }
                        if limit.unlimitedCredits == true { Text("Créditos ilimitados").font(.caption).foregroundStyle(.secondary) }
                        else if let balance = limit.creditBalance { Text("Créditos: \(balance.formatted())").font(.caption).foregroundStyle(.secondary) }
                    }
                }
                if store.connected && store.providerLimitsLoaded && store.providerLimits.isEmpty {
                    Text("Tu cuenta no informó límites. Un dato ausente no significa uso cero.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            Section("Perfil actual") {
                if let path = store.launchOptions?.state { Text(path).font(.caption).textSelection(.enabled) }
                Text("La elección del perfil es local a esta sesión de la app; no cambia el perfil de un próximo inicio.").font(.caption).foregroundStyle(.secondary)
            }
            Section("Estado de esta base") {
                Text(distributionDescription)
                Text("Las capacidades disponibles se consultan en «Herramientas» y «Memoria». La paridad completa de la base permanece en construcción.")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }.formStyle(.grouped).tabItem { Label("General", systemImage: "gearshape") }.tag("general")
            MaintenanceView(maintenance: store.maintenance, navigation: navigation, mayBegin: !store.channelRestoration.blocksInteraction && !store.memoryRestoration.blocksInteraction && !store.recovery.blocksInteraction && !store.restored.blocksInteraction && store.ready && !store.starting && !store.handoffPreparing && !store.busy && store.activeRunID == nil && !store.voice.canStopDictation, mayConfigure: !store.isRecoveryOnly).tabItem { Label("Mantenimiento", systemImage: "externaldrive.badge.timemachine") }.tag("maintenance")
            if !store.isRecoveryOnly {
            SecretVaultView(chat: store, isPresented: { windowVisible && selectedTab == "secrets" && !profiles.isOpening })
                .tabItem { Label("Secretos", systemImage: "lock.shield") }.tag("secrets")
            RestoreProfileView(restored: store.restored, navigation: navigation, profiles: profiles, runtimeID: store.runtime.id, mayBegin: !store.channelRestoration.blocksInteraction && !store.memoryRestoration.blocksInteraction && !store.recovery.blocksInteraction && !store.maintenance.blocksInteraction && store.ready && !store.starting && !store.handoffPreparing && !store.busy && store.activeRunID == nil && !store.voice.canStopDictation && !profiles.isOpening).tabItem { Label("Perfil restaurado", systemImage: "arrow.triangle.2.circlepath") }.tag("restored")
            RestoredChannelsView(channels: store.channelRestoration, telegram: store.telegram, navigation: navigation, mayBegin: !store.coreBlocksHost && store.ready && !store.starting && !store.busy && !store.handoffPreparing && !profiles.isOpening && store.activeRunID == nil && !store.voice.canStopDictation && !store.maintenance.blocksInteraction && !store.memoryRestoration.blocksInteraction && !store.restored.blocksInteraction && !store.recovery.blocksInteraction).tabItem { Label("Canales", systemImage: "point.3.connected.trianglepath.dotted") }.tag("channels-restored")
            RestoredMemoryView(restoration: store.memoryRestoration, navigation: navigation, agents: store.management.agents, mayBegin: !store.coreBlocksHost && store.ready && !store.starting && !store.handoffPreparing && !store.busy && store.activeRunID == nil && !store.voice.canStopDictation && !profiles.isOpening && !store.maintenance.blocksInteraction && !store.channelRestoration.blocksInteraction && !store.restored.blocksInteraction && !store.recovery.blocksInteraction).tabItem { Label("Memoria conservada", systemImage: "brain") }.tag("memory-restored")
            }
            RecoveryCenterView(recovery: store.recovery, navigation: navigation, workspacePath: store.access.workspacePath,
                profilePath: store.launchOptions?.state, maintenance: store.maintenance, origin: store.releaseProposalOrigin,
                mayBegin: !store.coreBlocksHost && store.ready && !store.starting && !store.handoffPreparing
                    && !store.busy && store.activeRunID == nil && !store.voice.canStopDictation && !profiles.isOpening
                    && !store.maintenance.blocksInteraction && !store.channelRestoration.blocksInteraction
                    && !store.memoryRestoration.blocksInteraction && !store.restored.blocksInteraction)
                .tabItem { Label("Recuperación", systemImage: "externaldrive.badge.checkmark") }.tag("recovery")
        }.disabled(!store.ready || store.starting || store.isShuttingDown)
            ResidentServiceView(store: store, login: delegate.loginItems, profiles: profiles)
                .tabItem { Label("Servicio", systemImage: "server.rack") }.tag("service")
        }
        }.frame(width: 760, height: 680)
            .onAppear { navigation.configure(runtimeID: store.runtime.id); navigation.detect(notices, visible: windowVisible) }
            .onChange(of: notices) { _, rows in navigation.detect(rows, visible: windowVisible) }
            .background(SettingsWindowVisibilityBridge(delivery: visibilityDelivery) { visible in
                let justOpened = visible && !windowVisible
                windowVisible = visible
                if justOpened, let notice = navigation.attention(in: notices) { navigation.reveal(notice) }
                // Use the delivered value directly: teardown can outlive the
                // SwiftUI storage while still needing to retire this owner.
                store.maintenance.setVisible(maintenanceViewID, visible: visible && selectedTab == "maintenance")
                store.restored.setVisible(maintenanceViewID, visible: visible && selectedTab == "restored")
                store.channelRestoration.setVisible(maintenanceViewID, visible: visible && selectedTab == "channels-restored")
                store.memoryRestoration.setVisible(maintenanceViewID, visible: visible && selectedTab == "memory-restored")
                store.recovery.setVisible(maintenanceViewID, visible: visible && selectedTab == "recovery")
            })
            .onChange(of: selectedTab) { _, _ in updateMaintenanceVisibility() }
            .onDisappear {
                windowVisible = false
                store.maintenance.setVisible(maintenanceViewID, visible: false)
                store.restored.setVisible(maintenanceViewID, visible: false)
                store.channelRestoration.setVisible(maintenanceViewID, visible: false)
                store.memoryRestoration.setVisible(maintenanceViewID, visible: false)
                store.recovery.setVisible(maintenanceViewID, visible: false)
            }
    }
    private var distributionDescription: String {
        switch store.launchOptions?.distributionMode {
        case .selfContained: "Runtime Python, dependencias y cliente oficial de Codex incluidos en el paquete. La cuenta se conecta por elección del dueño."
        case .qualification: "Paquete autocontenido de cualificación con perfil sintético fijado. No modifica Ítems de inicio."
        case .development: "Cliente nativo de desarrollo. Requiere las rutas explícitas del runtime Python y del cliente oficial de Codex."
        case nil: "El paquete o su configuración de arranque todavía no están admitidos. Consulta el estado del servicio."
        }
    }
    private func updateMaintenanceVisibility() {
        store.maintenance.setVisible(maintenanceViewID, visible: windowVisible && selectedTab == "maintenance")
        store.restored.setVisible(maintenanceViewID, visible: windowVisible && selectedTab == "restored")
        store.channelRestoration.setVisible(maintenanceViewID, visible: windowVisible && selectedTab == "channels-restored")
        store.memoryRestoration.setVisible(maintenanceViewID, visible: windowVisible && selectedTab == "memory-restored")
        store.recovery.setVisible(maintenanceViewID, visible: windowVisible && selectedTab == "recovery")
    }
}
