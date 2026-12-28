import Foundation
import XCTest
@testable import DesktopCore

final class CapabilityModelsTests: XCTestCase {
    private let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: true)
    private let runID = String(repeating: "b", count: 32)

    private func approval(_ overrides: [String: RPCValue] = [:]) -> RPCValue {
        .object([
            "approval_id": .string(String(repeating: "c", count: 32)),
            "session_id": .string(scope.sessionID), "temporary": .bool(true),
            "run_id": .string(runID), "tool_name": .string("workspace_write"),
            "arguments_json": .string("{\"value\":9007199254740993}"),
            "digest": .string(String(repeating: "d", count: 64)),
            "expires_at": .number(2_000_000_000)
        ].merging(overrides) { _, updated in updated })
    }

    private func telegramDestination(_ reference: String, digest: String) -> [String: RPCValue] {
        [
            "conversation_ref": .string(reference), "chat_id": .number(-12001),
            "chat_type": .string("supergroup"), "message_thread_id": .number(3),
            "bot_id": .number(9), "bot_username": .string("jarvis_test_bot"),
            "route_revision": .number(1), "digest": .string(digest),
        ]
    }

    func testApprovalPreservesLargeIntegerTextAndBindsDecisionToScopeAndDigest() throws {
        let operation = try ApprovalOperation(approval(), expectedScope: scope, expectedRunID: runID)
        XCTAssertEqual(operation.argumentsJSON, "{\"value\":9007199254740993}")
        let decision = operation.decision(allow: true)
        XCTAssertEqual(decision["session_id"]?.string, scope.sessionID)
        XCTAssertEqual(decision["temporary"]?.bool, true)
        XCTAssertEqual(decision["digest"]?.string, String(repeating: "d", count: 64))
        XCTAssertEqual(decision["allow"]?.bool, true)
        XCTAssertNil(decision["arguments"])
    }

    func testApprovalBindsExactOperationAndArgumentsBeforeDecision() throws {
        let identity = String(repeating: "e", count: 32)
        // Synthetic vector shared with the service test. Preserve UTF-8 and slashes.
        let card: [String: RPCValue] = [
            "operation_id": .string(identity),
            "arguments_json": .string(#"{"path":"qa/nota.txt","text":"Prueba ñ 9007199254740993"}"#),
            "digest": .string("8dfc7152c55f8f6776fc7f5d61d33904cdd2bc22e639ddbf7c75575c67111c3c")
        ]
        let operation = try ApprovalOperation(approval(card), expectedScope: scope, expectedRunID: runID)
        for allow in [true, false] {
            let decision = operation.decision(allow: allow)
            XCTAssertEqual(decision["operation_id"]?.string, identity)
            XCTAssertEqual(decision["run_id"]?.string, runID)
            XCTAssertNil(decision["arguments_json"])
        }
        let other = String(repeating: "f", count: 32)
        let changes: [String: RPCValue] = [
            "operation_id": .string(other), "run_id": .string(other), "session_id": .string(other),
            "tool_name": .string("workspace_read"),
            "arguments_json": .string(#"{"path":"qa/otra.txt","text":"Prueba ñ 9007199254740993"}"#),
            "digest": .string(String(repeating: "0", count: 64))
        ]
        for (key, change) in changes {
            var altered = card
            altered[key] = change
            let expected = key == "session_id" ? SessionScope(sessionID: other, temporary: true) : scope
            XCTAssertThrowsError(try ApprovalOperation(
                approval(altered), expectedScope: expected, expectedRunID: nil
            ), key)
        }
        var invalid = card
        invalid["operation_id"] = .number(1)
        XCTAssertThrowsError(try ApprovalOperation(approval(invalid), expectedScope: scope, expectedRunID: nil))
    }

    func testApprovalRejectsAnotherScopeRunOrMalformedIdentity() {
        for override in [
            ["session_id": RPCValue.string(String(repeating: "f", count: 32))],
            ["temporary": RPCValue.bool(false)],
            ["run_id": RPCValue.string(String(repeating: "f", count: 32))],
            ["digest": RPCValue.string("not-a-digest")],
            ["arguments_json": RPCValue.string("[1,2,3]")],
            ["expires_at": RPCValue.number(-1)]
        ] {
            XCTAssertThrowsError(try ApprovalOperation(approval(override), expectedScope: scope, expectedRunID: runID))
        }
    }

    func testTelegramApprovalBindsExactTextDestinationAndExplicitAllow() throws {
        let reference = "conv_" + String(repeating: "b", count: 32)
        let digest = String(repeating: "c", count: 64)
        var destination = telegramDestination(reference, digest: digest)
        var overrides: [String: RPCValue] = [
            "tool_name": .string("conversations_send"),
            "arguments_json": .string("{\"conversation_ref\":\"\(reference)\",\"text\":\"Prueba\"}"),
            "telegram_destination": .object(destination),
        ]
        let operation = try ApprovalOperation(approval(overrides), expectedScope: scope, expectedRunID: runID)
        XCTAssertEqual(operation.telegramDestination?.chatID, -12001)
        XCTAssertEqual(operation.telegramDestination?.text, "Prueba")
        XCTAssertNil(operation.telegramDestination?.timeoutSeconds)
        XCTAssertEqual(operation.decision(allow: true)["destination_digest"], .string(digest))
        XCTAssertNil(operation.decision(allow: false)["destination_digest"])

        destination["conversation_ref"] = .string("another")
        overrides["telegram_destination"] = .object(destination)
        let invalid = try ApprovalOperation(approval(overrides), expectedScope: scope, expectedRunID: runID)
        XCTAssertNil(invalid.telegramDestination)
        XCTAssertNil(invalid.decision(allow: true)["destination_digest"])
    }

    func testTelegramTurnApprovalBindsTheWaitAndRejectsMissingOrChangedTimeout() throws {
        let reference = "conv_" + String(repeating: "b", count: 32)
        let digest = String(repeating: "c", count: 64)
        func operation(_ argumentTimeout: String, _ reviewedTimeout: RPCValue?) throws -> ApprovalOperation {
            var destination = telegramDestination(reference, digest: digest)
            destination["timeout_seconds"] = reviewedTimeout
            let request = approval([
                "tool_name": .string("conversations_turn"),
                "arguments_json": .string("{\"conversation_ref\":\"\(reference)\",\"text\":\"Prueba\",\"timeout_seconds\":\(argumentTimeout)}"),
                "telegram_destination": .object(destination),
            ])
            return try ApprovalOperation(request, expectedScope: scope, expectedRunID: runID)
        }
        let valid = try operation("30", .number(30))
        XCTAssertTrue(valid.isTelegramConversation)
        XCTAssertEqual(valid.telegramDestination?.timeoutSeconds, 30)
        XCTAssertEqual(valid.telegramDestination?.threadID, 3)
        XCTAssertEqual(valid.decision(allow: true)["destination_digest"], .string(digest))
        XCTAssertNil(valid.decision(allow: false)["destination_digest"])
        let invalidTimeouts: [(String, RPCValue?)] = [
            ("30", nil), ("30", .number(29)), ("0", .number(0)),
            ("61", .number(61)), ("true", .number(1)), ("30", .bool(true)),
        ]
        for (argument, reviewed) in invalidTimeouts {
            let invalid = try operation(argument, reviewed)
            XCTAssertNil(invalid.telegramDestination)
            XCTAssertNil(invalid.decision(allow: true)["destination_digest"])
        }
    }

    func testChangedDigestIsADifferentSnapshotAndExpirationIsExplicit() throws {
        let first = try ApprovalOperation(approval(), expectedScope: scope, expectedRunID: runID)
        let changed = try ApprovalOperation(approval(["digest": .string(String(repeating: "e", count: 64))]),
                                            expectedScope: scope, expectedRunID: runID)
        XCTAssertNotEqual(first, changed)
        XCTAssertNotEqual(first.decision(allow: true)["digest"], changed.decision(allow: true)["digest"])
        XCTAssertFalse(first.isExpired(at: Date(timeIntervalSince1970: 1_999_999_999)))
        XCTAssertTrue(first.isExpired(at: Date(timeIntervalSince1970: 2_000_000_000)))
    }

    func testTelegramMessageReviewPinsTheTopicAndObservedMessage() throws {
        let target = "tgdest_" + String(repeating: "a", count: 32)
        let message = "tgmsg_" + String(repeating: "b", count: 32)
        let digest = String(repeating: "c", count: 64)
        var destination = telegramDestination(target, digest: digest)
        destination.removeValue(forKey: "conversation_ref")
        destination["destination_ref"] = .string(target)
        destination["action"] = .string("unpin")
        destination["attachment"] = .null
        destination["message_id"] = .number(99)
        func operation(_ reviewed: [String: RPCValue]) throws -> ApprovalOperation {
            try ApprovalOperation(approval([
                "tool_name": .string("message"),
                "arguments_json": .string("{\"action\":\"unpin\",\"destination_ref\":\"\(target)\",\"message_ref\":\"\(message)\"}"),
                "telegram_destination": .object(reviewed),
            ]), expectedScope: scope, expectedRunID: runID)
        }
        let valid = try operation(destination)
        XCTAssertTrue(valid.isTelegramConversation)
        XCTAssertEqual(valid.telegramDestination?.action, "unpin")
        XCTAssertEqual(valid.telegramDestination?.threadID, 3)
        XCTAssertEqual(valid.telegramDestination?.messageID, 99)
        XCTAssertEqual(valid.decision(allow: true)["destination_digest"], .string(digest))
        XCTAssertNil(valid.decision(allow: false)["destination_digest"])

        for (key, value) in [("action", RPCValue.string("delete")),
                             ("message_id", .null), ("destination_ref", .string("other"))] {
            var changed = destination
            changed[key] = value
            let invalid = try operation(changed)
            XCTAssertNil(invalid.telegramDestination)
            XCTAssertNil(invalid.decision(allow: true)["destination_digest"])
        }
    }

    func testTelegramMessageFileReviewChecksExactAttachmentIdentity() throws {
        let target = "tgdest_" + String(repeating: "a", count: 32)
        let id = String(repeating: "b", count: 32)
        let hash = String(repeating: "c", count: 64)
        var destination = telegramDestination(target, digest: String(repeating: "d", count: 64))
        destination["destination_ref"] = .string(target)
        destination["action"] = .string("send_attachment")
        destination["message_id"] = .null
        var attachment: [String: RPCValue] = [
            "attachment_id": .string(id), "sha256": .string(hash),
            "name": .string("nota.txt"), "bytes": .number(38), "mime": .string("text/plain"),
        ]
        func operation(_ attachment: [String: RPCValue]) throws -> ApprovalOperation {
            var reviewed = destination
            reviewed["attachment"] = .object(attachment)
            return try ApprovalOperation(approval([
                "tool_name": .string("message"),
                "arguments_json": .string("{\"action\":\"send_attachment\",\"destination_ref\":\"\(target)\",\"attachment_id\":\"\(id)\",\"sha256\":\"\(hash)\"}"),
                "telegram_destination": .object(reviewed),
            ]), expectedScope: scope, expectedRunID: runID)
        }
        let valid = try operation(attachment)
        XCTAssertEqual(valid.telegramDestination?.attachmentName, "nota.txt")
        XCTAssertEqual(valid.telegramDestination?.attachmentBytes, 38)
        attachment["sha256"] = .string(String(repeating: "f", count: 64))
        XCTAssertNil(try operation(attachment).telegramDestination)
    }

    func testTelegramSpeechApprovalRequiresTheExactLocalWAVAndOrigin() throws {
        let target = "tgdest_" + String(repeating: "a", count: 32)
        let id = String(repeating: "b", count: 32)
        let hash = String(repeating: "c", count: 64)
        let digest = String(repeating: "d", count: 64)
        let file: [String: RPCValue] = [
            "attachment_id": .string(id), "sha256": .string(hash),
            "name": .string("voz-\(id.prefix(12)).wav"), "bytes": .number(2048),
            "mime": .string("audio/wav"), "source": .string("local_tts"), "tts_run_id": .string(runID)
        ]
        func operation(_ change: [String: RPCValue] = [:], action: String = "send_tts",
                       temporary: Bool = false) throws -> ApprovalOperation {
            var reviewed = telegramDestination(target, digest: digest)
            reviewed["destination_ref"] = .string(target)
            reviewed["message_id"] = .null
            reviewed["action"] = .string(action)
            reviewed["attachment"] = .object(file.merging(change) { _, updated in updated })
            let arguments = #"{"action":"\#(action)","destination_ref":"\#(target)","attachment_id":"\#(id)","sha256":"\#(hash)"}"#
            return try ApprovalOperation(approval([
                "tool_name": .string("message"), "temporary": .bool(temporary),
                "arguments_json": .string(arguments), "telegram_destination": .object(reviewed),
                "requester_client_id": .string(String(repeating: "f", count: 64))
            ]), expectedScope: SessionScope(sessionID: scope.sessionID, temporary: temporary),
                expectedRunID: runID)
        }
        for action in ["send_tts", "send_attachment"] {
            let valid = try operation(action: action)
            XCTAssertEqual(valid.telegramDestination?.speechSHA256, hash)
            XCTAssertEqual(valid.decision(allow: true)["destination_digest"], .string(digest))
            XCTAssertNil(valid.decision(allow: false)["destination_digest"])
        }
        XCTAssertNil(try operation(temporary: true).telegramDestination)
        let changes: [String: RPCValue] = [
            "sha256": .string(digest), "source": .string("upload"), "tts_run_id": .null,
            "mime": .string("audio/ogg"), "name": .string("otro.wav"), "bytes": .number(3_000_000)
        ]
        for (field, value) in changes {
            XCTAssertNil(try operation([field: value]).telegramDestination, field)
        }
    }

    func testDraftsAreIsolatedBySessionAndTemporaryMode() {
        var drafts = SessionDrafts()
        let persistent = SessionScope(sessionID: scope.sessionID, temporary: false)
        drafts.set("texto temporal", for: scope)
        drafts.set("texto durable", for: persistent)
        XCTAssertEqual(drafts.value(for: scope), "texto temporal")
        XCTAssertEqual(drafts.value(for: persistent), "texto durable")
        drafts.clearTemporary()
        XCTAssertEqual(drafts.value(for: scope), "")
        XCTAssertEqual(drafts.value(for: persistent), "texto durable")
        drafts.remove(persistent)
        XCTAssertEqual(drafts.value(for: persistent), "")
    }

    func testMemoryMatchCannotClaimCitationForDifferentDocumentRevisionOrBytes() throws {
        let hash = String(repeating: "a", count: 64)
        let document: RPCValue = .object([
            "document_id": .string("document"), "key": .string("notes"), "title": .string("Notas"),
            "source_uri": .string("workspace:notes"), "revision": .number(2), "text_sha256": .string(hash)
        ])
        let citation: [String: RPCValue] = [
            "document_id": .string("document"), "revision": .number(2), "text_sha256": .string(hash),
            "start_byte": .number(4), "end_byte": .number(8),
            "excerpt_sha256": .string("b221d9dbb083a7f33428d7c2a3c3198ae925614d70210e28716ccaa7cd4ddb79"),
            "source_uri": .string("workspace:notes")
        ]
        let match = try MemoryMatch(.object(["document": document, "excerpt": .string("hola"), "citation": .object(citation)]))
        XCTAssertEqual(match.id, "document:2:4:8")
        for override in [["revision": RPCValue.number(1)], ["end_byte": RPCValue.number(3)],
                         ["source_uri": RPCValue.string("another:source")],
                         ["excerpt_sha256": RPCValue.string(hash)]] {
            XCTAssertThrowsError(try MemoryMatch(.object([
                "document": document, "excerpt": .string("hola"),
                "citation": .object(citation.merging(override) { _, updated in updated })
            ])))
        }
    }

    func testReceiptRejectsSuccessForAnUnknownEffectAndSeparatesReportedFromVerified() throws {
        let base: [String: RPCValue] = [
            "operation_id": .string(String(repeating: "a", count: 32)),
            "tool_name": .string("workspace_read"), "succeeded": .bool(true), "verified": .bool(false),
            "effect_status": .string("known"), "output": .string("resultado"), "output_truncated": .bool(true)
        ]
        let reported = try ActionReceipt(.object(base))
        XCTAssertEqual(reported.label, "Resultado reportado, sin comprobación")
        XCTAssertTrue(reported.outputTruncated)
        XCTAssertThrowsError(try ActionReceipt(.object(base.merging(["effect_status": .string("unknown")]) { _, updated in updated })))
        let verified = try ActionReceipt(.object(base.merging(["verified": .bool(true)]) { _, updated in updated }))
        XCTAssertEqual(verified.label, "Resultado comprobado")
    }

    func testCapabilityErrorsStayLocalizedWithoutExposingUnknownMachineCodes() {
        XCTAssertTrue(CapabilityPresentation.errorMessage(RPCFailure.remote(-32010, "stale_citation")).contains("cambió"))
        XCTAssertTrue(CapabilityPresentation.errorMessage(RPCFailure.remote(-32010, "approval_digest_mismatch")).contains("No se autorizó"))
        XCTAssertFalse(CapabilityPresentation.errorMessage(RPCFailure.remote(-32010, "unknown_private_machine_code")).contains("unknown_private_machine_code"))
        XCTAssertEqual(CapabilityPresentation.errorMessage(RPCFailure.disconnected), RPCFailure.disconnected.localizedDescription)
    }

    func testInternalStartFailureAndLostAcknowledgementRemainUncertain() {
        XCTAssertFalse(RunPresentation.startWasRejected(RPCFailure.disconnected))
        XCTAssertFalse(RunPresentation.startWasRejected(RPCFailure.remote(-32603, "internal_error")))
        XCTAssertFalse(RunPresentation.startWasRejected(RPCFailure.remote(-32010, "unknown_write_failure")))
        XCTAssertTrue(RunPresentation.startWasRejected(RPCFailure.remote(-32602, "invalid_params")))
        XCTAssertTrue(RunPresentation.startWasRejected(RPCFailure.remote(-32011, "busy")))
    }
}
