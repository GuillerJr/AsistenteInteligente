import Foundation
import XCTest
@testable import DesktopCore

final class MacNodeGatewayTransportTests: XCTestCase {
    func testCanonicalPrivateIPv4AndExplicitFingerprintAreRequired() {
        let pin = String(repeating: "a", count: 64)
        for address in ["127.0.0.1", "10.2.3.4", "172.31.1.2", "192.168.0.9",
                        "169.254.5.6", "100.127.2.3"] {
            XCTAssertNoThrow(try MacNodeGatewayTransport(address: address, port: 443,
                                                          certificateSHA256: pin))
        }
        for address in ["0.0.0.0", "localhost", "jarvis.local", "8.8.8.8", "::1",
                        "::ffff:127.0.0.1", "127.000.0.1", "127.1", " 127.0.0.1",
                        "172.32.1.2", "100.128.2.3", "127.0.0.1\n"] {
            XCTAssertThrowsError(try MacNodeGatewayTransport(address: address, port: 443,
                                                              certificateSHA256: pin))
        }
        for port in [0, -1, 65536] {
            XCTAssertThrowsError(try MacNodeGatewayTransport(address: "127.0.0.1", port: port,
                                                              certificateSHA256: pin))
        }
        for invalid in [pin.uppercased(), String(pin.dropLast()), pin + "\n",
                        String(repeating: "g", count: 64)] {
            XCTAssertThrowsError(try MacNodeGatewayTransport(address: "127.0.0.1", port: 443,
                                                              certificateSHA256: invalid))
        }
    }

    func testOnlyNodeMethodsAndCorrelatedBoundedRepliesAreAccepted() throws {
        let request = try MacNodeGatewayTransport.requestFrame("node.challenge", [
            "public_key": .string("fixture"),
        ])
        XCTAssertEqual(request.last, 10)
        let object = try XCTUnwrap(try JSONDecoder().decode(RPCValue.self, from: request).object)
        XCTAssertEqual(Set(object.keys), ["jsonrpc", "id", "method", "params"])
        XCTAssertEqual(object["id"]?.integer, 1)
        XCTAssertEqual(object["method"]?.string, "node.challenge")
        XCTAssertThrowsError(try MacNodeGatewayTransport.requestFrame("sessions.list", [:]))
        XCTAssertThrowsError(try MacNodeGatewayTransport.requestFrame("node.request", [
            "body": .string(String(repeating: "a", count: MacNodeGatewayTransport.frameLimit)),
        ])) { XCTAssertEqual($0 as? RPCFailure, .oversized) }
        let valid = Data("{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":{}}\n".utf8)
        XCTAssertEqual(try MacNodeGatewayTransport.responseFrame(valid), .object([:]))
        XCTAssertThrowsError(try MacNodeGatewayTransport.responseFrame(valid + valid))
        XCTAssertThrowsError(try MacNodeGatewayTransport.responseFrame(Data(valid.dropLast())))
        XCTAssertThrowsError(try MacNodeGatewayTransport.responseFrame(
            Data("{\"jsonrpc\":\"2.0\",\"id\":2,\"result\":{}}\n".utf8)
        ))
    }

    @MainActor func testPinnedTLSRejectsWrongLeafBeforeDispatchAndAcceptsSignedNodePair() async throws {
        let env = ProcessInfo.processInfo.environment
        guard let python = env["JARVIS_DESKTOP_PYTHON"],
              let source = env["JARVIS_DESKTOP_SOURCE"] else {
            throw XCTSkip("Usa script/test_desktop.sh para el gateway de prueba.")
        }
        let root = "/private/tmp/jarvis-node-tls-" + UUID().uuidString.prefix(8)
        try FileManager.default.createDirectory(atPath: root, withIntermediateDirectories: false,
                                                 attributes: [.posixPermissions: 0o700])
        let child = Process()
        child.executableURL = URL(fileURLWithPath: python)
        child.arguments = ["-B", "-c", """
        import asyncio, json, signal, sys
        from pathlib import Path
        from jarvis_core.device_nodes import DeviceNodeStore
        from jarvis_core.node_gateway import NodeGateway

        async def main(root):
            store = DeviceNodeStore(root / "nodes", assert_owner=lambda _owner: None)
            def dispatch(method, params):
                with (root / "calls").open("a") as log:
                    log.write(method + "\\n")
                return store.node_rpc(method, params, ingress="remote")
            gateway = NodeGateway(root / "gateway", dispatch)
            stop = asyncio.Event()
            asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
            try:
                status = await gateway.start({"address": "127.0.0.1", "port": 0,
                                             "peers": "127.0.0.0/8", "advertise": False})
                ready = root / "ready.tmp"
                ready.write_text(json.dumps(status["endpoint"]))
                ready.rename(root / "ready")
                await stop.wait()
            finally:
                await gateway.aclose()
        asyncio.run(main(Path(sys.argv[1])))
        """, root]
        child.environment = ["PATH": "/usr/bin:/bin", "PYTHONPATH": source,
                             "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"]
        child.standardOutput = FileHandle.nullDevice
        child.standardError = FileHandle.nullDevice
        try startFixtureProcess(child, directory: root)

        let ready = URL(fileURLWithPath: root + "/ready")
        var bytes: Data?
        for _ in 0..<400 {
            bytes = try? Data(contentsOf: ready)
            if bytes != nil { break }
            try await Task.sleep(for: .milliseconds(20))
        }
        let endpoint = try JSONDecoder().decode(RPCValue.self, from: XCTUnwrap(bytes))
        let port = try XCTUnwrap(endpoint["port"].integer)
        let pin = try XCTUnwrap(endpoint["certificate_sha256"].string)
        let wrong = try MacNodeGatewayTransport(address: "127.0.0.1", port: port,
                                                 certificateSHA256: String(repeating: "0", count: 64))
        do {
            _ = try await wrong.call("node.challenge", ["public_key": .string("fixture")])
            XCTFail("La huella errónea no debe enviar la solicitud.")
        } catch let failure as MacNodeGatewayTransport.Failure {
            XCTAssertEqual(failure, .connectionUnconfirmed)
        }
        XCTAssertFalse(FileManager.default.fileExists(atPath: root + "/calls"))

        let transport = try MacNodeGatewayTransport(address: "127.0.0.1", port: port,
                                                     certificateSHA256: pin)
        let identity = try RPCClientIdentity(raw: Data(repeating: 0x2d, count: 32))
        let node = MacDeviceNodeClient(identity: identity) { method, arguments in
            try await transport.call(method, arguments)
        }
        let result = try await node.call("pair", [
            "label": .string("Nodo TLS sintético"), "platform": .string("macos"),
            "capabilities": .array([.string("notification.show")]),
        ])
        XCTAssertEqual(result["status"].string, "pending")
        XCTAssertEqual(result["node_id"].string, identity.clientID)
        XCTAssertEqual(try String(contentsOfFile: root + "/calls", encoding: .utf8),
                       "node.challenge\nnode.request\n")
    }
}
