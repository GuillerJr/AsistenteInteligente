import AppKit
import DesktopCore
import SwiftUI

@MainActor struct ContentView: View {
    @Bindable var store: ChatStore
    @State private var inspector: InspectorPresentation
    @State private var exportFlow: ConversationExport?
    @State private var screenAttachment: UUID?
    @State private var screenWindow = ScreenWindowReference()
    @FocusState private var keyboardPane: ScreenPane?
    @AccessibilityFocusState private var accessibilityPane: ScreenPane?
    @Environment(\.profilePalette) private var palette

    init(store: ChatStore, inspector: InspectorPresentation? = nil) {
        _store = Bindable(wrappedValue: store)
        _inspector = State(initialValue: inspector ?? InspectorPresentation())
    }

    private var selectedClientID: String? {
        guard let snapshot = store.productCoordination.snapshot,
              snapshot.binding.scope == store.selected?.scope else { return nil }
        return snapshot.clientID
    }

    var body: some View {
        Group {
            if store.isRecoveryOnly {
                VStack(alignment: .leading, spacing: 16) {
                    Text("Recuperación local").font(.title2)
                    Text(store.statusText)
                    Text("Este inicio conserva cerradas las conversaciones y las tareas para recuperar sus archivos. No conecta cuentas. Abre Ajustes para revisar el perfil y preparar copias en carpetas nuevas.")
                    SettingsLink { Text("Abrir Mantenimiento y Recuperación…") }
                    if let error = store.errorMessage { Text(error).foregroundStyle(.orange).textSelection(.enabled) }
                    if store.starting { ProgressView() }
                }.padding(32).frame(minWidth: 720, minHeight: 520)
            } else { chatBody }
        }
    }

    private var ownsScreen: Bool {
        screenAttachment.map(store.screen.isAttached) == true
    }

    private var canSwitchInspector: Bool {
        !store.mcp.appSurfaceVisible || (store.mcp.app == nil && !store.mcp.appRequestPending
            && !store.mcp.appCleanupUnconfirmed)
    }

    private var screenKeyboard: ScreenKeyboardActions? {
        guard ownsScreen, store.ready, store.selected != nil, exportFlow == nil else { return nil }
        return ScreenKeyboardActions(panes: [.primary] + store.screen.openPanes,
                                     showingInspector: inspector.isPresented,
                                     inspectorAvailable: canSwitchInspector) { command in
            guard ownsScreen, store.screen.isCurrentWindow, store.ready, store.selected != nil,
                  exportFlow == nil else { return }
            switch command {
            case .focus(let pane): store.screen.focus(pane)
            case .toggleInspector: if canSwitchInspector { inspector.isPresented.toggle() }
            case .previousSurface: if canSwitchInspector { inspector.step(backward: true) }
            case .nextSurface: if canSwitchInspector { inspector.step(backward: false) }
            }
        }
    }

    private var exportAction: ConversationExportAction {
        ConversationExportAction(enabled: store.canExportConversation && exportFlow == nil) {
            if exportFlow == nil { exportFlow = store.makeConversationExport() }
        }
    }

    private var sidebarVisibility: Binding<NavigationSplitViewVisibility> {
        Binding(get: { ownsScreen && !store.screen.sidebarVisible ? .detailOnly : .all },
                set: { if ownsScreen { store.screen.setSidebarVisible($0 != .detailOnly) } })
    }

    private var navigation: some View {
        NavigationSplitView(columnVisibility: sidebarVisibility) {
            SidebarView(store: store, onManage: {
                inspector.selection = "coordination"; inspector.isPresented = true
            })
                .navigationSplitViewColumnWidth(min: 200, ideal: 245, max: 320)
        } detail: {
            splitChat
                .navigationTitle(store.selected?.title ?? "Jarvis")
                .toolbar { chatToolbar }
        }
        .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
    }

    @ViewBuilder private var splitChat: some View {
        if inspector.isPresented || (ownsScreen && !store.screen.references.isEmpty) {
            GeometryReader { geometry in
                let layout = ScreenWorkspaceLayout(available: geometry.size,
                    docks: ownsScreen ? store.screen.references : [:])
                if layout.overflow.isEmpty {
                    workspace(layout)
                } else {
                    ScrollViewReader { proxy in
                        ScrollView(layout.overflow) { workspace(layout) }
                            .onChange(of: store.screen.focusRequest, initial: true) {
                                proxy.scrollTo(store.screen.focusedPane)
                            }
                    }
                }
            }
        } else { primaryChat }
    }

