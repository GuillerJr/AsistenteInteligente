import CoreFoundation
import CryptoKit
import Foundation

public struct SessionScope: Hashable, Sendable {
    public let sessionID: String
    public let temporary: Bool

    public init(sessionID: String, temporary: Bool) {
        self.sessionID = sessionID
        self.temporary = temporary
    }

    public var params: [String: RPCValue] {
        ["session_id": .string(sessionID), "temporary": .bool(temporary)]
    }
}

public struct ToolDescriptor: Identifiable, Equatable, Sendable {
    public let name: String
    public let description: String
    public let requiresConfirmation: Bool
    public let inputSchema: RPCValue
    public var id: String { name }

    public init(_ value: RPCValue) throws {
        guard let name = value["name"].string, (1...128).contains(name.utf8.count),
              let description = value["description"].string,
              description.utf8.count <= 8_000,
              let confirmation = value["requires_confirmation"].bool,
              value["input_schema"].object != nil else { throw RPCFailure.invalidResponse }
        self.name = name
        self.description = description
        requiresConfirmation = confirmation
        inputSchema = value["input_schema"]
    }
}

public struct TelegramApprovalDestination: Equatable, Sendable {
    public let chatID: Int
    public let chatType: String
    public let threadID: Int?
    public let botID: Int
    public let botUsername: String?
    public let text: String
    public let timeoutSeconds: Int?
    public let action: String?
    public let messageID: Int?
    public let attachmentName: String?
    public let attachmentBytes: Int?
    public let speechSHA256: String?
    let digest: String

    fileprivate static let tools = ["conversations_send", "conversations_turn", "message"]
    private static let messageActions = Set(["send", "send_attachment", "send_tts", "reply", "poll",
                                             "edit", "delete", "react", "pin", "unpin"])
    private static let existingMessageActions = Set(["reply", "edit", "delete", "react", "pin", "unpin"])

    init(_ value: RPCValue, arguments: [String: Any], toolName: String) throws {
        guard let chat = value["chat_id"].integer, chat != 0,
              let type = value["chat_type"].string, ["private", "group", "supergroup"].contains(type),
              let bot = value["bot_id"].integer, bot > 0,
              let revision = value["route_revision"].integer, revision > 0,
              let digest = value["digest"].string, MemoryDocument.isHash(digest),
              value["message_thread_id"] == .null || (value["message_thread_id"].integer ?? 0) > 0,
              value["bot_username"] == .null || value["bot_username"].string != nil else {
            throw RPCFailure.invalidResponse
        }
        if toolName == "message" {
            let review = try Self.messageReview(value, arguments: arguments)
            action = review.action
            messageID = review.messageID
            attachmentName = review.attachmentName
            attachmentBytes = review.attachmentBytes
            speechSHA256 = value["attachment"]["source"].string == LocalSpeechReview.attachmentSource
                ? value["attachment"]["sha256"].string : nil
            text = arguments["text"] as? String ?? ""
        } else {
            guard let reference = arguments["conversation_ref"] as? String,
                  reference.hasPrefix("conv_"), reference.utf8.count == 37,
                  value["conversation_ref"].string == reference,
                  let argument = arguments["text"] as? String, !argument.isEmpty
            else { throw RPCFailure.invalidResponse }
            action = nil
            messageID = nil
            attachmentName = nil
            attachmentBytes = nil
            speechSHA256 = nil
            text = argument
        }
        if toolName == "conversations_turn" {
            guard let timeout = value["timeout_seconds"].integer, (1...60).contains(timeout),
                  let argument = arguments["timeout_seconds"] as? NSNumber,
                  CFGetTypeID(argument) == CFNumberGetTypeID(),
                  argument.doubleValue == Double(timeout) else { throw RPCFailure.invalidResponse }
            timeoutSeconds = timeout
        } else {
            guard arguments["timeout_seconds"] == nil, value.object?["timeout_seconds"] == nil
            else { throw RPCFailure.invalidResponse }
            timeoutSeconds = nil
        }
        chatID = chat; chatType = type; threadID = value["message_thread_id"].integer
        botID = bot; botUsername = value["bot_username"].string
        self.digest = digest
    }

