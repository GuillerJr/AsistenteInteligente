import Foundation
import XCTest
@testable import DesktopCore

private enum DelegationFixture {
    static let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: false)
    static let childID = String(repeating: "b", count: 32)
    static let childRun = String(repeating: "c", count: 32)
    static let grandchildID = String(repeating: "1", count: 32)
    static let grandchildRun = String(repeating: "2", count: 32)
    static let grandchildApprovalID = String(repeating: "3", count: 32)
    static let grandchildDigest = String(repeating: "4", count: 64)
    static func grandchild(changes: [String: RPCValue] = [:]) -> RPCValue {
        var row: [String: RPCValue] = ["parent_run_id": .string(childRun),
            "session_id": .string(grandchildID), "run_id": .string(grandchildRun)]
        row.merge(changes) { _, new in new }
        return .object(row)
    }
    static func snapshot(id: String, completed: Bool = false, childChanges: [String: RPCValue] = [:], changes: [String: RPCValue] = [:]) -> RPCValue {
        var child: [String: RPCValue] = ["index": .number(0), "agent_id": .string("jarvis"), "agent_revision": .number(1),
            "session_id": .string(childID), "run_id": .string(childRun), "max_steps": .number(10),
            "status": .string(completed ? "completed" : "waiting_approval"),
            "phase": .string(completed ? "settled" : "waiting_approval"), "outcome": .string(completed ? "known" : "pending"),
            "answer": completed ? .string("Reporte sintético") : .null, "answer_source": completed ? .string("model") : .null,
            "answer_bytes": .number(completed ? Double("Reporte sintético".utf8.count) : 0),
            "answer_sha256": completed ? .string(ManagementValidation.digest("Reporte sintético")) : .null,
            "answer_truncated": .bool(false), "action_receipts": .array([]), "action_receipts_total": .number(0),
            "action_receipts_truncated": .bool(false), "unknown_effects": .bool(false), "settled": .bool(completed)]
        child.merge(childChanges) { _, new in new }
        var goal: [String: RPCValue] = ["goal_id": .string(id), "parent_run_id": .string(id),
            "parent_session_id": .string(scope.sessionID), "temporary": .bool(false), "objective": .string("Objetivo sintético"),
            "status": .string(completed ? "completed" : "running"), "max_steps": .number(20), "reserved_steps": .number(10),
            "timeout_seconds": .number(120), "children": .array([.object(child)]), "created_ns": .number(1), "error_code": .null,
            "parent_settled": .bool(completed), "parent_outcome": .string(completed ? "known" : "pending"),
            "settled": .bool(completed), "snapshot_truncated": .bool(false), "permits_replay": .bool(false)]
        goal.merge(changes) { _, new in new }; return .object(goal)
    }
    static var approval: RPCValue {
        .object(["approval_id": .string(String(repeating: "e", count: 32)), "session_id": .string(childID), "temporary": .bool(false),
            "run_id": .string(childRun), "tool_name": .string("workspace_write"),
            "arguments_json": .string("{\"path\":\"fixture.txt\",\"text\":\"SINTETICO\"}"),
            "digest": .string(String(repeating: "f", count: 64)), "expires_at": .number(Date().timeIntervalSince1970 + 60)])
    }
    static var grandchildApproval: RPCValue {
        var row = approval.object!
        row["approval_id"] = .string(grandchildApprovalID)
        row["digest"] = .string(grandchildDigest)
        row["session_id"] = .string(grandchildID)
        row["run_id"] = .string(grandchildRun)
        return .object(row)
    }
}

private actor DelegationReadGate {
    private var continuation: CheckedContinuation<Void, Never>?
    private var entered = false
    func hold() async { entered = true; await withCheckedContinuation { continuation = $0 } }
    func waitUntilHeld() async { while !entered { await Task.yield() } }
    func release() { continuation?.resume(); continuation = nil }
}

