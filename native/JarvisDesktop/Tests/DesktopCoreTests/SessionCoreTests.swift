import Foundation
import XCTest
@testable import DesktopCore

private enum SessionCoreFixture {
    static let parent = String(repeating: "a", count: 32)
    static let child = String(repeating: "b", count: 32)
    static let scope = SessionScope(sessionID: parent, temporary: false)
    static let source = String(repeating: "a", count: 64)
    static let summary = "El acuerdo de prueba\npermanece sin verificar.\u{202e}"
    static func checkpoint(_ changes: [String: RPCValue] = [:]) -> RPCValue {
        var value: [String: RPCValue] = ["checkpoint_id": .string(String(repeating: "c", count: 32)),
            "source_revision": .number(2), "source_digest": .string(String(repeating: "d", count: 64)),
            "through_sequence": .number(2), "kept_message_count": .number(2), "omitted_message_count": .number(0),
            "byte_length": .number(384), "decisions_count": .number(1), "receipts_count": .number(1)]
        value.merge(changes) { _, new in new }; return .object(value)
    }
    static func context(compacted: Bool) -> RPCValue {
        .object(["revision": .number(compacted ? 4 : 2), "message_count": .number(compacted ? 4 : 2),
                 "checkpoint": compacted ? checkpoint() : .null])
    }
    static func session(id: String = parent, parentID: String? = nil) -> RPCValue {
        .object(["session_id": .string(id), "temporary": .bool(false), "title": .string("Conversación sintética"),
                 "agent_id": .string("jarvis"), "archived": .bool(false),
                 "parent_session_id": parentID.map(RPCValue.string) ?? .null])
    }
    static func lineage(_ changes: [String: RPCValue] = [:]) -> RPCValue {
        var value: [String: RPCValue] = ["kind": .string("rewind"), "source_session_id": .string(parent),
            "source_revision": .number(2), "until_sequence": .number(1),
            "source_digest": .string(String(repeating: "d", count: 64)), "effects_reverted": .bool(false),
            "permissions_inherited": .bool(false), "provider_thread_inherited": .bool(false)]
        value.merge(changes) { _, new in new }; return .object(value)
    }
}

