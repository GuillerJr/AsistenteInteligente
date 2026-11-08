import CryptoKit
import Darwin
import Foundation
import Network
import Security

/// One pinned TLS connection per node request. The caller supplies a
/// fingerprint obtained independently of discovery.
public struct MacNodeGatewayTransport: Sendable {
    static let frameLimit = 384 * 1024
    private static let applicationProtocol = "jarvis-node/1"
    private let endpoint: NWEndpoint
    private let certificateSHA256: String

    public enum Failure: LocalizedError, Equatable {
        case endpointInvalid, connectionUnconfirmed, protocolMismatch

        public var errorDescription: String? {
            switch self {
            case .endpointInvalid:
                return "Indica la dirección IPv4 privada, el puerto y la huella exacta del gateway."
            case .connectionUnconfirmed:
                return "No se confirmó la conexión segura con el gateway."
            case .protocolMismatch:
                return "El gateway no negoció el protocolo de nodos de Jarvis."
            }
        }
    }

    public init(address: String, port: Int, certificateSHA256: String) throws {
        guard let address = Self.privateIPv4(address),
              (1...65535).contains(port), let port = NWEndpoint.Port(rawValue: UInt16(port)),
              certificateSHA256.utf8.count == 64, certificateSHA256.utf8.allSatisfy({
                  (48...57).contains($0) || (97...102).contains($0)
              }) else { throw Failure.endpointInvalid }
        endpoint = .hostPort(host: .ipv4(address), port: port)
        self.certificateSHA256 = certificateSHA256
    }

    private static func privateIPv4(_ text: String) -> IPv4Address? {
        guard text.utf8.count <= 15, let address = IPv4Address(text) else { return nil }
        let bytes = Array(address.rawValue)
        guard bytes.count == 4, bytes.map({ String($0) }).joined(separator: ".") == text else {
            return nil
        }
        let first = bytes[0], second = bytes[1]
        let allowed = first == 127 || first == 10 || (first == 172 && (16...31).contains(second))
            || (first == 192 && second == 168) || (first == 169 && second == 254)
            || (first == 100 && (64...127).contains(second))
        return allowed ? address : nil
    }

    static func requestFrame(_ method: String, _ params: [String: RPCValue]) throws -> Data {
        guard method == "node.challenge" || method == "node.request" else {
            throw RPCFailure.configuration
        }
        var frame = try JSONEncoder().encode(RPCValue.object([
            "jsonrpc": .string("2.0"), "id": .number(1),
            "method": .string(method), "params": .object(params),
        ]))
        guard frame.count < frameLimit else { throw RPCFailure.oversized }
        frame.append(10)
        return frame
    }

    static func responseFrame(_ frame: Data) throws -> RPCValue {
        guard frame.count <= frameLimit else { throw RPCFailure.oversized }
        return try RPCFrame.response(frame, expectedID: 1)
    }

    public func call(_ method: String, _ params: [String: RPCValue]) async throws -> RPCValue {
        try Task.checkCancellation()
        let frame = try Self.requestFrame(method, params)
        let queue = DispatchQueue(label: "jarvis.device.gateway.exchange")
        let tls = NWProtocolTLS.Options()
        let options = tls.securityProtocolOptions
        sec_protocol_options_set_min_tls_protocol_version(options, .TLSv13)
        sec_protocol_options_set_tls_resumption_enabled(options, false)
        sec_protocol_options_set_tls_tickets_enabled(options, false)
        sec_protocol_options_set_tls_false_start_enabled(options, false)
        sec_protocol_options_set_peer_authentication_required(options, true)
        sec_protocol_options_add_tls_application_protocol(options, Self.applicationProtocol)
        let expected = certificateSHA256
        sec_protocol_options_set_verify_block(options, { _, trust, complete in
            // Security guarantees that leaf index zero is available without
            // trust evaluation. Read it synchronously on the verifier queue.
            let peer = sec_trust_copy_ref(trust).takeRetainedValue()
            guard let leaf = SecTrustGetCertificateAtIndex(peer, 0) else {
                complete(false)
                return
            }
            let der = SecCertificateCopyData(leaf) as Data
            let actual = SHA256.hash(data: der).map { String(format: "%02x", $0) }.joined()
            complete(actual == expected)
        }, queue)
        let connection = NWConnection(to: endpoint, using: NWParameters(tls: tls, tcp: .init()))
        let exchange = Exchange(connection: connection, queue: queue, frame: frame)
        return try Self.responseFrame(await exchange.run())
    }

