import AppKit
import CoreLocation
import DesktopCore
import Foundation
import Observation

/// Owns volatile selections and the peer's foreground review loop. Closing the
/// inspector drops file and surface tickets. There is no automatic effect.
@MainActor @Observable final class MacDeviceControls {
    static let hostedID = "mac-desktop"
    private let runtime: ProfileRuntimeGuard
    private let statePath: String
    private let client: LocalRPCClient
    @ObservationIgnored let surfaces = MacDeviceSurfaces()
    @ObservationIgnored let sensors = MacDeviceSensors()
    private var peer: MacDeviceNodeClient?
    @ObservationIgnored private var viewers = 0
    @ObservationIgnored private var polling: Task<Void, Never>?
    @ObservationIgnored private var decision: Task<Void, Never>?
    private var operationGeneration = UUID()
    private var fileRead: MacDeviceFile?
    private var fileWrite: MacDeviceFile?
    private var writePayload: Data?
    var surfaceItems: [MacDeviceSurface] = []
    var cameraItems: [MacDeviceCameraChoice] = []
    var selectedSurface = ""
    var selectedCamera = ""
    var command: MacDeviceCommand = .screen
    var notificationTitle = ""
    var notificationBody = ""
    var remoteAddress = ""
    var remotePort = ""
    var remoteFingerprint = ""
    var status = ""
    var preview: Data?
    private(set) var pending: MacDeviceNodeWork?
    private(set) var nodeID: String?
    private(set) var running = false
    private(set) var paired = false
    private(set) var remote = false
    private(set) var available = false
    private(set) var busy = false

    init(statePath: String, runtime: ProfileRuntimeGuard) {
        self.runtime = runtime
        self.statePath = statePath
        client = LocalRPCClient(stateDirectory: statePath, timeout: 4, runtime: runtime)
    }

    var currentSurface: MacDeviceSurface? { surfaceItems.first(where: { $0.id == selectedSurface }) }
    var readName: String? { fileRead?.name }
    var writeName: String? { fileWrite?.name }
    var readSelectionID: String? { fileRead?.id }
    var writeSelectionID: String? { fileWrite?.id }
    var writePayloadSize: Int? { writePayload?.count }
    var canSubmit: Bool {
        guard running, paired, available, !remote, !busy, pending == nil else { return false }
        switch command {
        case .screen: return currentSurface != nil
        case .camera: return !selectedCamera.isEmpty
        case .location: return true
        case .notification: return !notificationTitle.isEmpty && !notificationBody.isEmpty
        case .read: return fileRead != nil
        case .write: return fileWrite != nil && writePayload != nil
        }
    }

    func enter() {
        viewers += 1
        if viewers == 1 { loadDisplays(); reloadCameras() }
    }

    func leave() {
        viewers = max(0, viewers - 1)
        if viewers == 0 { stop() }
    }

    func loadDisplays() {
        surfaces.reloadDisplays(); surfaceItems = surfaces.items; selectedSurface = ""; preview = nil
    }

    func loadWindows(_ bundle: String) {
        selectedSurface = ""; preview = nil
        defer { surfaceItems = surfaces.items }
        do { try surfaces.loadWindows(bundleID: bundle); status = "" }
        catch { status = Self.message(error) }
    }

    func reloadCameras() {
        cameraItems = sensors.cameraChoices(); selectedCamera = ""
    }

    func chooseFile(_ url: URL, mode: MacDeviceFile.Mode) {
        do {
            let file = try MacDeviceFile(url: url, mode: mode)
            if mode == .read { fileRead = file } else { fileWrite = file }
            status = ""
        } catch { status = Self.message(error) }
    }

    func chooseWritePayload(_ url: URL) {
        do { writePayload = try MacDeviceFile(url: url, mode: .read).read(); status = "" }
        catch { status = Self.message(error) }
    }

    func previewSelected() async {
        guard !busy, let selected = currentSurface else { return }
        let generation = operationGeneration
        busy = true; preview = nil
        defer { busy = false }
        do {
            let data = try await surfaces.snapshot(selected.id)
            guard generation == operationGeneration, selectedSurface == selected.id else { return }
            preview = data; status = "Vista local de \(selected.title)."
        } catch { status = Self.message(error) }
    }

