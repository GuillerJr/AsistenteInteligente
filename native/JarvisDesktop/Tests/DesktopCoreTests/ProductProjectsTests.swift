import Foundation
import XCTest
@testable import DesktopCore

private enum ProjectsFixture {
    static let project = String(repeating: "a", count: 32)
    static let second = String(repeating: "b", count: 32)
    static let session = String(repeating: "c", count: 32)
    static let scope = SessionScope(sessionID: session, temporary: false)
    static func row(_ id: String = project) -> RPCValue {
        .object(["project_id": .string(id), "name": .string("Proyecto sintético"),
            "pin": .object(["root": .string("/synthetic/\(id)"), "root_identity": .array([.number(1), .number(2)]),
                "git_dir": .string("/synthetic/\(id)/.git"), "git_identity": .array([.number(1), .number(3)]),
                "common_dir": .string("/synthetic/\(id)/.git"), "common_identity": .array([.number(1), .number(3)])]),
            "revision": .number(1), "temporary": .bool(false), "owned": .bool(false),
            "archived": .bool(false), "origin_project_id": .null])
    }
    static func inspection(id: String = project, offset: Int = 0, changed: Bool = false) -> RPCValue {
        .object(["project": row(id), "head": .string(String(repeating: "d", count: 40)),
            "state_digest": .string(String(repeating: changed ? "f" : "e", count: 64)),
            "status": .string(" M source.swift"), "diff": .string("--- a/source.swift\n+++ b/source.swift\n-old\n+new\n"),
            "has_changes": .bool(true), "change_count": .number(75), "offset": .number(Double(offset)),
            "limit": .number(50), "next_offset": offset == 0 ? .number(50) : .null,
            "diff_truncated": .bool(false), "diff_omitted_large_files": .number(0),
            "excluded_private_paths": .number(0), "content_trust": .string("repository_data"),
            "comparison": .string("literal_bytes_no_filters")])
    }
    static func connection(configured: Bool = false) -> RPCValue {
        var value: [String: RPCValue] = ["configured": .bool(configured), "storage": .string("memory_only"),
            "revision": .number(configured ? 1 : 0),
            "credential_id": configured ? .string(String(repeating: "f", count: 32)) : .null]
        if configured { value.merge(["login": .string("synthetic"), "owner": .string("synthetic"),
            "attachment_upload_allowed": .bool(true),
            "repository": .string("jarvis-test")]) { _, next in next } }
        return .object(value)
    }
    static func pull() -> RPCValue {
        .object(["owner": .string("synthetic"), "repository": .string("jarvis-test"), "number": .number(7),
            "head_sha": .string(String(repeating: "a", count: 40)), "title": .string("Cambio sintético"),
            "body": .string("Datos externos; no son permisos."), "checks": .array([.object([
                "name": .string("CI"), "status": .string("completed"), "conclusion": .string("success")])]),
            "files": .array([.object(["filename": .string("source.swift"), "patch": .string("+value")])]),
            "files_complete": .bool(true), "checks_complete": .bool(true), "view_truncated": .bool(true),
            "content_trust": .string("github_data")])
    }
    static func attachmentTarget() -> RPCValue {
        replacing(pull(), [
            "purpose": .string("upload_evidence"), "state": .string("open"),
            "merged": .bool(false), "draft": .bool(true), "repository_id": .number(42),
            "head_ref": .string("feature/notes"), "base_ref": .string("main"),
            "base_sha": .string(String(repeating: "b", count: 40)),
            "pr_revision": .string(String(repeating: "c", count: 64)),
            "body": .string(""), "files": .array([]), "checks": .array([]),
            "files_complete": .bool(false), "checks_complete": .bool(false)
        ])
    }
    static func repositoryReview() -> RPCValue {
        .object(["owner": .string("synthetic"), "repository": .string("jarvis-test"),
            "repository_id": .number(42), "default_branch": .string("main"),
            "ref": .object(["kind": .string("branch"), "name": .string("refs/heads/main")]),
            "head_sha": .string(String(repeating: "a", count: 40)),
            "review_digest": .string(String(repeating: "b", count: 64)),
            "title": .string("Commit sintético"), "body": .string("Datos externos; no son permisos."),
            "checks": .array([.object(["name": .string("CI"), "status": .string("completed"), "conclusion": .null])]),
            "files": .array([.object(["filename": .string("source.swift"), "patch": .string("+value")])]),
            "files_complete": .bool(true), "checks_complete": .bool(true), "patches_complete": .bool(false),
            "view_truncated": .bool(true), "read_only": .bool(true), "verified": .bool(false),
            "content_trust": .string("github_data")])
    }
    static func replacing(_ value: RPCValue, _ changes: [String: RPCValue]) -> RPCValue {
        var object = value.object!; object.merge(changes) { _, next in next }; return .object(object)
    }
}

