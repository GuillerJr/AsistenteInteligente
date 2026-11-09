import Foundation

public enum MacDeviceCommand: String, CaseIterable, Identifiable, Sendable {
    case screen = "screen.snapshot"
    case camera = "camera.snapshot"
    case location = "location.current"
    case notification = "notification.show"
    case read = "file.read"
    case write = "file.write"
    case canvasPresent = "canvas.present"
    case canvasNavigate = "canvas.navigate"
    case canvasHide = "canvas.hide"

    public var id: String { rawValue }
    public var isCanvas: Bool { self == .canvasPresent || self == .canvasNavigate || self == .canvasHide }
    var supportsModelDeviceReview: Bool {
        switch self {
        case .camera, .screen, .location, .read, .write: true
        default: false
        }
    }

    public var title: String {
        switch self {
        case .screen: return "Observar pantalla o ventana"
        case .camera: return "Tomar una foto"
        case .location: return "Consultar ubicación"
        case .notification: return "Mostrar un aviso"
        case .read: return "Enviar un archivo"
        case .write: return "Recibir un archivo"
        case .canvasPresent: return "Mostrar un canvas remoto"
        case .canvasNavigate: return "Cambiar la página del canvas remoto"
        case .canvasHide: return "Cerrar el canvas remoto"
        }
    }

    public func validate(_ args: [String: RPCValue]) throws {
        try validate(args, canvasPolicy: BrowserAutomationPolicy())
    }

    func validate(_ args: [String: RPCValue], canvasPolicy: BrowserAutomationPolicy) throws {
        func ticket(_ key: String) -> Bool {
            guard let value = args[key]?.string else { return false }
            return value.range(of: "^[a-f0-9]{32,64}$", options: .regularExpression) != nil
        }
        let keys = Set(args.keys)
        let accepted: Bool
        switch self {
        case .screen: accepted = keys == ["surface_id"] && ticket("surface_id")
        case .camera: accepted = keys == ["camera_id"] && ticket("camera_id")
        case .location: accepted = keys.isEmpty
        case .notification:
            accepted = keys == ["title", "body"]
                && Self.text(args["title"], maximum: 80) && Self.text(args["body"], maximum: 500)
        case .read: accepted = keys == ["selection_id"] && ticket("selection_id")
        case .write:
            accepted = keys == ["selection_id", "sha256", "data_base64"]
                && ticket("selection_id") && (try? Self.transfer(args)) != nil
        case .canvasPresent, .canvasNavigate, .canvasHide:
            var expected: Set<String> = ["canvas_id"]
            if self != .canvasPresent { expected.insert("expected_revision") }
            if self != .canvasHide { expected.insert("url") }
            guard keys == expected, let id = args["canvas_id"]?.string, ManagementValidation.identifier(id) else {
                throw RPCFailure.invalidResponse
            }
            if self != .canvasPresent {
                guard let revision = args["expected_revision"]?.integer, (1..<Int(Int32.max)).contains(revision) else {
                    throw RPCFailure.invalidResponse
                }
            }
            if self != .canvasHide {
                guard let url = args["url"]?.string, Self.acceptsCanvasURL(url, policy: canvasPolicy) else {
                    throw RPCFailure.invalidResponse
                }
            }
            accepted = true
        }
        guard accepted else { throw RPCFailure.invalidResponse }
    }

    private static func acceptsCanvasURL(_ raw: String, policy: BrowserAutomationPolicy) -> Bool {
        guard !raw.isEmpty, raw.utf8.count <= 2048, !raw.contains("\\"), !raw.contains("#"),
              !raw.unicodeScalars.contains(where: {
                  CharacterSet.whitespacesAndNewlines.contains($0) || CharacterSet.controlCharacters.contains($0)
                    || $0.properties.generalCategory == .format
              }), raw.range(of: "%(?![0-9a-fA-F]{2})", options: .regularExpression) == nil,
              let url = try? policy.validate(raw), url.absoluteString.utf8.count <= 2048 else { return false }
        if policy.testOrigins.contains(BrowserAutomationPolicy.origin(url)) { return true }
        guard raw.hasPrefix("https://"), let host = url.host?.lowercased(), host.utf8.count <= 253 else { return false }
        let authority = raw.dropFirst("https://".count).prefix { $0 != "/" && $0 != "?" }
        guard authority.utf8.allSatisfy({ $0 < 128 }),
              authority.lowercased() == host || authority.lowercased() == host + ":443",
              host.contains("."), host.range(of: "^[0-9.]+$", options: .regularExpression) == nil,
              host.split(separator: ".", omittingEmptySubsequences: false).allSatisfy({
                  $0.range(of: "^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$", options: .regularExpression) != nil
              }) else { return false }
        return ![".localhost", ".local", ".internal", ".lan", ".home", ".home.arpa", ".onion", ".invalid", ".test",
                 ".example"].contains(where: { host.hasSuffix($0) })
    }

