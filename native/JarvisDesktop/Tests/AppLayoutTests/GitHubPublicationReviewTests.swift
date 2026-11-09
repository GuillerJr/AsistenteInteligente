import XCTest
@testable import JarvisApp

final class GitHubPublicationReviewTests: XCTestCase {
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