private actor DelegationWire {
    var id = String(repeating: "d", count: 32)
    var loseStart = false
    var allowed = false
    var background = false
    var hasGrandchild = false
    var mismatchedGrandchildApproval = false
    var gate: DelegationReadGate?
    private var calls: [(String, [String: RPCValue])] = []
    func setLostStart() { loseStart = true }
    func setGate(_ value: DelegationReadGate) { gate = value }
    func setBackground() { background = true }
    func setGrandchild(_ available: Bool, mismatched: Bool = false) {
        hasGrandchild = available
        mismatchedGrandchildApproval = mismatched
    }
    func count(_ method: String) -> Int { calls.filter { $0.0 == method }.count }
    func request(_ method: String, _ params: [String: RPCValue]) async throws -> RPCValue {
        calls.append((method, params))
        switch method {
        case "delegations.list":
            guard params["session_id"] == .string(DelegationFixture.scope.sessionID) else {
                return .object(["goals": .array([]), "has_more": .bool(false), "next_offset": .number(0)])
            }
            let changes: [String: RPCValue] = background ? ["background": .bool(true)] : [:]
            return .object(["goals": .array([DelegationFixture.snapshot(id: id, changes: changes)]), "has_more": .bool(false), "next_offset": .number(1)])
        case "delegations.get":
            var changes: [String: RPCValue] = background ? ["background": .bool(true)] : [:]
            if hasGrandchild { changes["approval_descendants"] = .array([DelegationFixture.grandchild()]) }
            let prior = DelegationFixture.snapshot(id: id, changes: changes)
            if let gate { self.gate = nil; await gate.hold() }
            return .object(["goal": prior])
        case "delegations.start":
            id = params["request_id"]!.string!
            if loseStart { throw RPCFailure.disconnected }
            return .object(["goal": DelegationFixture.snapshot(id: id)])
        case "delegations.lookup":
            XCTAssertEqual(params["request_id"], .string(id))
            return .object(["goal": DelegationFixture.snapshot(id: id), "permits_replay": .bool(false), "historical_ack_established": .bool(false)])
        case "approvals.list":
            if params["session_id"] == .string(DelegationFixture.grandchildID) {
                XCTAssertEqual(params["run_id"], .string(DelegationFixture.grandchildRun))
                let row = mismatchedGrandchildApproval ? DelegationFixture.approval : DelegationFixture.grandchildApproval
                return .object(["approvals": .array(allowed ? [] : [row])])
            }
            XCTAssertEqual(params["session_id"], .string(DelegationFixture.childID))
            XCTAssertEqual(params["run_id"], .string(DelegationFixture.childRun))
            return .object(["approvals": .array(allowed ? [] : [DelegationFixture.approval])])
        case "approvals.decide":
            if params["approval_id"] == .string(DelegationFixture.grandchildApprovalID) {
                XCTAssertEqual(params["session_id"], .string(DelegationFixture.grandchildID))
                XCTAssertEqual(params["digest"], .string(DelegationFixture.grandchildDigest))
                XCTAssertNil(params["remember"])
            } else {
                XCTAssertEqual(params["session_id"], .string(DelegationFixture.childID))
            }
            allowed = true; return .object(["accepted": .bool(true)])
        default: throw RPCFailure.invalidResponse
        }
    }
}

final class DelegationStoreTests: XCTestCase {
    func testSnapshotsBindParentsChildrenBudgetsAndResultProvenance() throws {
        let id = String(repeating: "d", count: 32)
        let goal = try DelegationSnapshot(DelegationFixture.snapshot(id: id), expectedScope: DelegationFixture.scope)
        XCTAssertFalse(goal.settled)
        XCTAssertFalse(goal.background)
        XCTAssertThrowsError(try DelegationSnapshot(DelegationFixture.snapshot(id: id,
            childChanges: ["session_id": .string(DelegationFixture.scope.sessionID)]), expectedScope: DelegationFixture.scope))
        XCTAssertThrowsError(try DelegationSnapshot(DelegationFixture.snapshot(id: id, completed: true,
            childChanges: ["answer_source": .string("independently_verified")]), expectedScope: DelegationFixture.scope))
        XCTAssertThrowsError(try DelegationSnapshot(DelegationFixture.snapshot(id: id, completed: true,
            childChanges: ["answer_sha256": .string(String(repeating: "0", count: 64))]), expectedScope: DelegationFixture.scope))
        XCTAssertThrowsError(try DelegationSnapshot(DelegationFixture.snapshot(id: id, changes: ["reserved_steps": .number(21)]), expectedScope: DelegationFixture.scope))
        let complete = try DelegationSnapshot(DelegationFixture.snapshot(id: id, completed: true), expectedScope: DelegationFixture.scope)
        XCTAssertTrue(complete.settled); XCTAssertTrue(complete.follows(goal)); XCTAssertFalse(goal.follows(complete))
        XCTAssertThrowsError(try DelegationSnapshot(DelegationFixture.snapshot(id: id,
            changes: ["background": .string("true")]), expectedScope: DelegationFixture.scope))
        let background = try DelegationSnapshot(DelegationFixture.snapshot(id: id,
            changes: ["background": .bool(true)]), expectedScope: DelegationFixture.scope)
        XCTAssertTrue(background.background); XCTAssertFalse(background.follows(goal))
    }

