import CoreLocation
import Foundation
import XCTest
@testable import DesktopCore

/// Delivers only synthetic callbacks. No CLLocationManager, prompts or sensors.
@MainActor private final class LocationManagerFixture: MacLocationManaging {
    var authorizationStatus: CLAuthorizationStatus = .authorizedAlways
    weak var delegate: CLLocationManagerDelegate?
    var desiredAccuracy: CLLocationAccuracy = 0
    var onRequest: (() -> Void)?
    private(set) var requests = 0
    private(set) var stops = 0
    private(set) var prompts = 0

    func requestLocation() {
        requests += 1
        let callback = onRequest
        onRequest = nil
        Task { @MainActor in callback?() }
    }

    func stopUpdatingLocation() { stops += 1 }
    func requestWhenInUseAuthorization() { prompts += 1 }
}

final class MacDeviceLocationTests: XCTestCase {
    private static let now = Date(timeIntervalSince1970: 1_700_000_000)

    private static func sample(offset: TimeInterval = 0, accuracy: Double = 10,
                               latitude: Double = 0, longitude: Double = 0) -> CLLocation {
        CLLocation(coordinate: CLLocationCoordinate2D(latitude: latitude, longitude: longitude),
                   altitude: 0, horizontalAccuracy: accuracy, verticalAccuracy: 0,
                   timestamp: now.addingTimeInterval(offset))
    }

    @MainActor private func expectFailure(_ expected: MacLocationFailure, from reader: MacDeviceLocation,
                                          file: StaticString = #filePath, line: UInt = #line) async {
        do {
            _ = try await reader.read()
            XCTFail("La lectura debía fallar", file: file, line: line)
        } catch {
            XCTAssertEqual(error as? MacLocationFailure, expected, file: file, line: line)
        }
    }

    @MainActor func testServiceStateAndAuthorizationBeforeReadingDoNotTriggerPrompts() async {
        XCTAssertEqual(MacLocationAccess.resolve(.authorizedAlways, servicesEnabled: true), .granted)
        XCTAssertEqual(MacLocationAccess.resolve(.authorizedAlways, servicesEnabled: false), .disabled)
        let statuses: [(CLAuthorizationStatus, MacLocationAccess)] = [
            (.notDetermined, .notRequested), (.denied, .denied), (.restricted, .restricted),
        ]
        for (status, access) in statuses {
            XCTAssertEqual(MacLocationAccess.resolve(status, servicesEnabled: true), access)
            let manager = LocationManagerFixture()
            manager.authorizationStatus = status
            let reader = MacDeviceLocation(manager: manager, timeout: .milliseconds(100))
            await expectFailure(.access(access), from: reader)
            XCTAssertEqual(manager.requests, 0)
            XCTAssertEqual(manager.prompts, 0)
        }
    }

    @MainActor func testPermissionPromptIsSingleAndIgnoresLocationsUntilDecision() async {
        for status in [CLAuthorizationStatus.authorizedAlways, .denied, .restricted] {
            let manager = LocationManagerFixture()
            manager.authorizationStatus = .notDetermined
            let permission = MacDeviceLocation(manager: manager, timeout: .seconds(1))
            var events: [MacLocationAccess] = []
            permission.requestPermission { events.append(permission.access()) }
            permission.requestPermission { XCTFail("La solicitud pendiente ya tiene una respuesta registrada") }
            permission.authorizationChanged()
            permission.receive([Self.sample()], now: Self.now)
            permission.fail(.network)
            XCTAssertTrue(events.isEmpty)
            XCTAssertEqual(manager.prompts, 1)
            XCTAssertEqual(manager.requests, 1)
            XCTAssertEqual(manager.stops, 0)
            manager.authorizationStatus = status
            if status == .authorizedAlways {
                // A granted status alone must not turn the in-flight prompt into a read.
                await expectFailure(.service, from: permission)
            }
            permission.authorizationChanged()
            permission.authorizationChanged()
            permission.receive([Self.sample()], now: Self.now)
            let resolved = MacLocationAccess.resolve(status, servicesEnabled: true)
            XCTAssertEqual(events, [resolved])
            XCTAssertNil(manager.delegate)
            XCTAssertEqual(manager.stops, 1)
            permission.requestPermission { events.append(permission.access()) }
            XCTAssertEqual(events, [resolved, resolved])
            XCTAssertEqual(manager.prompts, 1)
            XCTAssertEqual(manager.requests, 1)
        }
    }

    @MainActor func testPromptWithNoDecisionCanBeRequestedAgainOnlyByTheOwner() async {
        let manager = LocationManagerFixture()
        manager.authorizationStatus = .notDetermined
        let permission = MacDeviceLocation(manager: manager)
        var events = 0
        await withCheckedContinuation { continuation in
            permission.requestPermission(wait: .milliseconds(5)) {
                events += 1
                continuation.resume()
            }
        }
        XCTAssertEqual(permission.access(), .notRequested)
        XCTAssertEqual(manager.prompts, 1)
        XCTAssertNil(manager.delegate)
        permission.requestPermission { events += 1 }
        XCTAssertEqual(manager.prompts, 2)
        manager.authorizationStatus = .denied
        permission.authorizationChanged()
        XCTAssertEqual(events, 2)
        XCTAssertEqual(manager.stops, 2)
    }

