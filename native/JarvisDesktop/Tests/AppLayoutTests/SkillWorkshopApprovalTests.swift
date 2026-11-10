import Foundation
import XCTest
@testable import DesktopCore
@testable import JarvisApp

private enum WorkshopFixture {
    static let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: false)
    static let requester = String(repeating: "b", count: 64)
    static let run = String(repeating: "c", count: 32)
    static let skill = "skill_" + String(repeating: "d", count: 32)
    static let hash = String(repeating: "e", count: 64)
    static let resourceHash = String(repeating: "f", count: 64)
    static let path = "recursos/guía.txt"
    static let manifest = "---\nname: Guía local\ndescription: Prueba\n---\nPasos para la prueba."
    static let selection: [String: RPCValue] = [
        "skill_id": .string(skill), "expected_name": .string("Guía local"),
        "expected_revision": .number(7), "expected_sha256": .string(hash),
    ]

    static func args(_ action: String, _ fields: [String: RPCValue] = [:]) -> [String: RPCValue] {
        fields.merging(["action": .string(action), "agent_id": .string("jarvis"),
                        "expected_agent_revision": .number(2)]) { _, base in base }
    }

    static func review(_ fields: [String: RPCValue]) -> SkillWorkshopReview? {
        SkillWorkshopReview(argumentsJSON: ManagementValidation.json(.object(fields)), source: scope)
    }

    static func operation(_ arguments: [String: RPCValue], client: String? = requester,
                          scope: SessionScope = WorkshopFixture.scope) -> RPCValue {
        let json = ManagementValidation.json(.object(arguments))
        return .object(["approval_id": .string(String(repeating: "1", count: 32)),
                        "session_id": .string(scope.sessionID), "temporary": .bool(scope.temporary),
                        "run_id": .string(run), "tool_name": .string(SkillWorkshopReview.toolName),
                        "arguments_json": .string(json), "digest": .string(ManagementValidation.digest(json)),
                        "requester_client_id": client.map(RPCValue.string) ?? .null,
                        "expires_at": .number(Date().addingTimeInterval(90).timeIntervalSince1970)])
    }

    static func descriptor(revision: Int = 7, archived: RPCValue? = nil,
                           enabled: Bool = false) -> RPCValue {
        var value: [String: RPCValue] = [
            "skill_id": .string(skill), "agent_id": .string("jarvis"), "name": .string("Guía local"),
            "description": .string("Prueba"), "revision": .number(Double(revision)), "sha256": .string(hash),
            "enabled": .bool(enabled), "source_path": .string("jarvis://skills/" + skill),
            "resources": .array([.string(path)]), "source_verified": .bool(false),
        ]
        value["archived"] = archived
        return .object(value)
    }
}

private actor WorkshopWire {
    let card: RPCValue
    private(set) var decisions: [[String: RPCValue]] = []

    init(_ card: RPCValue) { self.card = card }

    func request(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        switch method {
        case "approvals.list": return .object(["approvals": .array(decisions.isEmpty ? [card] : [])])
        case "approvals.decide":
            decisions.append(params)
            return .object(["accepted": .bool(true)])
        default: throw RPCFailure.invalidResponse
        }
    }
}

final class SkillWorkshopApprovalTests: XCTestCase {
    func testWorkshopLifecycleDisclosesReviewTargetAndRetainedVersions() throws {
        let created = try XCTUnwrap(WorkshopFixture.review(WorkshopFixture.args("create",
            ["text": .string(WorkshopFixture.manifest)])))
        XCTAssertEqual(created.text, WorkshopFixture.manifest)
        XCTAssertEqual(created.agentID, "jarvis")
        XCTAssertEqual(created.agentRevision, 2)
        XCTAssertNil(created.target)
        XCTAssertTrue(created.effect.contains("deshabilitada"))

        let archive = try XCTUnwrap(WorkshopFixture.review(WorkshopFixture.args("archive", WorkshopFixture.selection)))
        let restore = try XCTUnwrap(WorkshopFixture.review(WorkshopFixture.args("restore", WorkshopFixture.selection)))
        XCTAssertEqual(archive.target?.id, WorkshopFixture.skill)
        XCTAssertEqual(archive.target?.hash, WorkshopFixture.hash)
        XCTAssertEqual(archive.target?.revision, 7)
        XCTAssertEqual(archive.target, restore.target)
        XCTAssertTrue(archive.effect.contains("historial"))
        XCTAssertTrue(restore.effect.contains("deshabilitada"))
        XCTAssertNil(archive.text)
        XCTAssertNil(restore.text)
    }