    private static func messageReview(_ value: RPCValue, arguments: [String: Any]) throws
        -> (action: String, messageID: Int?, attachmentName: String?, attachmentBytes: Int?) {
        guard let reference = arguments["destination_ref"] as? String,
              reference.hasPrefix("tgdest_"), ApprovalOperation.hex(String(reference.dropFirst(7)), count: 32),
              value["destination_ref"].string == reference,
              let action = arguments["action"] as? String, messageActions.contains(action),
              value["action"].string == action else { throw RPCFailure.invalidResponse }
        let messageID = value["message_id"].integer
        if existingMessageActions.contains(action) {
            guard let reference = arguments["message_ref"] as? String,
                  reference.hasPrefix("tgmsg_"), ApprovalOperation.hex(String(reference.dropFirst(6)), count: 32),
                  let messageID, (1..<2_147_483_648).contains(messageID) else { throw RPCFailure.invalidResponse }
        } else {
            guard arguments["message_ref"] == nil, value.object?["message_id"] == .null
            else { throw RPCFailure.invalidResponse }
        }
        guard action == "send_attachment" || action == "send_tts" else {
            guard value.object?["attachment"] == .null else { throw RPCFailure.invalidResponse }
            return (action, messageID, nil, nil)
        }
        let attachment = value["attachment"]
        guard let id = arguments["attachment_id"] as? String, ApprovalOperation.hex(id, count: 32),
              attachment["attachment_id"].string == id,
              let hash = arguments["sha256"] as? String, MemoryDocument.isHash(hash),
              attachment["sha256"].string == hash,
              let name = attachment["name"].string, (1...512).contains(name.utf8.count),
              let bytes = attachment["bytes"].integer, (1...5 * 1024 * 1024).contains(bytes),
              let mime = attachment["mime"].string, (1...128).contains(mime.utf8.count)
        else { throw RPCFailure.invalidResponse }
        if action == "send_tts" || attachment.object?["source"] != nil || attachment.object?["tts_run_id"] != nil {
            guard attachment["source"].string == LocalSpeechReview.attachmentSource,
                  let origin = attachment["tts_run_id"].string, ApprovalOperation.hex(origin, count: 32),
                  name == "voz-\(id.prefix(12)).wav", mime == "audio/wav",
                  bytes > LocalSpeechWAV.headerBytes, bytes <= LocalSpeechWAV.maximumBytes,
                  arguments["delivery"] == nil || arguments["delivery"] as? String == "document",
                  action != "send_tts" || Set(arguments.keys) == ["action", "destination_ref", "attachment_id", "sha256"]
            else { throw RPCFailure.invalidResponse }
        }
        return (action, messageID, name, bytes)
    }
}

public struct ApprovalOperation: Identifiable, Equatable, Sendable {
    public let id: String
    public let operationID: String?
    public let scope: SessionScope
    public let runID: String
    public let toolName: String
    public let argumentsJSON: String
    public let digest: String
    public let expiresAt: Date
    public let requesterClientID: String?
    public let requiresFreshApproval: Bool
    public let telegramDestination: TelegramApprovalDestination?
    public let nodeDestination: NodeApprovalDestination?
    public let pdfDownloadReview: PDFDownloadReview?
    public let sessionsReview: SessionsToolReview?
    public let sessionSendReview: SessionSendReview?
    public let sessionYieldReview: SessionYieldReview?
    public let skillWorkshopReview: SkillWorkshopReview?
    public let subagentControlReview: SubagentControlReview?
    public let profileThemeReview: ProfileThemeReview?
    public let localSpeechReview: LocalSpeechReview?
    public let webSearchReview: WebSearchReview?
    public let isBackgroundDelegation: Bool
    public let delegationAllocation: String?
    public var isTelegramConversation: Bool { TelegramApprovalDestination.tools.contains(toolName) }

