import AppKit
import Foundation
import SwiftUI
import XCTest
@testable import DesktopCore
@testable import JarvisApp

private enum EvidenceFixture {
    static let digest = String(repeating: "b", count: 64)
    static let attachment = String(repeating: "d", count: 32)
    static let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: false)
    static let run = String(repeating: "e", count: 32)
    static let workspace: [String: RPCValue] = [
        "action": .string("upload_evidence"), "owner": .string("jarvis"), "repository": .string("prueba"),
        "repository_id": .number(42), "login": .string("jarvis-ci"), "account_id": .number(23),
        "connection_id": .string(String(repeating: "1", count: 32)), "number": .number(7),
        "expected_head_sha": .string(String(repeating: "a", count: 40)),
        "expected_pr_revision": .string(String(repeating: "c", count: 64)),
        "evidence_source": .string("workspace"), "evidence_path": .string("Fotos/Prueba QA.png"),
        "byte_length": .number(300), "sha256": .string(digest),
    ]
    static let composer = workspace.merging([
        "evidence_source": .string("composer"), "evidence_path": .string("Prueba QA.png"),
        "attachment_id": .string(attachment),
    ]) { _, new in new }
    static let file: [String: RPCValue] = [
        "format": .string("jarvis-attachment/1"), "attachment_id": .string(attachment),
        "session_id": .string(scope.sessionID), "temporary": .bool(false),
        "workspace_id": .string(String(repeating: "f", count: 64)), "source": .string("composer"),
        "kind": .string("image"), "mime": .string("image/png"), "name": .string("Prueba QA.png"),
        "sha256": .string(digest), "byte_length": .number(300), "revoked": .bool(false),
    ]

    static func operation(_ args: [String: RPCValue], signed: Bool) -> RPCValue {
        let json = ManagementValidation.json(.object(args))
        return .object([
            "approval_id": .string(String(repeating: "3", count: 32)), "tool_name": .string("github_publish"),
            "run_id": .string(run), "session_id": .string(scope.sessionID), "temporary": .bool(false),
            "arguments_json": .string(json), "digest": .string(ManagementValidation.digest(json)),
            "requester_client_id": signed ? .string(String(repeating: "2", count: 64)) : .null,
            "expires_at": .number(Date().addingTimeInterval(120).timeIntervalSince1970),
        ])
    }
}

private actor EvidencePeer {
    let card: RPCValue
    var file = EvidenceFixture.file
    var decisions: [[String: RPCValue]] = []
    var reads = 0
    init(_ args: [String: RPCValue], signed: Bool = true) {
        card = EvidenceFixture.operation(args, signed: signed)
    }
    func change(_ key: String, _ value: RPCValue) { file[key] = value }
    func request(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        switch method {
        case "approvals.list": return .object(["approvals": .array(decisions.isEmpty ? [card] : [])])
        case "media.list":
            XCTAssertEqual(params, EvidenceFixture.scope.params)
            reads += 1
            return .object(["attachments": .array([.object(file)])])
        case "approvals.decide":
            decisions.append(params)
            return .object(["accepted": .bool(true)])
        default: throw RPCFailure.invalidResponse
        }
    }
}

final class GitHubPublicationReviewTests: XCTestCase {
    @MainActor func testOpenGitHubRequestFromProjectsRevealsChatWithoutDeciding() async throws {
        _ = NSApplication.shared
        let peer = EvidencePeer(EvidenceFixture.workspace)
        let chat = ChatStore(request: { try await peer.request($0, $1) })
        defer { chat.runtime.retire() }
        let session = try XCTUnwrap(ChatSession(.object([
            "session_id": .string(EvidenceFixture.scope.sessionID), "temporary": .bool(false),
            "title": .string("PR sintética"), "archived": .bool(false),
            "agent_id": .string("jarvis"), "parent_session_id": .null
        ])))
        chat.sessions = [session]; chat.selectedID = session.id; chat.ready = true
        chat.activeRunID = EvidenceFixture.run
        chat.productProjects.setScope(session.scope, runID: EvidenceFixture.run)
        chat.access.setContext(session.scope)
        chat.access.refreshCapabilities(.object(["tools": .bool(true)]))
        let inspector = InspectorPresentation(isPresented: true, selection: "projects")
        let window = NativeTestWindow(title: "Jarvis · GitHub sintético", width: 1180,
            content: ContentView(store: chat, inspector: inspector))
        defer { window.close() }
        try await chat.access.refreshApprovals(runID: EvidenceFixture.run)
        let original = try XCTUnwrap(chat.access.approvals.first)
        XCTAssertTrue(chat.access.hasGitHubRequest(scope: chat.selected?.scope, runID: chat.activeRunID, now: Date()))
        let shortcut: NSButton = try await window.waitFor("acceso a la solicitud", inspectAX: false) { _ in
            window.nativeViews(NSButton.self).first {
                $0.accessibilityIdentifier() == "jarvis.github.showApproval" && !$0.visibleRect.isEmpty && $0.isEnabled
            }
        }
        // Press only the visible navigation control in this test window.
        XCTAssertEqual(shortcut.title, "Ver solicitud en el chat")
        shortcut.performClick(nil)
        XCTAssertFalse(inspector.isPresented)
        let heading: NSTextField = try await window.waitFor("tarjeta del adjunto en la conversación", inspectAX: false) { _ in
            guard !inspector.isPresented, !window.nativeViews(NSButton.self).contains(where: {
                $0.accessibilityIdentifier() == "jarvis.github.showApproval"
            }) else { return nil }
            return window.nativeViews(NSTextField.self).first {
                $0.accessibilityIdentifier() == "jarvis.github.upload.\(original.id)" && !$0.visibleRect.isEmpty
            }
        }
        XCTAssertEqual(heading.stringValue, "Subir un archivo a GitHub")
        XCTAssertEqual(chat.selected?.scope, session.scope)
        XCTAssertEqual(chat.activeRunID, original.runID)
        XCTAssertEqual(chat.access.approvals, [original])
        let decisions = await peer.decisions
        XCTAssertTrue(decisions.isEmpty)
    }

