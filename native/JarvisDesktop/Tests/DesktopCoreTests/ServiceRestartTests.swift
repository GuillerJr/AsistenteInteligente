import Darwin
import Foundation
import XCTest
@testable import DesktopCore

private let session = String(repeating: "1", count: 32)
private let oldProfile = String(repeating: "2", count: 32)
private let newProfile = String(repeating: "3", count: 32)
private let restartFields: [String: RPCValue] = [
    "request_id": .string(String(repeating: "4", count: 32)), "session_id": .string(session),
    "run_id": .string(String(repeating: "5", count: 32)), "profile_id": .string(oldProfile),
    "generation": .number(7), "pid": .number(41801),
]

private func status(_ root: RPCValue, profile: String = oldProfile, generation: Int = 7) throws -> LocalProfileStatus {
    try LocalProfileStatus(.object([
        "profile_id": .string(profile), "generation": .number(Double(generation)), "root_identity": root,
        "restore_admission": .null, "provider_choice": .object([
            "required": .bool(false), "selected": .bool(true), "query_status_allowed": .bool(true), "revision": .number(1),
        ]),
    ]))
}

private actor RestartTransport {
    var methods: [String] = []
    var claimError: RPCFailure?
    var claimReply: RPCValue?
    func failOnce(_ error: RPCFailure) { claimError = error }
    func replaceReply(_ value: RPCValue) { claimReply = value }
    func call(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        methods.append(method)
        switch method {
        case "gateway.service_restart.status":
            XCTAssertEqual(params, ["session_id": .string(session)])
            return .object(["request": .object(restartFields)])
        case "gateway.service_restart.claim":
            XCTAssertEqual(params, restartFields)
            if let claimError { self.claimError = nil; throw claimError }
            return claimReply ?? .object(["request": .object(params), "draining": .bool(true)])
        case "gateway.service_restart.dismiss":
            XCTAssertEqual(params, restartFields)
            return .object(["dismissed": .bool(true)])
        default: throw RPCFailure.invalidResponse
        }
    }
}

@MainActor private final class RestartFixture {
    let root: RPCValue
    let options: LaunchOptions
    let old = SyntheticServiceChild(41801)
    let next = SyntheticServiceChild(41802)
    let transport = RestartTransport()
    var now = ContinuousClock.now
    var elapsed: TimeInterval = 0
    var launches = 0
    lazy var client = ServiceRestartClient(request: { [transport] in try await transport.call($0, $1) },
                                           now: { [unowned self] in self.now })
    lazy var service = ServiceProcess(makeChild: { [old] _ in old }, now: { [unowned self] in self.elapsed },
                                      sleep: { [unowned self] in self.elapsed += $0 }, gracePeriod: 0.1)
    lazy var successor = ServiceProcess(makeChild: { [unowned self] _ in self.launches += 1; return self.next },
                                        now: { 0 }, sleep: { _ in throw CancellationError() }, gracePeriod: 1)
    lazy var gate = ProfileHandoffGate(makeSuccessor: { [unowned self] in self.successor })

    init(path: String) throws {
        var info = stat()
        guard lstat(path, &info) == 0 else { throw RPCFailure.configuration }
        root = .object(["device": .string(String(info.st_dev)), "inode": .string(String(info.st_ino))])
        options = LaunchOptions(python: "/synthetic-python", source: "/synthetic-source",
                                state: path, codex: "/synthetic-codex", providerState: path + "/test-provider")
        old.exitOnTerm = .init(status: 0, wasSignalled: false)
        try service.start(options)
        try service.confirmReadyProfile(options)
    }

    func ticket() async throws -> ServiceRestartRequest {
        let ticket = try await client.status(sessionID: session, origin: status(root),
                                              predecessor: XCTUnwrap(service.ownedIdentity))
        return try XCTUnwrap(ticket)
    }

    func claim() async throws -> ServiceRestartAcknowledgment {
        let request = try await ticket()
        return try await client.claim(request)
    }

    func transfer(_ ack: ServiceRestartAcknowledgment,
                  beforeStop: @MainActor () -> Void = {},
                  afterStop: @MainActor () -> Void = {},
                  pid: Int = 41802, profile: String = newProfile, generation: Int = 3,
                  final: LocalProfileStatus? = nil) async throws {
        try await gate.restart(acknowledgment: ack, source: options, origin: status(root), service: service,
            retireAndStop: {
                beforeStop()
                _ = await self.service.stop()
                afterStop()
                return self.service.lastStopReport
            }, start: { options, successor in
                XCTAssertEqual(self.old.signals, [SIGTERM])
                XCTAssertNil(self.service.ownedIdentity)
                XCTAssertEqual(options, self.options)
                XCTAssertTrue(successor === self.successor)
                try await successor.startVerified(options)
                try successor.confirmReadyProfile(options)
                try await successor.confirmRestartIdentity(options) { method, params in
                    XCTAssertEqual(method, "gateway.service_restart.identity")
                    XCTAssertTrue(params.isEmpty)
                    return .object(["profile_id": .string(profile), "generation": .number(Double(generation)),
                                    "pid": .number(Double(pid))])
                }
                return try final ?? status(self.root, profile: newProfile, generation: generation)
            })
    }
}

