import AppKit
import DesktopCore
import SwiftUI

struct MacNoticePermissionView: View {
    let access: MacNoticeAccess?
    let asking: Bool
    let request: () -> Void
    let refresh: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(asking ? "Esperando la decisión de macOS…" :
                    (access?.explanation ?? "Comprobando el permiso de avisos…"))
                .font(.callout)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("jarvis.node.notification.permission")
            if !asking, access == .notRequested {
                Button("Solicitar permiso de avisos…", action: request)
                    .help("Permite a Jarvis mostrar avisos. El envío se aprueba por separado.")
            }
            if !asking, let access, access != .allowed {
                Button("Volver a comprobar el permiso", action: refresh)
            }
        }
    }
}

struct MacLocationPermissionView: View {
    let access: MacLocationAccess?
    let waiting: Bool
    let request: () -> Void
    let refresh: () -> Void
    @State private var requested = false

    static func message(access: MacLocationAccess?, waiting: Bool, requested: Bool) -> String {
        if waiting {
            return "Esperando a macOS. Si no ves el aviso, revisa Ajustes del Sistema → Privacidad y seguridad → Localización."
        }
        if requested, access == .notRequested {
            return "macOS no confirmó el permiso. Revisa Localización en Ajustes del Sistema y pulsa «Volver a comprobar el permiso»."
        }
        return access?.explanation ?? "Comprobando el permiso de ubicación…"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(Self.message(access: access, waiting: waiting, requested: requested))
                .font(.callout)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("jarvis.node.location.permission")
            if !waiting, access == .notRequested {
                Button("Solicitar permiso de ubicación…") {
                    requested = true
                    request()
                }
            }
            Button("Volver a comprobar el permiso", action: refresh)
                .disabled(access == nil || waiting)
                .help("Comprueba los ajustes de macOS sin consultar la posición.")
        }
    }
}