    public init(_ value: RPCValue, expectedScope: SessionScope, expectedRunID: String?) throws {
        guard let id = value["approval_id"].string, Self.hex(id, count: 32),
              let session = value["session_id"].string, session == expectedScope.sessionID,
              let run = value["run_id"].string, Self.hex(run, count: 32),
              expectedRunID == nil || expectedRunID == run,
              let name = value["tool_name"].string, (1...128).contains(name.utf8.count),
              let arguments = value["arguments_json"].string,
              arguments.utf8.count <= 131_072,
              let argumentData = arguments.data(using: .utf8),
              let decoded = (try? JSONSerialization.jsonObject(with: argumentData)) as? [String: Any],
              let digest = value["digest"].string, Self.hex(digest, count: 64),
              case .number(let expiry) = value["expires_at"], expiry.isFinite, expiry > 0
        else { throw RPCFailure.invalidResponse }
        if let temporary = value["temporary"].bool, temporary != expectedScope.temporary {
            throw RPCFailure.invalidResponse
        }
        if let identity = value.object?["operation_id"] {
            guard let operation = identity.string, Self.hex(operation, count: 32) else {
                throw RPCFailure.invalidResponse
            }
            // Match operation_digest without re-encoding numbers in the reviewed JSON.
            let envelope = try JSONSerialization.data(withJSONObject: [
                "arguments_json": arguments, "operation": operation, "run": run,
                "session": session, "tool": name
            ], options: [.sortedKeys, .withoutEscapingSlashes])
            guard SHA256.hash(data: envelope).map({ String(format: "%02x", $0) }).joined() == digest
            else { throw RPCFailure.invalidResponse }
            operationID = operation
        } else {
            // Earlier services only expose an opaque digest and approval ID.
            operationID = nil
        }
        self.id = id
        scope = expectedScope
        runID = run
        toolName = name
        argumentsJSON = arguments
        if let requirement = value.object?["requires_fresh_approval"] {
            guard let fresh = requirement.bool else { throw RPCFailure.invalidResponse }
            requiresFreshApproval = fresh
        } else {
            // Older services only supply the tool name and review details.
            requiresFreshApproval = false
        }
        isBackgroundDelegation = name == "agents_delegate" && decoded["background"] as? Bool == true
        let tokens = (decoded["background_tokens"] as? Int).map { "\($0) tokens" }
        let cost = (decoded["background_cost"] as? String).flatMap {
            ProductCoordinationValidation.cost($0) ? "\($0) USD" : nil
        }
        let allocation = [tokens, cost].compactMap { $0 }.joined(separator: " · ")
        delegationAllocation = isBackgroundDelegation && !allocation.isEmpty ? allocation : nil
        self.digest = digest
        expiresAt = Date(timeIntervalSince1970: expiry)
        let destination = TelegramApprovalDestination.tools.contains(name)
            ? (try? TelegramApprovalDestination(value["telegram_destination"], arguments: decoded,
                                                toolName: name))
            : nil
        if destination?.speechSHA256 != nil &&
            (expectedScope.temporary || value["requester_client_id"].string == nil) {
            telegramDestination = nil
        } else {
            telegramDestination = destination
        }
        nodeDestination = name == "nodes"
            ? (try? NodeApprovalDestination(value["node_destination"], arguments: decoded)) : nil
        pdfDownloadReview = name == PDFDownloadReview.toolName
            ? PDFDownloadReview(arguments: decoded) : nil
        if value["requester_client_id"] == .null { requesterClientID = nil }
        else {
            guard let requester = value["requester_client_id"].string,
                  Self.hex(requester, count: 64) else { throw RPCFailure.invalidResponse }
            requesterClientID = requester
        }
        sessionsReview = name == SessionsToolReview.toolName && !expectedScope.temporary && requesterClientID != nil
            ? SessionsToolReview(argumentsJSON: arguments) : nil
        sessionSendReview = name == SessionSendReview.toolName && requesterClientID != nil
            ? SessionSendReview(argumentsJSON: arguments, source: expectedScope) : nil
        sessionYieldReview = name == SessionYieldReview.toolName && requesterClientID != nil
            ? SessionYieldReview(argumentsJSON: arguments, source: expectedScope) : nil
        skillWorkshopReview = name == SkillWorkshopReview.toolName && requesterClientID != nil
            ? SkillWorkshopReview(argumentsJSON: arguments, source: expectedScope) : nil
        subagentControlReview = name == SubagentControlReview.toolName && requesterClientID != nil
            ? SubagentControlReview(argumentsJSON: arguments, source: expectedScope) : nil
        profileThemeReview = name == ProfileThemeReview.toolName && requesterClientID != nil
            ? ProfileThemeReview(argumentsJSON: arguments, source: expectedScope) : nil
        localSpeechReview = name == LocalSpeechReview.toolName && requesterClientID != nil
            ? LocalSpeechReview(argumentsJSON: arguments, source: expectedScope) : nil
        webSearchReview = name == WebSearchReview.toolName && requesterClientID != nil
            ? WebSearchReview(argumentsJSON: arguments, source: expectedScope) : nil
    }

    public func isExpired(at now: Date) -> Bool { now >= expiresAt }

    public func decision(allow: Bool, remember: String = "operation") -> [String: RPCValue] {
        var parameters = scope.params
        parameters["approval_id"] = .string(id)
        if let operationID {
            parameters["operation_id"] = .string(operationID)
            parameters["run_id"] = .string(runID)
        }
        parameters["digest"] = .string(digest)
        parameters["allow"] = .bool(allow)
        if allow, let reviewDigest = telegramDestination?.digest ?? nodeDestination?.digest {
            parameters["destination_digest"] = .string(reviewDigest)
        }
        if remember != "operation" { parameters["remember"] = .string(remember) }
        return parameters
    }

    fileprivate static func hex(_ value: String, count: Int) -> Bool {
        value.utf8.count == count && value.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }
}

public struct MemoryDocument: Identifiable, Equatable, Sendable {
    public let id: String
    public let key: String
    public let title: String
    public let sourceURI: String
    public let revision: Int
    public let hash: String