    func raiseSelected() async {
        guard !busy, let selected = currentSurface else { return }
        let generation = operationGeneration
        busy = true
        defer { busy = false }
        do {
            let focused = try await surfaces.bringForward(selected.id)
            guard generation == operationGeneration else { return }
            status = focused ? "Ventana seleccionada al frente." : "macOS recibió la acción sin confirmar el foco."
        } catch { if generation == operationGeneration { status = Self.message(error) } }
    }

    func start(remoteLink: Bool = false) async {
        guard runtime.isActive, !busy, !running else { return }
        busy = true
        let generation = operationGeneration
        defer { busy = false }
        do {
            let request: MacDeviceNodeClient.Request
            if remoteLink {
                guard let port = Int(remotePort) else { throw RPCFailure.configuration }
                let transport = try MacNodeGatewayTransport(address: remoteAddress, port: port,
                    certificateSHA256: remoteFingerprint)
                request = { try await transport.call($0, $1) }
            } else {
                request = { [client] method, args in try await client.call(method, params: args) }
            }
            let node = MacDeviceNodeClient(identity: try RPCClientIdentity.forMacNode(statePath),
                request: request)
            let response = try await node.call("pair", ["label": .string("Mac de Jarvis"),
                "platform": .string("macos"), "capabilities": Self.capabilities])
            guard generation == operationGeneration, runtime.isActive, response["node_id"].string == node.nodeID,
                  let state = response["status"].string, ["pending", "paired"].contains(state)
            else { throw RPCFailure.invalidResponse }
            peer = node; nodeID = node.nodeID; paired = state == "paired"; remote = remoteLink
            if paired { beginPolling() }
            if paired { status = remoteLink ? "Nodo conectado al servidor remoto." : "Nodo local conectado." }
            else { status = remoteLink ? "Espera la aprobación en el servidor remoto." : "Revisa la solicitud de vínculo." }
        } catch { status = Self.message(error) }
    }

    func authorizePairing() async {
        guard let node = peer, !paired, !remote, !busy else { return }
        busy = true
        let generation = operationGeneration
        defer { busy = false }
        do {
            let response = try await ownerDecision("pair", args: ["node_id": .string(node.nodeID)],
                detail: "Vincular el Mac \(node.nodeID). Sus capacidades quedan limitadas a las que se muestran aquí. Cada uso requiere una autorización local.",
                generation: generation)
            guard response["approved"].bool == true, response["node_id"].string == node.nodeID,
                  response["status"].string == "paired", generation == operationGeneration
            else { return }
            paired = true; beginPolling(); status = "Nodo local conectado."
        } catch { status = Self.message(error) }
    }

    func revoke() async {
        guard let node = peer, paired, !remote, !busy else { return }
        busy = true
        let generation = operationGeneration
        defer { busy = false }
        do {
            let response = try await ownerDecision("revoke", args: ["node_id": .string(node.nodeID)],
                detail: "Retirar el vínculo del Mac \(node.nodeID) e invalidar su trabajo pendiente.", generation: generation)
            guard response["approved"].bool == true, response["node_id"].string == node.nodeID,
                  response["status"].string == "revoked", generation == operationGeneration
            else { return }
            stop()
            status = "Vínculo revocado."
        } catch { status = Self.message(error) }
    }

    func stop() {
        polling?.cancel(); polling = nil
        decision?.cancel()
        operationGeneration = UUID(); running = false; paired = false; remote = false; available = false; peer = nil
        nodeID = nil; pending = nil; preview = nil
        fileRead = nil; fileWrite = nil; writePayload = nil
        loadDisplays()
    }

    func disconnect() async {
        guard let node = peer, running, !busy else { return }
        let previousPoll = polling
        busy = true
        stop()
        let generation = operationGeneration
        status = "Desconectando el nodo…"
        defer { busy = false }
        // Let the last in-flight poll finish before announcing offline. This
        // also keeps an earlier heartbeat from undoing the disconnection.
        _ = await previousPoll?.value
        guard generation == operationGeneration, runtime.isActive else { return }
        do {
            let response = try await node.call("presence", ["capabilities": .array([]), "status": .string("offline")])
            guard generation == operationGeneration, response["presence"].string == "offline" else {
                throw RPCFailure.invalidResponse
            }
            status = "Nodo desconectado."
        } catch {
            if generation == operationGeneration {
                status = "El nodo dejó de aceptar trabajo. El servidor retirará su presencia al caducar."
            }
        }
    }