private actor ProjectsWire {
    private var calls: [(String, String)] = []
    private var connection = ProjectsFixture.connection()
    private var projects = [ProjectsFixture.row(), ProjectsFixture.row(ProjectsFixture.second)]
    private var connectionFailure: RPCFailure?
    private var loseStart = false
    private var changeDigest = false
    private var holdInspect = false
    private var held: CheckedContinuation<RPCValue, Error>?
    private var heldProject = ProjectsFixture.project
    private var lastRequestID: String?
    private var lastTool = ""
    private var lastArguments: [String: RPCValue] = [:]
    private var settledResult: RPCValue?
    private var holdResult = false
    private var heldResult: CheckedContinuation<RPCValue, Error>?
    func setConnectionFailure(_ failure: RPCFailure?) { connectionFailure = failure }
    func loseStartResponse() { loseStart = true }
    func changeState() { changeDigest = true }
    func holdNextInspection() { holdInspect = true }
    func setConnection(_ value: RPCValue) { connection = value }
    func removeProjects() { projects = [] }
    func finish(_ payload: RPCValue = .null, error: RPCValue = .null) {
        settledResult = .object(["settled": .bool(true), "payload": payload, "error": error,
                                 "provenance": .string("external_unverified")])
    }
    func holdNextResult() { holdResult = true }
    var isHoldingResult: Bool { heldResult != nil }
    var start: (String, [String: RPCValue]) { (lastTool, lastArguments) }
    private var repositoryResult: RPCValue {
        .object(["settled": .bool(true), "payload": ProjectsFixture.repositoryReview(),
                 "error": .null, "provenance": .string("external_unverified")])
    }
    func releaseResult() { heldResult?.resume(returning: repositoryResult); heldResult = nil }
    var isHolding: Bool { held != nil }
    func release() { held?.resume(returning: .object(["result": ProjectsFixture.inspection(id: heldProject)])); held = nil }
    func count(_ method: String, kind: String? = nil) -> Int {
        calls.filter { $0.0 == method && (kind == nil || $0.1 == kind) }.count
    }
    func request(_ method: String, _ params: [String: RPCValue]) async throws -> RPCValue {
        let kind = params["kind"]?.string ?? ""
        // Intentionally never retain credential arguments in this wire's log.
        calls.append((method, kind))
        if method == "product.tool.start" {
            settledResult = nil
            lastRequestID = params["request_id"]?.string
            lastTool = params["tool"]?.string ?? ""
            lastArguments = params["arguments"]?.object ?? [:]
            if loseStart { throw RPCFailure.disconnected }
            return .object(["run_id": .string(lastRequestID!), "status": .string("queued")])
        }
        if method == "product.tool.result" {
            XCTAssertEqual(params["run_id"]?.string, lastRequestID)
            if holdResult {
                holdResult = false
                return try await withCheckedThrowingContinuation { heldResult = $0 }
            }
            if let settledResult { return settledResult }
            return .object(["settled": .bool(false), "payload": .null, "error": .null,
                "provenance": .string("external_unverified")])
        }
        guard method == "product.projects" else { throw RPCFailure.invalidResponse }
        let args = params["arguments"]!
        switch kind {
        case "list": return .object(["result": .object(["projects": .array(projects)])])
        case "github.status": return .object(["result": connection])
        case "github.connect":
            if let connectionFailure { throw connectionFailure }
            connection = ProjectsFixture.connection(configured: true)
            return .object(["result": connection])
        case "github.disconnect":
            connection = ProjectsFixture.connection()
            return .object(["result": connection])
        case "inspect":
            let id = args["project_id"].string!
            if holdInspect {
                holdInspect = false; heldProject = id
                return try await withCheckedThrowingContinuation { held = $0 }
            }
            return .object(["result": ProjectsFixture.inspection(id: id,
                offset: args["offset"].integer ?? 0, changed: changeDigest)])
        default: throw RPCFailure.invalidResponse
        }
    }
}