@MainActor struct MacDeviceControlsView: View {
    let controls: MacDeviceControls
    @State private var apps: [RunningAppChoice] = []
    @State private var application = ""
    @State private var remoteLink = false
    @State private var requestingPermission = false
    @State private var noticeAccess: MacNoticeAccess?
    @State private var noticeCheck = UUID()
    @State private var locationAccess: MacLocationAccess?
    @State private var locationCheck = UUID()
    @State private var panel: NSPanel?

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            surfacesSection
            Divider()
            nodeSection
            if !controls.status.isEmpty {
                Text(controls.status).font(.callout).textSelection(.enabled)
                    .accessibilityIdentifier("jarvis.node.status")
            }
            if let data = controls.preview, let image = NSImage(data: data) {
                DisclosureGroup("Última imagen de esta revisión") {
                    Image(nsImage: image)
                        .resizable().scaledToFit().frame(maxHeight: 220)
                        .accessibilityLabel("Imagen de la superficie o cámara elegida")
                    Button("Descartar imagen") { controls.preview = nil }
                }
            }
        }
        .onAppear { controls.enter() }
        .onDisappear {
            controls.leave()
            panel?.close()
            panel = nil
        }
        .onChange(of: controls.selectedSurface) { _, _ in controls.preview = nil }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didChangeScreenParametersNotification)) { _ in
            controls.loadDisplays()
            panel?.close()
            panel = nil
        }
    }

    private var changingSelection: Bool { controls.busy || controls.pending != nil || requestingPermission }

    // A remote command need not match the local picker. Always gate the
    // command being reviewed. The sensor still rechecks access at dispatch.
    static func permissionReady(for command: MacDeviceCommand, location: MacLocationAccess?,
                                waitingForLocation: Bool, notice: MacNoticeAccess?) -> Bool {
        switch command {
        case .location: return location == .granted && !waitingForLocation
        case .notification: return notice == .allowed
        default: return true
        }
    }

    private func permissionReady(for command: MacDeviceCommand) -> Bool {
        Self.permissionReady(for: command, location: locationAccess,
                             waitingForLocation: controls.sensors.locationPromptPending, notice: noticeAccess)
    }

    private var surfacesSection: some View {
        @Bindable var model = controls
        return VStack(alignment: .leading, spacing: 8) {
            Label("Superficies del Mac", systemImage: "rectangle.on.rectangle").font(.subheadline.bold())
            Text("Elige un monitor o una ventana concreta. La vista previa conserva un solo cuadro en memoria.")
                .font(.caption).foregroundStyle(.secondary)
            ViewThatFits(in: .horizontal) {
                HStack { surfaceDiscoveryButtons }
                VStack(alignment: .leading, spacing: 6) { surfaceDiscoveryButtons }
            }
            if !apps.isEmpty {
                Picker("Aplicación", selection: $application) {
                    Text("Selecciona una aplicación").tag("")
                    ForEach(apps) { Text($0.title).tag($0.id) }
                }
                .onChange(of: application) { _, value in
                    if value.isEmpty { controls.loadDisplays() } else { controls.loadWindows(value) }
                }
            }
            Picker("Superficie", selection: $model.selectedSurface) {
                Text("Selecciona una superficie").tag("")
                ForEach(controls.surfaceItems) { Text($0.title).tag($0.id) }
            }
            if let surface = controls.currentSurface {
                ViewThatFits(in: .horizontal) {
                    HStack { surfaceActions(surface) }
                    VStack(alignment: .leading, spacing: 6) { surfaceActions(surface) }
                }
                if controls.running { selectionTicket(surface.id) }
            }
        }.disabled(changingSelection)
    }

    @ViewBuilder private var surfaceDiscoveryButtons: some View {
        Button("Actualizar monitores") {
            application = ""; controls.loadDisplays()
        }
        Button("Elegir aplicación…") {
            apps = RunningAppChoice.available()
            if apps.isEmpty { controls.report("No hay aplicaciones aptas para elegir.") }
        }
    }

    @ViewBuilder private func surfaceActions(_ surface: MacDeviceSurface) -> some View {
        Button("Previsualizar…") {
            guard OwnerManagementReview.confirm(title: "Observar superficie", action: "Mostrar un cuadro",
                detail: "Observa una vez «\(surface.title)». La imagen sólo se mostrará en este panel. Un monitor puede contener información visible de varias apps.",
                isCurrent: { controls.currentSurface == surface && !changingSelection }) else { return }
            Task { await controls.previewSelected() }
        }
        if surface.kind == .display {
            Button("Abrir panel aquí…") {
                guard OwnerManagementReview.confirm(title: "Mostrar panel", action: "Abrir en este monitor",
                    detail: "Abre el panel local de Jarvis en «\(surface.title)».",
                    isCurrent: { controls.currentSurface == surface && !changingSelection }) else { return }
                openPanel(on: surface)
            }
        } else {
            Button("Traer ventana al frente…") {
                guard OwnerManagementReview.confirm(title: "Traer ventana al frente", action: "Traer esta ventana",
                    detail: "Actúa únicamente sobre «\(surface.title)».",
                    isCurrent: { controls.currentSurface == surface && !changingSelection }) else { return }
                Task { await controls.raiseSelected() }
            }
        }
    }

    private var nodeSection: some View {
        @Bindable var model = controls
        return VStack(alignment: .leading, spacing: 8) {
            Label("Dispositivo Mac", systemImage: "desktopcomputer").font(.subheadline.bold())
            Text("Vincula este Mac a Jarvis para usar cámara, pantalla, ubicación, avisos, archivos y canvas. Cada solicitud se revisa aquí antes de actuar.")
                .font(.caption).foregroundStyle(.secondary)
            if !controls.running {
                Toggle("Vincular a otro servidor Jarvis", isOn: $remoteLink)
                    .onChange(of: remoteLink) { _, _ in controls.stop() }
                    .disabled(changingSelection)
                if remoteLink {
                    TextField("IPv4 del servidor", text: $model.remoteAddress)
                    TextField("Puerto del servidor", text: $model.remotePort)
                    TextField("Huella SHA-256 del certificado", text: $model.remoteFingerprint)
                    Text("Compara la huella con el dueño del servidor antes de conectarte.")
                        .font(.caption).foregroundStyle(.secondary)
                    Button(controls.nodeID == nil ? "Revisar conexión remota…" : "Comprobar vínculo remoto") { startRemote() }
                        .disabled(changingSelection || model.remoteAddress.isEmpty || model.remotePort.isEmpty
                            || model.remoteFingerprint.isEmpty)
                } else if controls.nodeID == nil {
                    Button("Vincular este Mac…") { Task { await controls.start() } }.disabled(changingSelection)
                } else {
                    Button("Revisar solicitud de vínculo…") { Task { await controls.authorizePairing() } }
                        .disabled(changingSelection)
                    Button("Actualizar solicitud") { Task { await controls.start() } }.disabled(changingSelection)
                }
            }
            if let id = controls.nodeID {
                Text("Identificador del nodo \(id)").font(.caption).textSelection(.enabled)
            }
            if controls.running {
                Label(controls.remote ? "Conectado a servidor remoto" : "Conectado a este Jarvis", systemImage: "link")
                    .font(.caption)
                HStack {
                    Button("Desconectar aquí") { Task { await controls.disconnect() } }.disabled(controls.busy)
                    if !controls.remote {
                        Button("Revocar vínculo…", role: .destructive) { Task { await controls.revoke() } }
                            .disabled(controls.busy)
                    }
                }
                if controls.canvasUpgradePending {
                    Text("Revisa la ampliación para canvas en «Administrar dispositivos» del servidor Jarvis.")
                        .font(.caption).foregroundStyle(.secondary)
                    Button("Comprobar capacidades") { Task { await controls.refreshCanvasCapabilities() } }
                        .disabled(changingSelection)
                }
                if let work = controls.pending {
                    pendingReview(work)
                } else {
                    capabilityForm
                }
            }
        }
    }

    private var capabilityForm: some View {
        @Bindable var model = controls
        return VStack(alignment: .leading, spacing: 8) {
            Picker("Operación", selection: $model.command) {
                ForEach(MacDeviceCommand.allCases.filter { !$0.isCanvas }) { Text($0.title).tag($0) }
            }
            switch controls.command {
            case .screen:
                Text("Elige el monitor o la ventana en Superficies del Mac.")
                    .font(.caption).foregroundStyle(.secondary)
            case .camera:
                Picker("Cámara", selection: $model.selectedCamera) {
                    Text("Selecciona una cámara").tag("")
                    ForEach(controls.cameraItems) { Text($0.name).tag($0.id) }
                }
                if !controls.selectedCamera.isEmpty { selectionTicket(controls.selectedCamera) }
                Button("Actualizar cámaras") { controls.reloadCameras() }
                Button("Solicitar permiso de cámara…") { requestPermission { await controls.sensors.requestCameraPermission() } }
            case .location:
                locationPermission
            case .notification:
                if !controls.remote {
                    TextField("Título del aviso", text: $model.notificationTitle)
                    TextField("Mensaje del aviso", text: $model.notificationBody, axis: .vertical)
                        .lineLimit(1...5)
                    if !controls.validNotice {
                        Text("Escribe un título de hasta 80 caracteres y un mensaje de hasta 500, sin saltos de línea.")
                            .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    }
                }
                noticePermission
            case .read:
                Button("Elegir archivo para enviar…") { selectFile(mode: .read) }
                if let name = controls.readName { Text(name).font(.caption) }
                if let id = controls.readSelectionID { selectionTicket(id) }
            case .write:
                Button("Elegir nombre nuevo para guardar…") { selectFile(mode: .create) }
                if let name = controls.writeName { Text(name).font(.caption) }
                if let id = controls.writeSelectionID { selectionTicket(id) }
                if !controls.remote {
                    Button("Elegir contenido de prueba…") { selectFile(mode: .read, payload: true) }
                    if let bytes = controls.writePayloadSize { Text("\(bytes) bytes seleccionados").font(.caption) }
                }
            case .canvasPresent, .canvasNavigate, .canvasHide:
                EmptyView()
            }
            if controls.remote {
                Text("El dueño del servidor remoto envía las operaciones a la sesión Mesa de dispositivos.")
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                Button("Revisar solicitud…") { Task { await controls.submit() } }
                    .disabled(!controls.canSubmit || !permissionReady(for: controls.command))
            }
        }.disabled(changingSelection)
    }

    private var locationPermission: some View {
        MacLocationPermissionView(access: locationAccess, waiting: controls.sensors.locationPromptPending,
            request: { controls.sensors.requestLocationPermission(); refreshLocationAccess() },
            refresh: refreshLocationAccess)
        .disabled(controls.busy)
        .task(id: locationCheck) {
            locationAccess = nil
            let access = await controls.sensors.locationAccess()
            guard !Task.isCancelled else { return }
            locationAccess = access
        }
        .onChange(of: controls.sensors.locationPromptPending) { _, pending in
            if !pending { refreshLocationAccess() }
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            refreshLocationAccess()
        }
        .onDisappear { locationAccess = nil }
    }

    private func refreshLocationAccess() {
        locationAccess = nil
        locationCheck = UUID()
    }

    private var noticePermission: some View {
        MacNoticePermissionView(access: noticeAccess, asking: requestingPermission, request: {
            guard !requestingPermission, !controls.busy, noticeAccess == .notRequested else { return }
            requestingPermission = true
            Task {
                defer { requestingPermission = false; noticeCheck = UUID() }
                do { _ = try await controls.notifications.requestPermission() }
                catch { controls.report("No se pudo solicitar el permiso. Revisa Notificaciones en Ajustes del Sistema.") }
            }
        }, refresh: { noticeCheck = UUID() })
        .disabled(controls.busy)
        .task(id: noticeCheck) {
            noticeAccess = nil
            let access = await controls.notifications.noticeAccess()
            guard !Task.isCancelled else { return }
            noticeAccess = access
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            noticeCheck = UUID()
        }
        .onDisappear { noticeAccess = nil }
    }

    private func pendingReview(_ work: MacDeviceNodeWork) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Solicitud para este Mac").font(.subheadline.bold())
            Text(work.command.title).font(.callout.bold())
            if let detail = controls.pendingDetails(work) {
                Text(detail).font(.callout).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
            } else {
                Text("La selección ya no coincide. Rechaza la operación y revisa el destino.").font(.callout)
            }
            if work.command == .location { locationPermission }
            if work.command == .notification { noticePermission }
            Text("Vence a las \(work.expires.formatted(date: .omitted, time: .standard)).")
                .font(.caption).foregroundStyle(.secondary)
            ViewThatFits(in: .horizontal) {
                HStack { decisionButtons(work) }
                VStack(alignment: .leading, spacing: 6) { decisionButtons(work) }
            }
        }
    }

    @ViewBuilder private func decisionButtons(_ work: MacDeviceNodeWork) -> some View {
        Button("Autorizar en este Mac") { controls.decide(work, approve: true) }
            .disabled(controls.busy || requestingPermission || controls.pendingDetails(work) == nil
                      || !permissionReady(for: work.command))
        Button("Rechazar") { controls.decide(work, approve: false) }
            .disabled(controls.busy)
    }

    private func selectionTicket(_ id: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text("Código de selección para Jarvis").font(.caption).foregroundStyle(.secondary)
            Text(id).font(.caption.monospaced()).textSelection(.enabled)
        }
    }

    private func startRemote() {
        let address = controls.remoteAddress
        let port = controls.remotePort
        let fingerprint = controls.remoteFingerprint
        let current = {
            remoteLink && !changingSelection && controls.remoteAddress == address
                && controls.remotePort == port && controls.remoteFingerprint == fingerprint
        }
        guard OwnerManagementReview.confirm(title: "Vincular servidor remoto", action: "Conectar a este servidor",
            detail: "Servidor \(address):\(port).\n\nHuella SHA-256\n\(fingerprint)\n\nCompara la huella por un medio de confianza. El Mac pedirá autorización antes de cada operación.",
            isCurrent: current) else { return }
        Task { if current() { await controls.start(remoteLink: true) } }
    }

    private func selectFile(mode: MacDeviceFile.Mode, payload: Bool = false) {
        if mode == .read {
            let picker = NSOpenPanel()
            picker.canChooseFiles = true; picker.canChooseDirectories = false; picker.allowsMultipleSelection = false
            picker.resolvesAliases = false
            picker.prompt = "Elegir archivo"
            if picker.runModal() == .OK, let url = picker.url, !changingSelection {
                if payload { controls.chooseWritePayload(url) } else { controls.chooseFile(url, mode: .read) }
            }
        } else {
            let picker = NSSavePanel()
            picker.prompt = "Elegir destino"
            picker.canCreateDirectories = false
            picker.message = "Elige un nombre nuevo. Jarvis comprobará que el archivo no exista."
            if picker.runModal() == .OK, let url = picker.url, !changingSelection { controls.chooseFile(url, mode: .create) }
        }
    }

    private func openPanel(on surface: MacDeviceSurface) {
        do {
            let visible = try controls.surfaces.panelDestination(surface.id)
            let size = NSSize(width: min(360, visible.width), height: min(140, visible.height))
            let rect = NSRect(x: visible.midX - size.width / 2, y: visible.midY - size.height / 2,
                              width: size.width, height: size.height)
            let window = panel ?? NSPanel(contentRect: rect, styleMask: [.titled, .closable],
                backing: .buffered, defer: false)
            window.isReleasedWhenClosed = false
            window.title = "Panel de Jarvis"
            window.contentView = NSHostingView(rootView: VStack(alignment: .leading, spacing: 8) {
                Label("Panel de Jarvis", systemImage: "rectangle.inset.filled").font(.headline)
                Text(surface.title).font(.caption).foregroundStyle(.secondary)
            }.padding(20).frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading))
            window.setFrame(window.frameRect(forContentRect: rect), display: true)
            window.makeKeyAndOrderFront(nil)
            panel = window
        } catch { controls.report(error.localizedDescription) }
    }

    private func requestPermission(_ action: @escaping @MainActor () async throws -> Bool) {
        guard !changingSelection else { return }
        requestingPermission = true
        Task {
            defer { requestingPermission = false }
            do { controls.report(try await action() ? "Permiso concedido." : "Permiso sin conceder.") }
            catch { controls.report(error.localizedDescription) }
        }
    }

    private struct RunningAppChoice: Identifiable {
        let id: String
        let title: String

        @MainActor static func available() -> [Self] {
            let apps = NSWorkspace.shared.runningApplications.compactMap { app -> Self? in
                guard app.activationPolicy == .regular, !app.isTerminated, let id = app.bundleIdentifier,
                      let title = app.localizedName else { return nil }
                return Self(id: id, title: title)
            }
            var seen: Set<String> = []
            return apps.filter { seen.insert($0.id).inserted }
                .sorted { $0.title.localizedStandardCompare($1.title) == .orderedAscending }
        }
    }
}