private actor SessionCoreWire {
    private var calls: [(String, [String: RPCValue])] = []
    private var compacted = false
    private var previewChanges: [String: RPCValue] = [:]
    private var planChanges: [String: RPCValue] = [:]
    private var statusChanges: [String: RPCValue] = [:]
    private var loseStartACK = false
    var loseACK = false
    var includeOperation = true
    var lastID: String?
    func setLoseACK(_ value: Bool) { loseACK = value }
    func setIncludeOperation(_ value: Bool) { includeOperation = value }
    func changePreview(_ fields: [String: RPCValue]) { previewChanges = fields }
    func changePlan(_ fields: [String: RPCValue]) { planChanges = fields }
    func changeStatus(_ fields: [String: RPCValue]) { statusChanges = fields }
    func loseStartResponse() { loseStartACK = true }
    func advanceRevision() { compacted = true }
    func count(_ method: String) -> Int { calls.filter { $0.0 == method }.count }
    func params(_ method: String) -> [String: RPCValue]? { calls.last(where: { $0.0 == method })?.1 }
    private func preview(_ params: [String: RPCValue]) -> RPCValue {
        var response = params
        response.removeValue(forKey: "retained_decisions")
        response["kept_message_count"] = .number(2)
        response["omitted_message_count"] = .number(0)
        response["byte_length"] = .number(384)
        response["decisions_count"] = .number(1)
        response["receipts_count"] = .number(1)
        response["source_digest"] = .string(String(repeating: "d", count: 64))
        response["preview_digest"] = .string(String(repeating: "e", count: 64))
        response.merge(previewChanges) { _, new in new }
        return .object(response)
    }
    func request(_ method: String, _ params: [String: RPCValue]) async throws -> RPCValue {
        calls.append((method, params))
        XCTAssertEqual(params["session_id"], .string(SessionCoreFixture.parent))
        switch method {
        case "sessions.operations": return .object(["operations": .array([]), "has_more": .bool(false), "next_offset": .null])
        case "sessions.context": return .object(["context": SessionCoreFixture.context(compacted: compacted)])
        case "sessions.compact_preview": return preview(params)
        case "sessions.summary_plan":
            var response = params
            response.removeValue(forKey: "retained_decisions")
            response["source_count"] = .number(1)
            response["omitted_count"] = .number(0)
            response["source_bytes"] = .number(152)
            response["source_sha256"] = .string(SessionCoreFixture.source)
            response.merge(planChanges) { _, new in new }
            return .object(response)
        case "sessions.summary_start", "sessions.summary_cancel", "sessions.summary_status":
            var response = SessionCoreFixture.scope.params
            response["operation_id"] = params["operation_id"]
            if method == "sessions.summary_start" {
                if loseStartACK { throw RPCFailure.disconnected }
                response["status"] = .string("running")
            } else if method == "sessions.summary_cancel" {
                response["status"] = .string("cancelled")
            } else {
                response["status"] = statusChanges["status"] ?? .string("ready")
                if response["status"] == .string("ready") {
                    response["preview"] = preview(self.params("sessions.summary_plan") ?? [:])
                    response["summary"] = .string(SessionCoreFixture.summary)
                    response["summary_sha256"] = .string(ManagementValidation.digest(SessionCoreFixture.summary))
                    response["source_sha256"] = .string(SessionCoreFixture.source)
                }
                response.merge(statusChanges) { _, new in new }
            }
            return .object(response)
        case "sessions.compact":
            XCTAssertEqual(params["expected_revision"], .number(2))
            lastID = params["operation_id"]?.string; compacted = true
            if loseACK { throw RPCFailure.disconnected }
            return .object(["context": SessionCoreFixture.context(compacted: true), "session": SessionCoreFixture.session()])
        case "sessions.operation":
            XCTAssertEqual(params["operation_id"]?.string, lastID)
            if !includeOperation { return .object(["operation": .null]) }
            return .object(["operation": .object(["operation_id": .string(lastID!), "operation_kind": .string("compact"),
                "recorded": .bool(true), "historical_ack_established": .bool(false), "permits_replay": .bool(false),
                "result": .object(["context": SessionCoreFixture.context(compacted: true), "session": SessionCoreFixture.session()])])])
        case "sessions.rewind":
            return .object(["session": SessionCoreFixture.session(id: SessionCoreFixture.child, parentID: SessionCoreFixture.parent), "lineage": SessionCoreFixture.lineage()])
        default: throw RPCFailure.invalidResponse
        }
    }
}

final class SessionCoreTests: XCTestCase {
    func testContextCapsuleAndBranchRejectInvalidCountsAndInheritedAuthority() throws {
        XCTAssertEqual(try SessionContextSnapshot(SessionCoreFixture.context(compacted: true)).revision, 4)
        let changes: [[String: RPCValue]] = [
            ["byte_length": .number(16001)], ["source_digest": .string("not-a-digest")],
            ["decisions_count": .number(17)], ["kept_message_count": .number(3)],
            ["through_sequence": .number(0)], ["receipts_count": .number(-1)]
        ]
        for change in changes { XCTAssertThrowsError(try SessionContextCheckpoint(SessionCoreFixture.checkpoint(change))) }
        for key in ["effects_reverted", "permissions_inherited", "provider_thread_inherited"] {
            XCTAssertThrowsError(try SessionBranchSnapshot(
                session: SessionCoreFixture.session(id: SessionCoreFixture.child, parentID: SessionCoreFixture.parent),
                lineage: SessionCoreFixture.lineage([key: .bool(true)]), source: SessionCoreFixture.scope))
        }
        XCTAssertThrowsError(try SessionBranchSnapshot(session: SessionCoreFixture.session(),
            lineage: SessionCoreFixture.lineage(), source: SessionCoreFixture.scope))
    }