    private func beginPolling() {
        guard polling == nil, viewers > 0 else { return }
        running = true
        polling = Task { [weak self] in await self?.poll() }
    }

    private func poll() async {
        guard let node = peer, running else { return }
        let generation = operationGeneration
        do {
            let presence = try await node.call("presence", ["capabilities": Self.capabilities, "status": .string("ready")])
            guard generation == operationGeneration, runtime.isActive else { return }
            guard presence["presence"].string == "online" else { throw RPCFailure.invalidResponse }
            let sessions: RPCValue = .array([.object([
                "id": .string(Self.hostedID), "label": .string("Mesa de dispositivos")
            ])])
            let registration = try await node.call("sessions", ["sessions": sessions])
            guard generation == operationGeneration, runtime.isActive else { return }
            guard registration["sessions"] == sessions else { throw RPCFailure.invalidResponse }
            available = true
            var nextHeartbeat = ContinuousClock.now.advanced(by: .seconds(8))
            while !Task.isCancelled, generation == operationGeneration, runtime.isActive {
                if pending.map({ $0.expires <= Date() }) == true, !busy {
                    pending = nil; status = "La revisión local caducó."
                }
                if !busy, pending == nil {
                    let rows = try await node.call("poll", ["limit": .number(1)])
                    guard generation == operationGeneration, let work = rows["work"].array, work.count <= 1
                    else { throw RPCFailure.invalidResponse }
                    if let item = work.first {
                        pending = try MacDeviceNodeWork(item, nodeID: node.nodeID, session: Self.hostedID)
                    }
                }
                try await Task.sleep(for: .seconds(2))
                if ContinuousClock.now >= nextHeartbeat {
                    _ = try await node.call("presence", ["capabilities": Self.capabilities, "status": .string("ready")])
                    nextHeartbeat = ContinuousClock.now.advanced(by: .seconds(8))
                }
            }
        } catch is CancellationError {
            // The peer expires on the service if the view closes or the Mac sleeps.
        } catch {
            guard generation == operationGeneration else { return }
            stop(); status = Self.message(error)
        }
    }

    func submit() async {
        guard let node = peer, canSubmit else { return }
        let generation = operationGeneration
        busy = true
        defer { busy = false }
        do {
            let command = command
            let arguments = try args()
            let detail = try details(command, arguments)
            let reply = try await ownerDecision("invoke", args: ["node_id": .string(node.nodeID),
                "session_id": .string(Self.hostedID), "command": .string(command.rawValue),
                "arguments": .object(arguments), "request_id": .string(UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()),
                "ttl_seconds": .number(120)],
                detail: detail + "\n\nSesión: Mesa de dispositivos. El nodo pedirá autorización local antes de actuar.",
                generation: generation)
            if reply["approved"].bool == true, reply["node_id"].string == node.nodeID,
               reply["session_id"].string == Self.hostedID, reply["command"].string == command.rawValue,
               reply["work_id"].string != nil {
                status = "Solicitud enviada a la mesa del Mac."
            } else if reply["approved"].bool == true { throw RPCFailure.invalidResponse }
        } catch { status = Self.message(error) }
    }

    func pendingDetails(_ work: MacDeviceNodeWork) -> String? { try? details(work.command, work.arguments) }

    func report(_ message: String) { status = message }

    func decide(_ work: MacDeviceNodeWork, approve: Bool) {
        guard decision == nil else { return }
        decision = Task { [weak self] in
            guard let self else { return }
            await settle(work, approve: approve)
            decision = nil
        }
    }