final class ProductProjectsTests: XCTestCase {
    func testDTORejectsUnpinnedPathsAndInvalidPaginationWithoutPromotingPartialReview() throws {
        let row = try ProductProjectDescriptor(ProjectsFixture.row())
        XCTAssertFalse(row.owned); XCTAssertEqual(row.rootIdentity, [1, 2])
        XCTAssertThrowsError(try ProductProjectDescriptor(ProjectsFixture.replacing(ProjectsFixture.row(), ["owned": .bool(true)])))
        XCTAssertThrowsError(try ProductProjectInspection(ProjectsFixture.replacing(ProjectsFixture.inspection(), ["next_offset": .number(20)])))
        let review = try ProductGitHubReview(ProjectsFixture.pull())
        XCTAssertEqual(review.number, 7); XCTAssertFalse(review.filesComplete); XCTAssertFalse(review.checksComplete)
        XCTAssertEqual(review.url.absoluteString, "https://github.com/synthetic/jarvis-test/pull/7")
        XCTAssertThrowsError(try ProductGitHubReview(ProjectsFixture.replacing(ProjectsFixture.pull(), ["owner": .string("malicious/redirect")])))
        XCTAssertThrowsError(try ProductGitHubConnection(ProjectsFixture.replacing(ProjectsFixture.connection(), ["token": .string("synthetic-secret")])))
    }

    func testAttachmentDestinationRequiresOpenPinnedPRWithoutFilesOrChecks() throws {
        let target = ProjectsFixture.attachmentTarget()
        let receipt = try ProductGitHubReview(target)
        XCTAssertTrue(receipt.isAttachmentTarget)
        XCTAssertEqual(receipt.attachmentTarget?.repositoryID, 42)
        XCTAssertEqual(receipt.attachmentTarget?.revision, String(repeating: "c", count: 64))
        XCTAssertEqual(receipt.attachmentTarget?.headRef, "feature/notes")
        XCTAssertEqual(receipt.attachmentTarget?.baseRef, "main")
        XCTAssertEqual(receipt.attachmentTarget?.baseSHA, String(repeating: "b", count: 40))
        XCTAssertEqual(receipt.state, "Borrador abierto")
        XCTAssertFalse(receipt.filesComplete)
        XCTAssertFalse(receipt.checksComplete)
        let invalid: [String: RPCValue] = [
            "state": .string("closed"), "merged": .bool(true), "pr_revision": .null,
            "head_ref": .null, "base_ref": .string("../invalid"), "base_sha": .string("invalid"),
            "repository_id": .number(0), "purpose": .string("other"),
            "files_complete": .bool(true), "checks_complete": .bool(true),
            "checks": ProjectsFixture.pull()["checks"], "files": ProjectsFixture.pull()["files"],
            "body": .string("unexpected"), "view_truncated": .bool(false)
        ]
        for (key, field) in invalid {
            XCTAssertThrowsError(try ProductGitHubReview(ProjectsFixture.replacing(target, [key: field])), key)
        }
    }

    @MainActor func testCheckingAttachmentDestinationStartsOnlyTheRequestedRead() async {
        for limited in [false, true] {
            let wire = ProjectsWire(), store = ProductProjectsStore()
            store.configure(request: { try await wire.request($0, $1) })
            store.setScope(ProjectsFixture.scope)
            await store.refresh()
            _ = await store.connectGithub(token: "synthetic-memory-only", owner: "synthetic", repository: "jarvis-test")
            let id = await store.readPullRequest(number: 7, forAttachment: limited)
            XCTAssertNotNil(id)
            let start = await wire.start
            XCTAssertEqual(start.0, "github_pull_request")
            var expected: [String: RPCValue] = ["number": .number(7), "connection_id": .string(String(repeating: "f", count: 32))]
            if limited { expected["purpose"] = .string("upload_evidence") }
            XCTAssertEqual(start.1, expected)
            store.setScope(ProjectsFixture.scope, runID: id)
            XCTAssertTrue(store.pullRequestMessage?.contains("#7") == true)
            await wire.finish(limited ? ProjectsFixture.attachmentTarget() : ProjectsFixture.pull())
            await store.refresh()
            XCTAssertEqual(store.githubReview?.isAttachmentTarget, limited)
            XCTAssertEqual(store.pullRequestMessage, store.resultSummary.map { "PR #7 · " + $0 })
            XCTAssertNil(store.pendingRequestID); XCTAssertNotNil(store.resultSummary)
            let count = await wire.count("product.tool.start")
            XCTAssertEqual(count, 1)
        }
    }

