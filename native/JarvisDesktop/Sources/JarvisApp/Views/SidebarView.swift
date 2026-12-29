import SwiftUI

struct SidebarView: View {
    @Bindable var store: ChatStore
    var onManage: () -> Void = {}
    @State private var query = ""
    @State private var showArchived = false
    @State private var renaming: ChatSession?
    @State private var deleting: ChatSession?

    var body: some View {
        let catalog = SessionCatalog(
            sessions: store.sessions, bindings: store.sidebarBindings,
            query: query, showArchived: showArchived,
            workspaceName: store.sidebarWorkspaceName, hasGit: store.sidebarHasGit
        )
        VStack(spacing: 0) {
            HStack {
                Text("Jarvis").font(.title2.bold())
                Spacer()
                Button {
                    query = ""
                    Task { await store.createSession(temporary: false) }
                } label: { Image(systemName: "square.and.pencil") }
                .help("Nueva conversación (⌘N)")
                .accessibilityLabel("Nueva conversación")
                .disabled(!store.canNavigateSession)
            }.padding(16)
            Picker("Agente", selection: $store.newAgentID) {
                ForEach(store.management.agents) { agent in Text(agent.name).tag(agent.id) }
            }
            .accessibilityLabel("Agente para chats nuevos").help("Agente para chats nuevos")
            .padding(.horizontal, 14).padding(.bottom, 10).disabled(!store.canNavigateSession)
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                TextField("Buscar conversaciones", text: $query)
                    .textFieldStyle(.plain).help("Buscar por título, grupo o carpeta")
                if !query.isEmpty {
                    Button("Borrar búsqueda", systemImage: "xmark.circle.fill") { query = "" }
                        .buttonStyle(.plain).labelStyle(.iconOnly).foregroundStyle(.secondary)
                }
            }
            .padding(7).background(.quaternary, in: RoundedRectangle(cornerRadius: 7))
            .padding(.horizontal, 14).padding(.bottom, 6)
            List(selection: Binding(get: { store.selectedID }, set: { id in
                if let id { Task { await store.selectSession(id) } }
            })) {
                if !catalog.pinned.isEmpty {
                    Section("Fijadas") {
                        ForEach(catalog.pinned) { chat in row(chat, location: catalog.location[chat.scope]) }
                    }
                }
                ForEach(catalog.groups, id: \.self) { group in
                    Section {
                        ForEach(catalog.rows[group] ?? []) { chat in row(chat) }
                    } header: { groupLabel(group) }
                }
                if !catalog.archived.isEmpty {
                    Section("Archivadas") {
                        ForEach(catalog.archived) { chat in row(chat, location: catalog.location[chat.scope]) }
                    }
                }
            }
            .listStyle(.sidebar)
            .overlay {
                if !query.isEmpty && catalog.location.isEmpty {
                    Text("Sin coincidencias").foregroundStyle(.secondary)
                }
            }
            .disabled(!store.canNavigateSession)
            Divider()
            if store.sessions.contains(where: \.archived) {
                Toggle("Mostrar archivadas", isOn: $showArchived)
                    .toggleStyle(.checkbox).font(.caption).padding(.horizontal, 14).padding(.top, 10)
            }
            Button("Chat temporal", systemImage: "clock.badge.questionmark") {
                query = ""
                Task { await store.createSession(temporary: true) }
            }
            .disabled(!store.canNavigateSession)
            .padding(14)
            Button("Carpetas y colaboración", systemImage: "folder") { onManage() }
                .disabled(!store.ready).font(.callout).padding(.bottom, 12)
            Text("Base independiente · Fase A")
                .font(.caption).foregroundStyle(.secondary).padding(.bottom, 12)
        }
        .onChange(of: store.sessions.map(\.scope)) { _, visible in
            if let chat = renaming, !visible.contains(chat.scope) { renaming = nil }
            if let chat = deleting, !visible.contains(chat.scope) { deleting = nil }
        }
        .sheet(item: $renaming) { session in
            RenameSessionView(session: session, store: store)
        }
        .onChange(of: store.management.agents.map(\.id)) { _, identities in
            if !identities.contains(store.newAgentID), identities.contains("jarvis") { store.newAgentID = "jarvis" }
        }
        .confirmationDialog("¿Borrar esta conversación?", isPresented: Binding(
            get: { deleting != nil }, set: { if !$0 { deleting = nil } }
        ), presenting: deleting) { session in
            Button("Borrar conversación", role: .destructive) { Task { await store.deleteSession(session) } }
            Button("Cancelar", role: .cancel) {}
        } message: { session in
            Text("Se borrarán el registro local de «\(session.title)», sus mensajes y sus recibos en Jarvis. Esta acción no se puede deshacer.")
        }
    }

    private func groupLabel(_ group: SessionCatalog.Group) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(group.title).lineLimit(2).help(group.title)
            if group.registeredGit {
                Label("Árbol Git registrado", systemImage: "arrow.triangle.branch")
                    .labelStyle(.titleAndIcon).font(.caption)
            }
        }
    }

    private func row(_ session: ChatSession, location: SessionCatalog.Group? = nil) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 3) {
                Label(session.title, systemImage: session.archived ? "archivebox" : session.parentSessionID != nil ? "arrowshape.turn.up.right" : session.temporary ? "clock.badge.questionmark" : "bubble.left")
                    .lineLimit(1).help(session.title)
                if let location, location.workspace != nil {
                    groupLabel(location).font(.caption).foregroundStyle(.secondary)
                }
                if store.isSessionRunning(session.scope) {
                    Text(store.runTracker.observations[session.scope]?.acceptanceUnconfirmed == true ? "Envío sin confirmar"
                         : store.runTracker.observations[session.scope]?.phase == "waiting_approval"
                         ? "Aprobación pendiente" : "En curso")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 0)
            Menu { actions(session) } label: { Image(systemName: "ellipsis") }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize()
                .accessibilityLabel("Acciones de \(session.title)")
        }.tag(session.id)
            .contextMenu { actions(session) }
    }

    @ViewBuilder private func actions(_ session: ChatSession) -> some View {
        Button("Abrir organización…") { Task { await store.selectSession(session.id); onManage() } }
            .disabled(!store.canNavigateSession)
        Button("Renombrar…") { renaming = session }.disabled(!mayMutate(session))
        Button("Ramificar conversación…") { Task { await store.forkSession(session) } }.disabled(!mayMutate(session))
        Button(session.archived ? "Restaurar" : "Archivar") {
            if !session.archived { showArchived = true }
            Task { await store.setArchived(session, archived: !session.archived) }
        }.disabled(!mayMutate(session))
        Divider()
        Button("Borrar…", role: .destructive) { deleting = session }.disabled(!mayMutate(session))
    }

    private func mayMutate(_ session: ChatSession) -> Bool {
        store.canChangeSession && !store.isSessionRunning(session.scope)
    }
}