    @MainActor func testInspectorShortcutShowsOnlyLiveGitHubCardsOfCurrentRunAndNeverApproves() async throws {
        _ = NSApplication.shared
        let peer = EvidencePeer(EvidenceFixture.workspace)
        let (store, card) = try await load(peer)
        let now = Date()
        XCTAssertTrue(store.hasGitHubRequest(scope: card.scope, runID: card.runID, now: now))
        XCTAssertFalse(store.hasGitHubRequest(scope: nil, runID: card.runID, now: now))
        XCTAssertFalse(store.hasGitHubRequest(scope: card.scope, runID: nil, now: now))
        XCTAssertFalse(store.hasGitHubRequest(scope: card.scope, runID: String(repeating: "a", count: 32), now: now))
        XCTAssertFalse(store.hasGitHubRequest(scope: card.scope, runID: card.runID, now: card.expiresAt))
        store.decidingIDs.insert(card.id)
        XCTAssertFalse(store.hasGitHubRequest(scope: card.scope, runID: card.runID, now: now))
        store.decidingIDs.remove(card.id)
        var fields = try XCTUnwrap(EvidenceFixture.operation(EvidenceFixture.workspace, signed: true).object)
        for tool in ["github_pull_request", "github_repository_review", "workspace_write"] {
            fields["tool_name"] = .string(tool)
            store.approvals = [try ApprovalOperation(.object(fields), expectedScope: card.scope, expectedRunID: card.runID)]
            XCTAssertEqual(store.hasGitHubRequest(scope: card.scope, runID: card.runID, now: now), tool != "workspace_write")
        }
        let panel = NSHostingView(rootView: GitHubApprovalShortcut {
            XCTFail("Mostrar el aviso no debe cambiar de panel")
        }.frame(width: 260))
        XCTAssertEqual(panel.fittingSize.width, 260, accuracy: 1)
        XCTAssertGreaterThan(panel.fittingSize.height, 20)
        let decisions = await peer.decisions
        XCTAssertTrue(decisions.isEmpty)
    }

    @MainActor private func load(_ peer: EvidencePeer) async throws -> (AccessStore, ApprovalOperation) {
        let store = AccessStore(request: { try await peer.request($0, $1) })
        store.setContext(EvidenceFixture.scope)
        store.refreshCapabilities(.object(["tools": .bool(true)]))
        try await store.refreshApprovals(runID: EvidenceFixture.run)
        return (store, try XCTUnwrap(store.approvals.first))
    }

    @MainActor func testUploadIdentifiesFileDestinationAndSeparateConsentToEdit() async throws {
        for args in [EvidenceFixture.workspace, EvidenceFixture.composer] {
            let peer = EvidencePeer(args)
            let (store, card) = try await load(peer)
            let review = try XCTUnwrap(card.githubReview)
            let upload = try XCTUnwrap(review.upload)
            XCTAssertEqual(review.title, "Subir un archivo a GitHub")
            XCTAssertTrue(review.target.contains("jarvis/prueba · PR #7 · aaaaaaaaaaaa"))
            XCTAssertTrue(review.target.contains("@jarvis-ci · ID 23 · Repositorio 42"))
            XCTAssertEqual(upload.path, args["evidence_path"]?.string)
            XCTAssertEqual(upload.digest, EvidenceFixture.digest)
            XCTAssertEqual(upload.bytes, 300)
            XCTAssertEqual(upload.mime, "image/png")
            XCTAssertEqual(upload.source, args == EvidenceFixture.workspace ? "Carpeta de trabajo" : "Adjunto de este turno")
            XCTAssertTrue(GitHubEvidenceReview.scopeNotice.contains("otra aprobación"))
            XCTAssertTrue(GitHubEvidenceReview.scopeNotice.contains("quién podrá verlo"))
            XCTAssertTrue(store.mayApprove(card))
            await store.decide(card, allow: true, remember: "always")
            await store.decide(card, allow: true, remember: "session")
            await store.decide(card, allow: true)
            let decisions = await peer.decisions
            let reads = await peer.reads
            XCTAssertEqual(decisions, [card.decision(allow: true)])
            XCTAssertEqual(reads, args == EvidenceFixture.workspace ? 0 : 2)
        }
    }