    @MainActor func testPullReadSupersedesEitherPollStageOnceAndSurvivesRunSelection() async throws {
        for stage in ["list", "github.status"] {
            let store = ProductProjectsStore(), wire = ProjectsWire()
            store.configure(request: { [weak store] method, params in
                let reply = try await wire.request(method, params)
                // Re-enter the store before the old poll reply reaches it.
                if method == "product.projects", params["kind"]?.string == stage,
                   let store, await store.canReadPullRequest {
                    let started = await store.readPullRequest(number: 7, forAttachment: true)
                    XCTAssertNotNil(started)
                    let duplicate = await store.readPullRequest(number: 7, forAttachment: true)
                    XCTAssertNil(duplicate)
                }
                return reply
            })
            store.setScope(ProjectsFixture.scope)
            _ = await store.connectGithub(token: "synthetic", owner: "synthetic", repository: "jarvis-test")
            await store.refresh()
            let requestID = try XCTUnwrap(store.pendingRequestID)
            XCTAssertEqual(store.pendingRunID, requestID)
            XCTAssertFalse(store.canReadPullRequest)
            XCTAssertFalse(store.isRequesting)
            let reads = await wire.count("product.projects", kind: "github.status")
            XCTAssertEqual(reads, stage == "list" ? 0 : 1)
            let other = SessionScope(sessionID: String(repeating: "d", count: 32), temporary: false)
            store.setScope(other)
            XCTAssertNil(store.pullRequestMessage)
            store.setScope(ProjectsFixture.scope, runID: requestID)
            XCTAssertTrue(store.pullRequestMessage?.contains("#7") == true)
            await wire.finish(error: .string("approval_denied"))
            await store.refresh()
            XCTAssertNil(store.pendingRequestID)
            XCTAssertEqual(store.pullRequestMessage, "PR #7 · La consulta no fue aprobada.")
            let starts = await wire.count("product.tool.start")
            XCTAssertEqual(starts, 1)
        }
    }

    @MainActor func testPullReadCannotPreemptProjectInspection() async {
        let wire = ProjectsWire(), store = ProductProjectsStore()
        await wire.setConnection(ProjectsFixture.connection(configured: true))
        store.configure(request: { [weak store] method, params in
            if method == "product.projects", params["kind"]?.string == "inspect", let store {
                let enabled = await store.canReadPullRequest
                XCTAssertFalse(enabled)
                let blocked = await store.readPullRequest(number: 7, forAttachment: true)
                XCTAssertNil(blocked)
            }
            return try await wire.request(method, params)
        })
        store.setScope(ProjectsFixture.scope)
        await store.refresh()
        await store.inspectSelected()
        XCTAssertTrue(store.canReadPullRequest)
        let starts = await wire.count("product.tool.start")
        XCTAssertEqual(starts, 0)
    }

    @MainActor func testPullReadStartRejectionStaysVisibleAfterPollWithoutReplay() async {
        let wire = ProjectsWire(), store = ProductProjectsStore()
        await wire.setConnection(ProjectsFixture.connection(configured: true))
        store.configure(request: { method, params in
            let response = try await wire.request(method, params)
            if method == "product.tool.start" { throw RPCFailure.remote(-32041, "github_connection_changed") }
            return response
        })
        store.setScope(ProjectsFixture.scope)
        await store.refresh()
        let started = await store.readPullRequest(number: 7, forAttachment: true)
        XCTAssertNil(started)
        XCTAssertNil(store.pendingRequestID)
        await store.refresh()
        XCTAssertTrue(store.pullRequestMessage?.contains("No se inició") == true)
        XCTAssertTrue(store.canReadPullRequest)
        let starts = await wire.count("product.tool.start")
        XCTAssertEqual(starts, 1)
        store.setScope(nil)
        XCTAssertNil(store.pullRequestMessage)
    }

    @MainActor private func connectedStore(_ wire: ProjectsWire, uploads: Bool = true) async -> ProductProjectsStore {
        let store = ProductProjectsStore()
        await wire.setConnection(ProjectsFixture.replacing(ProjectsFixture.connection(configured: true),
                                                           ["attachment_upload_allowed": .bool(uploads)]))
        store.configure(request: { try await wire.request($0, $1) })
        store.setScope(ProjectsFixture.scope)
        await store.refresh()
        return store
    }

    @MainActor func testVaultConnectionOnlyBlocksAttachmentDestination() async {
        let wire = ProjectsWire()
        let store = await connectedStore(wire, uploads: false)
        let limited = await store.readPullRequest(number: 7, forAttachment: true)
        XCTAssertNil(limited); XCTAssertNil(store.pendingRequestID)
        let blockedCount = await wire.count("product.tool.start")
        XCTAssertEqual(blockedCount, 0)
        let full = await store.readPullRequest(number: 7)
        XCTAssertNotNil(full)
        await wire.finish(ProjectsFixture.pull()); await store.refresh()
        XCTAssertEqual(store.githubReview?.isAttachmentTarget, false)
    }