    private static func text(_ value: RPCValue?, maximum: Int) -> Bool {
        guard let text = value?.string, !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return false }
        guard text.unicodeScalars.count <= maximum else { return false }
        return text.unicodeScalars.allSatisfy { scalar in
            if scalar == " " { return true }
            switch scalar.properties.generalCategory {
            case .control, .format, .privateUse, .unassigned, .spaceSeparator, .lineSeparator, .paragraphSeparator:
                return false
            default: return true
            }
        }
    }

    public static func transfer(_ args: [String: RPCValue]) throws -> Data {
        guard let data = args["data_base64"]?.string,
              data.utf8.count <= MacDeviceFile.maximumBytes * 4 / 3,
              let bytes = Data(base64Encoded: data), !bytes.isEmpty, bytes.count <= MacDeviceFile.maximumBytes,
              bytes.base64EncodedString() == data, let digest = args["sha256"]?.string,
              MacDeviceFile.digest(bytes) == digest else { throw MacDeviceFailure.contentChanged }
        return bytes
    }

    public static func binaryResult(_ data: Data, image: Bool = false) throws -> [String: RPCValue] {
        guard !data.isEmpty else { throw MacDeviceFailure.unavailable }
        guard data.count <= MacDeviceFile.maximumBytes else { throw MacDeviceFailure.oversized }
        var result: [String: RPCValue] = [
            "data_base64": .string(data.base64EncodedString()), "sha256": .string(MacDeviceFile.digest(data))
        ]
        if image { result["mime_type"] = .string("image/jpeg") }
        return result
    }
}

public struct MacDeviceNodeWork: Identifiable, Equatable, Sendable {
    public let id: String
    public let claim: String
    public let nodeID: String
    public let session: String
    public let command: MacDeviceCommand
    public let arguments: [String: RPCValue]
    public let expires: Date
    public let recheckBeforeEffect: Bool
    public let stagedWriteBytes: Int?

    public init(_ value: RPCValue, nodeID: String, session: String) throws {
        let requiredFields: Set<String> = ["work_id", "claim", "node_id", "session_id", "command", "arguments", "expires_at"]
        guard let object = value.object,
              Set(object.keys).subtracting(["recheck_before_effect"]) == requiredFields,
              let id = value["work_id"].string, ManagementValidation.identifier(id),
              let claim = value["claim"].string, ManagementValidation.hash(claim),
              value["node_id"].string == nodeID, value["session_id"].string == session,
              let name = value["command"].string, let command = MacDeviceCommand(rawValue: name),
              let arguments = value["arguments"].object, let expiry = value["expires_at"].integer, expiry > 0
        else { throw RPCFailure.invalidResponse }
        if let recheck = object["recheck_before_effect"] {
            guard recheck == .bool(true), command.supportsModelDeviceReview else { throw RPCFailure.invalidResponse }
            recheckBeforeEffect = true
        } else { recheckBeforeEffect = false }
        if recheckBeforeEffect && command == .write {
            guard Set(arguments.keys) == ["selection_id", "sha256", "bytes"],
                  let selection = arguments["selection_id"]?.string, ManagementValidation.identifier(selection),
                  let hash = arguments["sha256"]?.string, ManagementValidation.hash(hash),
                  let bytes = arguments["bytes"]?.integer, (1...MacDeviceFile.maximumBytes).contains(bytes)
            else { throw RPCFailure.invalidResponse }
            stagedWriteBytes = bytes
        } else {
            try command.validate(arguments)
            stagedWriteBytes = nil
        }
        self.id = id; self.claim = claim; self.nodeID = nodeID; self.session = session
        self.command = command; self.arguments = arguments
        expires = Date(timeIntervalSince1970: TimeInterval(expiry))
    }

    public var claimArguments: [String: RPCValue] { ["work_id": .string(id), "claim": .string(claim)] }

    public func decodeStagedWritePayload(_ value: RPCValue) throws -> Data {
        guard let stagedWriteBytes, let payload = value.object,
              Set(payload.keys) == ["data_base64", "sha256"],
              payload["sha256"] == arguments["sha256"] else { throw RPCFailure.invalidResponse }
        let bytes = try MacDeviceCommand.transfer(payload)
        guard bytes.count == stagedWriteBytes else { throw MacDeviceFailure.contentChanged }
        return bytes
    }
}

/// The node has a distinct device key. Its one-use challenge signs the exact
/// body, independently of the local owner's RPC signature.
public struct MacDeviceNodeClient: Sendable {
    public typealias Request = @Sendable (String, [String: RPCValue]) async throws -> RPCValue
    private let identity: RPCClientIdentity
    private let request: Request
    public var nodeID: String { identity.clientID }

    public init(identity: RPCClientIdentity, request: @escaping Request) {
        self.identity = identity; self.request = request
    }

    public func call(_ method: String, _ params: [String: RPCValue] = [:]) async throws -> RPCValue {
        try Task.checkCancellation()
        let challenge = try await request("node.challenge", ["public_key": .string(identity.publicKey)])
        guard challenge["node_id"].string == nodeID,
              let binding = challenge["binding"].string, ManagementValidation.hash(binding),
              let server = challenge["server_id"].string, ManagementValidation.hash(server),
              let nonce = challenge["nonce"].string, ManagementValidation.hash(nonce),
              let seconds = challenge["expires_in_seconds"].integer, (1...60).contains(seconds)
        else { throw RPCFailure.invalidResponse }
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
        let body = try encoder.encode(RPCValue.object(["method": .string(method), "params": .object(params)]))
        guard body.count <= 144 * 1024 else { throw RPCFailure.oversized }
        let signature = try identity.signDeviceRequest(binding: binding, serverID: server, nonce: nonce, body: body)
        try Task.checkCancellation()
        return try await request("node.request", ["public_key": .string(identity.publicKey), "nonce": .string(nonce),
            "body": .string(body.base64EncodedString()), "signature": .string(signature)])
    }
}
