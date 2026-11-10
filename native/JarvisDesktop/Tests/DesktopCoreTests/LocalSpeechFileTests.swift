import AVFoundation
import Foundation
import XCTest
@testable import DesktopCore

private actor SpeechWire {
    let id: String
    let loseReply: Bool
    private(set) var offsets: [Int] = []
    private(set) var bytes = Data()

    init(id: String, loseReply: Bool = false) {
        self.id = id; self.loseReply = loseReply
    }

    func request(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        guard method == "automation.speech.chunk", params["operation_id"] == .string(id),
              let offset = params["offset"]?.integer, offset == bytes.count,
              let raw = params["data_base64"]?.string, let chunk = Data(base64Encoded: raw),
              (1...65_536).contains(chunk.count) else { throw RPCFailure.invalidResponse }
        offsets.append(offset)
        bytes.append(chunk)
        if loseReply { throw RPCFailure.disconnected }
        return .object(["accepted": .bool(true), "operation_id": .string(id),
                        "next_offset": .number(Double(bytes.count)), "permits_replay": .bool(false)])
    }
}

final class LocalSpeechFileTests: XCTestCase {
    private let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: false)
    private let operation = String(repeating: "b", count: 32)

    func testReviewShowsExactSpeechAndRejectsUnreviewedFields() throws {
        let review = try XCTUnwrap(LocalSpeechReview(
            argumentsJSON: #"{"text":"Prueba\nÁudio\u202E"}"#, source: scope))
        XCTAssertEqual(review.locale, "es-ES")
        XCTAssertEqual(review.displayText, "Prueba\nÁudio\\u{202e}")
        XCTAssertEqual(LocalSpeechReview(argumentsJSON: #"{"text":"Hola","locale":"en-US"}"#,
                                         source: scope)?.locale, "en-US")
        for invalid in [
            #"{"text":" ","locale":"es-ES"}"#,
            #"{"text":"Hola","locale":"es_ES"}"#,
            #"{"text":"Hola","locale":"es-ES\n"}"#,
            #"{"text":"Hola","locale":null}"#,
            #"{"text":"Hola","output":"x.wav"}"#,
            "{\"text\":\"\(String(repeating: "á", count: 601))\"}",
        ] {
            XCTAssertNil(LocalSpeechReview(argumentsJSON: invalid, source: scope), invalid)
        }
        XCTAssertNil(LocalSpeechReview(argumentsJSON: #"{"text":"Hola"}"#,
                                       source: SessionScope(sessionID: scope.sessionID, temporary: true)))
    }

    func testPCMDownmixEncodesCanonicalLittleEndianWAVAndRejectsFormatChanges() throws {
        let format = try XCTUnwrap(AVAudioFormat(commonFormat: .pcmFormatFloat32,
                                                sampleRate: 22_050, channels: 2, interleaved: false))
        let buffer = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 2))
        buffer.frameLength = 2
        let channels = try XCTUnwrap(buffer.floatChannelData)
        channels[0][0] = 1; channels[1][0] = 0
        channels[0][1] = -1; channels[1][1] = -1
        var writer = LocalSpeechPCM()
        try writer.append(buffer)
        let wav = try writer.wav()
        XCTAssertEqual(wav.count, 48)
        XCTAssertEqual(String(data: wav.prefix(4), encoding: .ascii), "RIFF")
        XCTAssertEqual(Array(wav.dropFirst(24).prefix(4)), [0x22, 0x56, 0, 0])
        XCTAssertEqual(Array(wav.suffix(4)), [0, 0x40, 1, 0x80])
        try LocalSpeechWAV.validate(wav)
        var retargeted = wav; retargeted[22] = 2
        XCTAssertThrowsError(try LocalSpeechWAV.validate(retargeted))
        let changed = try XCTUnwrap(AVAudioFormat(standardFormatWithSampleRate: 44_100, channels: 1))
        let extra = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: changed, frameCapacity: 1))
        extra.frameLength = 1
        XCTAssertThrowsError(try writer.append(extra))
        XCTAssertEqual(try writer.wav(), wav)
    }

    func testWAVCapsDurationSizeAndRejectsTrailingBytes() throws {
        let longest = Data(repeating: 0, count: 8_000 * 45 * 2)
        let wav = try LocalSpeechWAV.encode(sampleRate: 8_000, pcm: longest)
        try LocalSpeechWAV.validate(wav)
        XCTAssertThrowsError(try LocalSpeechWAV.encode(sampleRate: 8_000, pcm: longest + Data([0, 0])))
        XCTAssertThrowsError(try LocalSpeechWAV.encode(sampleRate: 96_000, pcm: Data([0, 0])))
        XCTAssertThrowsError(try LocalSpeechWAV.encode(sampleRate: 48_000,
                                                     pcm: Data(repeating: 0, count: LocalSpeechWAV.maximumBytes)))
        XCTAssertThrowsError(try LocalSpeechWAV.validate(wav + Data([0, 0])))
    }

    @MainActor func testTransferStagesExactOffsetsAndReturnsOnlyMetadata() async throws {
        let wav = try LocalSpeechWAV.encode(sampleRate: 16_000, pcm: Data(repeating: 1, count: 65_536))
        let wire = SpeechWire(id: operation)
        var authorizationChecks = 0
        let result = try await LocalSpeechTransfer.stage(wav, operationID: operation,
            params: ["operation_id": .string(operation)], request: { try await wire.request($0, $1) },
            authorize: { authorizationChecks += 1 })
        let offsets = await wire.offsets
        let payload = await wire.bytes
        XCTAssertEqual(offsets, [0, 65_536])
        XCTAssertEqual(payload, wav)
        XCTAssertEqual(authorizationChecks, 3)
        XCTAssertEqual(result["bytes"].integer, wav.count)
        XCTAssertEqual(result["sha256"].string, MediaFilePolicy.digest(wav))
        XCTAssertEqual(result["data_base64"], .null)
    }

    @MainActor func testTransferDoesNotRepeatLostChunkAndStopsAtRevocation() async throws {
        let wav = try LocalSpeechWAV.encode(sampleRate: 16_000, pcm: Data(repeating: 1, count: 65_536))
        for loseReply in [true, false] {
            let wire = SpeechWire(id: operation, loseReply: loseReply)
            var authorizationChecks = 0
            do {
                _ = try await LocalSpeechTransfer.stage(wav, operationID: operation,
                    params: ["operation_id": .string(operation)], request: { try await wire.request($0, $1) },
                    authorize: {
                        authorizationChecks += 1
                        if authorizationChecks == 2 { throw CancellationError() }
                    })
                XCTFail("Se obtuvo un recibo tras perder la autorización.")
            } catch {
                if loseReply { XCTAssertEqual(error as? RPCFailure, .disconnected) }
                else { XCTAssertTrue(error is CancellationError) }
            }
            let offsets = await wire.offsets
            XCTAssertEqual(offsets, [0])
        }
    }

    func testSpeechExportAllowsVerifiedWAVOverDeviceLimitAndDoesNotReplace() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        defer { try? FileManager.default.removeItem(at: root) }
        let wav = try LocalSpeechWAV.encode(sampleRate: 16_000, pcm: Data(repeating: 1, count: 128 * 1024))
        let url = root.appendingPathComponent("prueba.wav")
        let file = try MacDeviceFile(url: url, mode: .create)
        XCTAssertThrowsError(try file.create(wav, sha256: MediaFilePolicy.digest(wav)))
        XCTAssertThrowsError(try file.createSpeechWAV(wav, sha256: String(repeating: "0", count: 64)))
        XCTAssertFalse(FileManager.default.fileExists(atPath: url.path))
        try file.createSpeechWAV(wav, sha256: MediaFilePolicy.digest(wav))
        XCTAssertThrowsError(try file.createSpeechWAV(wav, sha256: MediaFilePolicy.digest(wav)))
        XCTAssertEqual(try Data(contentsOf: url), wav)
    }

    @MainActor func testInstalledSystemVoiceRendersCanonicalWAVWithoutPlayback() async throws {
        let available = Set(AVSpeechSynthesisVoice.speechVoices().map(\.language)).sorted()
        guard let locale = (["es-ES", "en-US"] + available).first(where: {
            LocalSpeechReview.accepts(text: "Jarvis", locale: $0)
                && MacLocalSpeechFileRenderer.installedVoice(locale: $0) != nil
        }) else { throw XCTSkip("No hay una voz Apple elegible ya instalada en este runner.") }
        let renderer = MacLocalSpeechFileRenderer()
        let wav = try await renderer.render(text: "Jarvis", locale: locale, timeout: 10)
        XCTAssertGreaterThan(wav.count, 44)
        XCTAssertTrue(wav.dropFirst(44).contains { $0 != 0 })
        try LocalSpeechWAV.validate(wav)
        XCTAssertTrue(renderer.confirmCleanup())
    }
}
