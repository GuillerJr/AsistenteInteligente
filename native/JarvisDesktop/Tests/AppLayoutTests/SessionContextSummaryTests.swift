import AppKit
import DesktopCore
import SwiftUI
import XCTest
@testable import JarvisApp

private actor ContextSummaryWire {
    static let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: true)
    static let modelText = "Síntesis de prueba\n[No es un recibo](https://example.com/)"
    static let source = String(repeating: "e", count: 64)
    private(set) var methods: [String] = []
    private(set) var compactParams: [String: RPCValue]?
    private var inputs: [String: RPCValue] = [:]
    private let stayRunning: Bool
    private let counts: [String: RPCValue] = [
        "kept_message_count": .number(2), "omitted_message_count": .number(7),
        "byte_length": .number(860), "decisions_count": .number(1), "receipts_count": .number(2),
        "source_digest": .string(String(repeating: "b", count: 64))
    ]

    init(stayRunning: Bool = false) { self.stayRunning = stayRunning }

    private func preview() -> RPCValue {
        var fields = inputs.merging(counts) { _, new in new }
        fields["preview_digest"] = .string(String(repeating: "c", count: 64))
        return .object(fields)
    }

    func request(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        methods.append(method)
        switch method {
        case "sessions.context":
            return .object(["context": .object(["revision": .number(9), "message_count": .number(9), "checkpoint": .null])])
        case "sessions.operations":
            return .object(["operations": .array([]), "has_more": .bool(false), "next_offset": .null])
        case "sessions.compact_preview", "sessions.summary_plan":
            var options = params
            let retained = options.removeValue(forKey: "retained_decisions")
            XCTAssertEqual(retained, .array([.string("Decisión local")]))
            XCTAssertEqual(options["budget_bytes"], .number(8000))
            XCTAssertEqual(options["keep_recent"], .number(2))
            inputs = options
            if method == "sessions.compact_preview" { return preview() }
            var plan = inputs
            plan["source_count"] = .number(6)
            plan["omitted_count"] = .number(1)
            plan["source_bytes"] = .number(472)
            plan["source_sha256"] = .string(Self.source)
            return .object(plan)
        case "sessions.summary_start", "sessions.summary_status", "sessions.summary_cancel":
            var status = Self.scope.params
            status["operation_id"] = params["operation_id"]
            if method == "sessions.summary_start" {
                XCTAssertEqual(params["source_sha256"], .string(Self.source))
                status["status"] = .string("running")
            } else if method == "sessions.summary_cancel" {
                status["status"] = .string("cancelled")
            } else if stayRunning {
                status["status"] = .string("running")
            } else {
                status["status"] = .string("ready")
                status["preview"] = preview()
                status["source_sha256"] = .string(Self.source)
                status["summary"] = .string(Self.modelText)
                status["summary_sha256"] = .string(ManagementValidation.digest(Self.modelText))
            }
            return .object(status)
        case "sessions.compact":
            compactParams = params
            var checkpoint = counts
            checkpoint["source_revision"] = .number(9)
            checkpoint["through_sequence"] = .number(9)
            checkpoint["checkpoint_id"] = .string(String(repeating: "d", count: 32))
            return .object(["session": .object(Self.scope.params),
                "context": .object(["revision": .number(11), "message_count": .number(11),
                                     "checkpoint": .object(checkpoint)])])
        case "sessions.messages": return .object(["messages": .array([]), "has_more": .bool(false)])
        case "tools.list": throw RPCFailure.unavailable
        default: throw RPCFailure.invalidResponse
        }
    }
}

final class SessionContextSummaryTests: XCTestCase {
    @MainActor func testContextCountsInReviewAndSavedCheckpoint() {
        XCTAssertEqual(SessionContextCounts.references(decisions: 1, receipts: 3), "1 decisión · 3 recibos")
        XCTAssertEqual(SessionContextCounts.references(decisions: 0, receipts: 1), "0 decisiones · 1 recibo")
        XCTAssertEqual(SessionContextCounts.references(decisions: 2, receipts: 0), "2 decisiones · 0 recibos")
        XCTAssertEqual(SessionContextCounts.messages(kept: 1, omitted: 0), "1 mensaje conservado · 0 fuera del contexto")
        XCTAssertEqual(SessionContextCounts.messages(kept: 4, omitted: 2), "4 mensajes conservados · 2 fuera del contexto")
    }

