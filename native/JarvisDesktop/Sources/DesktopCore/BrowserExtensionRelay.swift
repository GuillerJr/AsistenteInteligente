import Foundation
import Network
import Observation
import Security

/// A one-use local invitation for the Jarvis Chrome extension. Its code and
/// connection live in this native process only.
@MainActor @Observable
public final class BrowserExtensionRelay {
    nonisolated static let origin = "chrome-extension://jnchcajmapjegjmmkgobjocafhkdpfmk"
    nonisolated static let subprotocol = "jarvis-browser-relay-v1"

    public private(set) var port: Int?
    public private(set) var code: String?
    public private(set) var targetID: String?

    @ObservationIgnored private var listener: NWListener?
    @ObservationIgnored private var startup: CheckedContinuation<(port: Int, code: String), Error>?
    @ObservationIgnored private var expiry: DispatchWorkItem?
    @ObservationIgnored private var expiresAt: ContinuousClock.Instant?
    @ObservationIgnored private var candidates: [UUID: BrowserExtensionRelayPeer] = [:]
    @ObservationIgnored private var linked: BrowserExtensionRelayPeer?
    @ObservationIgnored private var claimed = false
    private let lifetime: Duration

    public init() { lifetime = .seconds(120) }

    init(lifetime: Duration) { self.lifetime = lifetime }

    public func start() async throws -> (port: Int, code: String) {
        guard listener == nil, linked == nil else { throw BrowserAutomationError.busy }
        try Task.checkCancellation()
        var bytes = [UInt8](repeating: 0, count: 32)
        guard SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess else {
            throw BrowserAutomationError.unavailable
        }
        let invitation = bytes.map { String(format: "%02x", $0) }.joined()
        let settings = NWProtocolWebSocket.Options()
        settings.autoReplyPing = true
        settings.maximumMessageSize = BrowserExtensionRelayPeer.maximumFrameBytes
        settings.setClientRequestHandler(.main) { protocols, headers in
            let origins = headers.filter { $0.name.lowercased() == "origin" }.map(\.value)
            guard origins == [BrowserExtensionRelay.origin],
                  protocols == [BrowserExtensionRelay.subprotocol] else {
                return .init(status: .reject, subprotocol: nil)
            }
            return .init(status: .accept, subprotocol: BrowserExtensionRelay.subprotocol)
        }
        let parameters = NWParameters.tcp
        parameters.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        parameters.defaultProtocolStack.applicationProtocols.insert(settings, at: 0)
        let candidate = try NWListener(using: parameters)
        listener = candidate
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                startup = continuation
                candidate.stateUpdateHandler = { [weak self, weak candidate] state in
                    Task { @MainActor in
                        guard let self, let candidate, self.listener === candidate else { return }
                        switch state {
                        case .ready:
                            self.listening(candidate, invitation: invitation)
                        case .failed, .cancelled:
                            self.stop()
                        default: break
                        }
                    }
                }
                candidate.newConnectionHandler = { [weak self, weak candidate] connection in
                    Task { @MainActor in
                        guard let self, let candidate, self.listener === candidate else {
                            connection.cancel()
                            return
                        }
                        self.admit(connection)
                    }
                }
                candidate.start(queue: .main)
                expiry = Self.schedule(after: .seconds(5)) { [weak self, weak candidate] in
                    guard let self, let candidate, self.listener === candidate, self.startup != nil else {
                        return
                    }
                    self.stop()
                }
            }
        } onCancel: { [weak self, weak candidate] in
            Task { @MainActor in
                guard let self, let candidate, self.listener === candidate else { return }
                self.stop()
            }
        }
    }

    private func listening(_ listener: NWListener, invitation: String) {
        guard let startup else { return }
        guard let port = listener.port?.rawValue, port != 0 else { stop(); return }
        self.startup = nil
        self.port = Int(port)
        code = invitation
        expiresAt = .now.advanced(by: lifetime)
        expiry?.cancel()
        expiry = Self.schedule(after: lifetime) { [weak self, weak listener] in
            guard let self, let listener, self.listener === listener else { return }
            self.stop()
        }
        startup.resume(returning: (Int(port), invitation))
    }

    private func admit(_ connection: NWConnection) {
        guard code != nil, candidates.count < 4 else { connection.cancel(); return }
        let id = UUID()
        let peer = BrowserExtensionRelayPeer(connection)
        candidates[id] = peer
        peer.onClose = { [weak self, weak peer] in
            guard let self, let peer else { return }
            self.candidates.removeValue(forKey: id)
            if self.linked === peer { self.stop() }
        }
        peer.start()
        let timeout = Self.schedule(after: .seconds(4)) { [weak peer] in peer?.close() }
        Task { [weak self, weak peer] in
            defer { timeout.cancel() }
            guard let peer else { return }
            do {
                let data = try await peer.receive()
                guard let self else { peer.close(); return }
                try await self.authenticate(data, id: id, peer: peer)
            } catch {
                peer.close()
            }
        }
    }

    private static func schedule(after delay: Duration,
                                 _ action: @escaping @MainActor @Sendable () -> Void) -> DispatchWorkItem {
        let parts = delay.components
        let interval = Double(parts.seconds) + Double(parts.attoseconds) / 1e18
        let work = DispatchWorkItem { MainActor.assumeIsolated { action() } }
        DispatchQueue.main.asyncAfter(deadline: .now() + max(0, interval), execute: work)
        return work
    }

    private struct Hello: Decodable {
        let type: String
        let version: Int
        let code: String
        let target_id: String
    }

    private struct Ready: Encodable {
        let type = "ready"
        let version = 1
        let target_id: String
    }

    private func authenticate(_ data: Data, id: UUID, peer: BrowserExtensionRelayPeer) async throws {
        guard candidates[id] === peer, linked == nil, let code, let expiresAt, expiresAt > .now,
              data.count <= 256,
              let json = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              Set(json.keys) == ["type", "version", "code", "target_id"],
              let hello = try? JSONDecoder().decode(Hello.self, from: data),
              hello.type == "hello", hello.version == 1,
              Self.isLowerHex(hello.code, count: 64),
              Self.isLowerHex(hello.target_id, count: 32),
              zip(hello.code.utf8, code.utf8).reduce(UInt8(0), { $0 | ($1.0 ^ $1.1) }) == 0
        else { throw BrowserAutomationError.invalidArguments }
        // Consume the ticket before any suspension, even if the ready frame is lost.
        self.code = nil
        self.expiresAt = nil
        expiry?.cancel()
        expiry = nil
        let oldListener = listener
        listener = nil
        oldListener?.cancel()
        candidates.removeValue(forKey: id)
        let rejected = Array(candidates.values)
        candidates.removeAll()
        for other in rejected { other.close() }
        linked = peer
        try await peer.send(JSONEncoder().encode(Ready(target_id: hello.target_id)))
        guard linked === peer, !peer.closed else { throw BrowserAutomationError.unavailable }
        targetID = hello.target_id
    }

    private static func isLowerHex(_ string: String, count: Int) -> Bool {
        string.utf8.count == count && string.utf8.allSatisfy {
            (48...57).contains($0) || (97...102).contains($0)
        }
    }

    func take(targetID: String) throws -> BrowserExtensionRelayPeer {
        guard !claimed, targetID == self.targetID, let linked, !linked.closed else {
            throw BrowserAutomationError.unknownTab
        }
        claimed = true
        return linked
    }

    public func stop() {
        let oldListener = listener
        let oldStartup = startup
        let peers = Array(candidates.values) + [linked].compactMap { $0 }
        listener = nil
        startup = nil
        candidates.removeAll()
        linked = nil
        claimed = false
        expiry?.cancel()
        expiry = nil
        expiresAt = nil
        port = nil
        code = nil
        targetID = nil
        oldListener?.cancel()
        for peer in peers { peer.close() }
        oldStartup?.resume(throwing: BrowserAutomationError.unavailable)
    }
}