    func testDescendantApprovalRoutesRejectDuplicateOutsideAndSettledLineage() throws {
        let id = String(repeating: "d", count: 32), row = DelegationFixture.grandchild()
        let routes: [String: RPCValue] = ["approval_descendants": .array([row])]
        let snapshot = DelegationFixture.snapshot(id: id, changes: routes)
        let goal = try DelegationSnapshot(snapshot, expectedScope: DelegationFixture.scope)
        XCTAssertEqual(goal.approvalDescendants.map(\.runID), [DelegationFixture.grandchildRun])
        for rejected in [
            [row, row],
            [DelegationFixture.grandchild(changes: ["parent_run_id": .string(id)])],
            [DelegationFixture.grandchild(changes: ["session_id": .string(DelegationFixture.childID)])],
            [DelegationFixture.grandchild(changes: ["run_id": .string(DelegationFixture.scope.sessionID)])],
            [DelegationFixture.grandchild(changes: ["message": .string("dato no solicitado")])],
        ] {
            let malformed = DelegationFixture.snapshot(id: id, changes: ["approval_descendants": .array(rejected)])
            XCTAssertThrowsError(try DelegationSnapshot(malformed, expectedScope: DelegationFixture.scope))
        }
        let settled = DelegationFixture.snapshot(id: id, completed: true, changes: routes)
        XCTAssertThrowsError(try DelegationSnapshot(settled, expectedScope: DelegationFixture.scope))
        let temporary = SessionScope(sessionID: DelegationFixture.scope.sessionID, temporary: true)
        let temporarySnapshot = DelegationFixture.snapshot(id: id, changes: routes.merging(["temporary": .bool(true)]) { _, new in new })
        XCTAssertThrowsError(try DelegationSnapshot(temporarySnapshot, expectedScope: temporary))

        // A route cannot move between direct parents across a polling refresh.
        let otherParent = String(repeating: "5", count: 32)
        var other = try XCTUnwrap(snapshot["children"].array?.first?.object)
        other["index"] = .number(1)
        other["session_id"] = .string(String(repeating: "6", count: 32))
        other["run_id"] = .string(otherParent)
        var changed = try XCTUnwrap(snapshot.object)
        changed["reserved_steps"] = .number(20)
        changed["children"] = .array(try XCTUnwrap(snapshot["children"].array) + [.object(other)])
        let previous = try DelegationSnapshot(.object(changed), expectedScope: DelegationFixture.scope)
        changed["approval_descendants"] = .array([DelegationFixture.grandchild(changes: ["parent_run_id": .string(otherParent)])])
        let moved = try DelegationSnapshot(.object(changed), expectedScope: DelegationFixture.scope)
        XCTAssertFalse(moved.follows(previous))
    }

    @MainActor func testDescendantApprovalRoutesToExactLiveGrandchild() async throws {
        let id = String(repeating: "d", count: 32), wire = DelegationWire()
        let client = DelegationClient(request: { try await wire.request($0, $1) })
        await wire.setGrandchild(true)
        let scope = DelegationFixture.scope
        let goal = try await client.get(scope: scope, parentRunID: id, goalID: id)
        let approvals = try await client.approvals(goal)
        XCTAssertEqual(approvals.map(\.runID), [DelegationFixture.childRun, DelegationFixture.grandchildRun])
        let descendant = try XCTUnwrap(approvals.last)
        XCTAssertEqual(descendant.scope.sessionID, DelegationFixture.grandchildID)

        await wire.setGrandchild(true, mismatched: true)
        do {
            _ = try await client.approvals(goal)
            XCTFail("La solicitud de otra ejecución no se puede mostrar en el nieto.")
        } catch let error as RPCFailure { XCTAssertEqual(error, .invalidResponse) }
        await wire.setGrandchild(false)
        do {
            _ = try await client.decide(descendant, goal: goal, allow: true)
            XCTFail("El descendiente ya no está disponible para una decisión.")
        } catch let error as RPCFailure { XCTAssertEqual(error, .configuration) }
        let rejectedWrites = await wire.count("approvals.decide")
        XCTAssertEqual(rejectedWrites, 0)

        await wire.setGrandchild(true)
        let accepted = try await client.decide(descendant, goal: goal, allow: true)
        XCTAssertTrue(accepted)
        let writes = await wire.count("approvals.decide")
        XCTAssertEqual(writes, 1)
    }