    @MainActor func testNativeClientBindsRevisionScopeAndOperationIdentity() async throws {
        let wire = SessionCoreWire(), client = SessionCoreClient(request: { try await wire.request($0, $1) })
        let original = try await client.context(SessionCoreFixture.scope)
        let operation = String(repeating: "e", count: 32)
        let compacted = try await client.compact(SessionCoreFixture.scope, revision: original.revision,
            operationID: operation, decisions: ["Conservar decisión sintética"])
        XCTAssertEqual(compacted.id, operation); XCTAssertFalse(compacted.isHistoricalObservation)
        let params = await wire.params("sessions.compact")
        XCTAssertEqual(params?["retained_decisions"], .array([.string("Conservar decisión sintética")]))
        let branch = try await client.rewind(SessionCoreFixture.scope, revision: 2, until: 1,
            operationID: String(repeating: "f", count: 32), title: "Rama propia")
        XCTAssertEqual(branch.branch?.parentID, SessionCoreFixture.parent)
        XCTAssertEqual(branch.branch?.scope.sessionID, SessionCoreFixture.child)
        do {
            _ = try await client.rewind(SessionCoreFixture.scope, revision: 2, until: 3,
                operationID: operation, title: "Rama inválida")
            XCTFail("Un punto fuera de revisión no se debe enviar.")
        } catch {}
        let count = await wire.count("sessions.rewind"); XCTAssertEqual(count, 1)
    }

    @MainActor func testCompactPreviewIsReadOnlyAndCommitsExactlyTheReviewedRequestOnce() async throws {
        let wire = SessionCoreWire(), store = SessionCoreStore()
        store.configure(SessionCoreClient(request: { try await wire.request($0, $1) }))
        store.setScope(SessionCoreFixture.scope)
        await store.refresh()
        let decisions = ["Conservar condiciones de prueba"]
        let before = store.snapshot
        let candidate = await store.previewCompact(decisions: decisions, budget: 8192, keepRecent: 2)
        let preview = try XCTUnwrap(candidate)
        XCTAssertEqual(preview.scope, SessionCoreFixture.scope)
        XCTAssertEqual(preview.revision, 2)
        XCTAssertEqual(preview.budget, 8192)
        XCTAssertEqual(preview.keepRecent, 2)
        XCTAssertEqual(preview.decisions, decisions)
        XCTAssertEqual(preview.keptMessages, 2)
        XCTAssertEqual(preview.omittedMessages, 0)
        XCTAssertEqual(preview.byteLength, 384)
        let display = preview.reviewDetail(title: "QA\n\u{202e}texto")
        XCTAssertTrue(display.contains("384 de 8192 bytes"))
        XCTAssertTrue(display.contains("QA\\u{a}\\u{202e}texto"))
        XCTAssertTrue(display.contains(decisions[0]))
        XCTAssertEqual(preview.decisionCount, 1)
        XCTAssertEqual(preview.receipts, 1)
        XCTAssertEqual(preview.sourceDigest, String(repeating: "d", count: 64))
        XCTAssertEqual(preview.digest, String(repeating: "e", count: 64))
        XCTAssertEqual(store.snapshot, before)
        XCTAssertNil(store.result)
        XCTAssertFalse(store.blocksInteraction)
        let writesBefore = await wire.count("sessions.compact")
        XCTAssertEqual(writesBefore, 0)
        var expected = SessionCoreFixture.scope.params
        expected["operation_id"] = .string(preview.operationID)
        expected["expected_revision"] = .number(2)
        expected["retained_decisions"] = .array(decisions.map(RPCValue.string))
        expected["budget_bytes"] = .number(8192)
        expected["keep_recent"] = .number(2)
        let request = await wire.params("sessions.compact_preview")
        XCTAssertEqual(request, expected)
        await store.compact(decisions: decisions, preview: preview)
        expected["preview_digest"] = .string(preview.digest)
        let applied = await wire.params("sessions.compact")
        XCTAssertEqual(applied, expected)
        XCTAssertEqual(store.result?.id, preview.operationID)
        XCTAssertEqual(store.snapshot?.checkpoint?.sourceDigest, preview.sourceDigest)
        await store.compact(decisions: decisions, preview: preview)
        let writes = await wire.count("sessions.compact")
        XCTAssertEqual(writes, 1)
    }

