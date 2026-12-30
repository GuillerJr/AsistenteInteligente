import CryptoKit
import DesktopCore
import XCTest
@testable import JarvisApp

final class WorkspacePatchReviewTests: XCTestCase {
    private let digest = String(repeating: "a", count: 64)
    private let fileName = "muestra.bin"

    private func review(_ kind: String, _ fields: [String: RPCValue], create: Bool = false,
                        mixed: Bool = false) -> WorkspacePatchReview? {
        var args: [String: RPCValue] = [
            kind: .object(fields),
            "expected_sha256": .object([fileName: create ? .null : .string(digest)])
        ]
        if mixed { args["patch"] = .string("cambio adicional") }
        return WorkspacePatchReview(argumentsJSON: ManagementValidation.json(.object(args)))
    }

    @MainActor func testModeReviewDisclosesExactPermissionsAndRequiresFreshApproval() throws {
        XCTAssertTrue(AccessStore.requiresFreshApproval(WorkspacePatchReview.toolName))
        var fields: [String: RPCValue] = [
            "path": .string(fileName), "expected_permissions": .string("0640"),
            "old_mode": .string("100644"), "new_mode": .string("100755")
        ]
        let grant = try XCTUnwrap(review("git_mode", fields))
        XCTAssertTrue(grant.title.contains("dueño"))
        XCTAssertTrue(grant.detail.contains("0740"))
        XCTAssertTrue(grant.detail.contains(digest))
        XCTAssertTrue(grant.detail.contains("no ejecutará"))
        XCTAssertNil(review("git_mode", fields, mixed: true))
        fields["new_mode"] = .string("100644")
        XCTAssertNil(review("git_mode", fields))
        fields["old_mode"] = .string("100755")
        fields["expected_permissions"] = .string("0755")
        let revoke = try XCTUnwrap(review("git_mode", fields))
        XCTAssertTrue(revoke.title.contains("Retirar"))
        XCTAssertTrue(revoke.detail.contains("0644"))
        fields["expected_permissions"] = .string("4755")
        XCTAssertNil(review("git_mode", fields))
    }

    func testGitModeUsesOnlyOwnerExecutionWithoutClearingOtherBits() throws {
        for (current, final) in [("0641", "0741"), ("0650", "0750")] {
            var fields: [String: RPCValue] = [
                "path": .string(fileName), "expected_permissions": .string(current),
                "old_mode": .string("100644"), "new_mode": .string("100755")
            ]
            let grant = try XCTUnwrap(review("git_mode", fields))
            XCTAssertTrue(grant.title.contains("dueño"))
            XCTAssertTrue(grant.detail.contains(current))
            XCTAssertTrue(grant.detail.contains(final))
            fields["old_mode"] = .string("100755")
            fields["new_mode"] = .string("100644")
            XCTAssertNil(review("git_mode", fields))
        }
    }

    func testBytesReviewShowsBoundsWithoutEchoingPayloadAndRejectsExecution() throws {
        let final = String(repeating: "b", count: 64)
        var fields: [String: RPCValue] = [
            "path": .string(fileName), "expected_permissions": .string("0600"),
            "base64": .string("AP+A"), "offset": .number(7), "remove_bytes": .number(2),
            "result_sha256": .string(final)
        ]
        let patch = try XCTUnwrap(review("binary", fields))
        XCTAssertTrue(patch.detail.contains("byte 7"))
        XCTAssertTrue(patch.detail.contains("2 bytes"))
        XCTAssertTrue(patch.detail.contains("3 bytes"))
        XCTAssertTrue(patch.detail.contains(final))
        XCTAssertFalse(patch.detail.contains("AP+A"))
        XCTAssertNil(review("binary", fields, mixed: true))
        for permissions in ["0700", "0641", "0650"] {
            fields["expected_permissions"] = .string(permissions)
            XCTAssertNil(review("binary", fields))
        }
        fields["expected_permissions"] = .null
        XCTAssertNil(review("binary", fields, create: true))
        fields["offset"] = .number(0)
        fields["remove_bytes"] = .number(0)
        XCTAssertNotNil(review("binary", fields, create: true))
        fields["new_mode"] = .string("100755")
        XCTAssertNil(review("binary", fields, create: true))
    }

    func testSpliceAndModeShowSeparateReviewsForTheSameBytes() throws {
        let path = "mi muestra.bin"
        func hash(_ bytes: [UInt8]) -> String {
            SHA256.hash(data: Data(bytes)).map { String(format: "%02x", $0) }.joined()
        }
        let before = hash([65, 66, 67, 68]), after = hash([65, 0, 255, 128, 68])
        let splice = try XCTUnwrap(WorkspacePatchReview(argumentsJSON: ManagementValidation.json(.object([
            "expected_sha256": .object([path: .string(before)]),
            "binary": .object(["path": .string(path), "expected_permissions": .string("0640"),
                               "offset": .number(1), "remove_bytes": .number(2),
                               "base64": .string("AP+A"), "result_sha256": .string(after)])
        ]))))
        XCTAssertEqual(splice.approvalButtonTitle, "Aplicar parche")
        XCTAssertEqual(splice.detail, """
        Archivo · \(path)
        SHA-256 inicial esperado · \(before)
        Permisos esperados · 0640
        Desde el byte 1 (base 0) · Quitar 2 bytes · Insertar 3 bytes
        SHA-256 final esperado · \(after)
        Permisos finales · 0640 · Sin ejecución
        """)
        let mode = try XCTUnwrap(WorkspacePatchReview(argumentsJSON: ManagementValidation.json(.object([
            "expected_sha256": .object([path: .string(after)]),
            "git_mode": .object(["path": .string(path), "expected_permissions": .string("0640"),
                                 "old_mode": .string("100644"), "new_mode": .string("100755")])
        ]))))
        XCTAssertEqual(mode.approvalButtonTitle, "Cambiar permisos")
        XCTAssertTrue(mode.detail.contains("SHA-256 inicial esperado · \(after)"))
        XCTAssertFalse(mode.detail.contains(before))
        XCTAssertTrue(mode.detail.contains("Permisos esperados · 0640"))
        XCTAssertTrue(mode.detail.contains("Permisos finales · 0740"))
        XCTAssertTrue(mode.detail.contains("no ejecutará"))
    }

    func testBinaryReviewUsesDecodedLengthAtTheFileLimit() throws {
        var fields: [String: RPCValue] = [
            "path": .string(fileName), "expected_permissions": .string("0600"),
            "base64": .string("QUI="), "offset": .number(31_999), "remove_bytes": .number(0),
            "result_sha256": .string(digest)
        ]
        XCTAssertNil(review("binary", fields))
        fields["base64"] = .string("QQ==")
        let accepted = try XCTUnwrap(review("binary", fields))
        XCTAssertTrue(accepted.detail.contains("Insertar 1 byte\n"))
    }
}