    @MainActor func testBackgroundGoalAllowsChatSwitchAndRestoresItsOwnApprovalsOnReturn() async throws {
        let wire = DelegationWire(), store = DelegationStore()
        let other = SessionScope(sessionID: String(repeating: "f", count: 32), temporary: false)
        store.configure(DelegationClient(request: { try await wire.request($0, $1) }))
        store.setScope(DelegationFixture.scope)
        await wire.setBackground()
        await store.refresh()
        let goal = try XCTUnwrap(store.goal)
        XCTAssertTrue(goal.background)
        XCTAssertFalse(goal.settled)
        XCTAssertTrue(store.blocksInteraction)
        XCTAssertFalse(store.blocksConversationInput)
        XCTAssertEqual(store.approvals.first?.runID, DelegationFixture.childRun)

        let gate = DelegationReadGate(); await wire.setGate(gate)
        let reading = Task { await store.refresh() }; await gate.waitUntilHeld()
        store.setScope(other)
        await store.reloadCatalogue()
        await gate.release(); await reading.value
        XCTAssertEqual(store.scope, other)
        XCTAssertNil(store.goal)
        XCTAssertTrue(store.approvals.isEmpty)

        store.setScope(DelegationFixture.scope)
        await store.reloadCatalogue()
        XCTAssertEqual(store.goal?.id, goal.id)
        XCTAssertEqual(store.goal?.background, true)
        await store.refresh()
        XCTAssertEqual(store.approvals.first?.runID, DelegationFixture.childRun)
        await store.close()
    }

    @MainActor func testLostStartOnlyLooksUpTheOriginalGoalIdentity() async throws {
        let wire = DelegationWire(), store = DelegationStore()
        store.configure(DelegationClient(request: { try await wire.request($0, $1) }))
        store.setScope(DelegationFixture.scope); await wire.setLostStart()
        await store.start(objective: "Objetivo sintético", children: [DelegatedTaskSpec(agentID: "jarvis", agentRevision: 1,
            message: "Responde sin herramientas")], maxSteps: 20, timeout: 120)
        let id = try XCTUnwrap(store.pendingRequestID)
        XCTAssertTrue(store.responseUnconfirmed); XCTAssertTrue(store.blocksInteraction)
        await store.refresh()
        XCTAssertEqual(store.goal?.id, id); XCTAssertFalse(store.responseUnconfirmed)
        let writes = await wire.count("delegations.start"), reads = await wire.count("delegations.lookup")
        XCTAssertEqual(writes, 1); XCTAssertGreaterThanOrEqual(reads, 1)
        await store.close()
    }

    @MainActor func testOwnerClickDuringReadIsNotDroppedAndOldReadCannotRestoreTicket() async throws {
        let wire = DelegationWire(), store = DelegationStore()
        store.configure(DelegationClient(request: { try await wire.request($0, $1) }))
        store.setScope(DelegationFixture.scope); await store.refresh()
        store.setScope(SessionScope(sessionID: String(repeating: "f", count: 32), temporary: false))
        XCTAssertEqual(store.scope, DelegationFixture.scope)
        let operation = try XCTUnwrap(store.approvals.first)
        let gate = DelegationReadGate(); await wire.setGate(gate)
        let reading = Task { await store.refresh() }; await gate.waitUntilHeld()
        XCTAssertTrue(store.isRefreshing)
        await store.decide(operation, allow: true)
        XCTAssertTrue(store.approvals.isEmpty)
        await gate.release(); await reading.value
        XCTAssertTrue(store.approvals.isEmpty)
        let decisions = await wire.count("approvals.decide"); XCTAssertEqual(decisions, 1)
        await store.refresh(); XCTAssertTrue(store.approvals.isEmpty)
        await store.close()
    }
}