    @MainActor func testInvalidUploadsNeverApproveButCanBeRejected() async throws {
        let invalid: [(String, RPCValue)] = [
            ("evidence_source", .string("telegram")), ("evidence_path", .string("../captura.png")),
            ("evidence_path", .string("/captura.png")), ("evidence_path", .string("a//captura.png")),
            ("evidence_path", .string("a\\archivo.png")), ("evidence_path", .string("a /archivo.png")),
            ("evidence_path", .string("a\u{202e}.png")), ("evidence_path", .string("x.pdf")),
            ("byte_length", .number(0)), ("byte_length", .number(10_000_001)), ("sha256", .string("bad")),
            ("attachment_id", .string(EvidenceFixture.attachment)), ("owner", .string("a/b")),
            ("number", .bool(true)), ("expected_pr_revision", .null), ("url", .string("https://example.org")),
        ]
        for (key, value) in invalid {
            var args = EvidenceFixture.workspace
            args[key] = value
            let peer = EvidencePeer(args)
            let (store, card) = try await load(peer)
            XCTAssertFalse(store.mayApprove(card), key)
            await store.decide(card, allow: true)
            await store.decide(card, allow: false)
            let decisions = await peer.decisions
            XCTAssertEqual(decisions, [card.decision(allow: false)])
        }
        let (store, card) = try await load(EvidencePeer(EvidenceFixture.composer, signed: false))
        XCTAssertFalse(store.mayApprove(card))
        let temporary = SessionScope(sessionID: EvidenceFixture.scope.sessionID, temporary: true)
        var fields = try XCTUnwrap(EvidenceFixture.operation(EvidenceFixture.workspace, signed: true).object)
        fields["temporary"] = .bool(true)
        let ephemeral = try ApprovalOperation(.object(fields), expectedScope: temporary, expectedRunID: EvidenceFixture.run)
        XCTAssertFalse(store.mayApprove(ephemeral))
    }

    @MainActor func testComposerCannotSendChangedOrRevokedEvidence() async throws {
        let changes: [(String, RPCValue)] = [
            ("source", .string("telegram")), ("name", .string("Otra.png")), ("revoked", .bool(true)),
            ("byte_length", .number(301)), ("mime", .string("image/jpeg")),
            ("workspace_id", .string(String(repeating: "3", count: 64))),
            ("session_id", .string(String(repeating: "4", count: 32))),
        ]
        for (key, value) in changes {
            let peer = EvidencePeer(EvidenceFixture.composer)
            let (store, card) = try await load(peer)
            XCTAssertTrue(store.mayApprove(card))
            await peer.change(key, value)
            await store.decide(card, allow: true)
            let decisions = await peer.decisions
            XCTAssertTrue(decisions.isEmpty, key)
            XCTAssertFalse(store.mayApprove(card))
            XCTAssertNotNil(store.errorMessage)
        }
    }

    func testLocalPRLinkShowsIdentityAndSeparatePublication() throws {
        let review = try XCTUnwrap(GitHubPublicationReview(argumentsJSON: """
        {"action":"adopt_workspace","owner":"jarvis","repository":"prueba","head":"feature/notes",
         "number":7,"expected_head_sha":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
         "expected_binding_revision":1}
        """))
        XCTAssertTrue(review.title.hasPrefix("Sustituir"))
        XCTAssertTrue(review.target.contains("jarvis/prueba · feature/notes · PR #7 · aaaaaaaaaaaa"))
        XCTAssertTrue(review.target.contains("Publicar requiere otra aprobación"))
    }

    @MainActor func testShowsExactRepositoryBranchAndPRAndRequiresFreshApproval() throws {
        let review = try XCTUnwrap(GitHubPublicationReview(argumentsJSON: """
        {"action":"publish_branch","owner":"jarvis","repository":"prueba","head":"feature/notes","number":7}
        """))
        XCTAssertEqual(review.title, "Publicar archivos seleccionados")
        XCTAssertEqual(review.target, "jarvis/prueba · feature/notes · PR #7")
        XCTAssertTrue(AccessStore.requiresFreshApproval("github_publish"))
    }

    func testNamesLegacyCreationAndRejectsUnknownOperation() throws {
        let legacy = try XCTUnwrap(GitHubPublicationReview(argumentsJSON: """
        {"owner":"jarvis","repository":"prueba","head":"change"}
        """))
        XCTAssertEqual(legacy.title, "Abrir una PR")
        XCTAssertNil(GitHubPublicationReview(argumentsJSON: """
        {"action":"unknown","owner":"jarvis","repository":"prueba","number":7}
        """))
    }
}