    private func workspace(_ layout: ScreenWorkspaceLayout) -> some View {
        VStack(spacing: 0) {
            HStack(spacing: 0) {
                primaryChat.frame(maxWidth: .infinity, maxHeight: .infinity).id(ScreenPane.primary)
                if !layout.right.isEmpty {
                    Divider()
                    VStack(spacing: 0) {
                        ForEach(layout.right, id: \.self) { pane in
                            if pane != layout.right.first { Divider() }
                            referencePane(pane)
                        }
                    }.frame(width: layout.rightWidth)
                }
            }
            if !layout.bottom.isEmpty {
                Divider()
                HStack(spacing: 0) {
                    ForEach(layout.bottom, id: \.self) { pane in
                        if pane != layout.bottom.first { Divider() }
                        referencePane(pane)
                    }
                }.frame(height: layout.bottomHeight)
            }
        }.frame(width: layout.size.width, height: layout.size.height)
    }

    @ViewBuilder private func referencePane(_ pane: ScreenPane) -> some View {
        if let dock = store.screen.references[pane] {
            ScreenReferencePane(pane: pane, reference: dock.reference, sessions: store.sessions,
                isFocused: store.screen.focusedPane == pane,
                canNavigate: store.canNavigateSession,
                navigate: { scope in Task { await store.navigateScreenReference(scope, pane: pane) } },
                close: { store.screen.close(pane) })
                .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
                .focusable()
                .focused($keyboardPane, equals: pane)
                .accessibilityFocused($accessibilityPane, equals: pane)
                .id(pane)
        }
    }