    @MainActor func testCompactCannotUseChangedDecisionsSupersededPreviewOrChangedRevision() async throws {
        let wire = SessionCoreWire(), store = SessionCoreStore()
        store.configure(SessionCoreClient(request: { try await wire.request($0, $1) }))
        store.setScope(SessionCoreFixture.scope)
        await store.refresh()
        let decisions = ["Conservar el contrato"]
        let initial = await store.previewCompact(decisions: decisions)
        let first = try XCTUnwrap(initial)
        let replacement = await store.previewCompact(decisions: decisions)
        let second = try XCTUnwrap(replacement)
        XCTAssertNotEqual(first.operationID, second.operationID)
        await store.compact(decisions: decisions, preview: first)
        let staleWrites = await wire.count("sessions.compact")
        XCTAssertEqual(staleWrites, 0)
        await store.refresh()
        let edited = await store.previewCompact(decisions: decisions)
        let reviewed = try XCTUnwrap(edited)
        await store.compact(decisions: ["Decisión modificada"], preview: reviewed)
        let editedWrites = await wire.count("sessions.compact")
        XCTAssertEqual(editedWrites, 0)
        await store.refresh()
        let next = await store.previewCompact(decisions: decisions)
        let previousRevision = try XCTUnwrap(next)
        await wire.advanceRevision()
        await store.refresh()
        XCTAssertEqual(store.snapshot?.revision, 4)
        await store.compact(decisions: decisions, preview: previousRevision)
        let finalWrites = await wire.count("sessions.compact")
        XCTAssertEqual(finalWrites, 0)
        XCTAssertFalse(store.responseUnconfirmed)
    }

    @MainActor func testCompactPreviewExpiresWhenLeavingAndReturningToSameChat() async throws {
        let wire = SessionCoreWire(), store = SessionCoreStore()
        store.configure(SessionCoreClient(request: { try await wire.request($0, $1) }))
        store.setScope(SessionCoreFixture.scope)
        await store.refresh()
        let decisions = ["Decisión local"]
        let candidate = await store.previewCompact(decisions: decisions)
        let preview = try XCTUnwrap(candidate)
        store.setScope(SessionScope(sessionID: SessionCoreFixture.child, temporary: false))
        store.setScope(SessionCoreFixture.scope)
        await store.refresh()
        XCTAssertEqual(store.snapshot?.revision, preview.revision)
        await store.compact(decisions: decisions, preview: preview)
        let fresh = await store.previewCompact(decisions: decisions)
        let cancelled = try XCTUnwrap(fresh)
        store.discardPreview()
        await store.compact(decisions: decisions, preview: cancelled)
        let writes = await wire.count("sessions.compact")
        XCTAssertEqual(writes, 0)
    }

    @MainActor func testCompactPreviewRejectsMismatchedScopeInputsCountsAndDigests() async throws {
        let wire = SessionCoreWire(), client = SessionCoreClient(request: { try await wire.request($0, $1) })
        let changes: [[String: RPCValue]] = [
            ["session_id": .string(SessionCoreFixture.child)], ["temporary": .bool(true)],
            ["expected_revision": .number(3)], ["operation_id": .string(SessionCoreFixture.child)],
            ["budget_bytes": .number(9000)], ["keep_recent": .number(3)],
            ["kept_message_count": .number(-1)], ["omitted_message_count": .number(1)],
            ["decisions_count": .number(17)], ["receipts_count": .number(-1)],
            ["byte_length": .number(8193)], ["source_digest": .string("incorrecto")],
            ["preview_digest": .string("incorrecto")], ["history": .array([])]
        ]
        for change in changes {
            await wire.changePreview(change)
            do {
                _ = try await client.previewCompact(SessionCoreFixture.scope, revision: 2,
                    operationID: String(repeating: "f", count: 32), budget: 8192,
                    keepRecent: 2, decisions: ["Decisión local"])
                XCTFail("Se aceptó una vista previa inválida en \(change.keys)")
            } catch {
                XCTAssertEqual(error as? RPCFailure, .invalidResponse)
            }
        }
        let writes = await wire.count("sessions.compact")
        XCTAssertEqual(writes, 0)
    }

