import CryptoKit
import Darwin
import Foundation
import XCTest
@testable import DesktopCore

final class MacDeviceNodeTests: XCTestCase {
    func testPeerSignsExactBodyForItsOwnOneUseChallenge() async throws {
        let raw = Data(repeating: 7, count: 32)
        let identity = try RPCClientIdentity(raw: raw)
        let publicKey = try Curve25519.Signing.PrivateKey(rawRepresentation: raw).publicKey
        let binding = String(repeating: "a", count: 64)
        let serverID = String(repeating: "b", count: 64)
        let nonce = String(repeating: "c", count: 64)
        let peer = MacDeviceNodeClient(identity: identity) { method, params in
            if method == "node.challenge" {
                XCTAssertEqual(params, ["public_key": .string(identity.publicKey)])
                return .object(["node_id": .string(identity.clientID), "binding": .string(binding),
                    "server_id": .string(serverID), "nonce": .string(nonce), "expires_in_seconds": .number(15)])
            }
            XCTAssertEqual(method, "node.request")
            XCTAssertEqual(params["public_key"]?.string, identity.publicKey)
            XCTAssertEqual(params["nonce"]?.string, nonce)
            let encoded = try XCTUnwrap(params["body"]?.string)
            let body = try XCTUnwrap(Data(base64Encoded: encoded))
            XCTAssertEqual(try JSONDecoder().decode(RPCValue.self, from: body),
                           .object(["method": .string("poll"), "params": .object(["limit": .number(1)])]))
            let signatureHex = try XCTUnwrap(params["signature"]?.string)
            let signature = try Self.hex(signatureHex)
            let digest = SHA256.hash(data: body).map { String(format: "%02x", $0) }.joined()
            let proof = ["jarvis-device-node/1", binding, serverID, identity.clientID, nonce, digest].joined(separator: "\n")
            XCTAssertTrue(publicKey.isValidSignature(signature, for: Data(proof.utf8)))
            return .object(["work": .array([])])
        }
        let reply = try await peer.call("poll", ["limit": .number(1)])
        XCTAssertEqual(reply["work"], .array([]))
    }

    func testRejectsChallengeForOtherDeviceBeforeSubmittingProof() async throws {
        let key = try RPCClientIdentity(raw: Data(repeating: 8, count: 32))
        let digest = String(repeating: "a", count: 64)
        let peer = MacDeviceNodeClient(identity: key) { method, _ in
            XCTAssertEqual(method, "node.challenge")
            return .object(["node_id": .string(digest), "binding": .string(digest), "server_id": .string(digest),
                "nonce": .string(digest), "expires_in_seconds": .number(15)])
        }
        do {
            _ = try await peer.call("poll", ["limit": .number(1)])
            XCTFail("Un reto de otro nodo no debe firmarse.")
        } catch { XCTAssertEqual(error as? RPCFailure, .invalidResponse) }
    }

    func testWorkDoesNotAcceptForeignNodeSessionOrPath() throws {
        let nodeID = String(repeating: "a", count: 64)
        let target = String(repeating: "c", count: 32)
        var work: [String: RPCValue] = [
            "node_id": .string(nodeID), "session_id": .string("mac-desktop"),
            "work_id": .string(String(repeating: "a", count: 32)), "claim": .string(String(repeating: "b", count: 64)),
            "command": .string("file.read"), "arguments": .object(["selection_id": .string(target)]),
            "expires_at": .number(1_800_000_000)
        ]
        let admitted = try MacDeviceNodeWork(.object(work), nodeID: nodeID, session: "mac-desktop")
        XCTAssertEqual(admitted.command, .read)
        XCTAssertEqual(admitted.arguments["selection_id"]?.string, target)
        XCTAssertFalse(admitted.recheckBeforeEffect)
        work["recheck_before_effect"] = .bool(true)
        XCTAssertTrue(try MacDeviceNodeWork(.object(work), nodeID: nodeID,
                                            session: "mac-desktop").recheckBeforeEffect)
        for invalid in [RPCValue.bool(false), .null, .number(1)] {
            work["recheck_before_effect"] = invalid
            XCTAssertThrowsError(try MacDeviceNodeWork(.object(work), nodeID: nodeID, session: "mac-desktop"))
        }
        work.removeValue(forKey: "recheck_before_effect")
        XCTAssertThrowsError(try MacDeviceNodeWork(.object(work), nodeID: nodeID, session: "other"))
        XCTAssertThrowsError(try MacDeviceNodeWork(.object(work), nodeID: String(repeating: "b", count: 64), session: "mac-desktop"))
        work["arguments"] = .object(["selection_id": .string(target), "path": .string("/private/tmp/foreign")])
        XCTAssertThrowsError(try MacDeviceNodeWork(.object(work), nodeID: nodeID, session: "mac-desktop"))
        work["arguments"] = .object(["selection_id": .string("../elsewhere")])
        XCTAssertThrowsError(try MacDeviceNodeWork(.object(work), nodeID: nodeID, session: "mac-desktop"))
    }