    private var primaryChat: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Circle().fill(store.connected ? .green : .secondary).frame(width: 7, height: 7)
                Text(store.statusText).font(.callout).foregroundStyle(palette?.color(.secondaryForeground) ?? .secondary)
                if store.selected != nil { Text("· \(store.selectedAgentName)").font(.caption).foregroundStyle(palette?.color(.secondaryForeground) ?? .secondary) }
                if let selected = store.selected, selected.archived {
                    Text("Archivada").font(.caption).foregroundStyle(palette?.color(.secondaryForeground) ?? .secondary)
                    Button("Restaurar") { Task { await store.setArchived(selected, archived: false) } }
                        .disabled(!store.canChangeSession)
                }
                Spacer()
                if !store.connected {
                    Button("Conectar ChatGPT") { Task { await store.login() } }.disabled(!store.ready)
                }
                if !store.ready && !store.starting && !store.isShuttingDown {
                    Button("Reconectar") { Task { await store.reconnect() } }
                }
            }
            .padding(.horizontal, 24).padding(.vertical, 12)
            .accessibilityElement(children: .contain)
            .accessibilityLabel("Panel principal")
            .accessibilityIdentifier("jarvis.screen.primary")
            .focusable()
            .focused($keyboardPane, equals: .primary)
            .accessibilityFocused($accessibilityPane, equals: .primary)
            if let palette { Rectangle().fill(palette.color(.border)).frame(height: 1).accessibilityHidden(true) }
            else { Divider() }
            if let notice = store.memoryRecallNotice {
                HStack(alignment: .top, spacing: 8) {
                    Image(systemName: "exclamationmark.bubble")
                    Text(notice)
                    Spacer(minLength: 8)
                    Button("Ver memoria") { inspector.selection = "memory"; inspector.isPresented = true }
                }
                .font(.caption).foregroundStyle(.secondary)
                .padding(.horizontal, 24).padding(.vertical, 8)
                .background(.quaternary)
            }
            MessageListView(messages: store.messages, temporary: store.selected?.temporary ?? false,
                            streamingText: store.streamingText, canRead: store.canUseVoice && !store.voice.canStopDictation,
                            onRead: store.readMessage)
                .background(ScreenTranscriptRegion(pane: .primary).allowsHitTesting(false))
            if store.productInteractions.scope == store.selected?.scope {
                if let request = store.productInteractions.credentialRequest {
                    ProductCredentialRequestView(store: store.productInteractions, request: request)
                        .id(request.id)
                }
                if let notice = store.productInteractions.credentialNotice {
                    HStack {
                        Text(notice).font(.callout)
                        Spacer()
                        Button("Ocultar") { store.productInteractions.dismissCredentialNotice() }
                    }.padding(.horizontal, 24).padding(.vertical, 8)
                }
            }
            if store.productInteractions.scope == store.selected?.scope,
               !store.productInteractions.pendingQuestions.isEmpty {
                ScrollView {
                    VStack(alignment: .leading, spacing: 12) {
                        Text("Jarvis necesita una decisión").font(.headline)
                        ForEach(store.productInteractions.pendingQuestions) { question in
                            ProductInteractionQuestionView(store: store.productInteractions, interaction: question)
                                .id("\(store.productInteractions.viewIdentity):\(question.id):\(question.revision)")
                        }
                    }.padding(.horizontal, 20).padding(.vertical, 12)
                }.frame(maxHeight: 300)
            }
            if store.ready {
                ApprovalListView(access: store.access, clientID: selectedClientID)
                if store.delegation.scope == store.selected?.scope {
                    DelegatedApprovalsView(coordination: store.delegation)
                }
            }
            if let goal = store.delegation.goal, goal.scope == store.selected?.scope, !goal.settled {
                HStack {
                    Text("Objetivo: \(goal.objective)").lineLimit(1).font(.caption)
                    Spacer()
                    Button("Ver tareas delegadas") { inspector.selection = "delegation"; inspector.isPresented = true }
                }.padding(.horizontal, 24).padding(.vertical, 8)
            }
            if let handoff = store.visibleTurnHandoff, let source = store.selected?.scope {
                TurnHandoffView(receipt: handoff, sourceSessionID: source.sessionID,
                    canOpenController: store.canChangeSession && store.sessions.contains {
                        $0.id == handoff.controllerSessionID && !$0.temporary && !$0.archived
                    }, onOpenController: {
                        Task { await store.selectSession(handoff.controllerSessionID) }
                    })
                    .id(handoff.yieldID)
                    .padding(.horizontal, 24).padding(.vertical, 8)
            }
            if !store.receipts.isEmpty {
                ReceiptListView(receipts: store.receipts, clientID: selectedClientID)
                    .padding(.horizontal, 24)
            }
            if let error = store.access.errorMessage {
                HStack(alignment: .top) {
                    Image(systemName: "exclamationmark.triangle")
                    Text(error).textSelection(.enabled)
                    Spacer()
                    Button("Ocultar") { store.access.errorMessage = nil }
                }.font(.callout).foregroundStyle(.red).padding(12)
            }
            if let error = store.management.errorMessage {
                HStack {
                    Text(error).textSelection(.enabled)
                    Spacer()
                    Button("Ocultar") { store.management.errorMessage = nil }
                }.font(.callout).foregroundStyle(.red).padding(12)
            }
            if let error = store.errorMessage {
                HStack(alignment: .top) {
                    Image(systemName: "exclamationmark.triangle")
                    Text(error).textSelection(.enabled)
                    Spacer()
                    Button("Ocultar") { store.errorMessage = nil }
                }
                .font(.callout).foregroundStyle(.red)
                .padding(12).background(.quaternary, in: .rect(cornerRadius: 10))
                .padding(.horizontal, 24)
            }
            if store.lostTemporaryRun {
                Button("Entendido: dejar el resultado sin confirmar") { store.acknowledgeLostTemporaryRun() }
                    .padding(.horizontal, 20)
            }
            ComposerView(store: store,
                         focusOnAppear: !ownsScreen || store.screen.focusedPane == .primary,
                         onFocus: {
                if ownsScreen && store.screen.isCurrentWindow { store.screen.observeFocus(.primary) }
            }).padding(20)
        }
        .foregroundStyle(palette?.color(.foreground) ?? .primary)
        .background(palette?.color(.background) ?? .clear)
        .overlay(alignment: .top) {
            if ownsScreen && !store.screen.references.isEmpty && store.screen.focusedPane == .primary {
                Rectangle().fill(palette?.color(.accent) ?? .accentColor).frame(height: 2).allowsHitTesting(false)
            }
        }
    }

    @ToolbarContentBuilder private var chatToolbar: some ToolbarContent {
        ToolbarItemGroup {
            Button("Herramientas", systemImage: "wrench.and.screwdriver") {
                inspector.selection = "tools"; inspector.isPresented = true
            }.disabled(!store.ready)
            Button("MCP", systemImage: "puzzlepiece.extension") {
                inspector.selection = "mcp"; inspector.isPresented = true
            }.disabled(!store.ready)
            Button("Memoria", systemImage: "tray") {
                inspector.selection = "memory"; inspector.isPresented = true
            }.disabled(!store.ready || store.selected == nil)
            Menu("Paneles", systemImage: "rectangle.split.2x1") {
                Button("Añadir panel a la derecha") { Task { await store.splitScreen(.right) } }
                    .disabled(!store.canNavigateSession || store.screen.nextPane == nil)
                Button("Añadir panel abajo") { Task { await store.splitScreen(.down) } }
                    .disabled(!store.canNavigateSession || store.screen.nextPane == nil)
                if !store.screen.references.isEmpty {
                    Divider()
                    Button("Enfocar panel principal") { store.screen.focus(.primary) }
                    ForEach(store.screen.openPanes, id: \.self) { pane in
                        if let dock = store.screen.references[pane] {
                            Menu(pane.label) {
                                Button("Enfocar") { store.screen.focus(pane) }
                                Button(dock.split == .right ? "Acoplar abajo" : "Acoplar a la derecha") {
                                    store.screen.dock(pane, split: dock.split == .right ? .down : .right)
                                }
                                Button("Cerrar panel") { store.screen.close(pane) }
                            }
                        }
                    }
                }
            }.disabled(!ownsScreen || store.selected == nil || !store.ready)
            Menu("Gestionar", systemImage: "slider.horizontal.3") {
                Button("Mac y navegador") { inspector.selection = "automation"; inspector.isPresented = true }
                Button("Pestañas del navegador") { inspector.selection = "screenBrowser"; inspector.isPresented = true }
                Button("Actividad y panel") { inspector.selection = "product"; inspector.isPresented = true }
                Button("Conversaciones y colaboración") { inspector.selection = "coordination"; inspector.isPresented = true }
                Button("Proyectos y GitHub") { inspector.selection = "projects"; inspector.isPresented = true }
                Button("Contexto y ramas") { inspector.selection = "sessionCore"; inspector.isPresented = true }
                Button("Exportar conversación en Markdown…") { exportAction.run() }
                    .disabled(!exportAction.enabled)
                    .help(store.selected?.temporary == true
                          ? "Los chats temporales solo se conservan en memoria."
                          : "Exporta el chat del panel principal cuando termine el turno.")
                Button("Clientes locales") { inspector.selection = "clients"; inspector.isPresented = true }
                Button("Delegación y objetivos") { inspector.selection = "delegation"; inspector.isPresented = true }
                Button("Turno y cola") { inspector.selection = "runInput"; inspector.isPresented = true }
                Button("Agentes") { inspector.selection = "agents"; inspector.isPresented = true }
                Button("Skills") { inspector.selection = "skills"; inspector.isPresented = true }
                Button("Plugins") { inspector.selection = "plugins"; inspector.isPresented = true }
                Button("Programador") { inspector.selection = "schedules"; inspector.isPresented = true }
                Button("Procesos") { inspector.selection = "processes"; inspector.isPresented = true }
                Button("Portales") { inspector.selection = "portals"; inspector.isPresented = true }
                    .disabled(store.selected == nil)
                Button("Telegram") { inspector.selection = "telegram"; inspector.isPresented = true }
            }.disabled(!store.ready)
        }
        ToolbarItem {
            if store.busy || store.starting { ProgressView().controlSize(.small) }
        }
    }

    private var chatBody: some View {
        GeometryReader { geometry in
            let layout = inspector.isPresented && inspector.placement == .down
                ? AnyLayout(VStackLayout(spacing: 0)) : AnyLayout(HStackLayout(spacing: 0))
            let size = inspector.panelSize(in: geometry.size)
            layout {
                navigation
                if inspector.isPresented {
                    if inspector.placement == .expanded { Divider() }
                    else if let extent = size.width ?? size.height {
                        InspectorResizeHandle(presentation: inspector, visibleExtent: extent)
                    }
                    inspectorPanel.frame(width: size.width, height: size.height)
                }
            }
        }
        .coordinateSpace(name: "jarvis.chat.layout")
        .focusedSceneValue(\.conversationExport, exportAction)
        .focusedSceneValue(\.screenKeyboard, screenKeyboard)
        .sheet(item: $exportFlow) { flow in ConversationExportSheet(flow: flow) }
        .frame(minWidth: 720, minHeight: 520)
        .background { ScreenWindowProbe(keyboardPane: keyboardPane, didMove: bindScreenWindow) }
        .onAppear { attachScreen() }
        .onDisappear {
            store.stopVoice()
            detachScreen()
        }
        .onChange(of: store.selected?.scope) { _, scope in
            store.stopVoice()
            if ownsScreen { store.screen.synchronizePrimary(scope) }
        }
        .onChange(of: store.screen.focusRequest) {
            guard ownsScreen else { return }
            keyboardPane = store.screen.focusedPane
            accessibilityPane = store.screen.focusedPane
        }
        .onChange(of: keyboardPane) { _, pane in
            guard ownsScreen, store.screen.isCurrentWindow, let pane,
                  screenWindow.restoring == nil, pane == keyboardPane else { return }
            store.screen.observeFocus(pane)
        }
        .onReceive(NotificationCenter.default.publisher(for: NSWindow.didResignKeyNotification)) { notification in
            guard let window = notification.object as? NSWindow, window === screenWindow.window,
                  ownsScreen, store.screen.focusedPane != .primary else { return }
            screenWindow.restoring = UUID()
        }
        .onReceive(NotificationCenter.default.publisher(for: NSWindow.didBecomeKeyNotification)) { notification in
            guard let window = notification.object as? NSWindow, window === screenWindow.window else { return }
            attachScreen()
            restorePaneFocus()
        }
        .onReceive(NotificationCenter.default.publisher(for: NSWindow.willCloseNotification)) { notification in
            if (notification.object as? NSWindow)?.identifier?.rawValue == "jarvis.main" {
                store.stopVoice(); store.telegram.clearSecretInput()
            }
            if (notification.object as? NSWindow) === screenWindow.window { detachScreen() }
        }
    }

    private func restorePaneFocus() {
        guard let token = screenWindow.restoring else { return }
        let viewID = store.screen.viewID
        let request = store.screen.focusRequest
        // AppKit can restore an older first responder as the window becomes key.
        // Reconcile that echo without publishing a new command or stealing a field.
        Task { @MainActor in
            await Task.yield()
            guard screenWindow.restoring == token else { return }
            screenWindow.restoring = nil
            guard ownsScreen, store.screen.isCurrentWindow, store.screen.viewID == viewID,
                  store.screen.focusRequest == request, keyboardPane != nil,
                  store.screen.focusedPane != .primary else { return }
            keyboardPane = store.screen.focusedPane
            accessibilityPane = store.screen.focusedPane
        }
    }

    private func bindScreenWindow(_ window: NSWindow?) {
        if screenWindow.window !== window { detachScreen() }
        screenWindow.window = window
        attachScreen()
    }

    private func attachScreen() {
        guard let window = screenWindow.window, window.isKeyWindow, !ownsScreen else { return }
        let token = store.screen.attach(inspector: inspector, primary: store.selected?.scope)
        store.screen.bindWindow(window, to: token)
        screenAttachment = token
    }

    private func detachScreen() {
        screenWindow.restoring = nil
        guard let screenAttachment else { return }
        store.screen.detach(screenAttachment)
        self.screenAttachment = nil
    }

    private var inspectorPanel: some View {
        InspectorViewport {
            VStack(spacing: 0) {
                HStack {
                    Picker("Panel", selection: $inspector.selection) {
                        ForEach(ScreenSurface.allCases, id: \.rawValue) { surface in
                            if let key = surface.inspectorKey { Text(surface.label).tag(key) }
                        }
                    }.pickerStyle(.menu)
                    .accessibilityLabel("Vista del inspector")
                    Menu {
                        Picker("Posición", selection: $inspector.placement) {
                            ForEach(ScreenPlacement.allCases, id: \.rawValue) { mode in
                                Text(mode.label).tag(mode)
                            }
                        }.pickerStyle(.inline)
                    } label: {
                        Image(systemName: inspector.placement == .down ? "rectangle.bottomthird.inset.filled"
                            : inspector.placement == .expanded ? "arrow.up.left.and.arrow.down.right" : "sidebar.right")
                    }
                    .menuStyle(.borderlessButton)
                    .fixedSize()
                    .accessibilityLabel("Posición del panel")
                    .accessibilityValue(inspector.placement.label)
                    .help("Cambiar posición del panel")
                    Button { inspector.isPresented = false } label: { Image(systemName: "xmark") }
                        .buttonStyle(.plain).help("Cerrar panel").accessibilityLabel("Cerrar panel")
                }.padding()
                Divider()
                if inspector.selection == "automation" { AutomationControlView(store: store) }
                else if inspector.selection == "screenBrowser" { ScreenBrowserStatusView(host: store.automation) }
                else if inspector.selection == "product" {
                    VStack(spacing: 0) {
                        HStack {
                            if store.productNotifications.permissionGranted {
                                Label("Avisos de macOS permitidos", systemImage: "bell").font(.caption).foregroundStyle(.secondary)
                            } else {
                                Button("Permitir avisos de macOS…") {
                                    Task { await store.productNotifications.requestPermission() }
                                }.disabled(!store.ready || store.productCoordination.snapshot?.isOwner != true
                                    || store.productNotifications.isRequestingPermission)
                            }
                            Spacer()
                        }.padding(.horizontal, 20).padding(.top, 12)
                        if let error = store.productNotifications.errorMessage {
                            Text(error).font(.caption).foregroundStyle(.orange).padding(.horizontal, 20)
                        }
                        ProductInteractionPanel(store: store.productInteractions,
                            onDraft: store.appendProductDraft,
                            onNavigate: { navigation in Task { await store.navigateProductNotification(navigation) } })
                    }
                }
                else if inspector.selection == "coordination" {
                    ProductCoordinationView(store: store.productCoordination,
                        onCreateSession: { id in Task { await store.createProductSession(workspaceID: id) } },
                        onSelectSession: { scope in Task { await store.selectSession(scope.sessionID) } },
                        onRunStarted: store.observeProductRun, canManage: store.canChangeSession,
                        canCreateSession: store.canNavigateSession)
                }
                else if inspector.selection == "projects" {
                    if store.ready && !store.access.approvals.isEmpty {
                        TimelineView(.periodic(from: .now, by: 1)) { timeline in
                            if store.access.hasGitHubRequest(scope: store.selected?.scope,
                                                            runID: store.activeRunID, now: timeline.date) {
                                GitHubApprovalShortcut { inspector.isPresented = false }
                            }
                        }
                    }
                    ProductProjectsView(store: store.productProjects,
                        onRunStarted: store.observeProductRun, canManage: store.canChangeSession)
                }
                else if inspector.selection == "mcp" { MCPView(store: store) }
                else if inspector.selection == "sessionCore" {
                    SessionCoreView(store: store).id(store.selected?.scope)
                }
                else if inspector.selection == "clients" { ClientIdentityView(store: store) }
                else if inspector.selection == "delegation" { DelegationView(store: store) }
                else if inspector.selection == "runInput" { RunInputView(store: store) }
                else if inspector.selection == "memory" { MemoryView(store: store, page: $inspector.memoryPage) }
                else if inspector.selection == "agents" { AgentsView(store: store) }
                else if inspector.selection == "skills" { SkillsView(store: store) }
                else if inspector.selection == "plugins" { PluginsView(store: store) }
                else if inspector.selection == "schedules" { SchedulesView(store: store) }
                else if inspector.selection == "processes" { ProcessesView(store: store) }
                else if inspector.selection == "portals" {
                    SessionPortalsView(chat: store, ownsScreen: ownsScreen,
                        isPresented: { inspector.isPresented && inspector.selection == "portals" })
                        .id(store.mcpSelectionKey)
                }
                else if inspector.selection == "telegram" { TelegramView(store: store) }
                else { CapabilitiesView(store: store) }
            }
        }
        .onChange(of: store.productCoordination.snapshot?.binding) {
            Task { await store.refreshProductWorkspace() }
        }
    }

}

@MainActor private final class ScreenWindowReference {
    weak var window: NSWindow?
    var restoring: UUID?
}

@MainActor struct ScreenWindowProbe: NSViewRepresentable {
    let keyboardPane: ScreenPane?
    let didMove: (NSWindow?) -> Void

    func makeNSView(context: Context) -> WindowView {
        let view = WindowView()
        view.didMove = didMove
        return view
    }

    func updateNSView(_ view: WindowView, context: Context) {
        view.didMove = didMove
        view.keyboardPane = keyboardPane
    }
    static func dismantleNSView(_ view: WindowView, coordinator: ()) { view.didMove = nil }

    final class WindowView: NSView {
        // Mirrors SwiftUI's FocusState, independently of the requested screen layout.
        fileprivate(set) var keyboardPane: ScreenPane?
        var didMove: ((NSWindow?) -> Void)?
        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            Task { @MainActor [weak self] in
                guard let self else { return }
                didMove?(window)
            }
        }
    }
}