    @MainActor func testPreviewCannotAuthorizeAnotherBudgetOrVerifyAnotherCheckpoint() async throws {
        let wire = SessionCoreWire(), client = SessionCoreClient(request: { try await wire.request($0, $1) })
        let id = String(repeating: "f", count: 32)
        let decisions = ["Revisión única"]
        await wire.changePreview(["source_digest": .string(String(repeating: "a", count: 64))])
        let preview = try await client.previewCompact(SessionCoreFixture.scope, revision: 2,
            operationID: id, decisions: decisions)
        do {
            _ = try await client.compact(SessionCoreFixture.scope, revision: 2,
                operationID: id, budget: 8192, decisions: decisions, preview: preview)
            XCTFail("El presupuesto cambió después de la revisión.")
        } catch {
            XCTAssertEqual(error as? RPCFailure, .configuration)
        }
        let writes = await wire.count("sessions.compact")
        XCTAssertEqual(writes, 0)
        do {
            _ = try await client.compact(SessionCoreFixture.scope, revision: 2,
                operationID: id, decisions: decisions, preview: preview)
            XCTFail("El recibo tiene una huella de origen distinta.")
        } catch {
            XCTAssertEqual(error as? RPCFailure, .invalidResponse)
        }
        let finalWrites = await wire.count("sessions.compact")
        XCTAssertEqual(finalWrites, 1)
    }

    @MainActor func testLostResponseKeepsIdentityAndOnlyInspectsWithoutReplay() async throws {
        let wire = SessionCoreWire(), store = SessionCoreStore()
        store.configure(SessionCoreClient(request: { try await wire.request($0, $1) }))
        store.setScope(SessionCoreFixture.scope); await store.refresh(); await wire.setLoseACK(true)
        await store.compact(decisions: [])
        XCTAssertTrue(store.responseUnconfirmed); XCTAssertTrue(store.blocksInteraction)
        let identity = try XCTUnwrap(store.pendingOperationID)
        store.setScope(SessionScope(sessionID: SessionCoreFixture.child, temporary: false))
        XCTAssertEqual(store.scope, SessionCoreFixture.scope)
        await store.refresh()
        XCTAssertFalse(store.responseUnconfirmed); XCTAssertEqual(store.result?.id, identity)
        XCTAssertEqual(store.result?.isHistoricalObservation, true)
        let writes = await wire.count("sessions.compact"), reads = await wire.count("sessions.operation")
        XCTAssertEqual(writes, 1); XCTAssertEqual(reads, 1)
    }

    @MainActor func testMissingRecordDoesNotConvertUncertaintyIntoSuccess() async {
        let wire = SessionCoreWire(), store = SessionCoreStore()
        store.configure(SessionCoreClient(request: { try await wire.request($0, $1) }))
        store.setScope(SessionCoreFixture.scope); await store.refresh()
        await wire.setLoseACK(true); await wire.setIncludeOperation(false)
        await store.compact(decisions: []); await store.refresh()
        XCTAssertTrue(store.responseUnconfirmed); XCTAssertNil(store.result)
        store.retainUnconfirmed()
        XCTAssertFalse(store.responseUnconfirmed); XCTAssertNil(store.snapshot)
        let writes = await wire.count("sessions.compact"); XCTAssertEqual(writes, 1)
    }

    func testSystemPresentationCannotPromoteModelTextToReceipt() throws {
        let value: RPCValue = .object(["kind": .string("jarvis.session.compaction.v1"), "checkpoint": SessionCoreFixture.checkpoint()])
        let text = "JARVIS_SESSION_CONTEXT_V1\n" + String(decoding: try JSONEncoder().encode(value), as: UTF8.self)
        XCTAssertNotNil(SessionContextPresentation.systemRecord(text, role: "system"))
        XCTAssertNil(SessionContextPresentation.systemRecord(text, role: "assistant"))
        XCTAssertNil(SessionContextPresentation.systemRecord(text, role: "user"))
        XCTAssertNil(SessionContextPresentation.systemRecord("JARVIS_SESSION_CONTEXT_V1\n{}", role: "system"))
    }
}

extension SessionCoreTests {
    @MainActor private func summaryStore(_ wire: SessionCoreWire, summaryTimeout: Duration = .seconds(65),
                                        reviewTimeout: Duration = .seconds(300)) async -> SessionCoreStore {
        let store = SessionCoreStore(summaryTimeout: summaryTimeout, reviewTimeout: reviewTimeout)
        store.configure(SessionCoreClient(request: { try await wire.request($0, $1) }))
        store.setScope(SessionCoreFixture.scope)
        await store.refresh()
        return store
    }