    @MainActor private func store(_ wire: ContextSummaryWire,
                                  confirm: @escaping ChatStore.ContextConfirmation) async throws -> ChatStore {
        let request: SessionCoreClient.Request = { try await wire.request($0, $1) }
        let chat = ChatStore(confirmContext: confirm, request: request)
        chat.sessions = try ["a", "b"].map { id in
            try XCTUnwrap(ChatSession(.object(["session_id": .string(String(repeating: id, count: 32)),
                "temporary": .bool(true), "title": .string("Chat \(id)"), "agent_id": .string("jarvis"),
                "parent_session_id": .null])))
        }
        chat.ready = true
        chat.selectedID = ContextSummaryWire.scope.sessionID
        chat.draft = "Borrador sin enviar"
        chat.messages = [ChatMessage(id: "1", role: "user", text: "Mensaje sintético", sequence: 9)]
        chat.sessionCore.configure(SessionCoreClient(request: request))
        await chat.refreshSessionContext()
        XCTAssertEqual(chat.sessionCore.snapshot?.revision, 9)
        return chat
    }

    @MainActor private func requestSummary(_ chat: ChatStore) async {
        await chat.requestContextSummary(decisions: " Decisión local\n\n", budget: 8000,
                                         keepRecent: 2, scope: ContextSummaryWire.scope, revision: 9)
    }

    @MainActor func testLocalCompactionStillWorksOfflineWithoutStartingASummary() async throws {
        let wire = ContextSummaryWire()
        let chat = try await store(wire) { _, action, detail, current in
            XCTAssertEqual(action, "Compactar este contexto")
            XCTAssertTrue(detail.contains("Decisión local"))
            return current()
        }
        XCTAssertFalse(chat.connected)
        await requestSummary(chat)
        await chat.compactSession(decisions: " Decisión local\n\n", budget: 8000,
                                  keepRecent: 2, scope: ContextSummaryWire.scope, revision: 9)
        let methods = await wire.methods, compact = await wire.compactParams
        XCTAssertEqual(methods, ["sessions.context", "sessions.operations", "sessions.compact_preview",
                                 "sessions.compact", "sessions.messages"])
        XCTAssertNil(compact?["summary_sha256"])
        XCTAssertEqual(chat.sessionCore.snapshot?.revision, 11)
    }

    @MainActor func testDenyingThePlanNeverStartsCodexAndPreservesChat() async throws {
        let wire = ContextSummaryWire()
        var reviewed = false
        let chat = try await store(wire) { _, action, detail, current in
            reviewed = true
            XCTAssertTrue(current())
            XCTAssertEqual(action, "Enviar para sintetizar")
            XCTAssertTrue(detail.contains("472"))
            XCTAssertTrue(detail.contains(ContextSummaryWire.source))
            XCTAssertFalse(detail.contains("Borrador sin enviar"))
            return false
        }
        chat.connected = true
        await requestSummary(chat)
        let methods = await wire.methods
        XCTAssertTrue(reviewed)
        XCTAssertFalse(methods.contains("sessions.summary_start"))
        XCTAssertTrue(methods.contains("sessions.summary_cancel"))
        XCTAssertNil(chat.sessionCore.summaryPlan)
        XCTAssertNil(chat.sessionCore.summaryResult)
        XCTAssertEqual(chat.draft, "Borrador sin enviar")
        XCTAssertEqual(chat.sessionCore.snapshot?.revision, 9)
    }

