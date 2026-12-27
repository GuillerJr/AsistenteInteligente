import AppKit
import DesktopCore
import SwiftUI
import XCTest
@testable import JarvisApp

@MainActor
final class ConversationExportTests: XCTestCase {
    private func pressDecision(in window: NativeTestWindow, flow: ConversationExport, allow: Bool) async throws {
        XCTAssertTrue(flow.canDecide)
        let button: NSButton = try await window.waitFor("botones de la exportación", inspectAX: false) { _ in
            let controls = window.nativeViews(NSButton.self).filter { !$0.visibleRect.isEmpty && $0.isEnabled }
            guard let discard = controls.first(where: { $0.accessibilityIdentifier() == "jarvis.export.discard" }),
                  let save = controls.first(where: { $0.accessibilityIdentifier() == "jarvis.export.save" })
            else { return nil }
            XCTAssertEqual(discard.title, "Descartar")
            XCTAssertEqual(save.title, "Guardar Markdown")
            XCTAssertTrue(save.keyEquivalent.isEmpty)
            return allow ? save : discard
        }
        button.performClick(nil)
        // Discard can dismiss the sheet. Check the signed response on the
        // originating flow, independently of whether the window is still open.
        let deadline = ContinuousClock.now.advanced(by: .seconds(8))
        while (!flow.decided || flow.busy) && ContinuousClock.now < deadline {
            try await Task.sleep(for: .milliseconds(30))
        }
        XCTAssertTrue(flow.decided)
        XCTAssertFalse(flow.busy)
    }

    func testNativeSheetAndSignedServiceExportOnlyReviewedChat() async throws {
        let service = try NativeSessionTestService()
        addTeardownBlock { try await service.close() }
        try await service.start()
        let client = service.client
        _ = try await client.call("product.initialize")
        let rows = try await client.call("fixture.screen.sessions")
        let first = try XCTUnwrap(ChatSession(rows["first"]))
        let second = try XCTUnwrap(ChatSession(rows["second"]))
        let transcript = try await client.call("sessions.messages", params: first.scope.params)
        let workspace = try await client.call("workspace.get", params: first.scope.params)
        let store = ChatStore(request: { try await client.call($0, params: $1) })
        defer { store.runtime.retire() }
        store.sessions = [first, second]
        store.selectedID = first.id
        store.access.workspacePath = try XCTUnwrap(workspace["workspace"]["path"].string)
        store.messages = try XCTUnwrap(transcript["messages"].array).map { row in
            let message = try ConversationMessage(row, scope: first.scope)
            return ChatMessage(id: message.id, role: message.role, text: message.text, sequence: message.sequence)
        }
        store.draft = "Borrador sin enviar"
        store.ready = true
        let filename = "Resumen de prueba.md"
        let destination = service.workspace.appendingPathComponent(filename)
        let rejected = try XCTUnwrap(store.makeConversationExport())
        rejected.filename = filename
        await rejected.prepare()
        XCTAssertNotNil(rejected.review, rejected.errorMessage ?? "")
        do {
            let window = NativeTestWindow(title: "Jarvis · descarte sintético",
                                          content: ConversationExportSheet(flow: rejected))
            defer { window.close() }
            try await pressDecision(in: window, flow: rejected, allow: false)
        }
        XCTAssertEqual(rejected.outcome, .denied)
        XCTAssertFalse(FileManager.default.fileExists(atPath: destination.path))

        let flow = try XCTUnwrap(store.makeConversationExport())
        flow.filename = filename
        _ = NSApplication.shared
        let editor = NSHostingView(rootView: ConversationExportSheet(flow: flow))
        XCTAssertEqual(editor.fittingSize.width, 520, accuracy: 1)
        await flow.prepare()
        let review = try XCTUnwrap(flow.review, flow.errorMessage ?? "")
        XCTAssertNotEqual(review.id, rejected.review?.id)
        XCTAssertEqual(review.messageCount, 1)
        XCTAssertEqual(review.attachmentCount, 0)
        XCTAssertEqual(review.workspace, service.workspace.path)
        let window = NativeTestWindow(title: "Jarvis · exportación sintética",
                                      content: ConversationExportSheet(flow: flow))
        defer { window.close() }
        window.assertPrivate(store.draft)
        window.assertPrivate("Transcripción de B")
        XCTAssertTrue(flow.canDecide)
        XCTAssertFalse(FileManager.default.fileExists(atPath: destination.path))
        try await pressDecision(in: window, flow: flow, allow: true)
        XCTAssertEqual(flow.outcome, .exported, flow.errorMessage ?? "")
        XCTAssertFalse(flow.canDecide)
        let document = try String(contentsOf: destination, encoding: .utf8)
        XCTAssertTrue(document.contains("Transcripción de A"))
        XCTAssertFalse(document.contains("Transcripción de B"))
        XCTAssertFalse(document.contains(store.draft))
        XCTAssertEqual(document.utf8.count, review.bytes)
        XCTAssertEqual(ManagementValidation.digest(document), review.sha256)
    }

    private func chat(_ id: String = "a", temporary: Bool = false) throws -> ChatSession {
        try XCTUnwrap(ChatSession(.object([
            "session_id": .string(String(repeating: id, count: 32)), "title": .string("Chat   de prueba"),
            "temporary": .bool(temporary), "archived": .bool(true), "agent_id": .string("jarvis"),
        ])))
    }