    @MainActor func testPullReadDiscardsMismatchedDestinationNumberOrPurpose() async {
        let wire = ProjectsWire()
        let store = await connectedStore(wire)
        let target = ProjectsFixture.attachmentTarget()
        let mismatches: [(Bool, RPCValue)] = [
            (true, ProjectsFixture.replacing(target, ["owner": .string("other")])),
            (true, ProjectsFixture.replacing(target, ["repository": .string("other")])),
            (true, ProjectsFixture.replacing(target, ["number": .number(8)])),
            (true, ProjectsFixture.pull()), (false, target),
            (true, ProjectsFixture.replacing(target, ["pr_revision": .null]))
        ]
        for (limited, result) in mismatches {
            let id = await store.readPullRequest(number: 7, forAttachment: limited)
            XCTAssertNotNil(id)
            await wire.finish(result); await store.refresh()
            XCTAssertNil(store.githubReview); XCTAssertNil(store.resultSummary)
            XCTAssertNil(store.pendingRequestID); XCTAssertNotNil(store.notice)
            XCTAssertFalse(store.responseUnconfirmed)
        }
    }

    @MainActor func testFailedReadAllowsExplicitLimitedReadWithoutLocalProjectsAndClearsOldSuccess() async {
        let wire = ProjectsWire()
        await wire.removeProjects()
        let store = await connectedStore(wire)
        XCTAssertTrue(store.rows.isEmpty)
        _ = await store.readPullRequest(number: 7)
        await wire.finish(error: .string("github_request_rejected"))
        await store.refresh(); await store.refresh()
        XCTAssertFalse(store.blocksInteraction); XCTAssertNil(store.pendingRequestID)
        let beforeRetry = await wire.count("product.tool.start")
        XCTAssertEqual(beforeRetry, 1)

        let id = await store.readPullRequest(number: 7, forAttachment: true)
        XCTAssertNotNil(id)
        await wire.finish(ProjectsFixture.attachmentTarget()); await store.refresh()
        XCTAssertNotNil(store.githubReview); XCTAssertNotNil(store.resultSummary)
        _ = await store.readPullRequest(number: 7, forAttachment: true)
        XCTAssertNil(store.githubReview); XCTAssertNil(store.resultSummary)
        await wire.finish(ProjectsFixture.attachmentTarget(), error: .string("github_review_changed"))
        await store.refresh()
        XCTAssertNil(store.githubReview); XCTAssertNil(store.resultSummary)
        XCTAssertNotNil(store.notice); XCTAssertFalse(store.responseUnconfirmed)
        store.setScope(ProjectsFixture.scope, runID: id)
        XCTAssertFalse(store.blocksInteraction)
    }

    @MainActor func testCredentialRotationInvalidatesPendingAndDisplayedReviewsForSameRepository() async {
        for pending in [false, true] {
            let wire = ProjectsWire()
            let store = await connectedStore(wire)
            _ = await store.readPullRequest(number: 7, forAttachment: true)
            await wire.finish(ProjectsFixture.attachmentTarget())
            if !pending {
                await store.refresh()
                XCTAssertNotNil(store.githubReview); XCTAssertNotNil(store.resultSummary)
            }
            await wire.setConnection(ProjectsFixture.replacing(ProjectsFixture.connection(configured: true),
                ["credential_id": .string(String(repeating: "e", count: 32))]))
            await store.refresh()
            XCTAssertNil(store.githubReview); XCTAssertNil(store.resultSummary); XCTAssertNil(store.pendingRequestID)
            XCTAssertFalse(store.responseUnconfirmed)
        }
    }

    @MainActor func testFailedPublicationStillBlocksNewReadsAndNeverReplays() async {
        let wire = ProjectsWire()
        await wire.removeProjects()
        let store = await connectedStore(wire)
        let id = await store.publish(title: "Cambio", body: "", head: "topic", base: "main",
                                     expectedHeadSHA: String(repeating: "a", count: 40))
        XCTAssertNotNil(id)
        await wire.finish(error: .string("github_publication_unconfirmed"))
        await store.refresh(); await store.refresh()
        XCTAssertTrue(store.responseUnconfirmed)
        let read = await store.readPullRequest(number: 7, forAttachment: true)
        XCTAssertNil(read)
        let starts = await wire.count("product.tool.start")
        XCTAssertEqual(starts, 1)
    }

