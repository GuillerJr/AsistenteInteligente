import AppKit
import Foundation
import SwiftUI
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
                           enabled: Bool = false, hash: String = WorkshopFixture.hash) -> RPCValue {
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

private actor SkillActivationWire {
    private let hash = ManagementValidation.digest(WorkshopFixture.manifest)
    private var enabled = false
    private(set) var requests: [String] = []
    private(set) var activations: [[String: RPCValue]] = []

    func request(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        requests.append(method)
        switch method {
        case "skills.get":
            return .object(["skill": descriptor, "text": .string(WorkshopFixture.manifest)])
        case "skills.enable":
            activations.append(params)
            enabled = true
            return .object(["skill": descriptor])
        case "agents.list":
            return .object(["agents": .array([.object(["agent_id": .string("jarvis"),
                "name": .string("Jarvis"), "instructions": .string(""), "revision": .number(1)])])])
        case "schedules.list":
            return .object(["schedules": .array([]), "configuration_hash": .string(hash),
                "runner_running": .bool(false), "workspace_id": .string(hash)])
        case "skills.list":
            return .object(["skills": .array([descriptor])])
        default:
            throw RPCFailure.invalidResponse
        }
    }

    private var descriptor: RPCValue {
        WorkshopFixture.descriptor(revision: enabled ? 8 : 7, archived: .bool(false), enabled: enabled, hash: hash)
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

    func testVersionHistoryAndHistoricalReadsBindTheCurrentRevisionSeparately() throws {
        let versions = WorkshopFixture.args("versions", WorkshopFixture.selection)
        let history = try XCTUnwrap(WorkshopFixture.review(versions))
        XCTAssertEqual(history.action, .versions)
        XCTAssertEqual(history.target?.revision, 7)
        XCTAssertNil(history.version)
        XCTAssertTrue(history.effect.contains("solo los metadatos"))
        XCTAssertEqual(history.action.buttonTitle, "Autorizar consulta")
        for key in ["path", "version", "limit", "expected_resource_sha256", "enabled"] {
            var invalid = versions
            invalid[key] = .null
            XCTAssertNil(WorkshopFixture.review(invalid), key)
        }
        var view = WorkshopFixture.args("view", WorkshopFixture.selection)
        view["version"] = .number(1)
        let manifest = try XCTUnwrap(WorkshopFixture.review(view))
        XCTAssertEqual(manifest.version, 1)
        XCTAssertEqual(manifest.target, history.target)
        XCTAssertTrue(manifest.effect.contains("manifiesto de la revisión histórica 1"))
        view["path"] = .string(WorkshopFixture.path)
        view["version"] = .number(6)
        let resource = try XCTUnwrap(WorkshopFixture.review(view))
        XCTAssertEqual(resource.resourcePath, WorkshopFixture.path)
        XCTAssertEqual(resource.version, 6)
        XCTAssertTrue(resource.effect.contains("recurso de la revisión histórica 6"))
        for review in [manifest, resource, history] {
            XCTAssertTrue(review.effect.contains("no modifica, restaura ni habilita"))
            XCTAssertNil(review.patch)
        }
        let invalidVersions: [RPCValue] = [.null, .bool(true), .string("1"), .number(0), .number(-1),
                                           .number(1.5), .number(7), .number(8), .number(9_007_199_254_740_992)]
        for invalid in invalidVersions {
            view["version"] = invalid
            XCTAssertNil(WorkshopFixture.review(view))
        }
        view["expected_revision"] = .number(9_007_199_254_740_991)
        view["version"] = .number(9_007_199_254_740_990)
        XCTAssertEqual(WorkshopFixture.review(view)?.version, 9_007_199_254_740_990)
        view["expected_resource_sha256"] = .string(WorkshopFixture.resourceHash)
        XCTAssertNil(WorkshopFixture.review(view))
    }

    func testLiteralPatchShowsWhitespaceDeletionAndUnicodeWithoutNormalization() throws {
        var args = WorkshopFixture.args("patch", WorkshopFixture.selection)
        args["old_text"] = .string(" \t\r\n")
        args["new_text"] = .string("")
        let manifest = try XCTUnwrap(WorkshopFixture.review(args))
        let deletion = try XCTUnwrap(manifest.patch)
        XCTAssertEqual(manifest.action, .patch)
        XCTAssertTrue(manifest.effect.contains("SKILL.md"))
        XCTAssertTrue(manifest.effect.contains("una sola coincidencia literal"))
        XCTAssertTrue(manifest.effect.contains("conservará la versión anterior"))
        XCTAssertTrue(manifest.effect.contains("no habilita una habilidad desactivada"))
        XCTAssertTrue(manifest.effect.contains("seguirá activa con los cambios desde el próximo turno"))
        XCTAssertNil(manifest.resourceHash)
        XCTAssertNil(manifest.resourcePath)
        XCTAssertEqual(deletion.displayOldText, #"␠\t\r\n"# + "\n")
        XCTAssertEqual(deletion.newText, "")
        args["old_text"] = .string("é")
        args["new_text"] = .string("e\u{301}")
        args["path"] = .string(WorkshopFixture.path)
        args["expected_resource_sha256"] = .string(WorkshopFixture.resourceHash)
        let resource = try XCTUnwrap(WorkshopFixture.review(args))
        let patch = try XCTUnwrap(resource.patch)
        XCTAssertEqual(resource.resourcePath, WorkshopFixture.path)
        XCTAssertEqual(resource.resourceHash, WorkshopFixture.resourceHash)
        XCTAssertTrue(resource.effect.contains("recurso de texto"))
        XCTAssertEqual(patch.displayOldText, "é")
        XCTAssertEqual(patch.displayNewText, #"e\u{301}"#)
        args["old_text"] = .string(patch.newText)
        args["new_text"] = .string(patch.oldText)
        XCTAssertNotEqual(WorkshopFixture.review(args)?.patch, patch)
        args["old_text"] = .string("\\n␠\u{202e}")
        args["new_text"] = .string(" ")
        XCTAssertEqual(WorkshopFixture.review(args)?.patch?.displayOldText, #"\\n\u{2420}\u{202e}"#)
        XCTAssertEqual(WorkshopFixture.review(args)?.patch?.displayNewText, "␠")
    }

    func testPatchRequiresExactFieldsTextBoundsAndAnExistingNonbinaryResource() {
        var args = WorkshopFixture.args("patch", WorkshopFixture.selection)
        let boundary = String(repeating: "é", count: 2000)
        args["old_text"] = .string(boundary)
        args["new_text"] = .string(String(repeating: "a", count: 4000))
        XCTAssertNotNil(WorkshopFixture.review(args))
        for key in ["old_text", "new_text", "expected_name", "expected_sha256", "expected_revision",
                    "agent_id", "expected_agent_revision", "skill_id"] {
            var missing = args
            missing.removeValue(forKey: key)
            XCTAssertNil(WorkshopFixture.review(missing), key)
        }
        let invalid: [(String, RPCValue)] = [
            ("old_text", .string("")), ("new_text", .string(boundary)), ("old_text", .null),
            ("new_text", .bool(true)), ("old_text", .string(boundary + "a")),
            ("new_text", .string(boundary + "a")), ("old_text", .string("a\0")), ("new_text", .string("\0")),
            ("path", .string(WorkshopFixture.path)), ("expected_resource_sha256", .string(WorkshopFixture.resourceHash)),
            ("version", .number(1)), ("enabled", .bool(true)), ("text", .string("extra"))
        ]
        for (key, value) in invalid {
            var altered = args
            altered[key] = value
            XCTAssertNil(WorkshopFixture.review(altered), key)
        }
        args["path"] = .string(WorkshopFixture.path)
        for hash in [RPCValue.null, .string(""), .string("incorrecta"), .string(String(repeating: "A", count: 64))] {
            args["expected_resource_sha256"] = hash
            XCTAssertNil(WorkshopFixture.review(args))
        }
        args["expected_resource_sha256"] = .string(WorkshopFixture.resourceHash)
        for path in ["recurso.BIN", "assets/image.png", "a.OGG", "SKILL.md", ".env", "../x.txt"] {
            args["path"] = .string(path)
            XCTAssertNil(WorkshopFixture.review(args), path)
        }
    }

    @MainActor func testVersionsHistoryAndPatchEachRequireSignedOneTimeConsent() async throws {
        let history = WorkshopFixture.args("versions", WorkshopFixture.selection)
        var view = WorkshopFixture.args("view", WorkshopFixture.selection)
        view["version"] = .number(6)
        var patch = WorkshopFixture.args("patch", WorkshopFixture.selection)
        patch["old_text"] = .string("contenido anterior")
        patch["new_text"] = .string("contenido nuevo")
        for args in [history, view, patch] {
            let (store, wire, card) = try await fixture(WorkshopFixture.operation(args))
            XCTAssertTrue(store.mayApprove(card))
            XCTAssertTrue(store.requiresFreshApproval(card))
            await store.decide(card, allow: true, remember: "session")
            let remembered = await wire.decisions
            XCTAssertTrue(remembered.isEmpty)
            await store.decide(card, allow: true)
            let decisions = await wire.decisions
            XCTAssertEqual(decisions, [card.decision(allow: true)])
            let decision = try XCTUnwrap(decisions.first)
            XCTAssertFalse(ManagementValidation.json(.object(decision)).contains("contenido nuevo"))
            let (unsigned, _, operation) = try await fixture(WorkshopFixture.operation(args, client: nil))
            XCTAssertFalse(unsigned.mayApprove(operation))
            let temporary = SessionScope(sessionID: WorkshopFixture.scope.sessionID, temporary: true)
            XCTAssertNil(SkillWorkshopReview(argumentsJSON: ManagementValidation.json(.object(args)), source: temporary))
        }
        patch["path"] = .string(WorkshopFixture.path)
        let (invalid, transport, invalidCard) = try await fixture(WorkshopFixture.operation(patch))
        XCTAssertFalse(invalid.mayApprove(invalidCard))
        await invalid.decide(invalidCard, allow: true)
        let skipped = await transport.decisions
        XCTAssertTrue(skipped.isEmpty)
        await invalid.decide(invalidCard, allow: false)
        let denied = await transport.decisions
        XCTAssertEqual(denied, [invalidCard.decision(allow: false)])
    }

    @MainActor func testAddingResourceShowsTheManifestChangeAndRequiresFreshApproval() async throws {
        _ = NSApplication.shared
        var text = WorkshopFixture.args("add_file", WorkshopFixture.selection)
        text["path"] = .string("references/guías/nueva.txt")
        text["text"] = .string("Texto de prueba\u{202e}")
        var binary = WorkshopFixture.args("add_binary", WorkshopFixture.selection)
        let bytes = Data([0, 255, 13, 10])
        binary["path"] = .string("assets/ejemplo.bin")
        binary["content_base64"] = .string(bytes.base64EncodedString())
        for args in [text, binary] {
            let (store, wire, card) = try await fixture(WorkshopFixture.operation(args))
            let review = try XCTUnwrap(card.skillWorkshopReview)
            XCTAssertTrue(review.action.addsResource)
            XCTAssertTrue(review.effect.contains("SKILL.md"))
            XCTAssertTrue(review.effect.contains("sin ejecutarlo"))
            XCTAssertTrue(review.effect.contains("deshabilitada"))
            XCTAssertTrue(review.effect.contains("por separado"))
            XCTAssertEqual(review.target?.hash, WorkshopFixture.hash)
            XCTAssertEqual(review.displayPath, args["path"]?.string)
            XCTAssertNil(review.resourceHash)
            if args == text {
                XCTAssertEqual(review.action, .addFile)
                XCTAssertEqual(review.displayText, #"Texto de prueba\u{202e}"#)
                XCTAssertNil(review.binary)
            } else {
                XCTAssertEqual(review.action, .addBinary)
                XCTAssertNil(review.text)
                XCTAssertEqual(review.binary?.bytes, bytes.count)
                XCTAssertEqual(review.binary?.hash, MacDeviceFile.digest(bytes))
            }
            let panel = NSHostingView(rootView: SkillWorkshopApprovalDetails(review: review).frame(width: 260))
            XCTAssertEqual(panel.fittingSize.width, 260, accuracy: 1)
            XCTAssertGreaterThan(panel.fittingSize.height, 100)
            XCTAssertTrue(store.mayApprove(card))
            XCTAssertTrue(store.requiresFreshApproval(card))
            await store.decide(card, allow: true, remember: "always")
            let remembered = await wire.decisions
            XCTAssertTrue(remembered.isEmpty)
            await store.decide(card, allow: true)
            let decisions = await wire.decisions
            XCTAssertEqual(decisions, [card.decision(allow: true)])
            let (unsigned, _, missing) = try await fixture(WorkshopFixture.operation(args, client: nil))
            XCTAssertFalse(unsigned.mayApprove(missing))
        }
    }

    func testNewResourceRequiresASafeNestedSupportPathAndBoundedData() throws {
        var text = WorkshopFixture.args("add_file", WorkshopFixture.selection)
        text["text"] = .string("")
        for root in ["assets", "examples", "references", "scripts", "templates"] {
            text["path"] = .string(root + "/archivo de prueba.txt")
            XCTAssertEqual(WorkshopFixture.review(text)?.text, "")
        }
        for path in ["sin-carpeta.txt", "assets", "Assets/a", "assets//a", "assets/.carpeta/a",
                     "assets/../a", "assets/Skill.MD", "references/auth.json", "otros/a",
                     "scripts/ salir", "references/a /b", "templates/a\u{00a0}", "templates/a\u{202e}b",
                     "templates/a\u{1f}b", "assets/a\u{2028}b", "assets/a\u{2029}b", "assets/a.bin",
                     "assets/" + String(repeating: "a/", count: 15) + "b"] {
            text["path"] = .string(path)
            XCTAssertNil(WorkshopFixture.review(text), path)
        }
        text["path"] = .string("examples/nuevo.md")
        text["text"] = .string(String(repeating: "á", count: 4000))
        XCTAssertNotNil(WorkshopFixture.review(text))
        text["text"] = .string(String(repeating: "á", count: 4001))
        XCTAssertNil(WorkshopFixture.review(text))
    }

    func testResourceAdditionCannotOverwriteOrEnableAndChecksTheBinaryDigest() {
        var text = WorkshopFixture.args("add_file", WorkshopFixture.selection)
        text["path"] = .string("templates/nota.md")
        text["text"] = .string("texto")
        var binary = WorkshopFixture.args("add_binary", WorkshopFixture.selection)
        binary["path"] = .string("assets/icono.png")
        binary["content_base64"] = .string("YWJj")
        binary["content_sha256"] = .string(ManagementValidation.digest("abc"))
        for args in [text, binary] {
            XCTAssertNotNil(WorkshopFixture.review(args))
            for hash in [RPCValue.null, .string(WorkshopFixture.resourceHash)] {
                var edit = args
                edit["expected_resource_sha256"] = hash
                XCTAssertNil(WorkshopFixture.review(edit))
            }
            var invalid = args
            invalid["enabled"] = .bool(true)
            XCTAssertNil(WorkshopFixture.review(invalid))
            XCTAssertNil(WorkshopFixture.review(args.filter { $0.key != "expected_name" }))
            XCTAssertNil(WorkshopFixture.review(args.filter { $0.key != "path" }))
        }
        binary["content_sha256"] = .string(WorkshopFixture.hash)
        XCTAssertNil(WorkshopFixture.review(binary))
        binary.removeValue(forKey: "content_sha256")
        binary["path"] = .string("scripts/iniciar.sh")
        XCTAssertNil(WorkshopFixture.review(binary))
    }

    @MainActor func testBinaryReviewBindsOpaqueBytesAndRequiresASeparateDecision() async throws {
        let raw = Data([0, 255, 32, 10])
        let encoded = raw.base64EncodedString()
        let fields = WorkshopFixture.selection.merging([
            "path": RPCValue.string("recursos/muestra.bin"),
            "expected_resource_sha256": .string(WorkshopFixture.resourceHash),
            "content_base64": .string(encoded)
        ]) { _, updated in updated }
        let args = WorkshopFixture.args("write_binary", fields)
        let review = try XCTUnwrap(WorkshopFixture.review(args))
        XCTAssertEqual(review.action, .writeBinary)
        XCTAssertEqual(review.resourceHash, WorkshopFixture.resourceHash)
        XCTAssertEqual(review.binary?.bytes, raw.count)
        XCTAssertEqual(review.binary?.contentBase64, encoded)
        XCTAssertEqual(review.binary?.hash, MacDeviceFile.digest(raw))
        XCTAssertTrue(review.effect.contains("sin abrirlos ni ejecutarlos"))
        XCTAssertTrue(review.effect.contains("deshabilitará"))
        XCTAssertNil(review.displayText)
        let (store, wire, operation) = try await fixture(WorkshopFixture.operation(args))
        XCTAssertTrue(store.mayApprove(operation))
        XCTAssertTrue(store.requiresFreshApproval(operation))
        await store.decide(operation, allow: true, remember: "session")
        let remembered = await wire.decisions
        XCTAssertTrue(remembered.isEmpty)
        await store.decide(operation, allow: true)
        let decisions = await wire.decisions
        XCTAssertEqual(decisions, [operation.decision(allow: true)])
        let sent = try XCTUnwrap(decisions.first)
        XCTAssertFalse(ManagementValidation.json(.object(sent)).contains(encoded))
    }

    func testBinaryReviewRejectsUnboundMalformedOrOversizedInput() throws {
        let payload = Data(repeating: 0, count: 8192)
        let fields = WorkshopFixture.selection.merging([
            "path": RPCValue.string("assets/imagen.PNG"), "expected_resource_sha256": .null,
            "content_base64": .string(payload.base64EncodedString()),
            "content_sha256": .string(MacDeviceFile.digest(payload))
        ]) { _, updated in updated }
        let args = WorkshopFixture.args("write_binary", fields)
        let newFile = try XCTUnwrap(WorkshopFixture.review(args))
        XCTAssertEqual(newFile.binary?.bytes, 8192)
        XCTAssertNil(newFile.resourceHash)
        var textVersion = fields
        textVersion.removeValue(forKey: "content_base64")
        textVersion.removeValue(forKey: "content_sha256")
        textVersion["text"] = .string("no sobrescribir como texto")
        XCTAssertNil(WorkshopFixture.review(WorkshopFixture.args("write_file", textVersion)))
        let changes: [(String, RPCValue)] = [
            ("path", .string("scripts/iniciar.sh")), ("path", .string("../muestra.bin")),
            ("path", .string("assets/bin")), ("expected_resource_sha256", .string("incorrecta")),
            ("text", .string("texto")), ("enabled", .bool(true)), ("content_sha256", .null),
            ("content_sha256", .string(WorkshopFixture.hash))
        ]
        for (field, value) in changes {
            var invalid = args
            invalid[field] = value
            XCTAssertNil(WorkshopFixture.review(invalid), field)
        }
        for invalidValue in ["", "YR==", "YQ==\n", "123", "!!!!",
                             Data(repeating: 0, count: 8193).base64EncodedString()] {
            var invalid = args
            invalid.removeValue(forKey: "content_sha256")
            invalid["content_base64"] = .string(invalidValue)
            XCTAssertNil(WorkshopFixture.review(invalid))
        }
    }

    func testDeclaredBinaryIsNeverPresentedAsTextEvenWhenUTF8IsValid() throws {
        let path = "assets/muestra.bin"
        var result: [String: RPCValue] = [
            "path": .string(path), "bytes": .number(3), "sha256": .string(ManagementValidation.digest("abc")),
            "content_base64": .string("YWJj"), "binary": .bool(true)
        ]
        let binary = try ExtensionResource(.object(result), expectedPath: path)
        XCTAssertEqual(binary.data, Data("abc".utf8))
        XCTAssertNil(binary.text)
        result.removeValue(forKey: "binary")
        XCTAssertEqual(try ExtensionResource(.object(result), expectedPath: path).text, "abc")
        result["binary"] = .string("sí")
        XCTAssertThrowsError(try ExtensionResource(.object(result), expectedPath: path))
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

    @MainActor func testEnablingRestoredSkillRequiresNewOwnerReviewBeforeSendingExactRevision() async throws {
        let hash = ManagementValidation.digest(WorkshopFixture.manifest)
        let restored = try SkillDescriptor(WorkshopFixture.descriptor(archived: .bool(false), hash: hash))
        let wire = SkillActivationWire()
        var allow = false
        var reviewedDetails: [String] = []
        let store = ManagementStore(confirmReview: { title, action, detail, current in
            XCTAssertEqual(title, "Habilitar skill")
            XCTAssertEqual(action, "Confirmar cambio")
            XCTAssertTrue(current())
            reviewedDetails.append(detail)
            return allow
        })
        store.configure(ManagementClient(request: { try await wire.request($0, $1) }), runtimeIsActive: { true })
        store.skills = [restored]

        await store.enableSkill(restored)
        let cancelledRequests = await wire.requests
        XCTAssertEqual(cancelledRequests, ["skills.get"])
        XCTAssertEqual(reviewedDetails.count, 1)
        XCTAssertEqual(store.skills, [restored])

        allow = true
        await store.enableSkill(restored)
        let activations = await wire.activations
        let requests = await wire.requests
        let expected = restored.revisionParams.merging(["enabled": .bool(true)]) { _, enabled in enabled }
        XCTAssertEqual(activations, [expected])
        XCTAssertEqual(requests, ["skills.get", "skills.get", "skills.enable", "agents.list", "schedules.list", "skills.list"])
        XCTAssertEqual(reviewedDetails.count, 2)
        for detail in reviewedDetails {
            let sections = detail.components(separatedBy: "\n\nManifiesto de esta versión:\n")
            XCTAssertEqual(sections.count, 2)
            let reviewed = try JSONDecoder().decode(RPCValue.self, from: Data(sections[0].utf8))
            XCTAssertEqual(reviewed, .object(expected))
            XCTAssertEqual(sections.last, WorkshopFixture.manifest)
        }
        XCTAssertEqual(store.skills.first?.enabled, true)
        XCTAssertEqual(store.skills.first?.revision, restored.revision + 1)
        XCTAssertNil(store.errorMessage)
        await store.close()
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