    private func preview(_ session: ChatSession) -> [String: RPCValue] {
        [
            "session_id": .string(session.id), "temporary": .bool(session.temporary),
            "title": .string("Chat de prueba"), "title_sha256": .string(ManagementValidation.digest(session.title)),
            "review_id": .string(String(repeating: "b", count: 32)),
            "review_digest": .string(String(repeating: "c", count: 64)),
            "filename": .string("Prueba.md"), "workspace": .string("/tmp/jarvis-prueba"),
            "revision": .number(4), "message_count": .number(2), "attachment_count": .number(1),
            "bytes": .number(600), "sha256": .string(String(repeating: "d", count: 64)),
            "expires_in_seconds": .number(120),
        ]
    }

    func testTemporaryEmptyRunningAndSwitchedConversationsCannotAuthorize() async throws {
        let first = try chat(), other = try chat("b"), temporary = try chat("c", temporary: true)
        let reply = RPCValue.object(preview(first))
        let store = ChatStore(request: { method, params in
            XCTAssertEqual(method, "sessions.export.review")
            XCTAssertEqual(params, ["session_id": .string(first.id), "temporary": .bool(false),
                                    "filename": .string("Prueba.md")])
            return reply
        })
        defer { store.runtime.retire() }
        store.sessions = [first, other, temporary]
        store.ready = true
        store.selectedID = first.id
        XCTAssertNil(store.makeConversationExport())
        store.messages = [ChatMessage(id: "1", role: "user", text: "Prueba sintética")]
        store.selectedID = temporary.id
        XCTAssertNil(store.makeConversationExport())
        store.selectedID = first.id
        store.activeRunID = String(repeating: "a", count: 32)
        XCTAssertNil(store.makeConversationExport())
        store.activeRunID = nil
        let flow = try XCTUnwrap(store.makeConversationExport())
        flow.filename = "Prueba.md"
        await flow.prepare()
        XCTAssertEqual(flow.review?.title, "Chat de prueba")
        XCTAssertTrue(flow.canDecide)
        store.selectedID = other.id
        store.selectedID = first.id
        XCTAssertFalse(flow.canDecide)
        await flow.decide(allow: true)
        XCTAssertFalse(flow.decided)
    }

    func testExpiryAndLostReplyNeverRetryTheDecision() async throws {
        let session = try chat()
        let reply = preview(session)
        var now = ContinuousClock.now
        var decisions = 0
        func makeFlow() -> ConversationExport {
            let flow = ConversationExport(session: session, workspace: nil, isCurrent: { true }, now: { now }) {
                method, params in
                if method == "sessions.export.review" { return .object(reply) }
                XCTAssertEqual(method, "sessions.export.decide")
                XCTAssertEqual(params, [
                    "session_id": .string(session.id), "temporary": .bool(false), "allow": .bool(true),
                    "review_id": .string(String(repeating: "b", count: 32)),
                    "review_digest": .string(String(repeating: "c", count: 64)),
                ])
                decisions += 1
                throw RPCFailure.disconnected
            }
            flow.filename = "Prueba.md"
            return flow
        }
        let expired = makeFlow()
        await expired.prepare()
        now = now.advanced(by: .seconds(120))
        XCTAssertTrue(expired.expired)
        await expired.decide(allow: true)
        XCTAssertEqual(decisions, 0)

        let pending = makeFlow()
        await pending.prepare()
        await pending.decide(allow: true)
        XCTAssertEqual(pending.outcome, .uncertain)
        await pending.decide(allow: true)
        XCTAssertEqual(decisions, 1)
        XCTAssertFalse(pending.canPrepare)
    }

    func testUnsafeNamesSubstitutedReviewAndUnrelatedReceiptFailClosed() throws {
        for name in [".md", ".chat.md", "chat.md ", "x.txt", "a:b.md", "../b.md", "a\\b.md", "archivo\u{202E}.md",
                     "AGENTS.md", "claude.MD", "SKILL.md", String(repeating: "á", count: 89) + ".md"] {
            XCTAssertFalse(ConversationExportReview.validFilename(name))
        }
        XCTAssertTrue(ConversationExportReview.validFilename("Prueba de acción.MD"))
        let session = try chat()
        let fields = preview(session)
        func parse(_ values: [String: RPCValue]) throws -> ConversationExportReview {
            try ConversationExportReview(.object(values), session: session.scope, title: session.title, filename: "Prueba.md")
        }
        let review = try parse(fields)
        for key in ["session_id", "temporary", "review_id", "review_digest", "title_sha256", "sha256",
                    "workspace", "filename", "message_count", "bytes", "expires_in_seconds", "extra"] {
            var invalid = fields
            invalid[key] = .string("cambio")
            XCTAssertThrowsError(try parse(invalid))
        }
        var receipt = fields.filter { ["workspace", "filename", "sha256", "bytes", "message_count", "attachment_count"].contains($0.key) }
        receipt["operation_id"] = .string(review.id)
        receipt["status"] = .string("uncertain")
        XCTAssertEqual(try review.outcome(.object(receipt), allow: true), .uncertain)
        receipt["status"] = .string("exported")
        XCTAssertThrowsError(try review.outcome(.object(receipt), allow: false))
        for key in ["workspace", "filename", "sha256", "operation_id", "bytes", "message_count", "attachment_count"] {
            var invalid = receipt
            invalid[key] = .string("cambio")
            XCTAssertThrowsError(try review.outcome(.object(invalid), allow: true))
        }
    }
}