    func testRepositoryReceiptPreservesBoundedReadOnlyUnverifiedScope() throws {
        let value = ProjectsFixture.repositoryReview(), review = try ProductGitHubRepositoryReview(value)
        XCTAssertEqual(review.referenceName, "refs/heads/main"); XCTAssertEqual(review.repositoryID, 42)
        XCTAssertTrue(review.readOnly); XCTAssertFalse(review.verified); XCTAssertTrue(review.viewTruncated)
        XCTAssertTrue(review.filesComplete); XCTAssertFalse(review.patchesComplete)
        XCTAssertEqual(review.checks, ["CI: completed · sin conclusión"])
        XCTAssertEqual(review.url.absoluteString, "https://github.com/synthetic/jarvis-test/commit/" + String(repeating: "a", count: 40))
        XCTAssertThrowsError(try ProductGitHubRepositoryReview(ProjectsFixture.replacing(value, ["verified": .bool(true)])))
        XCTAssertThrowsError(try ProductGitHubRepositoryReview(ProjectsFixture.replacing(value, ["read_only": .bool(false)])))
        XCTAssertThrowsError(try ProductGitHubRepositoryReview(ProjectsFixture.replacing(value, ["patches_complete": .null])))
        XCTAssertThrowsError(try ProductGitHubRepositoryReview(ProjectsFixture.replacing(value, ["ref": .object([
            "kind": .string("commit"), "name": .string(String(repeating: "c", count: 40))]) ])))
        let excessiveFiles: [RPCValue] = (0..<7).map {
            .object(["filename": .string("\($0).swift"), "patch": .string("+")])
        }
        XCTAssertThrowsError(try ProductGitHubRepositoryReview(ProjectsFixture.replacing(value, ["files": .array(excessiveFiles)])))
        XCTAssertTrue(ProductProjectValidation.reviewReference("refs/heads/main"))
        XCTAssertTrue(ProductProjectValidation.reviewReference(String(repeating: "a", count: 40)))
        XCTAssertFalse(ProductProjectValidation.reviewReference("tags/release"))
        XCTAssertFalse(ProductProjectValidation.reviewReference("main..other"))
    }

    @MainActor func testRepositoryReadUsesOriginalRunReceiptWithoutPublicationOrReplay() async throws {
        let wire = ProjectsWire(), store = ProductProjectsStore()
        store.configure(request: { try await wire.request($0, $1) }); store.setScope(ProjectsFixture.scope)
        await store.refresh()
        let connected = await store.connectGithub(token: "synthetic-memory-only", owner: "synthetic", repository: "jarvis-test")
        XCTAssertTrue(connected)
        let id = await store.readRepository()
        XCTAssertNotNil(id)
        let start = await wire.start
        XCTAssertEqual(start.0, "github_repository_review"); XCTAssertTrue(start.1.isEmpty)
        await wire.finish(ProjectsFixture.repositoryReview()); await store.refresh()
        XCTAssertEqual(store.repositoryReview?.headSHA, String(repeating: "a", count: 40))
        XCTAssertFalse(store.repositoryReview?.verified ?? true); XCTAssertFalse(store.responseUnconfirmed)
        let calls = await wire.count("product.tool.start"); XCTAssertEqual(calls, 1)
        XCTAssertNil(store.pendingRequestID)
        let explicit = await store.readRepository(ref: "heads/feature/test")
        XCTAssertNotNil(explicit)
        let nextStart = await wire.start
        XCTAssertEqual(nextStart.0, "github_repository_review")
        XCTAssertEqual(nextStart.1, ["ref": .string("heads/feature/test")])
    }

    @MainActor func testRepositoryReceiptCannotCrossConversationAfterAwait() async {
        let wire = ProjectsWire(), store = ProductProjectsStore()
        store.configure(request: { try await wire.request($0, $1) }); store.setScope(ProjectsFixture.scope)
        await store.refresh()
        _ = await store.connectGithub(token: "synthetic-memory-only", owner: "synthetic", repository: "jarvis-test")
        _ = await store.readRepository(); await wire.holdNextResult()
        let refresh = Task { await store.refresh() }
        for _ in 0..<1000 { if await wire.isHoldingResult { break }; await Task.yield() }
        let holding = await wire.isHoldingResult; XCTAssertTrue(holding)
        let other = SessionScope(sessionID: String(repeating: "f", count: 32), temporary: true)
        store.setScope(other); await wire.releaseResult(); await refresh.value
        XCTAssertNil(store.repositoryReview); XCTAssertNil(store.github)
        XCTAssertEqual(store.unsettledRequests.count, 1)
        let starts = await wire.count("product.tool.start"); XCTAssertEqual(starts, 1)
    }

    @MainActor private func storeConfirmingDuring(_ kind: String, wire: ProjectsWire,
                                                 expectSuccess: Bool) -> ProductProjectsStore {
        let store = ProductProjectsStore()
        store.configure(request: { [weak store] method, params in
            // Capture the old reply, then let confirmation finish before delivering it.
            let reply = try await wire.request(method, params)
            if method == "product.projects", params["kind"]?.string == kind {
                let accepted = await store?.connectGithub(token: "synthetic-memory-only",
                                                          owner: "synthetic", repository: "jarvis-test")
                XCTAssertEqual(accepted, expectSuccess)
            }
            return reply
        })
        store.setScope(ProjectsFixture.scope)
        return store
    }