    public init(_ value: RPCValue) throws {
        guard let id = value["document_id"].string, (1...256).contains(id.utf8.count),
              let key = value["key"].string, key.utf8.count <= 2048,
              let title = value["title"].string, title.utf8.count <= 2048,
              let uri = value["source_uri"].string, uri.utf8.count <= 4096,
              let revision = value["revision"].integer, revision > 0,
              let hash = value["text_sha256"].string, Self.isHash(hash)
        else { throw RPCFailure.invalidResponse }
        self.id = id; self.key = key; self.title = title; sourceURI = uri
        self.revision = revision; self.hash = hash
    }

    static func isHash(_ value: String) -> Bool {
        value.utf8.count == 64 && value.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }
}

public struct MemoryMatch: Identifiable, Equatable, Sendable {
    public let document: MemoryDocument
    public let excerpt: String
    public let citation: RPCValue
    public let startByte: Int
    public let endByte: Int
    public var id: String { "\(document.id):\(document.revision):\(startByte):\(endByte)" }

    public init(_ value: RPCValue) throws {
        document = try MemoryDocument(value["document"])
        let citation = value["citation"]
        guard let excerpt = value["excerpt"].string, excerpt.utf8.count <= 65_536,
              citation["document_id"].string == document.id,
              citation["revision"].integer == document.revision,
              citation["text_sha256"].string == document.hash,
              citation["source_uri"].string == document.sourceURI,
              let first = citation["start_byte"].integer, first >= 0,
              let last = citation["end_byte"].integer, last >= first,
              let excerptHash = citation["excerpt_sha256"].string, MemoryDocument.isHash(excerptHash),
              excerpt.utf8.count == last - first,
              SHA256.hash(data: Data(excerpt.utf8)).map({ String(format: "%02x", $0) }).joined() == excerptHash
        else { throw RPCFailure.invalidResponse }
        self.excerpt = excerpt; self.citation = citation; startByte = first; endByte = last
    }
}

public struct SessionDrafts: Sendable {
    private var values: [SessionScope: String] = [:]
    public init() {}
    public func value(for scope: SessionScope?) -> String { scope.flatMap { values[$0] } ?? "" }
    public mutating func set(_ value: String, for scope: SessionScope?) {
        guard let scope else { return }
        if value.isEmpty { values.removeValue(forKey: scope) } else { values[scope] = value }
    }
    public mutating func remove(_ scope: SessionScope) { values.removeValue(forKey: scope) }
    public mutating func clearTemporary() { values = values.filter { !$0.key.temporary } }
    public var byteLength: Int { values.values.reduce(0) { $0 + $1.utf8.count } }
    public var durableOnly: SessionDrafts { var copy = self; copy.clearTemporary(); return copy }
}

/// Set only for a recorded decision. A grant never proves the effect succeeded.
public struct ApprovalAttribution: Equatable, Sendable {
    public let requesterClientID: String
    public let approverClientID: String
    public let approvalID: String
    public let operationID: String

    init(_ value: RPCValue) throws {
        operationID = try ProductCoordinationValidation.id(value["operation_id"])
        guard value.object?.count == 5,
              value["allow"].bool == true else {
            throw RPCFailure.invalidResponse
        }
        requesterClientID = try ProductCoordinationValidation.id(value["requester_client_id"], client: true)
        approverClientID = try ProductCoordinationValidation.id(value["approver_client_id"], client: true)
        approvalID = try ProductCoordinationValidation.id(value["approval_id"])
    }
}

public struct ActionReceipt: Identifiable, Equatable, Sendable {
    public let id: String
    public let approval: ApprovalAttribution?
    public let toolName: String
    public let succeeded: Bool
    public let verified: Bool
    public let unknown: Bool
    public let output: String
    public let error: String?
    public let outputTruncated: Bool

    public init(_ value: RPCValue) throws {
        try self.init(value, attribution: nil)
    }

    init(_ value: RPCValue, attribution: ApprovalAttribution?) throws {
        guard let id = value["operation_id"].string, !id.isEmpty,
              attribution == nil || attribution?.operationID == id,
              let name = value["tool_name"].string, !name.isEmpty,
              let succeeded = value["succeeded"].bool,
              let verified = value["verified"].bool,
              let effect = value["effect_status"].string, ["known", "unknown"].contains(effect),
              let output = value["output"].string, output.utf8.count <= 65_536,
              (!verified || succeeded), !(effect == "unknown" && (succeeded || verified))
        else { throw RPCFailure.invalidResponse }
        approval = attribution
        self.id = id; toolName = name; self.succeeded = succeeded; self.verified = verified
        unknown = effect == "unknown"; self.output = output; error = value["error"].string
        outputTruncated = value["output_truncated"].bool ?? false
    }

    public var label: String {
        if unknown { return "Resultado sin confirmar" }
        if verified { return "Resultado comprobado" }
        if succeeded { return "Resultado reportado, sin comprobación" }
        return "Operación no completada"
    }
}