    func testWorkshopQueriesAndResourceChangesHaveExactBoundedShapes() throws {
        let listing = try XCTUnwrap(WorkshopFixture.review(WorkshopFixture.args("list",
            ["query": .string("local"), "offset": .number(32), "limit": .number(16)])))
        XCTAssertEqual(listing.query, "local")
        XCTAssertEqual(listing.offset, 32)
        XCTAssertEqual(listing.limit, 16)
        XCTAssertNil(WorkshopFixture.review(WorkshopFixture.args("list", ["limit": .number(17)])))
        XCTAssertNil(WorkshopFixture.review(WorkshopFixture.args("list")
            .merging(["agent_id": .string("jarvis\n")]) { _, changed in changed }))

        let view = WorkshopFixture.selection.merging(["path": .string(WorkshopFixture.path)]) { _, changed in changed }
        let read = try XCTUnwrap(WorkshopFixture.review(WorkshopFixture.args("view", view)))
        XCTAssertEqual(read.resourcePath, WorkshopFixture.path)
        XCTAssertTrue(read.effect.contains("leer el texto del recurso indicado"))
        XCTAssertNil(WorkshopFixture.review(WorkshopFixture.args("view", view.merging(["text": .string("extra")]) { _, changed in changed })))

        let text = "Texto 1\nTexto\u{202e} 2"
        var write = view.merging(["text": .string(text), "expected_resource_sha256": .null]) { _, changed in changed }
        let missing = try XCTUnwrap(WorkshopFixture.review(WorkshopFixture.args("write_file", write)))
        XCTAssertNil(missing.resourceHash)
        XCTAssertEqual(missing.text, text)
        XCTAssertEqual(missing.displayText, #"Texto 1"# + "\n" + #"Texto\u{202e} 2"#)
        write["expected_resource_sha256"] = .string(WorkshopFixture.resourceHash)
        XCTAssertEqual(WorkshopFixture.review(WorkshopFixture.args("write_file", write))?.resourceHash,
                       WorkshopFixture.resourceHash)
        write["text"] = .string("")
        XCTAssertEqual(WorkshopFixture.review(WorkshopFixture.args("write_file", write))?.text, "")
        write.removeValue(forKey: "text")
        XCTAssertEqual(WorkshopFixture.review(WorkshopFixture.args("remove_file", write))?.resourceHash,
                       WorkshopFixture.resourceHash)
        write["expected_resource_sha256"] = .null
        XCTAssertNil(WorkshopFixture.review(WorkshopFixture.args("remove_file", write)))
    }

    func testWorkshopRejectsUnsafePathsAndOversizedContent() {
        for path in ["/absoluta", "../guía.txt", "docs/.env", "docs/CREDENTIALS.JSON", "SKILL.md",
                     "docs//guía.txt", "docs\\guía.txt", "docs\r\nguía.txt"] {
            let fields = WorkshopFixture.selection.merging(["path": .string(path)]) { _, changed in changed }
            XCTAssertNil(WorkshopFixture.review(WorkshopFixture.args("view", fields)), path)
        }
        let oversized = String(repeating: "é", count: 4001)
        XCTAssertNil(WorkshopFixture.review(WorkshopFixture.args("create", ["text": .string(oversized)])))
        XCTAssertNil(WorkshopFixture.review(WorkshopFixture.args("create", ["text": .string("")])))
    }

    @MainActor func testWorkshopRequiresSignedDurableOneUseApprovalIncludingLegacyEdits() async throws {
        var legacy = WorkshopFixture.selection.filter { $0.key != "expected_name" }
        legacy["text"] = .string(WorkshopFixture.manifest)
        let (store, wire, review) = try await fixture(WorkshopFixture.operation(legacy))
        XCTAssertEqual(review.skillWorkshopReview?.action, .editManifest)
        XCTAssertTrue(store.mayApprove(review))
        XCTAssertTrue(store.requiresFreshApproval(review))
        await store.decide(review, allow: true, remember: "always")
        let remembered = await wire.decisions
        XCTAssertTrue(remembered.isEmpty)
        await store.decide(review, allow: true)
        let decisions = await wire.decisions
        XCTAssertEqual(decisions, [review.decision(allow: true)])

        let invalid = [WorkshopFixture.operation(legacy, client: nil),
                       WorkshopFixture.operation(WorkshopFixture.args("archive"))]
        for card in invalid {
            let (access, transport, operation) = try await fixture(card)
            XCTAssertFalse(access.mayApprove(operation))
            await access.decide(operation, allow: true)
            let calls = await transport.decisions
            XCTAssertTrue(calls.isEmpty)
        }
        let temporary = SessionScope(sessionID: WorkshopFixture.scope.sessionID, temporary: true)
        let operation = try ApprovalOperation(WorkshopFixture.operation(legacy, scope: temporary),
                                              expectedScope: temporary, expectedRunID: WorkshopFixture.run)
        XCTAssertNil(operation.skillWorkshopReview)
    }

    func testArchiveWireStateSupportsLegacyDescriptorsAndRejectsEnabledArchivedSkills() async throws {
        let legacy = try SkillDescriptor(WorkshopFixture.descriptor())
        XCTAssertFalse(legacy.archived)
        XCTAssertThrowsError(try SkillDescriptor(WorkshopFixture.descriptor(archived: .bool(true), enabled: true)))
        XCTAssertThrowsError(try SkillDescriptor(WorkshopFixture.descriptor(archived: .null)))

        let client = ManagementClient(request: { method, params in
            guard params == legacy.revisionParams else { throw RPCFailure.invalidResponse }
            return .object(["skill": WorkshopFixture.descriptor(revision: 8,
                archived: .bool(method == "skills.archive"))])
        })
        let result = try await client.mutate("skills.archive", params: legacy.revisionParams)
        XCTAssertTrue(try SkillDescriptor(result["skill"]).archived)
        let restored = try await client.mutate("skills.restore", params: legacy.revisionParams)
        let row = try SkillDescriptor(restored["skill"])
        XCTAssertFalse(row.archived)
        XCTAssertFalse(row.enabled)

        let wrongState = ManagementClient(request: { _, _ in
            .object(["skill": WorkshopFixture.descriptor(revision: 8, archived: .bool(false))])
        })
        do {
            _ = try await wrongState.mutate("skills.archive", params: legacy.revisionParams)
            XCTFail("Se aceptó una respuesta que no archivó la habilidad.")
        } catch {
            XCTAssertEqual(error as? RPCFailure, .invalidResponse)
        }
    }

    @MainActor private func fixture(_ card: RPCValue) async throws -> (AccessStore, WorkshopWire, ApprovalOperation) {
        let wire = WorkshopWire(card)
        let store = AccessStore(request: { try await wire.request($0, $1) })
        store.setContext(WorkshopFixture.scope)
        store.refreshCapabilities(.object(["tools": .bool(true)]))
        try await store.refreshApprovals(runID: WorkshopFixture.run)
        return (store, wire, try XCTUnwrap(store.approvals.first))
    }
}