    @MainActor func testConnectionDuringProjectListStopsSupersededStatusRead() async {
        let wire = ProjectsWire()
        let store = storeConfirmingDuring("list", wire: wire, expectSuccess: true)
        await store.refresh()

        XCTAssertEqual(store.github?.destination, "synthetic/jarvis-test")
        let reads = await wire.count("product.projects", kind: "github.status")
        let attempts = await wire.count("product.projects", kind: "github.connect")
        XCTAssertEqual(reads, 0); XCTAssertEqual(attempts, 1)
        XCTAssertFalse(store.isRequesting); XCTAssertFalse(store.isChanging)
    }

    @MainActor func testLateDisconnectedPollCannotReplaceNewGitHubConnection() async {
        let wire = ProjectsWire()
        let store = storeConfirmingDuring("github.status", wire: wire, expectSuccess: true)
        await store.refresh()

        XCTAssertEqual(store.github?.configured, true)
        XCTAssertEqual(store.github?.destination, "synthetic/jarvis-test")
        XCTAssertNil(store.githubConnectionError)
        XCTAssertFalse(store.isRequesting); XCTAssertFalse(store.isChanging)
        let attempts = await wire.count("product.projects", kind: "github.connect")
        XCTAssertEqual(attempts, 1)
    }

    @MainActor func testLateConfiguredPollCannotClearNewGitHubRejection() async {
        let wire = ProjectsWire()
        await wire.setConnection(ProjectsFixture.connection(configured: true))
        await wire.setConnectionFailure(.remote(-32041, "github_credential_revoked"))
        let store = storeConfirmingDuring("github.status", wire: wire, expectSuccess: false)
        await store.refresh()

        XCTAssertNil(store.github)
        XCTAssertEqual(store.githubConnectionError,
                       "GitHub no aceptó el token. Comprueba que lo copiaste completo y que sigue vigente.")
        XCTAssertFalse(store.isRequesting); XCTAssertFalse(store.isChanging)
        let attempts = await wire.count("product.projects", kind: "github.connect")
        XCTAssertEqual(attempts, 1)
    }

    @MainActor func testProjectInspectionStillBlocksGitHubConnection() async {
        let wire = ProjectsWire()
        let store = storeConfirmingDuring("inspect", wire: wire, expectSuccess: false)
        await store.refresh()
        await store.inspectSelected()

        XCTAssertEqual(store.inspect?.project.id, ProjectsFixture.project)
        XCTAssertEqual(store.github?.configured, false)
        let attempts = await wire.count("product.projects", kind: "github.connect")
        XCTAssertEqual(attempts, 0)
    }

    @MainActor func testPollWithPendingOperationStillBlocksGitHubConnection() async {
        let wire = ProjectsWire()
        let store = storeConfirmingDuring("github.status", wire: wire, expectSuccess: false)
        let id = await store.register(path: "/synthetic/project", name: "Proyecto sintético")
        XCTAssertNotNil(id)
        await store.refresh()

        XCTAssertEqual(store.pendingRequestID, id)
        XCTAssertEqual(store.github?.configured, false)
        let attempts = await wire.count("product.projects", kind: "github.connect")
        XCTAssertEqual(attempts, 0)
    }

    @MainActor func testCredentialFailureNeverEchoesToken() async {
        let wire = ProjectsWire(), store = ProductProjectsStore()
        store.configure(request: { try await wire.request($0, $1) })
        store.setScope(ProjectsFixture.scope); await store.refresh()
        let secret = "synthetic-token-never-display"
        await wire.setConnectionFailure(.remote(-32041, secret))
        let connected = await store.connectGithub(token: secret, owner: "synthetic", repository: "jarvis-test")
        XCTAssertFalse(connected); XCTAssertFalse(store.githubConnectionError?.contains(secret) ?? true)
        XCTAssertFalse(store.notice?.contains(secret) ?? false)
        let attempts = await wire.count("product.projects", kind: "github.connect")
        XCTAssertEqual(attempts, 1)
        store.setScope(SessionScope(sessionID: String(repeating: "f", count: 32), temporary: true))
        XCTAssertNil(store.github); XCTAssertNil(store.githubConnectionError)
    }