@MainActor
final class BrowserExtensionRelayPeer {
    nonisolated static let maximumFrameBytes = 256 * 1024
    private let connection: NWConnection
    private var frames: [Data] = []
    private var queuedBytes = 0
    private var reader: CheckedContinuation<Data, Error>?
    private var writer: CheckedContinuation<Void, Error>?
    var onClose: (() -> Void)?
    private(set) var closed = false

    init(_ connection: NWConnection) { self.connection = connection }

    func start() {
        connection.stateUpdateHandler = { [weak self] state in
            Task { @MainActor in
                guard let self, !self.closed else { return }
                switch state {
                case .ready: self.readMessage()
                case .failed, .cancelled, .waiting: self.close()
                default: break
                }
            }
        }
        connection.start(queue: .main)
    }

    func send(_ data: Data) async throws {
        try Task.checkCancellation()
        guard !closed, writer == nil, !data.isEmpty, data.count <= Self.maximumFrameBytes else {
            throw BrowserAutomationError.unavailable
        }
        let context = NWConnection.ContentContext(identifier: "jarvis.relay.text",
            metadata: [NWProtocolWebSocket.Metadata(opcode: .text)])
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
                writer = continuation
                connection.send(content: data, contentContext: context, isComplete: true,
                                completion: .contentProcessed { [weak self] error in
                    Task { @MainActor in
                        guard let self, let writer = self.writer else { return }
                        self.writer = nil
                        if let error { writer.resume(throwing: error); self.close() }
                        else { writer.resume() }
                    }
                })
            }
        } onCancel: { [weak self] in
            Task { @MainActor in self?.close() }
        }
    }

    func receive() async throws -> Data {
        try Task.checkCancellation()
        guard !closed, reader == nil else { throw BrowserAutomationError.unavailable }
        if !frames.isEmpty {
            let data = frames.removeFirst()
            queuedBytes -= data.count
            return data
        }
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { reader = $0 }
        } onCancel: { [weak self] in
            Task { @MainActor in self?.close() }
        }
    }

    func close() {
        guard !closed else { return }
        closed = true
        connection.cancel()
        frames.removeAll()
        queuedBytes = 0
        let reader = reader
        let writer = writer
        self.reader = nil
        self.writer = nil
        reader?.resume(throwing: BrowserAutomationError.unavailable)
        writer?.resume(throwing: BrowserAutomationError.unavailable)
        let close = onClose
        onClose = nil
        close?()
    }

    private func readMessage() {
        connection.receiveMessage { [weak self] data, context, complete, error in
            let metadata = context?.protocolMetadata(definition: NWProtocolWebSocket.definition)
                as? NWProtocolWebSocket.Metadata
            let opcode = metadata?.opcode
            Task { @MainActor in
                guard let self, !self.closed else { return }
                if error == nil, opcode == .ping || opcode == .pong {
                    self.readMessage()
                    return
                }
                guard error == nil, complete, opcode == .text,
                      let data, !data.isEmpty, data.count <= Self.maximumFrameBytes else {
                    self.close()
                    return
                }
                if let reader = self.reader {
                    self.reader = nil
                    reader.resume(returning: data)
                } else {
                    guard self.frames.count < 32, self.queuedBytes + data.count <= 512 * 1024 else {
                        self.close()
                        return
                    }
                    self.frames.append(data)
                    self.queuedBytes += data.count
                }
                self.readMessage()
            }
        }
    }
}
