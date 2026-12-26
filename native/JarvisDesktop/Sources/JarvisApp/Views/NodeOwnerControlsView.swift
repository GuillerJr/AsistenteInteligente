import AppKit
import DesktopCore
import SwiftUI
import UniformTypeIdentifiers

@MainActor
struct NodeOwnerControlsView: View {
    let stateDirectory: String
    let runtime: ProfileRuntimeGuard

    @State private var pairings: [NodeOwnerClient.Node] = []
    @State private var nodes: [NodeOwnerClient.Node] = []
    @State private var sessions: [NodeOwnerClient.Session] = []
    @State private var pairingID = ""
    @State private var peerProof = ""
    @State private var nodeID = ""
    @State private var sessionID = ""
    @State private var command: MacDeviceCommand = .notification
    @State private var title = ""
    @State private var message = ""
    @State private var ticket = ""
    @State private var chooseSource = false
    @State private var source: SelectedSource?
    @State private var workID = ""
    @State private var work: NodeOwnerClient.Work?
    @State private var loaded = false
    @State private var busy = false
    @State private var feedback: String?
    @State private var generation = UUID()

    private struct SelectedSource: Equatable {
        let name: String
        let bytes: Data
    }

    private var pairing: NodeOwnerClient.Node? { pairings.first { $0.id == pairingID } }
    private var node: NodeOwnerClient.Node? { nodes.first { $0.id == nodeID } }
    private var session: NodeOwnerClient.Session? { sessions.first { $0.id == sessionID } }
    private var comparedID: String { peerProof.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var canReview: Bool {
        if command == .write {
            let selected = ticket.trimmingCharacters(in: .whitespacesAndNewlines)
            return source != nil
                && (ManagementValidation.identifier(selected) || ManagementValidation.hash(selected))
        }
        return (try? operationArguments()) != nil
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Administrar nodos vinculados").font(.subheadline.bold())
            Text("Revisa los vínculos de este perfil y envía solicitudes a las sesiones que ofrece cada Mac.")
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Button("Actualizar nodos") { Task { await refresh() } }.disabled(busy)
                if busy { ProgressView().controlSize(.small).accessibilityLabel("Consultando nodos") }
            }
            if loaded {
                pairingControls
                Divider()
                nodeControls
                Divider()
                receiptControls
            }
            if let feedback { Text(feedback).font(.caption).textSelection(.enabled) }
        }
        .task(id: runtime.id) { await refresh() }
        .onDisappear {
            generation = UUID()
            source = nil
            work = nil
            peerProof = ""
        }
        .onChange(of: pairingID) { _, _ in peerProof = "" }
        .onChange(of: nodeID) { _, _ in clearTarget() }
        .onChange(of: sessionID) { _, _ in ticket = ""; source = nil }
        .onChange(of: command) { _, _ in ticket = ""; source = nil; title = ""; message = "" }
        .onChange(of: workID) { _, selected in if work?.id != selected { work = nil } }
        .fileImporter(isPresented: $chooseSource, allowedContentTypes: [.data]) { result in
            loadSource(result)
        }
    }

    @ViewBuilder private var pairingControls: some View {
        Text("Solicitudes de vínculo y ampliación").font(.callout.bold())
        if pairings.isEmpty {
            Text("Cuando otro Mac solicite el vínculo, aparecerá aquí al actualizar.")
                .font(.caption).foregroundStyle(.secondary)
        } else {
            Picker("Solicitud", selection: $pairingID) {
                Text("Elige un Mac").tag("")
                ForEach(pairings) { item in Text(nodeLabel(item)).tag(item.id) }
            }
            if let pairing {
                Text(pairing.id).font(.caption.monospaced()).textSelection(.enabled)
                    .accessibilityLabel("Identificador de la solicitud \(pairing.id)")
                Text("Comprueba el identificador que muestra el otro Mac y pégalo para comparar.")
                    .font(.caption).foregroundStyle(.secondary)
                TextField("Identificador del otro Mac", text: $peerProof)
                    .textFieldStyle(.roundedBorder)
                Button("Revisar capacidades del vínculo…") { Task { await changeLink(pairing, action: "pair") } }
                    .disabled(busy || comparedID != pairing.id || pairing.expiresAt.map { $0 <= Date() } != false)
            }
        }
    }

    @ViewBuilder private var nodeControls: some View {
        Text("Nodos de este perfil").font(.callout.bold())
        if nodes.isEmpty {
            Text("Los Mac que vincules aparecerán en esta lista.").font(.caption).foregroundStyle(.secondary)
        } else {
            Picker("Nodo", selection: $nodeID) {
                Text("Elige un nodo").tag("")
                ForEach(nodes) { item in Text(nodeLabel(item)).tag(item.id) }
            }
            if let node {
                Text(node.id).font(.caption.monospaced()).textSelection(.enabled)
                Text(Self.presence(node.presence)).font(.caption).foregroundStyle(.secondary)
                if node.presence != "revoked" {
                    HStack {
                        Button("Consultar sesiones") { Task { await loadSessions(node) } }
                            .disabled(busy || node.presence != "online")
                        Button("Revisar revocación…", role: .destructive) {
                            Task { await changeLink(node, action: "revoke") }
                        }.disabled(busy)
                    }
                    if !sessions.isEmpty {
                        Picker("Sesión", selection: $sessionID) {
                            Text("Elige una sesión").tag("")
                            ForEach(sessions) { Text($0.name).tag($0.id) }
                        }
                    }
                    if node.presence == "online", let session {
                        let manual = node.available.filter { !$0.isCanvas }
                        if !manual.isEmpty { operationControls(node, session: session, commands: manual) }
                        if node.available.contains(where: \.isCanvas) {
                            Text("El chat puede solicitar un canvas en esta sesión. Cada orden se confirma en el Mac del nodo.")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
            }
        }
    }

    private func operationControls(_ node: NodeOwnerClient.Node,
                                   session: NodeOwnerClient.Session, commands: [MacDeviceCommand]) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Picker("Operación", selection: $command) {
                ForEach(commands) { Text($0.title).tag($0) }
            }
            switch command {
            case .notification:
                TextField("Título del aviso", text: $title).textFieldStyle(.roundedBorder)
                TextField("Texto del aviso", text: $message).textFieldStyle(.roundedBorder)
            case .screen, .camera, .read, .write:
                TextField("Código de selección del otro Mac", text: $ticket)
                    .textFieldStyle(.roundedBorder)
                if command == .write {
                    Button("Elegir archivo para enviar…") { chooseSource = true }
                    if let source { Text("\(source.name) · \(source.bytes.count) bytes").font(.caption) }
                }
            case .location:
                Text("El otro Mac revisará una consulta de ubicación.")
                    .font(.caption).foregroundStyle(.secondary)
            case .canvasPresent, .canvasNavigate, .canvasHide:
                EmptyView()
            }
            Button("Revisar solicitud…") { Task { await invoke(node, session: session) } }
                .disabled(!commands.contains(command) || !canReview)
        }.disabled(busy)
    }

    private var receiptControls: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Estado de una solicitud").font(.callout.bold())
            TextField("Identificador de la solicitud", text: $workID).textFieldStyle(.roundedBorder)
            Button("Consultar solicitud") { Task { await loadWork() } }
                .disabled(busy || !ManagementValidation.identifier(workID))
            if let work {
                Text("\(work.command.title) · \(Self.workStatus(work.status))").font(.callout)
                if work.command == .notification {
                    Text(Self.noticeOutcome(work)).font(.callout).fixedSize(horizontal: false, vertical: true)
                } else {
                    Text(Self.effect(work.effect)).font(.caption).foregroundStyle(.secondary)
                }
                if work.command == .location && work.status == "failed" {
                    Text("No se recibieron coordenadas. Consulta el detalle en Dispositivo Mac del equipo que recibió la solicitud.")
                        .font(.callout).fixedSize(horizontal: false, vertical: true)
                }
                if ["queued", "claimed", "dispatching"].contains(work.status) {
                    ProgressView(value: Double(work.percent), total: 100).accessibilityLabel("Avance informado")
                }
                if let hash = work.attachmentHash {
                    Text("Huella SHA-256 \(hash)").font(.caption.monospaced()).textSelection(.enabled)
                }
                if let bytes = work.attachmentBytes { Text("\(bytes) bytes informados").font(.caption) }
                if work.canSaveReceivedFile {
                    Button("Guardar archivo recibido…") { selectReceivedFileDestination(work) }.disabled(busy)
                } else if work.command == .read && work.status == "reported" {
                    Text("Los bytes de este archivo ya no están disponibles.").font(.caption).foregroundStyle(.secondary)
                }
            }
        }
    }

    private func nodeLabel(_ item: NodeOwnerClient.Node) -> String { "\(item.name) · \(item.id.prefix(8))" }

    private func refresh() async {
        await withClient(error: "No se pudieron consultar los nodos de este perfil.") { client, current in
            let pending = try await client.pairings()
            let registered = try await client.nodes()
            guard current() else { return }
            pairings = pending; nodes = registered; loaded = true
            if !pending.contains(where: { $0.id == pairingID }) { pairingID = "" }
            if !registered.contains(where: { $0.id == nodeID && $0.presence == "online" }) { clearTarget() }
        }
    }

    private func clearTarget() {
        sessions = []; sessionID = ""; ticket = ""; source = nil; title = ""; message = ""
    }

    private func loadSessions(_ selected: NodeOwnerClient.Node) async {
        await withClient(error: "No se pudieron consultar las sesiones. Actualiza el nodo.") { client, current in
            let rows = try await client.sessions(nodeID: selected.id)
            guard current(), node == selected else { return }
            sessions = rows
            if !rows.contains(where: { $0.id == sessionID }) { sessionID = "" }
            let manual = selected.available.filter { !$0.isCanvas }
            if !manual.contains(command), let first = manual.first { command = first }
            if rows.isEmpty { feedback = "El nodo todavía no publicó una sesión disponible." }
        }
    }

    private func changeLink(_ selected: NodeOwnerClient.Node, action: String) async {
        let pairingAction = action == "pair"
        guard !pairingAction || comparedID == selected.id else { return }
        await withClient(error: "No se confirmó el cambio de vínculo. Actualiza la lista.") { client, current in
            let review = try await client.review(action, arguments: ["node_id": .string(selected.id)])
            guard current(), review.matches(selected) else { throw RPCFailure.invalidResponse }
            let isCurrent = {
                current() && (pairingAction ? pairing == selected && comparedID == selected.id : node == selected)
            }
            let detail = "Mac: \(selected.name)\nIdentificador: \(selected.id)"
                + "\nCapacidades: \(selected.commands.map(\.title).joined(separator: ", "))"
            let approved = OwnerManagementReview.confirm(
                title: pairingAction ? "Revisar capacidades de este Mac" : "Revocar el vínculo",
                action: pairingAction ? "Autorizar este vínculo" : "Revocar este nodo",
                detail: detail, isCurrent: { isCurrent() && review.expiresAt > Date() })
            guard isCurrent(), review.expiresAt > Date() else { return }
            let response = try await client.decide(review, approve: approved)
            guard approved, current() else { return }
            guard response["node_id"].string == selected.id,
                  response["status"].string == (pairingAction ? "paired" : "revoked")
            else { throw RPCFailure.invalidResponse }
            let pending = try await client.pairings()
            let registered = try await client.nodes()
            guard current() else { return }
            pairings = pending; nodes = registered
            clearTarget()
            if pairingAction { pairingID = ""; peerProof = ""; nodeID = selected.id }
            feedback = pairingAction ? "Vínculo autorizado. Comprueba las capacidades en el Mac del nodo." : "Vínculo revocado."
        }
    }

    private func invoke(_ selected: NodeOwnerClient.Node, session target: NodeOwnerClient.Session) async {
        let chosenCommand = command
        guard let arguments = try? operationArguments() else { return }
        let request = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        await withClient(error: "No se confirmó la solicitud. Comprueba su estado antes de repetirla.") { client, current in
            let review = try await client.review("invoke", arguments: [
                "node_id": .string(selected.id), "session_id": .string(target.id),
                "command": .string(chosenCommand.rawValue), "arguments": .object(arguments),
                "request_id": .string(request), "ttl_seconds": .number(120),
            ])
            guard current(), review.matches(selected, session: target) else { throw RPCFailure.invalidResponse }
            let isCurrent = {
                current() && node == selected && session == target && command == chosenCommand
                    && (try? operationArguments()) == arguments && review.expiresAt > Date()
            }
            let accepted = OwnerManagementReview.confirm(title: chosenCommand.title,
                action: "Enviar esta solicitud",
                detail: reviewDetail(selected, session: target, command: chosenCommand, arguments: arguments),
                isCurrent: isCurrent)
            guard isCurrent() else { return }
            let reply = try await client.decide(review, approve: accepted)
            guard accepted, current() else { return }
            let receipt = try NodeOwnerClient.authorizedWork(reply, nodeID: selected.id,
                                                            sessionID: target.id, command: chosenCommand)
            workID = receipt.id; work = receipt
            source = nil
            feedback = "Solicitud enviada. El otro Mac debe autorizar su ejecución."
        }
    }

    private func operationArguments() throws -> [String: RPCValue] {
        let selectedTicket = ticket.trimmingCharacters(in: .whitespacesAndNewlines)
        let arguments: [String: RPCValue]
        switch command {
        case .notification:
            guard title.unicodeScalars.count <= 80,
                  !title.unicodeScalars.contains(where: CharacterSet.controlCharacters.contains),
                  !message.unicodeScalars.contains(where: CharacterSet.controlCharacters.contains)
            else { throw RPCFailure.configuration }
            arguments = ["title": .string(title), "body": .string(message)]
        case .location: arguments = [:]
        case .screen: arguments = ["surface_id": .string(selectedTicket)]
        case .camera: arguments = ["camera_id": .string(selectedTicket)]
        case .read: arguments = ["selection_id": .string(selectedTicket)]
        case .write:
            guard let source else { throw RPCFailure.configuration }
            var payload = try MacDeviceCommand.binaryResult(source.bytes)
            payload["selection_id"] = .string(selectedTicket)
            arguments = payload
        case .canvasPresent, .canvasNavigate, .canvasHide: throw RPCFailure.configuration
        }
        try command.validate(arguments)
        return arguments
    }

    private func reviewDetail(_ node: NodeOwnerClient.Node, session: NodeOwnerClient.Session,
                              command: MacDeviceCommand, arguments: [String: RPCValue]) -> String {
        let target = "Mac: \(node.name)\nIdentificador: \(node.id)\nSesión: \(session.name) (\(session.id))"
        let details: String
        switch command {
        case .notification:
            details = "Título: \(arguments["title"]?.string ?? "")\nAviso: \(arguments["body"]?.string ?? "")"
        case .location: details = "Una lectura de ubicación."
        case .screen: details = "Una imagen de la superficie \(arguments["surface_id"]?.string ?? "")."
        case .camera: details = "Una foto de la cámara \(arguments["camera_id"]?.string ?? "")."
        case .read: details = "Recibir el archivo con código \(arguments["selection_id"]?.string ?? "")."
        case .write:
            details = "Enviar «\(source?.name ?? "")», \(source?.bytes.count ?? 0) bytes."
                + "\nDestino seleccionado: \(arguments["selection_id"]?.string ?? "")"
                + "\nSHA-256: \(arguments["sha256"]?.string ?? "")"
        case .canvasPresent, .canvasNavigate, .canvasHide: details = command.title
        }
        return target + "\n\n" + details + "\n\nLa solicitud caduca a los dos minutos."
    }

    private func loadSource(_ result: Result<URL, Error>) {
        guard runtime.isActive, command == .write else { return }
        source = nil
        do {
            let url = try result.get()
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            let file = try MacDeviceFile(url: url, mode: .read)
            let bytes = try file.read()
            guard !bytes.isEmpty else { throw RPCFailure.configuration }
            source = SelectedSource(name: file.name, bytes: bytes)
            feedback = nil
        } catch { feedback = "No se pudo leer un archivo local válido de hasta 96 KiB." }
    }

    private func loadWork() async {
        let requested = workID
        await withClient(error: "No se encontró una solicitud de este dueño con ese identificador.") { client, current in
            let result = try await client.work(requested)
            if current(), workID == requested { work = result }
        }
    }

    private func selectReceivedFileDestination(_ reviewed: NodeOwnerClient.Work) {
        let picker = NSSavePanel()
        picker.prompt = "Guardar archivo"
        picker.canCreateDirectories = false
        picker.message = "Elige un nombre nuevo para guardar los bytes verificados del nodo."
        guard picker.runModal() == .OK, let url = picker.url, runtime.isActive, work == reviewed else { return }
        Task { await saveReceivedFile(reviewed, to: url) }
    }

    private func saveReceivedFile(_ reviewed: NodeOwnerClient.Work, to url: URL) async {
        guard let hash = reviewed.attachmentHash, work == reviewed else { return }
        await withClient(error: "No se pudo guardar el archivo. Comprueba que el resultado siga disponible y elige un nombre nuevo.") { client, current in
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            let destination = try MacDeviceFile(url: url, mode: .create)
            let payload = try await client.receivedFile(for: reviewed)
            guard current(), work == reviewed else { return }
            do {
                try destination.create(payload, sha256: hash)
                feedback = "Archivo guardado como «\(destination.name)»."
            } catch MacDeviceFailure.deliveryUnconfirmed {
                feedback = "No se confirmó el guardado. Comprueba el destino antes de volver a intentarlo."
            }
        }
    }

    private func withClient(error message: String,
                            _ operation: (NodeOwnerClient, @escaping () -> Bool) async throws -> Void) async {
        guard !busy, runtime.isActive else { return }
        busy = true; feedback = nil
        let began = generation
        let current = { runtime.isActive && generation == began && !Task.isCancelled }
        let transport = LocalRPCClient(stateDirectory: stateDirectory, timeout: 8, runtime: runtime)
        let client = NodeOwnerClient { method, params in try await transport.call(method, params: params) }
        do { try await operation(client, current) }
        catch { if current() { feedback = message } }
        await transport.close()
        busy = false
    }

    private static func presence(_ value: String) -> String {
        switch value {
        case "online": return "Disponible"
        case "revoked": return "Vínculo revocado"
        default: return "Desconectado"
        }
    }

    static func noticeOutcome(_ work: NodeOwnerClient.Work) -> String {
        if work.notificationReported {
            return "El Mac informó de la entrega del aviso. No se sabe si alguien lo leyó."
        }
        switch work.status {
        case "reported": return "El detalle de la entrega ya no está disponible."
        case "unknown", "failed": return "No se confirmó la entrega. Revisa el Mac de destino. El aviso no se reenviará."
        default: return effect(work.effect)
        }
    }

    private static func workStatus(_ value: String) -> String {
        switch value {
        case "queued": return "En espera"
        case "claimed": return "Pendiente de decisión en el otro Mac"
        case "dispatching": return "Ejecución autorizada"
        case "reported": return "Resultado informado"
        case "denied": return "Rechazada"
        case "failed": return "Fallida"
        case "expired": return "Caducada"
        case "cancelled": return "Cancelada"
        case "revoked": return "Revocada"
        default: return "Resultado sin confirmar"
        }
    }

    private static func effect(_ value: String) -> String {
        switch value {
        case "reported_unverified": return "El nodo informó el efecto. Falta comprobación independiente."
        case "unknown": return "El efecto aún no está confirmado."
        default: return "El servicio aún no registra un efecto."
        }
    }
}
