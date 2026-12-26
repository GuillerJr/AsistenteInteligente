import DesktopCore
import Foundation
import UserNotifications
import XCTest
@testable import JarvisApp

/// No real notification center, permission request, user data or wall-clock sleeps.
@MainActor private final class SyntheticNoticeCenter: MacDeviceNoticeCenter {
    enum Step: Equatable { case permission, check, submit, poll, pause }
    var access = MacNoticeAccess.allowed
    var current = true
    var observedAt: Int?
    var submissionError: Error?
    var onStep: (Step, SyntheticNoticeCenter) -> Void = { _, _ in }
    private(set) var steps: [Step] = []
    private(set) var submitted: [String] = []
    private(set) var withdrawn: [String] = []
    private(set) var polls = 0

    func record(_ step: Step) {
        steps.append(step)
        onStep(step, self)
    }

    func noticeAccess() async -> MacNoticeAccess {
        record(.permission)
        return access
    }

    func submitNotice(identifier: String, title: String, body: String) async throws {
        XCTAssertEqual(title, "Aviso de prueba")
        XCTAssertEqual(body, "Prueba de nodo")
        submitted.append(identifier)
        record(.submit)
        if let submissionError { throw submissionError }
    }

    func deliveredNoticeIDs() async -> Set<String> {
        polls += 1
        record(.poll)
        var ids: Set<String> = ["jarvis.product.otra", "jarvis.device.otra"]
        if let id = submitted.last {
            ids.insert(id + "-otro")
            if polls == observedAt { ids.insert(id) }
        }
        return ids
    }

    func withdrawPendingNotice(identifier: String) { withdrawn.append(identifier) }

    func send(title: String = "Aviso de prueba", body: String = "Prueba de nodo",
              check: @MainActor () throws -> Void = {}) async throws {
        let notice = MacDeviceNotice(center: self, pause: { self.record(.pause) })
        try await notice.send(title: title, body: body, check: {
            self.record(.check)
            try check()
        }, current: { self.current })
    }
}

final class MacDeviceNoticeTests: XCTestCase {
    @MainActor func testOnlyExplicitPermissionWithEnabledAlertsAdmitsDelivery() async {
        XCTAssertEqual(MacNoticeAccess(authorization: .authorized, alerts: .enabled), .allowed)
        let cases: [(UNAuthorizationStatus, UNNotificationSetting, MacNoticeAccess)] = [
            (.notDetermined, .enabled, .notRequested), (.denied, .enabled, .denied),
            (.provisional, .enabled, .denied), (.authorized, .disabled, .alertsOff),
            (.authorized, .notSupported, .alertsOff),
        ]
        for (authorization, alerts, expected) in cases {
            let center = SyntheticNoticeCenter()
            center.access = MacNoticeAccess(authorization: authorization, alerts: alerts)
            XCTAssertEqual(center.access, expected)
            do {
                try await center.send()
                XCTFail("La consulta de permisos debía impedir el aviso.")
            } catch {
                XCTAssertEqual(error as? MacNoticeFailure, .cannotSend(expected))
                XCTAssertEqual((error as? MacNoticeFailure)?.uncertain, false)
            }
            XCTAssertEqual(center.steps, [.permission])
            XCTAssertTrue(center.withdrawn.isEmpty)
        }
    }

    @MainActor func testInvalidNoticeDoesNotReadSettingsOrAuthorize() async {
        for (title, body) in [(" ", "Texto"), ("Aviso", "Uno\nDos"),
                              (String(repeating: "t", count: 81), "Texto"),
                              ("Aviso", String(repeating: "x", count: 501))] {
            let center = SyntheticNoticeCenter()
            do {
                try await center.send(title: title, body: body)
                XCTFail("Se aceptaron argumentos inválidos.")
            } catch { XCTAssertEqual(error as? RPCFailure, .invalidResponse) }
            XCTAssertTrue(center.steps.isEmpty)
        }
    }

    @MainActor func testRejectedCheckAndPermissionRevokedDuringCheckPreventSubmission() async {
        let rejected = SyntheticNoticeCenter()
        do {
            try await rejected.send { throw RPCFailure.disconnected }
            XCTFail("La comprobación fallida debe impedir el envío.")
        } catch { XCTAssertEqual(error as? RPCFailure, .disconnected) }
        XCTAssertEqual(rejected.steps, [.permission, .check])
        let revoked = SyntheticNoticeCenter()
        do {
            try await revoked.send { revoked.access = .denied }
            XCTFail("Se retiró el permiso antes del envío.")
        } catch { XCTAssertEqual(error as? MacNoticeFailure, .cannotSend(.denied)) }
        XCTAssertEqual(revoked.steps, [.permission, .check, .permission])
        XCTAssertTrue(revoked.withdrawn.isEmpty)
    }

