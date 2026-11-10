import Foundation
import XCTest
@testable import DesktopCore
@testable import JarvisApp

private enum PDFApprovalFixture {
    static let scope = SessionScope(sessionID: String(repeating: "a", count: 32), temporary: false)
    static let run = String(repeating: "b", count: 32)
    static let attachmentID = String(repeating: "c", count: 32)
    static let hash = String(repeating: "d", count: 64)
    static let url = "https://docs.example.com/pdfs/nota%20exacta.pdf"
    static let inspect = ["attachment_id": RPCValue.string(attachmentID), "sha256": .string(hash)]

    static func operation(_ arguments: [String: RPCValue], tool: String = "pdf") -> RPCValue {
        let json = ManagementValidation.json(.object(arguments))
        return .object(["approval_id": .string(String(repeating: "e", count: 32)),
                        "session_id": .string(scope.sessionID), "temporary": .bool(scope.temporary),
                        "run_id": .string(run), "tool_name": .string(tool), "arguments_json": .string(json),
                        "digest": .string(ManagementValidation.digest(json)),
                        "expires_at": .number(Date().addingTimeInterval(90).timeIntervalSince1970)])
    }

    static func attachment(source: String = "public_pdf", url: String? = PDFApprovalFixture.url) -> RPCValue {
        var row: [String: RPCValue] = [
            "format": .string("jarvis-attachment/2"), "attachment_id": .string(attachmentID),
            "session_id": .string(scope.sessionID), "workspace_id": .string(hash),
            "temporary": .bool(scope.temporary), "name": .string("nota.pdf"),
            "mime": .string("application/pdf"), "kind": .string("pdf"), "byte_length": .number(100),
            "sha256": .string(hash), "source": .string(source), "revoked": .bool(false),
            "imported_at_unix_ms": .number(10), "catalog_sequence": .number(1),
            "ingress_run_id": .string(run), "source_kind": .string("document"),
        ]
        if let url { row["source_url"] = .string(url) }
        return .object(row)
    }
}

private actor PDFApprovalWire {
    let card: RPCValue
    var attachment: RPCValue
    private var recorded: [[String: RPCValue]] = []

    init(card: RPCValue, attachment: RPCValue) { self.card = card; self.attachment = attachment }

    func replaceAttachment(_ row: RPCValue) { attachment = row }
    func decisions() -> [[String: RPCValue]] { recorded }

    func request(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        switch method {
        case "approvals.list":
            return .object(["approvals": .array(recorded.isEmpty ? [card] : [])])
        case "media.list":
            return .object(["attachments": .array([attachment])])
        case "approvals.decide":
            recorded.append(params)
            return .object(["accepted": .bool(true)])
        default: throw RPCFailure.invalidResponse
        }
    }
}

final class PDFApprovalTests: XCTestCase {
    @MainActor private func fixture(_ card: RPCValue, attachment: RPCValue = PDFApprovalFixture.attachment())
        async throws -> (AccessStore, PDFApprovalWire, ApprovalOperation) {
        let wire = PDFApprovalWire(card: card, attachment: attachment)
        let store = AccessStore(request: { try await wire.request($0, $1) })
        store.setContext(PDFApprovalFixture.scope)
        store.refreshCapabilities(.object(["tools": .bool(true)]))
        try await store.refreshApprovals(runID: PDFApprovalFixture.run)
        return (store, wire, try XCTUnwrap(store.approvals.first))
    }

    @MainActor func testDownloadShowsTheExactURLAndOnlyAcceptsOneUseApproval() async throws {
        let card = PDFApprovalFixture.operation(["url": .string(PDFApprovalFixture.url)])
        let (store, wire, operation) = try await fixture(card)
        XCTAssertEqual(operation.pdfDownloadReview?.url, PDFApprovalFixture.url)
        XCTAssertTrue(store.mayApprove(operation))
        XCTAssertTrue(store.requiresFreshApproval(operation))
        await store.decide(operation, allow: true, remember: "session")
        await store.decide(operation, allow: true, remember: "always")
        let remembered = await wire.decisions()
        XCTAssertTrue(remembered.isEmpty)
        await store.decide(operation, allow: true)
        let decisions = await wire.decisions()
        XCTAssertEqual(decisions, [operation.decision(allow: true)])
        XCTAssertNil(decisions.first?["destination_digest"])
        XCTAssertNil(decisions.first?["remember"])
    }