    private static func hasRequiredProtocol(_ connection: NWConnection) -> Bool {
        guard let metadata = connection.metadata(definition: NWProtocolTLS.definition)
                as? NWProtocolTLS.Metadata else { return false }
        let tls = metadata.securityProtocolMetadata
        guard sec_protocol_metadata_get_negotiated_tls_protocol_version(tls) == .TLSv13 else {
            return false
        }
        if #available(macOS 15.5, *) {
            guard let name = sec_protocol_metadata_copy_negotiated_protocol(tls) else { return false }
            defer { free(UnsafeMutableRawPointer(mutating: name)) }
            return String(cString: name) == applicationProtocol
        }
        guard let name = sec_protocol_metadata_get_negotiated_protocol(tls) else { return false }
        return String(cString: name) == applicationProtocol
    }

    /// Network callbacks, completion, and cancellation all serialize on this
    /// exchange's queue. A continuation is resumed at most once.
    private final class Exchange: @unchecked Sendable {
        private let connection: NWConnection
        private let queue: DispatchQueue
        private let frame: Data
        private var continuation: CheckedContinuation<Data, Error>?
        private var timer: DispatchWorkItem?
        private var cancelled = false
        private var sent = false
        private var response = Data()

        init(connection: NWConnection, queue: DispatchQueue, frame: Data) {
            self.connection = connection
            self.queue = queue
            self.frame = frame
        }

        func run() async throws -> Data {
            try await withTaskCancellationHandler {
                try await withCheckedThrowingContinuation { continuation in
                    queue.async { self.start(continuation) }
                }
            } onCancel: {
                queue.async {
                    self.cancelled = true
                    self.finish(.failure(CancellationError()))
                }
            }
        }

        private func start(_ continuation: CheckedContinuation<Data, Error>) {
            guard !cancelled else {
                continuation.resume(throwing: CancellationError())
                return
            }
            self.continuation = continuation
            let timer = DispatchWorkItem { [weak self] in
                self?.finish(.failure(Failure.connectionUnconfirmed))
            }
            self.timer = timer
            queue.asyncAfter(deadline: .now() + 6, execute: timer)
            connection.stateUpdateHandler = { [weak self] state in self?.advance(state) }
            connection.start(queue: queue)
        }

        private func advance(_ state: NWConnection.State) {
            guard continuation != nil else { return }
            switch state {
            case .ready:
                guard !sent else { return }
                guard MacNodeGatewayTransport.hasRequiredProtocol(connection) else {
                    finish(.failure(Failure.protocolMismatch))
                    return
                }
                sent = true
                connection.send(content: frame, completion: .contentProcessed { [weak self] error in
                    if error == nil { self?.receive() }
                    else { self?.finish(.failure(Failure.connectionUnconfirmed)) }
                })
            case .waiting, .failed, .cancelled:
                finish(.failure(Failure.connectionUnconfirmed))
            default:
                break
            }
        }

        private func receive() {
            guard continuation != nil else { return }
            let remaining = MacNodeGatewayTransport.frameLimit - response.count
            guard remaining > 0 else {
                finish(.failure(RPCFailure.oversized))
                return
            }
            connection.receive(minimumIncompleteLength: 1, maximumLength: min(remaining, 32768)) {
                [weak self] chunk, _, complete, error in
                guard let self, self.continuation != nil else { return }
                if let chunk { self.response.append(chunk) }
                if chunk?.contains(10) == true {
                    self.finish(.success(self.response))
                } else if complete || error != nil || chunk?.isEmpty != false {
                    self.finish(.failure(Failure.connectionUnconfirmed))
                } else {
                    self.receive()
                }
            }
        }

        private func finish(_ result: Result<Data, Error>) {
            guard let continuation else { return }
            self.continuation = nil
            timer?.cancel()
            timer = nil
            connection.stateUpdateHandler = nil
            connection.forceCancel()
            continuation.resume(with: result)
        }
    }
}
