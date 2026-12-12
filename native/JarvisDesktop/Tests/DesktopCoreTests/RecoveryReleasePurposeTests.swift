import Foundation
import XCTest
@testable import DesktopCore

final class RecoveryReleasePurposeTests: XCTestCase {
    private func retained(_ changes: [String: RPCValue] = [:], candidates: [RPCValue]? = nil) -> RPCValue {
        var fields: [String: RPCValue] = [
            "install_root": .string("/private/tmp/JarvisFixture"), "current_key": .string("v3"),
            "previous_key": .string("v2"), "interrupted": .number(1),
            "candidates": .array(candidates ?? [candidate("v1")])
        ]
        fields.merge(changes) { _, changed in changed }
        return .object(["retained": .object(fields)])
    }

    private func candidate(_ key: String, changes: [String: RPCValue] = [:]) -> RPCValue {
        let fields: [String: RPCValue] = [
            "version_key": .string(key), "manifest_sha256": .string(RecoveryFixture.hash),
            "files": .number(3), "bytes": .number(400)
        ]
        return .object(fields.merging(changes) { _, changed in changed })
    }

    func testRetainedInventoryRejectsProtectedDuplicateAndUnboundCandidates() throws {
        let inventory = try RecoveryRetainedReleases(retained())
        XCTAssertEqual(inventory.interrupted, 1)
        let entry = try XCTUnwrap(inventory.candidates.first)
        XCTAssertTrue(inventory.canRetire(entry))
        let empty = try RecoveryRetainedReleases(retained(["previous_key": .null], candidates: []))
        XCTAssertFalse(empty.canRetire(entry))
        for key in ["v3", "V3", "v2", "../v1", ".retiring", "old/v1", "v1\n"] {
            XCTAssertThrowsError(try RecoveryRetainedReleases(retained(candidates: [candidate(key)])))
        }
        for invalid in [
            retained(["current_key": .string("v2")]), retained(["install_root": .string("/bad/../root")]),
            retained(["interrupted": .number(-1)]), retained(["interrupted": .number(17)]),
            retained(["previous_key": .null]), retained(["paths": .array([])]),
            retained(candidates: [candidate("v1"), candidate("V1")]),
            retained(candidates: (10...24).map { candidate("v\($0)") }),
            retained(candidates: [candidate("v1", changes: ["bytes": .number(268_435_457)])]),
            retained(candidates: [candidate("v1", changes: ["files": .number(0)])]),
            retained(candidates: [candidate("v1", changes: ["manifest_sha256": .string("x")])]),
            retained(candidates: [candidate("v1", changes: ["private_path": .string("/unknown")])])
        ] {
            XCTAssertThrowsError(try RecoveryRetainedReleases(invalid))
        }
    }

    func testRetirementProtectsRunningBundleAndExecutableByComponent() {
        let base = "/private/tmp/JarvisFixture/releases/"
        let app = URL(fileURLWithPath: base + "v1/app/Jarvis.app", isDirectory: true)
        let binary = URL(fileURLWithPath: base + "v2/app/Jarvis.app/Contents/MacOS/Jarvis")
        for key in ["v1", "V1", "v2"] {
            XCTAssertTrue(RecoveryRetainedReleases.containsRunningBundle(base + key, bundle: app, executable: binary))
        }
        XCTAssertFalse(RecoveryRetainedReleases.containsRunningBundle(base + "v", bundle: app, executable: binary))
    }

    func testRetirementRequiresNewJournalPurposeWithoutInvalidatingOlderProfiles() throws {
        let purposes = ["release.retire.apply", "release.rollback.apply", "release.update.apply"]
        XCTAssertEqual(try RecoveryReleaseDetails.maintenancePurposes(.array(purposes.map(RPCValue.string))), purposes)
        XCTAssertThrowsError(try RecoveryReleaseDetails.maintenancePurposes(.array([.string("release.retire.apply")])))
        let old = Array(purposes.dropFirst())
        XCTAssertEqual(try RecoveryReleaseDetails.maintenancePurposes(.array(old.map(RPCValue.string))), old)
    }

    func testReleaseAndProfilePinsRecognizeOnlyTheTypedNewChannelEffect() throws {
        let purposes = ["release.rollback.apply", "release.update.apply", "telegram.restore.reconcile"]
        let valid = RPCValue.array(purposes.map(RPCValue.string))
        XCTAssertEqual(try RecoveryReleaseDetails.maintenancePurposes(valid), purposes)
        for invalid in [
            RPCValue.array(purposes.reversed().map(RPCValue.string)),
            .array((purposes + ["telegram.restore.reconcile"]).map(RPCValue.string)),
            .array((purposes + ["telegram.restore.pairing.confirm"]).sorted().map(RPCValue.string)),
            .array((purposes + ["telegram.unknown"]).sorted().map(RPCValue.string)),
            .array([.string("telegram.restore.reconcile")]),
        ] {
            XCTAssertThrowsError(try RecoveryReleaseDetails.maintenancePurposes(invalid))
        }
    }
}
