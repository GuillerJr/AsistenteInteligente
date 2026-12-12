import XCTest
@testable import JarvisApp

final class GitHubPublicationReviewTests: XCTestCase {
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