    @MainActor func testSummaryRequiresSeparateSendAndCommitBoundToReviewedBytes() async throws {
        let wire = SessionCoreWire()
        let store = await summaryStore(wire)
        let before = store.snapshot
        let decisions = ["Conservar la decisión"]
        let draft = await store.planSummary(decisions: decisions, budget: 8192, keepRecent: 2)
        let plan = try XCTUnwrap(draft)
        XCTAssertEqual(store.summaryPlan, plan)
        XCTAssertEqual(plan.sourceBytes, 152)
        XCTAssertEqual(plan.sourceDigest, SessionCoreFixture.source)
        let detail = plan.reviewDetail(title: "QA\n\u{202e}texto")
        XCTAssertTrue(detail.contains("QA\\u{a}\\u{202e}texto"))
        XCTAssertTrue(detail.contains("152 bytes"))
        XCTAssertTrue(detail.contains(plan.sourceDigest))
        XCTAssertTrue(detail.contains("Codex con ChatGPT"))
        let startsBefore = await wire.count("sessions.summary_start")
        XCTAssertEqual(startsBefore, 0)
        let prepared = await wire.params("sessions.summary_plan")
        var expected = try XCTUnwrap(prepared)
        XCTAssertEqual(expected["retained_decisions"], .array(decisions.map(RPCValue.string)))
        XCTAssertEqual(expected["expected_revision"], .number(2))
        XCTAssertEqual(expected["keep_recent"], .number(2))
        XCTAssertEqual(expected["budget_bytes"], .number(8192))
        let proposal = await store.startSummary(plan)
        let result = try XCTUnwrap(proposal)
        XCTAssertEqual(result.plan, plan)
        XCTAssertEqual(store.summaryResult, result)
        XCTAssertNil(store.summaryPlan)
        XCTAssertFalse(store.blocksInteraction)
        XCTAssertEqual(store.snapshot, before)
        XCTAssertTrue(result.visibleSummary.contains("\n"))
        XCTAssertTrue(result.visibleSummary.contains("\\u{202e}"))
        XCTAssertTrue(result.reviewDetail(title: "Prueba").contains(result.visibleSummary))
        XCTAssertEqual(result.summaryDigest, ManagementValidation.digest(SessionCoreFixture.summary))
        let start = await wire.params("sessions.summary_start")
        XCTAssertEqual(start, expected.merging(["source_sha256": .string(plan.sourceDigest)]) { _, new in new })
        let status = await wire.params("sessions.summary_status")
        XCTAssertEqual(status, plan.statusParams)
        let duplicate = await store.startSummary(plan)
        XCTAssertNil(duplicate)
        await store.compact(decisions: decisions, preview: result.preview)
        await store.compact(decisions: ["Cambió la decisión"], summary: result)
        let writesBefore = await wire.count("sessions.compact")
        XCTAssertEqual(writesBefore, 0)
        await store.compact(decisions: decisions, summary: result)
        expected["preview_digest"] = .string(result.preview.digest)
        expected["summary_sha256"] = .string(result.summaryDigest)
        let applied = await wire.params("sessions.compact")
        XCTAssertEqual(applied, expected)
        XCTAssertNil(store.summaryResult)
        XCTAssertEqual(store.result?.id, plan.operationID)
        await store.compact(decisions: decisions, summary: result)
        let starts = await wire.count("sessions.summary_start")
        let writes = await wire.count("sessions.compact")
        let cancels = await wire.count("sessions.summary_cancel")
        XCTAssertEqual(starts, 1)
        XCTAssertEqual(writes, 1)
        XCTAssertEqual(cancels, 0)
    }