    func testCanvasWorkBindsExactCommandURLAndRevisionToItsNodeAndSession() throws {
        let nodeID = String(repeating: "a", count: 64)
        let canvasID = String(repeating: "c", count: 32)
        let workID = String(repeating: "b", count: 32)
        let claim = String(repeating: "d", count: 64)
        func envelope(_ command: MacDeviceCommand, _ arguments: [String: RPCValue]) -> RPCValue {
            .object(["node_id": .string(nodeID), "session_id": .string("mac-desktop"), "work_id": .string(workID),
                "claim": .string(claim), "command": .string(command.rawValue), "arguments": .object(arguments),
                "expires_at": .number(1_800_000_000)])
        }
        let id: [String: RPCValue] = ["canvas_id": .string(canvasID)]
        let url: RPCValue = .string("https://example.com/prueba?q=42")
        let present = id.merging(["url": url]) { _, last in last }
        let hide = id.merging(["expected_revision": .number(1)]) { _, last in last }
        let navigate = hide.merging(["url": url]) { _, last in last }
        for (command, arguments) in [(MacDeviceCommand.canvasPresent, present), (.canvasNavigate, navigate), (.canvasHide, hide)] {
            let work = envelope(command, arguments)
            let admitted = try MacDeviceNodeWork(work, nodeID: nodeID, session: "mac-desktop")
            XCTAssertEqual(admitted.command, command)
            XCTAssertEqual(admitted.arguments, arguments)
            XCTAssertEqual(admitted.claimArguments, ["work_id": .string(workID), "claim": .string(claim)])
            XCTAssertThrowsError(try MacDeviceNodeWork(work, nodeID: nodeID, session: "foreign"))
            XCTAssertThrowsError(try MacDeviceNodeWork(work, nodeID: String(repeating: "e", count: 64), session: "mac-desktop"))
        }
        var invalid = navigate
        for revision in [RPCValue.bool(true), .number(0), .number(1.5), .number(Double(Int32.max))] {
            invalid["expected_revision"] = revision
            XCTAssertThrowsError(try MacDeviceNodeWork(envelope(.canvasNavigate, invalid), nodeID: nodeID, session: "mac-desktop"))
        }
        for url in ["http://example.com/", "https://localhost/", "https://user:pass@example.com/", "file:///private/tmp/item"] {
            invalid = present
            invalid["url"] = .string(url)
            XCTAssertThrowsError(try MacDeviceNodeWork(envelope(.canvasPresent, invalid), nodeID: nodeID, session: "mac-desktop"))
        }
        invalid = navigate
        invalid["script"] = .string("window.location='/otro'")
        XCTAssertThrowsError(try MacDeviceNodeWork(envelope(.canvasNavigate, invalid), nodeID: nodeID, session: "mac-desktop"))
        XCTAssertThrowsError(try MacDeviceNodeWork(envelope(.canvasHide, navigate), nodeID: nodeID, session: "mac-desktop"))
        invalid = present
        invalid["canvas_id"] = .string(canvasID.uppercased())
        XCTAssertThrowsError(try MacDeviceNodeWork(envelope(.canvasPresent, invalid), nodeID: nodeID, session: "mac-desktop"))
    }

    func testModelWriteClaimStagesOnlyMetadataAndRequiresIdenticalBytes() throws {
        let node = String(repeating: "a", count: 64)
        let selection = String(repeating: "b", count: 32)
        let payload = Data("Transferencia de prueba".utf8)
        let encoded = try MacDeviceCommand.binaryResult(payload)
        var reviewed: [String: RPCValue] = [
            "node_id": .string(node), "session_id": .string("mac-desktop"),
            "work_id": .string(selection), "claim": .string(node), "command": .string("file.write"),
            "arguments": .object(["selection_id": .string(selection),
                "sha256": try XCTUnwrap(encoded["sha256"]), "bytes": .number(Double(payload.count))]),
            "expires_at": .number(2_000_000_000), "recheck_before_effect": .bool(true),
        ]
        let work = try MacDeviceNodeWork(.object(reviewed), nodeID: node, session: "mac-desktop")
        XCTAssertEqual(work.stagedWriteBytes, payload.count)
        XCTAssertNil(work.arguments["data_base64"])
        XCTAssertEqual(try work.decodeStagedWritePayload(.object(encoded)), payload)
        XCTAssertThrowsError(try work.decodeStagedWritePayload(.null))
        XCTAssertThrowsError(try work.decodeStagedWritePayload(.object(
            MacDeviceCommand.binaryResult(Data("Otro contenido".utf8)))))
        var arguments = try XCTUnwrap(reviewed["arguments"]?.object)
        arguments["bytes"] = .number(Double(payload.count + 1))
        reviewed["arguments"] = .object(arguments)
        let wrongSize = try MacDeviceNodeWork(.object(reviewed), nodeID: node, session: "mac-desktop")
        XCTAssertThrowsError(try wrongSize.decodeStagedWritePayload(.object(encoded)))

        let legacyArguments = encoded.merging(["selection_id": .string(selection)]) { first, _ in first }
        reviewed["arguments"] = .object(legacyArguments)
        XCTAssertThrowsError(try MacDeviceNodeWork(.object(reviewed), nodeID: node, session: "mac-desktop"))
        reviewed.removeValue(forKey: "recheck_before_effect")
        XCTAssertNil(try MacDeviceNodeWork(.object(reviewed), nodeID: node, session: "mac-desktop").stagedWriteBytes)
    }