final class ServiceRestartTests: XCTestCase {
    @MainActor private func fixture() throws -> RestartFixture {
        let path = "/private/tmp/jarvis-restart-" + UUID().uuidString
        try FileManager.default.createDirectory(atPath: path, withIntermediateDirectories: false,
                                                attributes: [.posixPermissions: 0o700])
        addTeardownBlock { try FileManager.default.removeItem(atPath: path) }
        let descriptor = Darwin.open(path + "/profile.lock", O_RDWR | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)
        guard descriptor >= 0 else { throw RPCFailure.configuration }
        Darwin.close(descriptor)
        return try RestartFixture(path: path)
    }

    @MainActor private func reject(_ expected: RPCFailure, _ operation: @MainActor () async throws -> Void) async {
        do { try await operation(); XCTFail("Se admitió una operación inválida") }
        catch { XCTAssertEqual(error as? RPCFailure, expected) }
    }

    @MainActor private func rejectTransition(_ expected: ServiceProcessFailure,
                                            _ operation: @MainActor () async throws -> Void) async {
        do { try await operation(); XCTFail("Se admitió una transición inválida") }
        catch { XCTAssertEqual(error as? ServiceProcessFailure, expected) }
    }

    @MainActor func testSignedOwnerStatusRequiresExactRequestAndLocalScope() async throws {
        let fixture = try fixture()
        let source = try status(fixture.root)
        let owner = try XCTUnwrap(fixture.service.ownedIdentity)
        let empty = ServiceRestartClient(request: { _, _ in .object(["request": .null]) })
        let none = try await empty.status(sessionID: session, origin: source, predecessor: owner)
        XCTAssertNil(none)
        let invalid: [String: RPCValue] = [
            "session_id": .string(newProfile), "run_id": .string(String(repeating: "A", count: 32)),
            "request_id": .string("invalid"), "profile_id": .string(newProfile), "generation": .number(8),
            "pid": .number(41802), "extra": .null,
        ]
        for (key, value) in invalid {
            let changed = restartFields.merging([key: value]) { _, new in new }
            let client = ServiceRestartClient(request: { _, _ in .object(["request": .object(changed)]) })
            await reject(.invalidResponse) {
                _ = try await client.status(sessionID: session, origin: source, predecessor: owner)
            }
        }
        XCTAssertTrue(fixture.old.signals.isEmpty)
    }

    @MainActor func testDismissAndUnknownClaimAreNeverResent() async throws {
        for dismiss in [true, false] {
            let fixture = try fixture()
            let ticket = try await fixture.ticket()
            if dismiss {
                try await fixture.client.dismiss(ticket)
            } else {
                await fixture.transport.failOnce(.disconnected)
                await reject(.disconnected) { _ = try await fixture.client.claim(ticket) }
            }
            await reject(.configuration) { _ = try await fixture.client.claim(ticket) }
            await reject(.configuration) { try await fixture.client.dismiss(ticket) }
            let methods = await fixture.transport.methods
            XCTAssertEqual(methods, ["gateway.service_restart.status",
                                     dismiss ? "gateway.service_restart.dismiss" : "gateway.service_restart.claim"])
            XCTAssertTrue(fixture.old.signals.isEmpty)
        }
    }

    @MainActor func testOnlyExplicitBusyRefusalAllowsAnotherManualClaim() async throws {
        let fixture = try fixture()
        let ticket = try await fixture.ticket()
        let error = RPCFailure.remote(-32037, "profile_not_quiescent")
        await fixture.transport.failOnce(error)
        await reject(error) { _ = try await fixture.client.claim(ticket) }
        let methods = await fixture.transport.methods
        XCTAssertEqual(methods.count, 2)
        let ack = try await fixture.client.claim(ticket)
        try await fixture.transfer(ack)
        await reject(.configuration) { try await fixture.transfer(ack) }
        XCTAssertEqual(fixture.launches, 1)
        XCTAssertEqual(fixture.old.signals, [SIGTERM])
        XCTAssertTrue(fixture.successor.isRunning)
        XCTAssertFalse(fixture.gate.inProgress)
    }

    @MainActor func testClaimRejectsChangedRunMissingDrainOrAdditionalData() async throws {
        let changed = restartFields.merging(["run_id": .string(newProfile)]) { _, new in new }
        for reply in [RPCValue.object(["request": .object(changed), "draining": .bool(true)]),
                      .object(["request": .object(restartFields), "draining": .bool(false)]),
                      .object(["request": .object(restartFields), "draining": .bool(true), "extra": .null])] {
            let fixture = try fixture()
            await fixture.transport.replaceReply(reply)
            await reject(.invalidResponse) { _ = try await fixture.claim() }
            XCTAssertTrue(fixture.old.signals.isEmpty)
        }
    }