    @MainActor func testInvalidURLOrArgumentsDisableAllowButCanBeRejected() async throws {
        let invalidURLs = [
            "http://docs.example.com/a.pdf", "https://docs.example.com",
            "https://DOCS.example.com/a.pdf", "https://docs.example.com:443/a.pdf",
            "https://docs.example.com/a.pdf?token=synthetic", "https://docs.example.com/a.pdf#page=1",
            "https://synthetic@docs.example.com/a.pdf", "https://127.0.0.1/a.pdf",
            "https://[::1]/a.pdf", "https://docs.internal/a.pdf",
            "https://docs.example.com/a b.pdf", "https://docs.example.com/a%2x.pdf",
        ]
        let invalid = invalidURLs.map { ["url": RPCValue.string($0)] }
            + [["url": .string(PDFApprovalFixture.url), "inspect": .bool(true)], ["url": .null]]
        for arguments in invalid {
            let (store, wire, operation) = try await fixture(PDFApprovalFixture.operation(arguments))
            XCTAssertNil(operation.pdfDownloadReview)
            XCTAssertFalse(store.mayApprove(operation))
            await store.decide(operation, allow: true)
            let approvals = await wire.decisions()
            XCTAssertTrue(approvals.isEmpty)
            await store.decide(operation, allow: false)
            let denials = await wire.decisions()
            XCTAssertEqual(denials, [operation.decision(allow: false)])
        }
    }

    func testAttachmentOriginRequiresAValidPublicPDFManifest() throws {
        let original = PDFApprovalFixture.attachment()
        let file = try MediaAttachment(original)
        XCTAssertEqual(file.sourceURL, PDFApprovalFixture.url)
        XCTAssertEqual(file.ingressRunID, PDFApprovalFixture.run)
        XCTAssertNil(try MediaAttachment(PDFApprovalFixture.attachment(source: "composer", url: nil)).sourceURL)
        XCTAssertThrowsError(try MediaAttachment(PDFApprovalFixture.attachment(source: "composer")))
        XCTAssertThrowsError(try MediaAttachment(PDFApprovalFixture.attachment(url: nil)))
        XCTAssertThrowsError(try MediaAttachment(PDFApprovalFixture.attachment(url: "https://127.0.0.1/a.pdf")))
        var row = try XCTUnwrap(original.object)
        row["source_kind"] = .string("photo")
        XCTAssertThrowsError(try MediaAttachment(.object(row)))
    }

    @MainActor func testPublicInspectionShowsOriginAndRequiresSeparateFreshApproval() async throws {
        let card = PDFApprovalFixture.operation(PDFApprovalFixture.inspect, tool: "media_inspect")
        let (store, wire, operation) = try await fixture(card)
        XCTAssertTrue(store.mayApprove(operation))
        XCTAssertTrue(store.requiresFreshApproval(operation))
        XCTAssertTrue(store.mediaApprovalDetails[operation.id]?.text.contains(PDFApprovalFixture.url) == true)
        await store.decide(operation, allow: true, remember: "session")
        await store.decide(operation, allow: true, remember: "always")
        let remembered = await wire.decisions()
        XCTAssertTrue(remembered.isEmpty)
        let changedURL = "https://docs.example.com/revision.pdf"
        await wire.replaceAttachment(PDFApprovalFixture.attachment(url: changedURL))
        await store.decide(operation, allow: true)
        let stale = await wire.decisions()
        XCTAssertTrue(stale.isEmpty)
        XCTAssertTrue(store.mediaApprovalDetails[operation.id]?.text.contains(changedURL) == true)
        await store.decide(operation, allow: true)
        let decisions = await wire.decisions()
        XCTAssertEqual(decisions, [operation.decision(allow: true)])

        let local = PDFApprovalFixture.attachment(source: "composer", url: nil)
        let (localStore, _, localOperation) = try await fixture(card, attachment: local)
        XCTAssertTrue(localStore.mayApprove(localOperation))
        XCTAssertFalse(localStore.requiresFreshApproval(localOperation))
    }
}