    private func settle(_ work: MacDeviceNodeWork, approve: Bool) async {
        guard let node = peer, running, pending == work, !busy, work.expires > Date() else { return }
        let generation = operationGeneration
        busy = true
        defer { if pending == work { pending = nil }; busy = false }
        var passedDispatch = false
        do {
            var disposition = "denied"
            var result: [String: RPCValue] = [:]
            var localSummary = "Operación rechazada en el Mac."
            if approve, let effect = try? prepare(work) {
                let authorized = try await node.call("authorize", work.claimArguments)
                guard authorized["authorized"].bool == true,
                      authorized["expires_at"].integer.map({ Date(timeIntervalSince1970: TimeInterval($0)) > Date() }) == true,
                      generation == operationGeneration, runtime.isActive, pending == work, work.expires > Date()
                else { throw RPCFailure.invalidResponse }
                do {
                    try Task.checkCancellation()
                    passedDispatch = true
                    result = try await effect()
                    disposition = "reported"
                    localSummary = resultSummary(work.command, result)
                } catch {
                    disposition = (error as? MacDeviceFailure) == .deliveryUnconfirmed || error is CancellationError
                        ? "unknown" : "failed"
                    localSummary = Self.message(error)
                }
            } else if approve { localSummary = "El destino cambió y la operación se rechazó." }
            guard generation == operationGeneration, runtime.isActive else { return }
            var arguments = work.claimArguments
            arguments["status"] = .string(disposition)
            arguments["result"] = .object(result)
            let reply = try await node.call("finish", arguments)
            guard reply["accepted"].bool == true, reply["status"].string == disposition else {
                throw RPCFailure.invalidResponse
            }
            status = localSummary
            if disposition == "reported", [.screen, .camera].contains(work.command),
               let encoded = result["data_base64"]?.string {
                preview = Data(base64Encoded: encoded)
            }
        } catch {
            if generation == operationGeneration {
                status = passedDispatch ? "No se confirmó el recibo de la operación. No se repetirá automáticamente."
                    : Self.message(error)
            }
        }
    }

    private static func message(_ error: Error) -> String {
        guard let failure = error as? RPCFailure, case let .remote(number, reason) = failure,
              number == -32045 else { return error.localizedDescription }
        switch reason {
        case "node_pairing_unavailable", "node_pairing_changed":
            return "La solicitud de vínculo cambió o caducó. Actualízala y vuelve a revisarla."
        case "node_not_paired":
            return "El Mac no está vinculado a este servidor o su vínculo fue revocado."
        case "node_challenge_expired_or_changed", "node_ingress_changed":
            return "La conexión cambió. Vuelve a conectar el nodo antes de solicitar otra operación."
        case "node_claim_expired", "node_claim_invalid", "node_review_expired_or_changed":
            return "La autorización cambió o caducó. Revisa una nueva solicitud."
        case "node_offline", "node_session_offline", "node_session_not_found":
            return "La mesa del Mac no está disponible. Abre Dispositivo Mac y vuelve a conectar el nodo."
        case "node_capability_not_approved", "node_capability_unavailable":
            return "El nodo no tiene disponible esa capacidad."
        case "node_payload_too_large":
            return "El contenido supera el límite de la operación."
        case "node_attachment_digest_mismatch":
            return "El contenido no coincide con la huella revisada."
        default:
            return "El servidor del nodo no pudo aceptar la operación."
        }
    }

    private static var capabilities: RPCValue { .array(MacDeviceCommand.allCases.map { .string($0.rawValue) }) }

    private func ownerDecision(_ action: String, args: [String: RPCValue], detail: String,
                               generation: UUID) async throws -> RPCValue {
        let review = try await client.call("nodes.review", params: ["action": .string(action), "arguments": .object(args)])
        guard review["action"].string == action, review["arguments"] == .object(args),
              let reviewID = review["review_id"].string, ManagementValidation.identifier(reviewID),
              let digest = review["review_digest"].string, ManagementValidation.hash(digest),
              let expiry = review["expires_at"].integer
        else { throw RPCFailure.invalidResponse }
        let accepted = OwnerManagementReview.confirm(title: "Revisar operación del nodo",
            action: "Autorizar esta operación", detail: detail, isCurrent: {
                self.runtime.isActive && self.operationGeneration == generation
                    && Date(timeIntervalSince1970: TimeInterval(expiry)) > Date()
            })
        guard generation == operationGeneration, runtime.isActive else { throw CancellationError() }
        return try await client.call("nodes.decide", params: ["review_id": .string(reviewID),
            "review_digest": .string(digest), "approve": .bool(accepted)])
    }

    private func args() throws -> [String: RPCValue] {
        let args: [String: RPCValue]
        switch command {
        case .screen: args = ["surface_id": .string(selectedSurface)]
        case .camera: args = ["camera_id": .string(selectedCamera)]
        case .location: args = [:]
        case .notification: args = ["title": .string(notificationTitle), "body": .string(notificationBody)]
        case .read: args = ["selection_id": .string(fileRead?.id ?? "")]
        case .write:
            guard let writePayload, let fileWrite else { throw MacDeviceFailure.unavailable }
            args = try MacDeviceCommand.binaryResult(writePayload).merging(["selection_id": .string(fileWrite.id)]) { first, _ in first }
        }
        try command.validate(args)
        return args
    }