    @MainActor func testExpiredClaimOrDelayedNativeCleanupCannotSignal() async throws {
        let first = try fixture()
        let expired = try await first.claim()
        first.now = first.now.advanced(by: .seconds(8))
        await reject(.disconnected) { try await first.transfer(expired) }
        XCTAssertTrue(first.old.signals.isEmpty)
        let second = try fixture()
        let ack = try await second.claim()
        await rejectTransition(.cleanupUnconfirmed) {
            try await second.transfer(ack, beforeStop: { second.now = second.now.advanced(by: .seconds(8)) })
        }
        XCTAssertTrue(second.old.signals.isEmpty)
        XCTAssertTrue(second.service.isRunning)
        XCTAssertEqual(second.launches, 0)
    }

    @MainActor func testNoForcedTerminationOrLaunchAfterTimeoutOrUncleanExit() async throws {
        for stalls in [false, true] {
            let fixture = try fixture()
            fixture.old.exitOnTerm = stalls ? nil : .init(status: 1, wasSignalled: false)
            let ack = try await fixture.claim()
            await rejectTransition(.cleanupUnconfirmed) { try await fixture.transfer(ack) }
            if stalls {
                _ = await fixture.service.stop()
                XCTAssertTrue(fixture.service.requiresCleanupConfirmation)
            }
            XCTAssertEqual(fixture.old.signals, [SIGTERM])
            XCTAssertEqual(fixture.launches, 0)
        }
    }

    @MainActor func testMatchingPIDWithoutMatchingOwnerCannotSignifyOwnership() async throws {
        let fixture = try fixture()
        let wrongOwner = ServiceOwnerIdentity(ownerID: UUID(), processIdentifier: fixture.old.processIdentifier)
        let candidate = try await fixture.client.status(sessionID: session, origin: status(fixture.root), predecessor: wrongOwner)
        let ack = try await fixture.client.claim(XCTUnwrap(candidate))
        await rejectTransition(.recoveryContextChanged) { try await fixture.transfer(ack) }
        XCTAssertTrue(fixture.old.signals.isEmpty)
        XCTAssertEqual(fixture.launches, 0)
    }

    @MainActor func testDifferentPhysicalProfileDuringNativeCleanupPreventsSignal() async throws {
        let fixture = try fixture()
        let ack = try await fixture.claim()
        let original = fixture.options.state
        let moved = original + ".original"
        await rejectTransition(.cleanupUnconfirmed) {
            try await fixture.transfer(ack, beforeStop: {
                do {
                    try FileManager.default.moveItem(atPath: original, toPath: moved)
                    self.addTeardownBlock { try FileManager.default.removeItem(atPath: moved) }
                    try FileManager.default.createDirectory(atPath: original, withIntermediateDirectories: false,
                                                            attributes: [.posixPermissions: 0o700])
                    XCTAssertTrue(FileManager.default.createFile(atPath: original + "/profile.lock", contents: nil,
                                                                 attributes: [.posixPermissions: 0o600]))
                } catch { XCTFail("No se pudo sustituir el perfil sintético: \(error)") }
            })
        }
        XCTAssertTrue(fixture.old.signals.isEmpty)
        XCTAssertEqual(fixture.launches, 0)
    }

    @MainActor func testBusyLeaseOrReplacementOfLeaseAfterTerminationPreventsLaunch() async throws {
        for replaced in [false, true] {
            let fixture = try fixture()
            let path = fixture.options.state + "/profile.lock"
            let lease = Darwin.open(path, O_RDWR | O_NOFOLLOW)
            guard lease >= 0 else { throw RPCFailure.configuration }
            defer { Darwin.close(lease) }
            XCTAssertEqual(flock(lease, LOCK_EX | LOCK_NB), 0)
            let ack = try await fixture.claim()
            await rejectTransition(replaced ? .recoveryContextChanged : .recoveryResourcesBusy) {
                try await fixture.transfer(ack, afterStop: {
                    if replaced {
                        XCTAssertEqual(Darwin.rename(path, path + ".retained"), 0)
                        let other = Darwin.open(path, O_RDWR | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)
                        XCTAssertGreaterThanOrEqual(other, 0)
                        if other >= 0 { Darwin.close(other) }
                    }
                })
            }
            XCTAssertEqual(fixture.launches, 0)
        }
    }

    @MainActor func testSuccessorRequiresDistinctPIDFreshProfileAndSamePhysicalRoot() async throws {
        for (pid, profile) in [(41801, newProfile), (41802, oldProfile)] {
            let fixture = try fixture()
            let ack = try await fixture.claim()
            await reject(.invalidResponse) { try await fixture.transfer(ack, pid: pid, profile: profile) }
            XCTAssertEqual(fixture.launches, 1)
            XCTAssertTrue(fixture.successor.isRunning)
        }
        for otherRoot in [false, true] {
            let fixture = try fixture()
            let root = otherRoot ? RPCValue.object(["device": .string("1"), "inode": .string("2")]) : fixture.root
            let wrong = try status(root, profile: newProfile, generation: otherRoot ? 3 : 2)
            let ack = try await fixture.claim()
            await rejectTransition(.recoveryContextChanged) { try await fixture.transfer(ack, final: wrong) }
            XCTAssertEqual(fixture.launches, 1)
        }
    }
}