    @MainActor func testSummaryLostAcknowledgementsOnlyReadStatusAndReceipt() async throws {
        let wire = SessionCoreWire()
        let store = await summaryStore(wire)
        await wire.loseStartResponse()
        await wire.setLoseACK(true)
        let draft = await store.planSummary(decisions: [])
        let plan = try XCTUnwrap(draft)
        let proposal = await store.startSummary(plan)
        let result = try XCTUnwrap(proposal)
        await store.compact(decisions: [], summary: result)
        XCTAssertTrue(store.responseUnconfirmed)
        XCTAssertNil(store.summaryResult)
        XCTAssertEqual(store.pendingOperationID, plan.operationID)
        await store.refresh()
        XCTAssertFalse(store.responseUnconfirmed)
        XCTAssertEqual(store.result?.isHistoricalObservation, true)
        await store.compact(decisions: [], summary: result)
        for method in ["sessions.summary_start", "sessions.summary_status", "sessions.compact", "sessions.operation"] {
            let count = await wire.count(method)
            XCTAssertEqual(count, 1, method)
        }
    }

    @MainActor func testSummaryCancellationAndScopeChangeStopPollingWithoutCompact() async throws {
        for changeScope in [false, true] {
            let wire = SessionCoreWire()
            let store = await summaryStore(wire)
            await wire.changeStatus(["status": .string("running")])
            let draft = await store.planSummary(decisions: [])
            let plan = try XCTUnwrap(draft)
            let pending = Task { await store.startSummary(plan) }
            for _ in 0..<100 {
                if await wire.count("sessions.summary_status") > 0 { break }
                try await Task.sleep(for: .milliseconds(10))
            }
            XCTAssertTrue(store.isSummarizing)
            XCTAssertTrue(store.blocksInteraction)
            XCTAssertEqual(store.activeSummary, plan)
            if changeScope {
                store.setScope(SessionScope(sessionID: SessionCoreFixture.child, temporary: true))
                XCTAssertEqual(store.scope?.sessionID, SessionCoreFixture.child)
                store.setScope(SessionCoreFixture.scope)
                await store.refresh()
            } else {
                await store.cancelSummary()
            }
            let late = await pending.value
            XCTAssertNil(late)
            XCTAssertNil(store.summaryResult)
            XCTAssertNil(store.activeSummary)
            XCTAssertFalse(store.isSummarizing)
            XCTAssertFalse(store.blocksInteraction)
            for _ in 0..<100 {
                if await wire.count("sessions.summary_cancel") > 0 { break }
                try await Task.sleep(for: .milliseconds(10))
            }
            let cancellation = await wire.params("sessions.summary_cancel")
            XCTAssertEqual(cancellation, plan.statusParams)
            let writes = await wire.count("sessions.compact")
            XCTAssertEqual(writes, 0)
        }
    }

    @MainActor func testSummaryDiscardBeforeAndAfterSendAndReviewExpiryInvalidateApproval() async throws {
        for expire in [false, true] {
            let wire = SessionCoreWire()
            let store = await summaryStore(wire, reviewTimeout: expire ? .zero : .seconds(300))
            let first = await store.planSummary(decisions: [])
            let discarded = try XCTUnwrap(first)
            await store.cancelSummary()
            let superseded = await store.startSummary(discarded)
            XCTAssertNil(superseded)
            let earlyCancels = await wire.count("sessions.summary_cancel")
            XCTAssertEqual(earlyCancels, 1)
            let starts = await wire.count("sessions.summary_start")
            XCTAssertEqual(starts, 0)
            let draft = await store.planSummary(decisions: [])
            let plan = try XCTUnwrap(draft)
            let proposal = await store.startSummary(plan)
            let result = try XCTUnwrap(proposal)
            if !expire { await store.cancelSummary() }
            await store.compact(decisions: [], summary: result)
            for _ in 0..<100 {
                if await wire.count("sessions.summary_cancel") == 2 { break }
                try await Task.sleep(for: .milliseconds(10))
            }
            XCTAssertNil(store.summaryResult)
            let cancel = await wire.params("sessions.summary_cancel")
            XCTAssertEqual(cancel, plan.statusParams)
            let writes = await wire.count("sessions.compact")
            XCTAssertEqual(writes, 0)
        }
    }