    func testTransferVerifiesBoundsAndDigest() throws {
        let bytes = Data(repeating: 0x55, count: MacDeviceFile.maximumBytes)
        var envelope = try MacDeviceCommand.binaryResult(bytes)
        XCTAssertEqual(try MacDeviceCommand.transfer(envelope), bytes)
        envelope["sha256"] = .string(String(repeating: "0", count: 64))
        XCTAssertThrowsError(try MacDeviceCommand.transfer(envelope))
        XCTAssertThrowsError(try MacDeviceCommand.binaryResult(Data(count: MacDeviceFile.maximumBytes + 1)))
        XCTAssertThrowsError(try MacDeviceCommand.binaryResult(Data()))
    }

    func testReadRejectsReplacementAfterSelectingEvenWithSameBytes() throws {
        let root = try scratch()
        defer { try? FileManager.default.removeItem(at: root) }
        let url = root.appendingPathComponent("selected.txt")
        let bytes = Data("MARCADOR SINTÉTICO".utf8)
        try bytes.write(to: url)
        let selection = try MacDeviceFile(url: url, mode: .read)
        XCTAssertEqual(try selection.read(), bytes)
        try FileManager.default.moveItem(at: url, to: root.appendingPathComponent("original.txt"))
        try bytes.write(to: url)
        XCTAssertThrowsError(try selection.read()) {
            XCTAssertEqual($0 as? MacDeviceFailure, .contentChanged)
        }
    }

    func testCreateUsesExactBytesAndNeverReplacesExistingDestination() throws {
        let root = try scratch()
        defer { try? FileManager.default.removeItem(at: root) }
        let bytes = Data("ARCHIVO SINTÉTICO".utf8)
        let digest = MacDeviceFile.digest(bytes)
        let url = root.appendingPathComponent("received.txt")
        let destination = try MacDeviceFile(url: url, mode: .create)
        try destination.create(bytes, sha256: digest)
        XCTAssertEqual(try Data(contentsOf: url), bytes)
        let contested = root.appendingPathComponent("contested.txt")
        let next = try MacDeviceFile(url: contested, mode: .create)
        let existing = Data("ORIGINAL".utf8)
        try existing.write(to: contested)
        XCTAssertThrowsError(try next.create(bytes, sha256: digest))
        XCTAssertEqual(try Data(contentsOf: contested), existing)
        XCTAssertEqual(Set(try FileManager.default.contentsOfDirectory(atPath: root.path)), ["received.txt", "contested.txt"])
    }

    func testChangedDestinationDirectoryNeverReceivesTheTransfer() throws {
        let root = try scratch()
        defer { try? FileManager.default.removeItem(at: root) }
        let original = root.appendingPathComponent("folder", isDirectory: true)
        let moved = root.appendingPathComponent("moved", isDirectory: true)
        try FileManager.default.createDirectory(at: original, withIntermediateDirectories: false)
        let name = "received.txt"
        let selected = try MacDeviceFile(url: original.appendingPathComponent(name), mode: .create)
        try FileManager.default.moveItem(at: original, to: moved)
        try FileManager.default.createDirectory(at: original, withIntermediateDirectories: false)
        let data = Data("NO DEBE APARECER".utf8)
        XCTAssertThrowsError(try selected.create(data, sha256: MacDeviceFile.digest(data))) {
            XCTAssertEqual($0 as? MacDeviceFailure, .targetChanged)
        }
        XCTAssertFalse(FileManager.default.fileExists(atPath: original.appendingPathComponent(name).path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: moved.appendingPathComponent(name).path))
    }

    func testDirectoryThatBecomesWritableByOthersIsRejected() throws {
        let root = try scratch()
        defer { _ = chmod(root.path, 0o700); try? FileManager.default.removeItem(at: root) }
        let url = root.appendingPathComponent("received.txt")
        let selection = try MacDeviceFile(url: url, mode: .create)
        XCTAssertEqual(chmod(root.path, 0o777), 0)
        let data = Data("NO SE TRANSFIERE".utf8)
        XCTAssertThrowsError(try selection.create(data, sha256: MacDeviceFile.digest(data))) {
            XCTAssertEqual($0 as? MacDeviceFailure, .targetChanged)
        }
        XCTAssertFalse(FileManager.default.fileExists(atPath: url.path))
    }

    private static func hex(_ text: String) throws -> Data {
        let characters = Array(text)
        guard characters.count % 2 == 0 else { throw RPCFailure.invalidResponse }
        return Data(try stride(from: 0, to: characters.count, by: 2).map { index in
            try XCTUnwrap(UInt8(String(characters[index...index+1]), radix: 16))
        })
    }

    private func scratch() throws -> URL {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("jarvis-node-tests-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
        return root
    }
}
