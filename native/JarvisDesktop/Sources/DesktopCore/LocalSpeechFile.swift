import AVFoundation
import Foundation

public enum LocalSpeechFileIssue: String, Error, LocalizedError, Sendable {
    case invalidRequest = "speech_request_invalid"
    case voiceUnavailable = "speech_voice_unavailable"
    case invalidAudio = "speech_audio_invalid"
    case limit = "speech_audio_limit"
    case deadline = "speech_deadline"
    case cancelled = "speech_cancelled"
    case cleanupUnconfirmed = "speech_cleanup_unconfirmed"

    public var errorDescription: String? {
        switch self {
        case .invalidRequest: "El texto o el idioma de la síntesis no es válido."
        case .voiceUnavailable: "Instala una voz de macOS para el idioma exacto y vuelve a pedir la síntesis."
        case .invalidAudio: "La voz local no devolvió audio WAV válido."
        case .limit: "El audio superó su límite. Pide la síntesis de un texto más corto."
        case .deadline: "La voz local agotó el plazo de síntesis."
        case .cancelled: "La síntesis se canceló."
        case .cleanupUnconfirmed: "El cierre de la síntesis local sigue sin confirmar."
        }
    }
}

public struct LocalSpeechReview: Equatable, Sendable {
    public static let toolName = "tts"
    public static let attachmentSource = "local_tts"
    public static let textLimit = 1200
    public static let defaultLocale = "es-ES"
    public let text: String
    public let locale: String

    public init?(argumentsJSON: String, source: SessionScope) {
        guard !source.temporary, argumentsJSON.utf8.count <= 8192,
              let fields = (try? JSONDecoder().decode(RPCValue.self,
                  from: Data(argumentsJSON.utf8)))?.object,
              Set(fields.keys).isSubset(of: ["text", "locale"]),
              let text = fields["text"]?.string else { return nil }
        let locale: String
        if let supplied = fields["locale"] {
            guard let value = supplied.string else { return nil }
            locale = value
        } else { locale = Self.defaultLocale }
        guard Self.accepts(text: text, locale: locale) else { return nil }
        self.text = text; self.locale = locale
    }

    public var displayText: String {
        ManagementValidation.visibleApprovalText(text, preservingLineBreaks: true)
    }

    static func accepts(text: String, locale: String) -> Bool {
        ManagementValidation.text(text, limit: textLimit) && locale.utf8.count <= 64
            && locale.range(of: #"\A[A-Za-z]{2,8}(?:-[A-Za-z0-9]{2,8})*\z"#,
                            options: .regularExpression) != nil
    }
}

/// Canonical WAV shared by the worker, upload and owner export.
public enum LocalSpeechWAV {
    public static let maximumBytes = 2 * 1024 * 1024
    public static let maximumSeconds = 45
    static let headerBytes = 44
    static let rates = 8_000...48_000

    static func accepts(sampleRate: Int, pcmBytes: Int) -> Bool {
        rates.contains(sampleRate) && pcmBytes > 0 && pcmBytes.isMultiple(of: 2)
            && pcmBytes <= maximumBytes - headerBytes && pcmBytes / 2 <= maximumSeconds * sampleRate
    }

    private static func header(rate: Int, pcmBytes: Int) -> Data {
        var data = Data("RIFF".utf8)
        func append<T: FixedWidthInteger>(_ value: T) {
            var little = value.littleEndian
            withUnsafeBytes(of: &little) { data.append(contentsOf: $0) }
        }
        append(UInt32(pcmBytes + 36))
        data.append(contentsOf: "WAVEfmt ".utf8)
        append(UInt32(16))
        append(UInt16(1)); append(UInt16(1))
        append(UInt32(rate)); append(UInt32(rate * 2))
        append(UInt16(2)); append(UInt16(16))
        data.append(contentsOf: "data".utf8)
        append(UInt32(pcmBytes))
        return data
    }

    static func encode(sampleRate: Int, pcm: Data) throws -> Data {
        guard accepts(sampleRate: sampleRate, pcmBytes: pcm.count) else { throw LocalSpeechFileIssue.limit }
        var data = header(rate: sampleRate, pcmBytes: pcm.count)
        data.append(pcm)
        return data
    }