    @MainActor func testExpiredSummaryPlanCannotSendEvenWhenTimerHasNotRun() async throws {
        let wire = SessionCoreWire()
        let store = SessionCoreStore(summaryTimeout: .seconds(65), reviewTimeout: .seconds(300), planTimeout: .zero)
        store.configure(SessionCoreClient(request: { try await wire.request($0, $1) }))
        store.setScope(SessionCoreFixture.scope)
        await store.refresh()
        let draft = await store.planSummary(decisions: [])
        let plan = try XCTUnwrap(draft)
        let result = await store.startSummary(plan)
        XCTAssertNil(result)
        XCTAssertNil(store.summaryPlan)
        XCTAssertNotNil(store.errorMessage)
        let starts = await wire.count("sessions.summary_start")
        XCTAssertEqual(starts, 0)
    }

    @MainActor func testSummaryGenerationTimeoutAndTerminalStatesNeverApplyOrExposeErrors() async throws {
        for status in ["failed", "cancelled", "expired", "running"] {
            let wire = SessionCoreWire()
            let store = await summaryStore(wire, summaryTimeout: status == "running" ? .milliseconds(100) : .seconds(65))
            var fields: [String: RPCValue] = ["status": .string(status)]
            if status == "failed" { fields["error"] = .string("private_service_code") }
            await wire.changeStatus(fields)
            let draft = await store.planSummary(decisions: [])
            let plan = try XCTUnwrap(draft)
            let result = await store.startSummary(plan)
            XCTAssertNil(result)
            XCTAssertNil(store.summaryResult)
            XCTAssertFalse(store.blocksInteraction)
            XCTAssertNotNil(store.errorMessage)
            XCTAssertFalse(store.errorMessage?.contains("private_service_code") == true)
            let writes = await wire.count("sessions.compact")
            XCTAssertEqual(writes, 0)
        }
    }

    @MainActor func testSummaryParserRejectsCrossChatChangedSelectionOrUnverifiedResult() async throws {
        let wire = SessionCoreWire()
        let client = SessionCoreClient(request: { try await wire.request($0, $1) })
        let id = String(repeating: "d", count: 32)
        let mismatches: [[String: RPCValue]] = [
            ["session_id": .string(SessionCoreFixture.child)], ["temporary": .bool(true)],
            ["operation_id": .string(SessionCoreFixture.child)], ["source_sha256": .string("abc")],
            ["text": .string("contenido inesperado")]
        ]
        let invalidPlans: [[String: RPCValue]] = [
            ["source_bytes": .number(24001)], ["source_count": .number(0)], ["omitted_count": .number(-1)],
            ["source_count": .number(81)], ["expected_revision": .number(3)], ["keep_recent": .number(10)]
        ]
        for change in mismatches + invalidPlans {
            await wire.changePlan(change)
            do {
                _ = try await client.planSummary(SessionCoreFixture.scope, revision: 100, operationID: id)
                XCTFail("Se aceptó una selección inválida.")
            } catch { XCTAssertEqual(error as? RPCFailure, .invalidResponse) }
        }
        await wire.changePlan([:])
        let plan = try await client.planSummary(SessionCoreFixture.scope, revision: 2, operationID: id)
        let oversized = String(repeating: "á", count: 1537)
        let invalidResults: [[String: RPCValue]] = [
            ["status": .string("unknown")], ["source_sha256": .string(String(repeating: "b", count: 64))],
            ["summary_sha256": .string(SessionCoreFixture.source)], ["summary": .string("Otro texto")],
            ["summary": .string(oversized), "summary_sha256": .string(ManagementValidation.digest(oversized))],
            ["preview": .null], ["status": .string("failed"), "error": .string("error con texto")]
        ]
        for change in mismatches + invalidResults {
            await wire.changeStatus(change)
            do {
                _ = try await client.summaryStatus(plan)
                XCTFail("Se aceptó una síntesis inválida.")
            } catch { XCTAssertEqual(error as? RPCFailure, .invalidResponse) }
        }
        await wire.changeStatus([:])
        await wire.changePreview(["operation_id": .string(SessionCoreFixture.child)])
        do {
            _ = try await client.summaryStatus(plan)
            XCTFail("Se aceptó una vista previa de otra operación.")
        } catch { XCTAssertEqual(error as? RPCFailure, .invalidResponse) }
    }
}
