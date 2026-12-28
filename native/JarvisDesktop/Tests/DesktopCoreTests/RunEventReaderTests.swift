import Foundation
import XCTest
@testable import DesktopCore

final class RunEventReaderTests: XCTestCase {
    private let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: false)
    private let runID = String(repeating: "b", count: 32)
    private let other = String(repeating: "c", count: 32)

    private var receipt: RPCValue {
        .object(["run": .object(["run_id": .string(runID), "status": .string("completed"),
                                "outcome": .string("known"), "action_receipts": .array([])])])
    }

    private func event(_ sequence: Int, text: String = "Prueba") -> RPCValue {
        .object(["sequence": .number(Double(sequence)), "kind": .string("answer.delta"),
                 "payload": .object(["text": .string(text)])])
    }

    private func page(_ rows: [RPCValue], more: Bool = false, changes: [String: RPCValue] = [:]) -> RPCValue {
        var value = scope.params
        value["run_id"] = .string(runID)
        value["events"] = .array(rows)
        value["has_more"] = .bool(more)
        return .object(value.merging(changes) { _, new in new })
    }

    func testStartMustEchoOriginalRequestEvenForSettledDuplicate() throws {
        let settled = RPCValue.object(["run_id": .string(runID), "status": .string("completed")])
        XCTAssertEqual(try RunInputReply(started: settled, requestID: runID).runID, runID)
        XCTAssertThrowsError(try RunInputReply(started: settled, requestID: other)) { error in
            XCTAssertFalse(RunPresentation.startWasRejected(error))
        }
        XCTAssertThrowsError(try RunInputReply(started: .object(["run_id": .string(runID)]), requestID: runID))
    }

    @MainActor func testInconsistentOutcomeStopsBeforeReadingEvents() async throws {
        let cases: [(String, Set<String>)] = [
            ("queued", ["pending"]), ("running", ["pending"]), ("waiting_approval", ["pending"]),
            ("cancelling", ["pending"]), ("cleaning", ["pending"]), ("completed", ["known"]),
            ("failed", ["known", "unknown"]), ("cancelled", ["known", "unknown"]),
            ("interrupted", ["unknown"])
        ]
        for (status, allowed) in cases {
            for outcome in ["pending", "known", "unknown"] {
                let row = RPCValue.object(["run_id": .string(runID), "status": .string(status),
                    "outcome": .string(outcome), "action_receipts": .array([])])
                if allowed.contains(outcome) {
                    let parsed = try ConversationRun(row, expectedID: runID, expectedScope: scope)
                    XCTAssertEqual(parsed.outcome, outcome)
                    continue
                }
                var calls: [String] = []
                do {
                    _ = try await RunEventReader.poll(scope: scope, runID: runID, after: 0, request: { method, _ in
                        calls.append(method)
                        return .object(["run": row])
                    }, isCurrent: { true }) { _ in XCTFail("Se entregó un evento con recibo contradictorio") }
                    XCTFail("Se aceptó \(status) con resultado \(outcome)")
                } catch { XCTAssertEqual(error as? RPCFailure, .invalidResponse) }
                XCTAssertEqual(calls, ["runs.get"])
            }
        }
    }

    @MainActor func testReadReceiptThenDrainShortPagesAtOriginalCursor() async throws {
        var order: [String] = []
        var fragments: [String] = []
        let result = try await RunEventReader.poll(scope: scope, runID: runID, after: 7, request: { method, params in
            XCTAssertEqual(params["session_id"], .string(scope.sessionID))
            XCTAssertEqual(params["run_id"], .string(runID))
            order.append(method)
            if method == "runs.get" { return receipt }
            let after = try XCTUnwrap(params["after"]?.integer)
            if after == 7 { return page([event(8, text: "Uno")], more: true) }
            XCTAssertEqual(after, 8)
            return page([event(9, text: "Dos")])
        }, isCurrent: { true }) { event in
            fragments.append(try XCTUnwrap(event.delta))
        }
        XCTAssertFalse(result.active)
        XCTAssertEqual(order, ["runs.get", "events.poll", "events.poll"])
        XCTAssertEqual(fragments, ["Uno", "Dos"])
    }

    @MainActor func testRejectsWrongChatRunCursorAndMalformedSuffixBeforePresentingAnyRow() async {
        let damaged = RPCValue.object(["sequence": .number(2), "kind": .string("answer.delta"), "payload": .object([:])])
        let invalid = [
            page([event(1)], changes: ["session_id": .string(other)]),
            page([event(1)], changes: ["temporary": .bool(true)]),
            page([event(1)], changes: ["run_id": .string(other)]),
            page([event(1)], changes: ["has_more": .string("false")]),
            page([], more: true), page([event(1), event(1)]), page([event(1), event(3)]),
            page([event(2), event(1)]), page([event(1), damaged]),
            page((1...51).map { event($0) })
        ]
        for sample in invalid {
            do {
                _ = try await RunEventReader.poll(scope: scope, runID: runID, after: 0, request: { method, _ in
                    method == "runs.get" ? receipt : sample
                }, isCurrent: { true }) { _ in XCTFail("La página completa se debe rechazar") }
                XCTFail("Se aceptó una página inválida")
            } catch { XCTAssertEqual(error as? RPCFailure, .invalidResponse) }
        }
    }

    @MainActor func testSelectionChangeAfterPageRequestProducesNoActivityOrFurtherCalls() async {
        var current = true
        var calls = 0
        do {
            _ = try await RunEventReader.poll(scope: scope, runID: runID, after: 0, request: { method, _ in
                calls += 1
                if method == "runs.get" { return receipt }
                current = false
                return page([event(1)], more: true)
            }, isCurrent: { current }) { _ in XCTFail("No se puede publicar un evento en otro chat") }
            XCTFail("No se detectó el cambio de chat")
        } catch { XCTAssertTrue(error is CancellationError) }
        XCTAssertEqual(calls, 2)
    }
}