    public static func validate(_ data: Data) throws {
        guard (headerBytes + 2...maximumBytes).contains(data.count) else {
            throw LocalSpeechFileIssue.invalidAudio
        }
        let rate = data.dropFirst(24).prefix(4).enumerated().reduce(0) {
            $0 | (Int($1.element) << ($1.offset * 8))
        }
        let size = data.count - headerBytes
        guard accepts(sampleRate: rate, pcmBytes: size),
              data.prefix(headerBytes) == header(rate: rate, pcmBytes: size) else {
            throw LocalSpeechFileIssue.invalidAudio
        }
    }
}

struct LocalSpeechPCM {
    private var rate: Int?
    private var data = Data()

    mutating func append(_ buffer: AVAudioPCMBuffer) throws {
        let sampleRate = buffer.format.sampleRate
        let channels = Int(buffer.format.channelCount)
        guard sampleRate.isFinite, sampleRate.rounded() == sampleRate,
              sampleRate >= Double(LocalSpeechWAV.rates.lowerBound),
              sampleRate <= Double(LocalSpeechWAV.rates.upperBound),
              (1...2).contains(channels), (1...channels).contains(buffer.stride),
              buffer.frameLength > 0, buffer.frameLength <= buffer.frameCapacity,
              rate == nil || rate == Int(sampleRate) else { throw LocalSpeechFileIssue.invalidAudio }
        let frames = Int(buffer.frameLength)
        guard LocalSpeechWAV.accepts(sampleRate: Int(sampleRate), pcmBytes: data.count + frames * 2) else {
            throw LocalSpeechFileIssue.limit
        }
        let stride = buffer.stride
        var samples = [Int16]()
        samples.reserveCapacity(frames)
        if let pcm = buffer.int16ChannelData {
            for i in 0..<frames {
                let left = Int32(pcm[0][i * stride])
                let sample = channels == 1 ? left : (left + Int32(pcm[1][i * stride])) / 2
                samples.append(Int16(sample).littleEndian)
            }
        } else if let pcm = buffer.floatChannelData {
            for i in 0..<frames {
                let left = Double(pcm[0][i * stride])
                let sample = channels == 1 ? left : (left + Double(pcm[1][i * stride])) / 2
                guard sample.isFinite else { throw LocalSpeechFileIssue.invalidAudio }
                let quantized = (min(1, max(-1, sample)) * Double(Int16.max)).rounded()
                samples.append(Int16(quantized).littleEndian)
            }
        } else if let pcm = buffer.int32ChannelData {
            for i in 0..<frames {
                let left = Int64(pcm[0][i * stride])
                let sample = channels == 1 ? left : (left + Int64(pcm[1][i * stride])) / 2
                samples.append(Int16(sample >> 16).littleEndian)
            }
        } else { throw LocalSpeechFileIssue.invalidAudio }
        samples.withUnsafeBytes { data.append(contentsOf: $0) }
        rate = Int(sampleRate)
    }

    func wav() throws -> Data {
        guard let rate else { throw LocalSpeechFileIssue.invalidAudio }
        return try LocalSpeechWAV.encode(sampleRate: rate, pcm: data)
    }
}

private final class LocalSpeechCapture: @unchecked Sendable {
    private let lock = NSLock()
    private var pcm = LocalSpeechPCM()
    private var outcome: Result<Data, Error>?

    var result: Result<Data, Error>? { lock.withLock { outcome } }

    func cancel() {
        lock.withLock {
            outcome = .failure(LocalSpeechFileIssue.cancelled)
            pcm = LocalSpeechPCM()
        }
    }

    func callback() -> AVSpeechSynthesizer.BufferCallback {
        { [self] raw in
            lock.withLock {
                guard outcome == nil else { return }
                do {
                    guard let buffer = raw as? AVAudioPCMBuffer else { throw LocalSpeechFileIssue.invalidAudio }
                    if buffer.frameLength == 0 {
                        outcome = .success(try pcm.wav())
                        pcm = LocalSpeechPCM()
                    } else { try pcm.append(buffer) }
                } catch {
                    outcome = .failure(error)
                    pcm = LocalSpeechPCM()
                }
            }
        }
    }
}

/// Drives only a named installed system voice. No playback or temporary files.
@MainActor public final class MacLocalSpeechFileRenderer {
    private var active: AVSpeechSynthesizer?

    public init() {}

    public func confirmCleanup() -> Bool {
        guard let active else { return true }
        guard !active.isSpeaking else { return false }
        self.active = nil
        return true
    }

