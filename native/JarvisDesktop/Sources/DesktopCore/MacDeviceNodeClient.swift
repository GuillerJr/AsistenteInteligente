import Foundation

public enum MacDeviceCommand: String, CaseIterable, Identifiable, Sendable {
    case screen = "screen.snapshot"
    case camera = "camera.snapshot"
    case location = "location.current"
    case notification = "notification.show"
    case read = "file.read"
    case write = "file.write"

    public var id: String { rawValue }
    public var title: String {
        switch self {
        case .screen: return "Observar pantalla o ventana"
        case .camera: return "Tomar una foto"
        case .location: return "Consultar ubicación"
        case .notification: return "Mostrar un aviso"
        case .read: return "Enviar un archivo"
        case .write: return "Recibir un archivo"
        }
    }

    public func validate(_ args: [String: RPCValue]) throws {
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
        }
        guard accepted else { throw RPCFailure.invalidResponse }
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

    public init(_ value: RPCValue, nodeID: String, session: String) throws {
        guard let object = value.object,
              Set(object.keys) == ["work_id", "claim", "node_id", "session_id", "command", "arguments", "expires_at"],
              let id = value["work_id"].string, ManagementValidation.identifier(id),
              let claim = value["claim"].string, ManagementValidation.hash(claim),
              value["node_id"].string == nodeID, value["session_id"].string == session,
              let name = value["command"].string, let command = MacDeviceCommand(rawValue: name),
              let arguments = value["arguments"].object, let expiry = value["expires_at"].integer, expiry > 0
        else { throw RPCFailure.invalidResponse }
        try command.validate(arguments)
        self.id = id; self.claim = claim; self.nodeID = nodeID; self.session = session
        self.command = command; self.arguments = arguments
        expires = Date(timeIntervalSince1970: TimeInterval(expiry))
    }

    public var claimArguments: [String: RPCValue] { ["work_id": .string(id), "claim": .string(claim)] }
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