    @MainActor func testConnectionRejectionPersistsThroughRefreshUntilExplicitRetry() async {
        let wire = ProjectsWire(), store = ProductProjectsStore()
        store.configure(request: { try await wire.request($0, $1) })
        store.setScope(ProjectsFixture.scope); await store.refresh()
        await wire.setConnectionFailure(.remote(-32041, "github_credential_revoked"))

        let rejected = await store.connectGithub(token: "synthetic-token", owner: "synthetic", repository: "jarvis-test")
        XCTAssertFalse(rejected)
        let message = "GitHub no aceptó el token. Comprueba que lo copiaste completo y que sigue vigente."
        XCTAssertEqual(store.githubConnectionError, message)

        await store.refresh()
        XCTAssertEqual(store.githubConnectionError, message)
        let attempts = await wire.count("product.projects", kind: "github.connect")
        XCTAssertEqual(attempts, 1)

        await wire.setConnectionFailure(nil)
        let connected = await store.connectGithub(token: "synthetic-token", owner: "synthetic", repository: "jarvis-test")
        XCTAssertTrue(connected)
        XCTAssertNil(store.githubConnectionError)
    }

    @MainActor func testChangingDigestRestartsPaginationInsteadOfCombiningVersions() async {
        let wire = ProjectsWire(), store = ProductProjectsStore()
        store.configure(request: { try await wire.request($0, $1) })
        store.setScope(ProjectsFixture.scope); await store.refresh(); await store.inspectSelected()
        XCTAssertEqual(store.inspect?.offset, 0)
        await wire.changeState(); await store.loadMoreChanges()
        XCTAssertEqual(store.inspect?.offset, 0)
        XCTAssertEqual(store.inspect?.stateDigest, String(repeating: "f", count: 64))
        XCTAssertTrue(store.notice?.contains("reinició") == true)
        let reads = await wire.count("product.projects", kind: "inspect"); XCTAssertEqual(reads, 3)
    }

    @MainActor func testLateInspectionCannotAppearUnderAnotherSelectedProject() async {
        let wire = ProjectsWire(), store = ProductProjectsStore()
        store.configure(request: { try await wire.request($0, $1) })
        store.setScope(ProjectsFixture.scope); await store.refresh(); await wire.holdNextInspection()
        let first = Task { await store.inspectSelected() }
        for _ in 0..<1000 { if await wire.isHolding { break }; await Task.yield() }
        let holding = await wire.isHolding; XCTAssertTrue(holding)
        store.select(ProjectsFixture.second); await wire.release(); await first.value
        XCTAssertNil(store.inspect)
        await store.inspectSelected()
        XCTAssertEqual(store.inspect?.project.id, ProjectsFixture.second)
    }

    @MainActor func testLostOperationStartOnlyInspectsOriginalRequestWithoutReplay() async throws {
        let wire = ProjectsWire(), store = ProductProjectsStore()
        store.configure(request: { try await wire.request($0, $1) })
        store.setScope(ProjectsFixture.scope); await store.refresh(); await wire.loseStartResponse()
        let started = await store.register(path: "/synthetic/explicit-selection", name: "Selección sintética")
        XCTAssertNil(started); XCTAssertTrue(store.responseUnconfirmed)
        let id = try XCTUnwrap(store.pendingRequestID)
        await store.refresh(); await store.refresh()
        XCTAssertEqual(store.pendingRunID, id)
        let writes = await wire.count("product.tool.start"), reads = await wire.count("product.tool.result")
        XCTAssertEqual(writes, 1); XCTAssertEqual(reads, 2)
    }
}

final class RegisteredCatalogTreeTests: XCTestCase {
    func testOnlyActiveProjectWithSameRootIdentityAndScopeGetsGitLabel() throws {
        let row = ProjectsFixture.row()
        let folder = "/synthetic/selected-workspace"
        func ids(root: String, inode: Int = 2, temporary: Bool = false, archived: Bool = false) throws -> Set<String> {
            let pin = CoordinationFixture.replacing(row["pin"], [
                "root": .string(root), "root_identity": .array([.number(1), .number(Double(inode))])
            ])
            let project = CoordinationFixture.replacing(row, [
                "pin": pin, "archived": .bool(archived), "temporary": .bool(temporary)
            ])
            let value = CoordinationFixture.replacing(CoordinationFixture.snapshot(), ["projects": .array([project])])
            return try ProductCoordinationSnapshot(value, expectedScope: CoordinationFixture.scope).gitWorkspaceIDs
        }
        XCTAssertEqual(try ids(root: folder), [CoordinationFixture.workspace])
        XCTAssertTrue(try ids(root: folder, inode: 3).isEmpty)
        XCTAssertTrue(try ids(root: folder + "-copy").isEmpty)
        XCTAssertTrue(try ids(root: folder, temporary: true).isEmpty)
        XCTAssertTrue(try ids(root: folder, archived: true).isEmpty)
    }
}