    static func installedVoice(locale: String) -> AVSpeechSynthesisVoice? {
        guard let language = LocalSpeechPolicy.canonicalLocale(locale) else { return nil }
        return AVSpeechSynthesisVoice.speechVoices().lazy.compactMap { candidate -> AVSpeechSynthesisVoice? in
            guard LocalSpeechPolicy.canonicalLocale(candidate.language) == language,
                  MacLocalVoicePolicy.isAllowed(identifier: candidate.identifier,
                    isPersonalVoice: candidate.voiceTraits.contains(.isPersonalVoice)),
                  let installed = AVSpeechSynthesisVoice(identifier: candidate.identifier),
                  LocalSpeechPolicy.canonicalLocale(installed.language) == language,
                  !installed.voiceTraits.contains(.isPersonalVoice) else { return nil }
            return installed
        }.first
    }

    public func render(text: String, locale: String, timeout: Double) async throws -> Data {
        guard LocalSpeechReview.accepts(text: text, locale: locale), timeout.isFinite,
              timeout > 0, timeout <= Double(LocalSpeechWAV.maximumSeconds) else {
            throw LocalSpeechFileIssue.invalidRequest
        }
        try Task.checkCancellation()
        guard active == nil else { throw LocalSpeechFileIssue.cleanupUnconfirmed }
        guard let voice = Self.installedVoice(locale: locale) else { throw LocalSpeechFileIssue.voiceUnavailable }
        let synth = AVSpeechSynthesizer()
        let utterance = AVSpeechUtterance(string: text)
        utterance.voice = voice
        let capture = LocalSpeechCapture()
        let deadline = ContinuousClock.now.advanced(by: .seconds(timeout))
        active = synth
        synth.write(utterance, toBufferCallback: capture.callback())
        let result: Result<Data, Error>
        do {
            while capture.result == nil {
                guard ContinuousClock.now < deadline else { throw LocalSpeechFileIssue.deadline }
                try await Task.sleep(for: .milliseconds(20))
            }
            try Task.checkCancellation()
            guard ContinuousClock.now < deadline, let completed = capture.result else {
                throw LocalSpeechFileIssue.deadline
            }
            result = completed
        } catch is CancellationError {
            result = .failure(LocalSpeechFileIssue.cancelled)
        } catch { result = .failure(error) }
        // Closing the capture waits for any in-flight callback and makes late
        // buffers inert. Check the framework after stop before releasing custody.
        capture.cancel()
        if synth.isSpeaking { synth.stopSpeaking(at: .immediate) }
        if !confirmCleanup() {
            let joined = await Task { @MainActor in
                let end = ContinuousClock.now.advanced(by: .seconds(1))
                while !self.confirmCleanup(), ContinuousClock.now < end {
                    try? await Task.sleep(for: .milliseconds(20))
                }
                return self.confirmCleanup()
            }.value
            guard joined else { throw LocalSpeechFileIssue.cleanupUnconfirmed }
        }
        if Task.isCancelled { throw LocalSpeechFileIssue.cancelled }
        return try result.get()
    }
}

enum LocalSpeechTransfer {
    @MainActor static func stage(_ wav: Data, operationID: String, params: [String: RPCValue],
                                 request: MaintenanceClient.Request,
                                 authorize: @MainActor () async throws -> Void) async throws -> RPCValue {
        try LocalSpeechWAV.validate(wav)
        var offset = 0
        while offset < wav.count {
            try await authorize()
            let end = min(wav.count, offset + 65_536)
            var arguments = params
            arguments["offset"] = .number(Double(offset))
            arguments["data_base64"] = .string(wav.dropFirst(offset).prefix(end - offset).base64EncodedString())
            let reply = try await request("automation.speech.chunk", arguments)
            guard let fields = reply.object,
                  Set(fields.keys) == ["accepted", "operation_id", "next_offset", "permits_replay"],
                  reply["accepted"].bool == true, reply["operation_id"].string == operationID,
                  reply["next_offset"].integer == end, reply["permits_replay"].bool == false else {
                throw RPCFailure.invalidResponse
            }
            offset = end
        }
        try await authorize()
        return .object(["schema": .string("jarvis.speech.v1"), "succeeded": .bool(true),
            "verified": .bool(true), "effect_status": .string("known"), "bytes": .number(Double(wav.count)),
            "sha256": .string(MediaFilePolicy.digest(wav))])
    }
}