    @MainActor func testRevocationWhileWaitingOrAfterValidCallbackNeverReturnsCoordinates() async {
        for alreadyDelivered in [false, true] {
            let manager = LocationManagerFixture()
            let reader = MacDeviceLocation(manager: manager, timeout: .seconds(1))
            manager.onRequest = {
                if alreadyDelivered { reader.receive([Self.sample()], now: Self.now) }
                // Still on the main actor, before read() can resume.
                manager.authorizationStatus = .denied
                if !alreadyDelivered {
                    reader.authorizationChanged()
                    reader.receive([Self.sample()], now: Self.now)
                }
            }
            await expectFailure(.access(.denied), from: reader)
            XCTAssertEqual(manager.requests, 1)
            XCTAssertEqual(manager.stops, 1)
            XCTAssertNil(manager.delegate)
        }
    }

    @MainActor func testLastValidSampleWinsIncludingBothTimeAndAccuracyBoundaries() async throws {
        for (offset, accuracy) in [(-30.0, 0.0), (30.0, 100_000.0)] {
            let manager = LocationManagerFixture()
            let reader = MacDeviceLocation(manager: manager, timeout: .seconds(1))
            let selected = Self.sample(offset: offset, accuracy: accuracy)
            manager.onRequest = {
                reader.receive([Self.sample(), selected, Self.sample(offset: 31),
                                Self.sample(accuracy: -1)], now: Self.now)
            }
            let result = try await reader.read()
            XCTAssertEqual(result.timestamp, selected.timestamp)
            XCTAssertEqual(result.horizontalAccuracy, selected.horizontalAccuracy)
            XCTAssertEqual(manager.requests, 1)
            XCTAssertEqual(manager.stops, 1)
            XCTAssertNil(manager.delegate)
        }
    }

    @MainActor func testInvalidAndStaleSamplesHaveDistinctFailures() async {
        let cases: [([CLLocation], MacLocationFailure)] = [
            ([], .invalidSample),
            ([Self.sample(latitude: 91)], .invalidSample),
            ([Self.sample(longitude: -181)], .invalidSample),
            ([Self.sample(accuracy: -1)], .invalidSample),
            ([Self.sample(accuracy: .nan)], .invalidSample),
            ([Self.sample(accuracy: .infinity)], .invalidSample),
            ([Self.sample(accuracy: 100_001)], .invalidSample),
            ([Self.sample(offset: -30.1)], .staleSample),
            ([Self.sample(offset: 30.1)], .staleSample),
        ]
        for (samples, expected) in cases {
            let manager = LocationManagerFixture()
            let reader = MacDeviceLocation(manager: manager, timeout: .seconds(1))
            manager.onRequest = { reader.receive(samples, now: Self.now) }
            await expectFailure(expected, from: reader)
            XCTAssertEqual(manager.stops, 1)
            XCTAssertNil(manager.delegate)
        }
    }

    @MainActor func testErrorsAreClassifiedByDomainAndCodeWithoutExposingDiagnostics() async {
        let marker = "PRIVATE-TEST-9283"
        let cases: [(String, CLError.Code, MacLocationFailure)] = [
            (kCLErrorDomain, .network, .network), (kCLErrorDomain, .locationUnknown, .unknownPosition),
            (kCLErrorDomain, .denied, .access(.denied)), ("fixture.remote", .denied, .service),
        ]
        for (domain, code, expected) in cases {
            let error = NSError(domain: domain, code: code.rawValue,
                                userInfo: [NSLocalizedDescriptionKey: marker])
            let failure = MacLocationFailure.classify(error)
            XCTAssertEqual(failure, expected)
            XCTAssertFalse(failure.localizedDescription.contains(marker))
            let manager = LocationManagerFixture()
            let reader = MacDeviceLocation(manager: manager, timeout: .seconds(1))
            manager.onRequest = { reader.fail(failure) }
            await expectFailure(expected, from: reader)
            XCTAssertEqual(manager.stops, 1)
        }
    }

    @MainActor func testTimeoutAndLateCallbacksFinishOnlyOnce() async {
        let manager = LocationManagerFixture()
        let reader = MacDeviceLocation(manager: manager, timeout: .milliseconds(5))
        await expectFailure(.timeout, from: reader)
        reader.receive([Self.sample()], now: Self.now)
        reader.fail(.network)
        XCTAssertEqual(manager.requests, 1)
        XCTAssertEqual(manager.stops, 1)
        XCTAssertNil(manager.delegate)
    }

    @MainActor func testCancellationStopsThePendingReadAndDiscardsLateSample() async {
        let manager = LocationManagerFixture()
        let reader = MacDeviceLocation(manager: manager, timeout: .seconds(1))
        let task = Task { @MainActor in try await reader.read() }
        manager.onRequest = { task.cancel() }
        do {
            _ = try await task.value
            XCTFail("La cancelación debía interrumpir la lectura")
        } catch {
            XCTAssertTrue(error is CancellationError)
        }
        reader.receive([Self.sample()], now: Self.now)
        XCTAssertEqual(manager.requests, 1)
        XCTAssertEqual(manager.stops, 1)
        XCTAssertNil(manager.delegate)
    }
}