    @MainActor func testReviewIsSeparateFromApplyingAndOnlyOwnerDecisionsSurvive() async throws {
        let wire = ContextSummaryWire()
        var actions: [String] = []
        let chat = try await store(wire) { _, action, detail, current in
            actions.append(action)
            if action == "Aplicar al contexto" {
                XCTAssertTrue(detail.contains(ContextSummaryWire.modelText))
                XCTAssertTrue(detail.contains("Decisión local"))
                XCTAssertTrue(detail.contains("860"))
            }
            return current()
        }
        chat.connected = true
        await requestSummary(chat)
        let result = try XCTUnwrap(chat.sessionCore.summaryResult)
        XCTAssertEqual(actions, ["Enviar para sintetizar"])
        let before = await wire.compactParams
        XCTAssertNil(before)
        XCTAssertEqual(chat.draft, "Borrador sin enviar")
        XCTAssertEqual(chat.messages.map(\.text), ["Mensaje sintético"])
        XCTAssertTrue(chat.receipts.isEmpty)
        XCTAssertEqual(result.plan.decisions, ["Decisión local"])
        XCTAssertTrue(chat.canApplyContextSummary(result))
        _ = NSApplication.shared
        let view = NSHostingView(rootView: SessionSummaryReviewView(result: result, canApply: true,
            apply: { XCTFail("Renderizar no autoriza.") }, discard: { XCTFail("Renderizar no descarta.") })
            .frame(width: 260))
        XCTAssertGreaterThan(view.fittingSize.height, 100)
        await chat.applyContextSummary(result)
        await chat.applyContextSummary(result)
        XCTAssertEqual(actions, ["Enviar para sintetizar", "Aplicar al contexto"])
        let params = await wire.compactParams, methods = await wire.methods
        XCTAssertEqual(methods.filter { $0 == "sessions.compact" }.count, 1)
        XCTAssertEqual(params?["retained_decisions"], .array([.string("Decisión local")]))
        XCTAssertEqual(params?["summary_sha256"], .string(result.summaryDigest))
        XCTAssertEqual(params?["operation_id"], .string(result.plan.operationID))
        XCTAssertEqual(params?["preview_digest"], .string(result.preview.digest))
        XCTAssertNil(params?["summary"])
        XCTAssertEqual(chat.sessionCore.result?.id, result.plan.operationID)
        XCTAssertEqual(chat.draft, "Borrador sin enviar")
    }

    @MainActor func testDiscardKeepsOriginalReferenceAndUncertainReceiptAndBlocksLateApply() async throws {
        let wire = ContextSummaryWire()
        var actions: [String] = []
        let chat = try await store(wire) { _, action, detail, current in
            actions.append(action)
            XCTAssertFalse(detail.contains("SALIDA-SOLO-LOCAL"))
            return current()
        }
        chat.connected = true
        let original = ChatMessage(id: "1", role: "user", text: "Conservar contrato.txt, página 7", sequence: 9)
        let receipt = try ActionReceipt(.object([
            "operation_id": .string(String(repeating: "f", count: 32)), "tool_name": .string("workspace_write"),
            "succeeded": .bool(false), "verified": .bool(false), "effect_status": .string("unknown"),
            "output": .string("SALIDA-SOLO-LOCAL")
        ]))
        chat.messages = [original]
        chat.receipts = [receipt]
        let context = chat.sessionCore.snapshot
        await requestSummary(chat)
        let proposal = try XCTUnwrap(chat.sessionCore.summaryResult)
        let detail = proposal.reviewDetail(title: "Chat a")
        XCTAssertTrue(detail.contains("Referencias a recibos · 2"))
        XCTAssertTrue(detail.contains("Decisiones en total · 1"))
        XCTAssertTrue(detail.contains("Decisión local"))
        XCTAssertTrue(detail.contains("Propuesta de Codex sin verificar"))
        XCTAssertTrue(detail.contains(ContextSummaryWire.modelText))
        XCTAssertTrue(detail.contains(proposal.summaryDigest))
        XCTAssertFalse(detail.contains(receipt.output))
        XCTAssertEqual(chat.receipts, [receipt])
        XCTAssertTrue(chat.canApplyContextSummary(proposal))
        await chat.sessionCore.cancelSummary()
        XCTAssertNil(chat.sessionCore.summaryResult)
        XCTAssertFalse(chat.canApplyContextSummary(proposal))
        await chat.applyContextSummary(proposal)
        let methods = await wire.methods
        XCTAssertEqual(methods.filter { $0 == "sessions.summary_cancel" }.count, 1)
        XCTAssertFalse(methods.contains("sessions.compact"))
        XCTAssertEqual(actions, ["Enviar para sintetizar"])
        XCTAssertEqual(chat.sessionCore.snapshot, context)
        XCTAssertEqual(chat.messages, [original])
        XCTAssertEqual(chat.receipts, [receipt])
        XCTAssertEqual(chat.draft, "Borrador sin enviar")
    }