    @MainActor func testExactIDAppearsOnThirdPollAndIsNeverReused() async throws {
        let center = SyntheticNoticeCenter()
        center.observedAt = 3
        try await center.send()
        XCTAssertEqual(center.steps, [.permission, .check, .permission, .submit,
                                     .poll, .pause, .poll, .pause, .poll, .permission])
        XCTAssertEqual(center.submitted.count, 1)
        center.observedAt = 4
        try await center.send()
        XCTAssertEqual(center.submitted.count, 2)
        XCTAssertEqual(Set(center.submitted).count, 2)
        XCTAssertTrue(center.submitted.allSatisfy { $0.hasPrefix("jarvis.device.") })
        XCTAssertTrue(center.withdrawn.isEmpty)
    }

    @MainActor func testAcceptanceAndUnrelatedDeliveriesNeverConfirmTheNotice() async {
        let center = SyntheticNoticeCenter()
        do {
            try await center.send()
            XCTFail("La aceptación no acredita la entrega.")
        } catch {
            XCTAssertEqual(error as? MacNoticeFailure, .deliveryUnconfirmed)
            XCTAssertEqual((error as? MacNoticeFailure)?.uncertain, true)
        }
        XCTAssertEqual(center.polls, 10)
        XCTAssertEqual(center.submitted.count, 1)
        XCTAssertEqual(center.withdrawn, center.submitted)
    }

    @MainActor func testPrivateSubmissionErrorIsUncertainAndOnlyOwnPendingNoticeIsWithdrawn() async {
        let center = SyntheticNoticeCenter()
        let marker = "DETALLE PRIVADO SIMULADO"
        center.submissionError = NSError(domain: "qa.local", code: 77,
                                         userInfo: [NSLocalizedDescriptionKey: marker])
        do {
            try await center.send()
            XCTFail("El fallo de envío no puede confirmar la entrega.")
        } catch {
            XCTAssertEqual(error as? MacNoticeFailure, .submissionUnconfirmed)
            XCTAssertEqual((error as? MacNoticeFailure)?.uncertain, true)
            XCTAssertFalse(error.localizedDescription.contains(marker))
        }
        XCTAssertEqual(center.polls, 0)
        XCTAssertEqual(center.submitted.count, 1)
        XCTAssertEqual(center.withdrawn, center.submitted)
    }

    @MainActor func testCancellationBeforeDuringAndAfterSubmissionNeverProducesSuccess() async {
        for stage in [SyntheticNoticeCenter.Step.permission, .check, .submit, .poll, .pause] {
            let center = SyntheticNoticeCenter()
            center.observedAt = stage == .pause ? 2 : 1
            center.onStep = { step, _ in
                if step == stage { withUnsafeCurrentTask { $0?.cancel() } }
            }
            let job = Task { @MainActor in try await center.send() }
            let before = stage == .permission || stage == .check
            do {
                try await job.value
                XCTFail("La tarea cancelada no puede confirmar la entrega.")
            } catch {
                if before { XCTAssertTrue(error is CancellationError) }
                else { XCTAssertEqual(error as? MacNoticeFailure, .deliveryUnconfirmed) }
            }
            XCTAssertTrue(job.isCancelled)
            XCTAssertEqual(center.submitted.count, before ? 0 : 1)
            XCTAssertEqual(center.withdrawn, center.submitted)
        }
    }

    @MainActor func testStaleClaimOrPermissionLostWhileObservingDiscardsTheExactID() async {
        for revoke in [true, false] {
            let center = SyntheticNoticeCenter()
            center.observedAt = 2
            center.onStep = { stage, source in
                if stage == .poll, source.polls == 2 {
                    if revoke { source.access = .alertsOff } else { source.current = false }
                }
            }
            do {
                try await center.send()
                XCTFail("El identificador coincidente ya no es suficiente.")
            } catch { XCTAssertEqual(error as? MacNoticeFailure, .deliveryUnconfirmed) }
            XCTAssertEqual(center.polls, 2)
            XCTAssertEqual(center.submitted.count, 1)
            XCTAssertEqual(center.withdrawn, center.submitted)
        }
    }
}