    private func details(_ command: MacDeviceCommand, _ args: [String: RPCValue]) throws -> String {
        let destination = remote ? "al servidor remoto elegido" : "al servicio de este perfil"
        switch command {
        case .screen:
            guard let id = args["surface_id"]?.string, let chosen = currentSurface, chosen.id == id
            else { throw MacDeviceFailure.targetChanged }
            return "Observar un único cuadro de \(chosen.title). La imagen se entregará \(destination)."
        case .camera:
            guard let id = args["camera_id"]?.string, let camera = cameraItems.first(where: { $0.id == id }),
                  selectedCamera == id else { throw MacDeviceFailure.targetChanged }
            return "Tomar una foto con \(camera.name). La imagen se entregará \(destination)."
        case .location: return "Consultar la ubicación una vez. Las coordenadas se entregarán \(destination)."
        case .notification:
            return "Mostrar en el Mac el aviso «\(args["title"]?.string ?? "")»\n\n\(args["body"]?.string ?? "")"
        case .read:
            guard let fileRead, fileRead.id == args["selection_id"]?.string else { throw MacDeviceFailure.targetChanged }
            return "Enviar \(destination) el archivo seleccionado «\(fileRead.name)»."
        case .write:
            guard let fileWrite, fileWrite.id == args["selection_id"]?.string else { throw MacDeviceFailure.targetChanged }
            return "Crear «\(fileWrite.name)» con \(try MacDeviceCommand.transfer(args).count) bytes. Huella SHA-256 \(args["sha256"]?.string ?? "")."
        }
    }

    private func prepare(_ work: MacDeviceNodeWork) throws -> @MainActor () async throws -> [String: RPCValue] {
        _ = try details(work.command, work.arguments)
        let args = work.arguments
        return { [self] in
            // The first check captured the reviewed target. This second check
            // follows the server authorization, before any physical action.
            _ = try details(work.command, args)
            switch work.command {
            case .screen:
                guard let id = args["surface_id"]?.string else { throw RPCFailure.invalidResponse }
                return try MacDeviceCommand.binaryResult(await surfaces.snapshot(id), image: true)
            case .camera:
                guard let id = args["camera_id"]?.string else { throw RPCFailure.invalidResponse }
                return try MacDeviceCommand.binaryResult(await sensors.photograph(id), image: true)
            case .location:
                let value = try await sensors.currentLocation()
                return ["latitude": .number(value.coordinate.latitude), "longitude": .number(value.coordinate.longitude),
                        "accuracy_m": .number(value.horizontalAccuracy)]
            case .notification:
                guard let title = args["title"]?.string, let body = args["body"]?.string else { throw RPCFailure.invalidResponse }
                try await sensors.notify(title: title, body: body)
                return ["delivered": .bool(true)]
            case .read:
                guard let fileRead else { throw MacDeviceFailure.targetChanged }
                return try MacDeviceCommand.binaryResult(fileRead.read())
            case .write:
                guard let fileWrite, let digest = args["sha256"]?.string else { throw MacDeviceFailure.targetChanged }
                let bytes = try MacDeviceCommand.transfer(args)
                try fileWrite.create(bytes, sha256: digest)
                return ["sha256": .string(digest), "bytes": .number(Double(bytes.count))]
            }
        }
    }

    private func resultSummary(_ command: MacDeviceCommand, _ result: [String: RPCValue]) -> String {
        switch command {
        case .location:
            guard case .number(let lat) = result["latitude"], case .number(let lon) = result["longitude"],
                  case .number(let accuracy) = result["accuracy_m"] else { return "Ubicación obtenida." }
            return "Ubicación \(lat.formatted(.number.precision(.fractionLength(4)))), \(lon.formatted(.number.precision(.fractionLength(4)))) · ±\(accuracy.formatted(.number.precision(.fractionLength(0)))) m."
        case .notification: return "macOS registró la entrega del aviso."
        case .write: return "Archivo creado. SHA-256 \(result["sha256"]?.string ?? "")."
        case .read: return "Archivo enviado. SHA-256 \(result["sha256"]?.string ?? "")."
        case .screen, .camera: return "Imagen recibida por el servicio."
        }
    }
}