    @MainActor func testDiscardAndChatSwitchInvalidateReviewedResults() async throws {
        let wire = ContextSummaryWire()
        let chat = try await store(wire) { _, action, _, current in
            current() && action == "Enviar para sintetizar"
        }
        chat.connected = true
        await requestSummary(chat)
        let first = try XCTUnwrap(chat.sessionCore.summaryResult)
        await chat.applyContextSummary(first)
        await chat.sessionCore.cancelSummary()
        XCTAssertNil(chat.sessionCore.summaryResult)
        await requestSummary(chat)
        let second = try XCTUnwrap(chat.sessionCore.summaryResult)
        XCTAssertFalse(chat.canApplyContextSummary(first))
        XCTAssertTrue(chat.canApplyContextSummary(second))
        await chat.selectSession(chat.sessions[1].id)
        XCTAssertEqual(chat.selected?.title, "Chat b")
        XCTAssertNil(chat.sessionCore.summaryResult)
        XCTAssertFalse(chat.canApplyContextSummary(second))
        let compact = await wire.compactParams
        XCTAssertNil(compact)
    }

    @MainActor func testNewMessageDuringReviewInvalidatesConfirmation() async throws {
        let wire = ContextSummaryWire()
        var change: (() -> Void)?
        let chat = try await store(wire) { _, action, _, current in
            XCTAssertTrue(current())
            if action == "Aplicar al contexto" {
                change?()
                XCTAssertFalse(current())
            }
            return true
        }
        chat.connected = true
        await requestSummary(chat)
        let result = try XCTUnwrap(chat.sessionCore.summaryResult)
        change = { [weak chat] in
            chat?.messages.append(ChatMessage(id: "10", role: "user", text: "Otro turno", sequence: 10))
        }
        await chat.applyContextSummary(result)
        XCTAssertTrue(chat.contextNeedsRefresh)
        XCTAssertFalse(chat.canApplyContextSummary(result))
        let compact = await wire.compactParams
        XCTAssertNil(compact)
    }

    @MainActor func testChangingChatDuringGenerationAbandonsOnlyTheSummary() async throws {
        let wire = ContextSummaryWire(stayRunning: true)
        let chat = try await store(wire) { _, _, _, current in current() }
        chat.connected = true
        let work = Task { await self.requestSummary(chat) }
        defer { work.cancel() }
        let deadline = ContinuousClock.now.advanced(by: .seconds(2))
        while !chat.sessionCore.isSummarizing {
            guard ContinuousClock.now < deadline else { return XCTFail("No empezó la síntesis.") }
            await Task.yield()
        }
        XCTAssertTrue(chat.canNavigateSession)
        XCTAssertFalse(chat.canSend)
        await chat.selectSession(chat.sessions[1].id)
        XCTAssertEqual(chat.selected?.title, "Chat b")
        XCTAssertFalse(chat.sessionCore.isSummarizing)
        guard !chat.sessionCore.isSummarizing else { return }
        await work.value
        XCTAssertNil(chat.sessionCore.summaryResult)
        XCTAssertNil(chat.sessionCore.activeSummary)
        await chat.selectSession(ContextSummaryWire.scope.sessionID)
        XCTAssertEqual(chat.draft, "Borrador sin enviar")
        XCTAssertNil(chat.sessionCore.summaryResult)
        let compact = await wire.compactParams
        XCTAssertNil(compact)
    }

    @MainActor func testDisconnectedAccountCannotReuseAnApprovedProposal() async throws {
        let wire = ContextSummaryWire()
        let chat = try await store(wire) { _, action, _, current in
            XCTAssertEqual(action, "Enviar para sintetizar")
            return current()
        }
        chat.connected = true
        await requestSummary(chat)
        let result = try XCTUnwrap(chat.sessionCore.summaryResult)
        chat.connected = false
        chat.connected = true
        await chat.applyContextSummary(result)
        XCTAssertNil(chat.sessionCore.summaryResult)
        XCTAssertFalse(chat.canApplyContextSummary(result))
        let compact = await wire.compactParams
        XCTAssertNil(compact)
    }
}
