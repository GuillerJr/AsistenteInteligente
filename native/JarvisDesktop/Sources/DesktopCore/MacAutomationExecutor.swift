import CryptoKit
import Foundation

/// Executes only an already-authorized native request. The host broker owns the
/// permission decision; this object never issues grants or prompts for TCC.
@MainActor public final class MacAutomationExecutor {
    private struct Snapshot {
        let id: String
        let target: MacAutomationTarget
        let windowID: String
        let tree: MacAutomationTree
        let references: [String: String]
        let created: TimeInterval
        let epoch: Int
    }
    private struct RecordedStep {
        let nodeID: String
        let verificationNodeID: String?
        let preview: RPCValue
        let before: String
        let after: String
    }
    private struct Recording {
        let id: String
        let scope: String
        let run: String
        let target: MacAutomationTarget
        let window: String
        let started: TimeInterval
        let initialDigest: String
        var steps: [RecordedStep] = []
        var digest: String?

        var expectedDigest: String { steps.last?.after ?? initialDigest }
        var plan: RPCValue { .array(steps.map(\.preview)) }
    }
    private let driver: any MacAutomationDriver
    private let now: () -> TimeInterval
    private var epoch = 0
    private var snapshots: [String: Snapshot] = [:]
    private var consumed: Set<String> = []
    private var cancelled: Set<String> = []
    private var busyOperation: String?
    private var capturing: String?
    private var recordings: [String: Recording] = [:]
    public static let snapshotLifetime: TimeInterval = 120
    private static let recordingLifetime: TimeInterval = 180
    private static let recordingCapacity = 8
    private static let stepCapacity = 8
    private static let verifiedAXActions: Set<String> = ["press", "scroll_up", "scroll_down", "scroll_left", "scroll_right"]
    private static let textActions: Set<String> = ["set_value", "type_text"]
    /// Set by the trusted host worker to recheck its exact central dispatch lease.
    /// Component tests may omit it; this executor is not an approval authority.
    public var beforeEffect: (@MainActor (String) async throws -> Void)?

    public convenience init(allowOwnTestWindow: Bool = false) {
        self.init(driver: MacAutomationAXDriver(allowOwnTestWindow: allowOwnTestWindow))
    }
    public init(driver: any MacAutomationDriver,
                now: @escaping () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }) {
        self.driver = driver; self.now = now
    }

    func expireRecordings() {
        guard !recordings.isEmpty else { return }
        let time = now()
        recordings = recordings.filter { _, record in
            record.started <= time && time - record.started < Self.recordingLifetime
        }
    }

    public func cancel(operationID: String) async {
        if cancelled.count < 8192 { cancelled.insert(operationID) }
        snapshots.removeAll()
        if busyOperation == operationID, let capturing { recordings.removeValue(forKey: capturing) }
    }

    public func reset() async {
        epoch += 1; snapshots.removeAll(); recordings.removeAll(); driver.reset()
        // Keep IDs of a pending command until its awaited native callback returns.
        if busyOperation == nil { consumed.removeAll(); cancelled.removeAll() }
    }

    public func execute(_ command: String, arguments: [String: RPCValue]) async throws -> RPCValue {
        if command == "desktop.status" {
            guard arguments.isEmpty else { throw RPCFailure.configuration }
            return driver.status()
        }
        guard let operationID = arguments["operation_id"]?.string,
              operationID.range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil
        else { throw RPCFailure.configuration }
        var dispatched = false
        do {
            guard busyOperation == nil else { throw MacAutomationFailure("busy") }
            guard consumed.count < 8192 else { throw MacAutomationFailure("operation_capacity") }
            guard consumed.insert(operationID).inserted else { throw MacAutomationFailure("operation_already_used") }
            let admissionEpoch = epoch
            try current(operationID, epoch: admissionEpoch)
            busyOperation = operationID
            defer { busyOperation = nil; capturing = nil }
            try await authorize(operationID, epoch: admissionEpoch)
            expireRecordings()
            switch command {
            case "desktop.resolve":
                try keys(arguments, allowed: ["operation_id", "bundle_id"], required: ["bundle_id"])
                guard let bundle = arguments["bundle_id"]?.string, !bundle.isEmpty,
                      bundle.utf8.count <= 256 else { throw MacAutomationFailure("invalid_target") }
                let targets = try driver.resolve(bundleID: bundle)
                guard targets.count <= 16 else { throw MacAutomationFailure("too_many_targets") }
                try current(operationID, epoch: admissionEpoch)
                return success(["targets": .array(targets.map(\.wire))])
            case "desktop.windows":
                try keys(arguments, allowed: ["operation_id", "target"], required: ["target"])
                let target = try MacAutomationTarget(arguments["target"]!)
                try driver.validate(target)
                let windows = try driver.windows(target)
                guard windows.count <= 32 else { throw MacAutomationFailure("too_many_windows") }
                try current(operationID, epoch: admissionEpoch)
                return success(["target": target.wire, "windows": .array(windows.map(\.wire))])
            case "desktop.observe":
                try keys(arguments, allowed: ["operation_id", "target", "window_ref", "include_frame"],
                         required: ["target", "window_ref"])
                let target = try MacAutomationTarget(arguments["target"]!)
                let window = try text(arguments, "window_ref", maximum: 64)
                guard arguments["include_frame"] == nil || arguments["include_frame"]?.bool != nil
                else { throw MacAutomationFailure("invalid_arguments") }
                try driver.validate(target)
                var tree = try checkedTree(driver.read(target, windowID: window))
                var frame: RPCValue?
                if arguments["include_frame"]?.bool == true {
                    guard !tree.truncated else { throw MacAutomationFailure("frame_requires_complete_accessibility") }
                    frame = try await driver.frame(target, windowID: window)
                    guard try JSONEncoder().encode(frame!).count <= 70_000 else {
                        throw MacAutomationFailure("frame_oversized")
                    }
                    try driver.validate(target)
                    tree = try checkedTree(driver.read(target, windowID: window))
                }
                try current(operationID, epoch: admissionEpoch)
                return observation(target, window: window, tree: tree, frame: frame)
            case "desktop.action":
                try keys(arguments, allowed: ["operation_id", "target", "window_ref", "snapshot_id", "ref", "action", "value", "point", "end_point", "key", "verify_ref", "expected_value", "recording_id", "recording_scope", "recording_run"],
                         required: ["target", "window_ref", "snapshot_id", "ref", "action"])
                let target = try MacAutomationTarget(arguments["target"]!)
                let window = try text(arguments, "window_ref", maximum: 64)
                let recording = try activeRecording(arguments, target: target, window: window)
                capturing = recording?.id
                let snapshotID = try text(arguments, "snapshot_id", maximum: 64)
                let reference = try text(arguments, "ref", maximum: 64)
                let action = try text(arguments, "action", maximum: 32)
                let value = arguments["value"]?.string
                let point = try normalizedPoint(arguments["point"])
                let endPoint = try normalizedPoint(arguments["end_point"])
                let key = arguments["key"]?.string
                guard arguments["value"] == nil || value != nil,
                      (value?.utf8.count ?? 0) <= 8000 else { throw MacAutomationFailure("invalid_arguments") }
                guard let snapshot = snapshots.removeValue(forKey: snapshotID),
                      snapshot.target == target, snapshot.windowID == window,
                      snapshot.epoch == epoch, now() >= snapshot.created,
                      now() - snapshot.created <= Self.snapshotLifetime,
                      let nodeID = snapshot.references[reference],
                      let node = snapshot.tree.nodes.first(where: { $0.id == nodeID })
                else { throw MacAutomationFailure("stale_snapshot") }
                guard !node.secure else { throw MacAutomationFailure("secure_element") }
                guard node.enabled, node.actions.contains(action),
                      ["press", "focus", "set_value", "type_text", "scroll_up", "scroll_down", "scroll_left", "scroll_right", "click_at", "drag", "key"].contains(action)
                else { throw MacAutomationFailure("unsupported_action") }
                guard ["set_value", "type_text"].contains(action) ? value != nil : value == nil,
                      !(["set_value", "type_text"].contains(action) && node.valueTruncated)
                else { throw MacAutomationFailure("invalid_arguments") }
                guard (action == "click_at" || action == "drag") == (point != nil),
                      (action == "drag") == (endPoint != nil),
                      (action == "key") == (key != nil),
                      key == nil || MacAutomationAction.keys.contains(key!)
                else { throw MacAutomationFailure("invalid_arguments") }
                var verificationNode: String?
                let expectedResult = arguments["expected_value"]?.string
                if let verification = arguments["verify_ref"]?.string {
                    guard let expectedResult, expectedResult.utf8.count <= 8000,
                          let found = snapshot.references[verification],
                          let node = snapshot.tree.nodes.first(where: { $0.id == found }),
                          !node.secure, !node.valueTruncated, node.value != nil
                    else { throw MacAutomationFailure("invalid_verification") }
                    verificationNode = found
                } else if arguments["verify_ref"] != nil || arguments["expected_value"] != nil {
                    throw MacAutomationFailure("invalid_verification")
                }
                try driver.validate(target)
                let before = try checkedTree(driver.read(target, windowID: window))
                guard before.digest == snapshot.tree.digest else { throw MacAutomationFailure("stale_snapshot") }
                let preview = try recording.map { recording in
                    try recordingPreview(recording, node: node, tree: before, action: action,
                        value: value, verificationNode: verificationNode, expectedResult: expectedResult)
                }
                try current(operationID, epoch: admissionEpoch)
                var enteredEffect = false
                var finishedCapture = false
                defer {
                    if let recording, enteredEffect && !finishedCapture { recordings.removeValue(forKey: recording.id) }
                }
                let actionRequest = MacAutomationAction(name: action, value: value, point: point,
                        endPoint: endPoint, key: key, expectedValue: node.value,
                        expectedSelection: node.selectedRange, verificationNodeID: verificationNode,
                        expectedResult: expectedResult, expectedBounds: snapshot.tree.bounds)
                // The driver owns the final gate at its native dispatch boundary.
                dispatched = true
                let effect = try await driver.perform(target, windowID: window, nodeID: nodeID,
                    action: actionRequest, beforeEffect: { [self] in
                            try await authorize(operationID, epoch: admissionEpoch); try driver.validate(target)
                            if let recording, !enteredEffect {
                                try requireRecording(recording)
                                try requireTreeDigest(before.digest, target: target, window: window)
                                enteredEffect = true
                            }
                        })
                do {
                    try current(operationID, epoch: admissionEpoch)
                    let after = try checkedTree(driver.read(target, windowID: window))
                    var result = observation(target, window: window, tree: after, frame: nil).object!
                    result["succeeded"] = .bool(effect.effectStatus == "known")
                    result["verified"] = .bool(effect.effectStatus == "known" && effect.verified)
                    result["verification"] = .string(effect.verification)
                    if let acknowledged = effect.nativeAcknowledged {
                        result["native_acknowledged"] = .bool(acknowledged)
                    }
                    result["effect_status"] = .string(effect.effectStatus)
                    result["dispatched"] = .bool(true)
                    if var recording, let preview {
                        let confirmed = enteredEffect && effect.effectStatus == "known" && effect.verified && !after.truncated
                            && confirmsRecordedValue(expectedResult, verificationNode: verificationNode, tree: after)
                            && (try? requireRecording(recording)) != nil
                        if confirmed {
                            recording.steps.append(RecordedStep(nodeID: nodeID, verificationNodeID: verificationNode,
                                preview: preview, before: before.digest, after: after.digest))
                            recordings[recording.id] = recording
                            finishedCapture = true
                        } else { recordings.removeValue(forKey: recording.id) }
                        result["recording_id"] = .string(recording.id)
                        result["recording_status"] = .string(confirmed ? "recording" : "discarded")
                        result["completed_steps"] = .number(Double(recording.steps.count))
                    }
                    return .object(result)
                } catch {
                    throw MacAutomationFailure("result_unconfirmed", dispatched: true)
                }
            case "desktop.sequence":
                return try await sequence(arguments, operationID: operationID, epoch: admissionEpoch)
            case "desktop.forget":
                try keys(arguments, allowed: ["operation_id"], required: [])
                snapshots.removeAll(); recordings.removeAll(); driver.reset()
                return success(["forgotten": .bool(true)])
            default: throw MacAutomationFailure("unsupported_command")
            }
        } catch let error as MacAutomationFailure {
            return .object(["schema": .string("jarvis.desktop.v1"), "succeeded": .bool(false),
                "verified": .bool(false), "effect_status": .string(error.dispatched ? "unknown" : "known"),
                "dispatched": .bool(error.dispatched), "error_code": .string(error.code),
                "error": .string(error.localizedDescription), "permits_replay": .bool(false)])
        } catch {
            return .object(["schema": .string("jarvis.desktop.v1"), "succeeded": .bool(false),
                "verified": .bool(false),
                "dispatched": .bool(dispatched),
                "error_code": .string(dispatched ? "native_result_unconfirmed" : "native_observation_failed"),
                "effect_status": .string(dispatched ? "unknown" : "known"), "permits_replay": .bool(false)])
        }
    }

    private func current(_ operation: String, epoch expected: Int) throws {
        guard epoch == expected, !cancelled.contains(operation), !Task.isCancelled
        else { throw MacAutomationFailure("cancelled") }
    }
    private func authorize(_ operation: String, epoch expected: Int) async throws {
        try current(operation, epoch: expected)
        do { try await beforeEffect?(operation) }
        catch { throw MacAutomationFailure("authorization_unconfirmed") }
        try current(operation, epoch: expected)
    }
    private func checkedTree(_ tree: MacAutomationTree) throws -> MacAutomationTree {
        guard tree.nodes.count <= 160, Set(tree.nodes.map(\.id)).count == tree.nodes.count,
              tree.bounds.count == 4, tree.bounds.allSatisfy({ $0.isFinite && abs($0) <= 65_536 }),
              tree.bounds[2] > 0, tree.bounds[3] > 0,
              tree.nodes.allSatisfy({ !$0.id.isEmpty && $0.id.utf8.count <= 64 && $0.role.utf8.count <= 128
                  && $0.label.utf8.count <= 512 && ($0.value?.utf8.count ?? 0) <= 12_000
                  && (!$0.secure || ($0.value == nil && $0.actions.isEmpty)) })
        else { throw MacAutomationFailure("native_observation_oversized") }
        return tree
    }
    private func observation(_ target: MacAutomationTarget, window: String,
                             tree: MacAutomationTree, frame: RPCValue?) -> RPCValue {
        snapshots = snapshots.filter { now() - $0.value.created <= Self.snapshotLifetime && $0.value.epoch == epoch
            && !($0.value.target == target && $0.value.windowID == window) }
        if snapshots.count >= 16 { snapshots.removeAll() }
        let identity = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        let refs = Dictionary(uniqueKeysWithValues: tree.nodes.map {
            (UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased(), $0.id)
        })
        let inverse = Dictionary(uniqueKeysWithValues: refs.map { ($0.value, $0.key) })
        var remaining = 12_000
        var nodes: [RPCValue] = [], visibleIDs: Set<String> = []
        var elementBudget = frame == nil ? 100_000 : 42_000
        for node in tree.nodes {
            var row = node.identity.object!
            row.removeValue(forKey: "id")
            row["ref"] = .string(inverse[node.id]!)
            row["parent"] = node.parentID.flatMap { inverse[$0] }.map(RPCValue.string) ?? .null
            var visible = String(decoding: (node.value ?? "").utf8.prefix(min(2048, max(0, remaining))), as: UTF8.self)
            while visible.utf8.count > min(2048, max(0, remaining)) { visible.removeLast() }
            remaining = max(0, remaining - visible.utf8.count)
            row["value"] = node.secure || node.value == nil ? .null : .string(visible)
            row["value_truncated"] = .bool(node.valueTruncated || visible != (node.value ?? ""))
            let value = RPCValue.object(row), size = ((try? JSONEncoder().encode(value).count) ?? 100_001) + 1
            guard size <= elementBudget else { break }
            elementBudget -= size; nodes.append(value); visibleIDs.insert(node.id)
        }
        snapshots[identity] = Snapshot(id: identity, target: target, windowID: window,
            tree: tree, references: refs.filter { visibleIDs.contains($0.value) }, created: now(), epoch: epoch)
        var payload: [String: RPCValue] = ["target": target.wire, "window_ref": .string(window),
            "snapshot_id": .string(identity), "expires_in_seconds": .number(Self.snapshotLifetime),
            "elements": .array(nodes), "truncated": .bool(tree.truncated || nodes.count < tree.nodes.count),
            "bounds": .array(tree.bounds.map(RPCValue.number)),
            "source": .string("native_accessibility_observation"), "permits_replay": .bool(false)]
        if let frame { payload["frame"] = frame }
        return success(payload)
    }
    private func success(_ payload: [String: RPCValue]) -> RPCValue {
        .object(payload.merging(["schema": .string("jarvis.desktop.v1"),
            "succeeded": .bool(true), "verified": .bool(true), "effect_status": .string("known"),
            "permits_replay": .bool(false), "dispatched": .bool(false)]) { _, rhs in rhs })
    }
    private func keys(_ arguments: [String: RPCValue], allowed: Set<String>, required: Set<String>) throws {
        guard Set(arguments.keys).isSubset(of: allowed), required.isSubset(of: arguments.keys)
        else { throw MacAutomationFailure("invalid_arguments") }
    }
    private func text(_ arguments: [String: RPCValue], _ key: String, maximum: Int) throws -> String {
        guard let value = arguments[key]?.string, !value.isEmpty, value.utf8.count <= maximum
        else { throw MacAutomationFailure("invalid_arguments") }; return value
    }
    private func normalizedPoint(_ value: RPCValue?) throws -> [Double]? {
        guard let value else { return nil }
        guard let values = value.array, values.count == 2 else { throw MacAutomationFailure("invalid_arguments") }
        let numbers: [Double] = try values.map {
            guard case .number(let number) = $0, number.isFinite, (0...1).contains(number)
            else { throw MacAutomationFailure("invalid_arguments") }; return number
        }
        return numbers
    }
}

extension MacAutomationExecutor {
    private func recordingContext(_ arguments: [String: RPCValue]) throws -> (scope: String, run: String) {
        guard let scope = arguments["recording_scope"]?.string, MacAutomationTarget.isDigest(scope),
              let run = arguments["recording_run"]?.string, ManagementValidation.identifier(run)
        else { throw MacAutomationFailure("invalid_arguments") }
        return (scope, run)
    }

    private func findRecording(_ arguments: [String: RPCValue], target: MacAutomationTarget, window: String) throws -> Recording {
        let context = try recordingContext(arguments)
        guard let id = arguments["recording_id"]?.string, ManagementValidation.identifier(id),
              let recording = recordings[id], recording.scope == context.scope,
              recording.digest != nil || recording.run == context.run,
              recording.target == target, recording.window == window
        else { throw MacAutomationFailure("recording_unavailable") }
        return recording
    }

    private func activeRecording(_ arguments: [String: RPCValue], target: MacAutomationTarget, window: String) throws -> Recording? {
        if arguments["recording_id"] == nil {
            guard arguments["recording_scope"] == nil, arguments["recording_run"] == nil
            else { throw MacAutomationFailure("invalid_arguments") }
            return nil
        }
        let recording = try findRecording(arguments, target: target, window: window)
        guard recording.digest == nil else { throw MacAutomationFailure("recording_unavailable") }
        guard recording.steps.count < Self.stepCapacity else { throw MacAutomationFailure("recording_capacity") }
        return recording
    }

    private func requireRecording(_ recording: Recording) throws {
        try requireRecordingTime(recording)
        guard recordings[recording.id] != nil else { throw MacAutomationFailure("recording_unavailable") }
    }

    private func requireRecordingTime(_ recording: Recording) throws {
        let time = now()
        guard recording.started <= time, time - recording.started < Self.recordingLifetime
        else { throw MacAutomationFailure("recording_unavailable") }
    }

    private func requireTreeDigest(_ expected: String, target: MacAutomationTarget, window: String) throws {
        let tree = try checkedTree(driver.read(target, windowID: window))
        guard !tree.truncated, tree.digest == expected else { throw MacAutomationFailure("recording_state_changed") }
    }

    private func recordingPreview(_ recording: Recording, node: MacAutomationNode, tree: MacAutomationTree,
                          action: String, value: String?, verificationNode: String?,
                          expectedResult: String?) throws -> RPCValue {
        let explicitVerification = Self.verifiedAXActions.contains(action)
        guard explicitVerification || Self.textActions.contains(action) || action == "focus",
              explicitVerification == (verificationNode != nil),
              value.map(Self.validRecordingText) != false, expectedResult.map(Self.validRecordingText) != false
        else { throw MacAutomationFailure("recording_action_unsupported") }
        guard !tree.truncated, tree.digest == recording.expectedDigest else {
            recordings.removeValue(forKey: recording.id)
            throw MacAutomationFailure("recording_state_changed")
        }
        var preview: [String: RPCValue] = ["action": .string(action), "element": .string(Self.recordingLabel(node))]
        if let value { preview["value"] = .string(value) }
        if explicitVerification {
            guard let verificationNode, let expectedResult,
                  let control = tree.nodes.first(where: { $0.id == verificationNode }),
                  let previous = control.value, !previous.utf8.elementsEqual(expectedResult.utf8)
            else { throw MacAutomationFailure("invalid_verification") }
            preview["verify_element"] = .string(Self.recordingLabel(control))
            preview["expected_value"] = .string(expectedResult)
        }
        return .object(preview)
    }

    private func confirmsRecordedValue(_ expected: String?, verificationNode: String?, tree: MacAutomationTree) -> Bool {
        guard let expected, let verificationNode else { return expected == nil && verificationNode == nil }
        guard let control = tree.nodes.first(where: { $0.id == verificationNode }),
              !control.secure, !control.valueTruncated, let actual = control.value else { return false }
        return actual.utf8.elementsEqual(expected.utf8)
    }

    private static func validRecordingText(_ value: String) -> Bool { value.utf8.count <= 1024 && !value.contains("\0") }

    private static func recordingLabel(_ node: MacAutomationNode) -> String {
        let label = node.label.isEmpty ? node.role : node.label
        let scalars = label.unicodeScalars.filter { scalar in
            scalar.properties.generalCategory != .control && scalar.properties.generalCategory != .format
        }
        var clean = String(String.UnicodeScalarView(scalars)).trimmingCharacters(in: .whitespacesAndNewlines)
        while clean.utf8.count > 160 { clean.removeLast() }
        return clean.isEmpty ? "Control AX" : clean
    }

    private func sequence(_ arguments: [String: RPCValue], operationID: String, epoch: Int) async throws -> RPCValue {
        let action = try text(arguments, "action", maximum: 6)
        guard ["start", "status", "stop", "replay"].contains(action) else { throw MacAutomationFailure("invalid_arguments") }
        var fields: Set<String> = ["operation_id", "action", "target", "window_ref", "recording_scope", "recording_run"]
        if action != "start" { fields.insert("recording_id") }
        if action == "replay" { fields.formUnion(["plan", "plan_digest"]) }
        try keys(arguments, allowed: fields, required: fields)
        let target = try MacAutomationTarget(arguments["target"]!)
        let window = try text(arguments, "window_ref", maximum: 64)
        let context = try recordingContext(arguments)
        if action == "start" {
            guard !recordings.values.contains(where: { $0.scope == context.scope && $0.run == context.run && $0.digest == nil })
            else { throw MacAutomationFailure("recording_active") }
            // An unfinished recording from an earlier run can never receive
            // new steps, even when that chat returns to the same window.
            recordings = recordings.filter { _, record in record.scope != context.scope || record.digest != nil }
            guard recordings.count < Self.recordingCapacity, recordings[operationID] == nil
            else { throw MacAutomationFailure("recording_capacity") }
            try driver.validate(target)
            let tree = try checkedTree(driver.read(target, windowID: window))
            guard !tree.truncated else { throw MacAutomationFailure("recording_state_changed") }
            try current(operationID, epoch: epoch)
            let recording = Recording(id: operationID, scope: context.scope, run: context.run,
                target: target, window: window, started: now(), initialDigest: tree.digest)
            recordings[recording.id] = recording
            return recordingState(recording, status: "recording")
        }
        var recording = try findRecording(arguments, target: target, window: window)
        switch action {
        case "status": return recordingState(recording, status: recording.digest == nil ? "recording" : "ready")
        case "stop":
            guard recording.digest == nil else { throw MacAutomationFailure("recording_unavailable") }
            if recording.steps.isEmpty {
                recordings.removeValue(forKey: recording.id)
                return recordingState(recording, status: "discarded")
            }
            let exact: RPCValue = .object(["id": .string(recording.id), "target": target.wire, "window": .string(window),
                "steps": .array(recording.steps.map { step in
                    .object(["node": .string(step.nodeID), "verify": step.verificationNodeID.map(RPCValue.string) ?? .null,
                        "before": .string(step.before), "after": .string(step.after), "preview": step.preview])
                })])
            recording.digest = SHA256.hash(data: try exactRecordingJSON(exact)).map { String(format: "%02x", $0) }.joined()
            recordings[recording.id] = recording
            return recordingState(recording, status: "ready")
        case "replay":
            guard let digest = recording.digest, arguments["plan_digest"] == .string(digest),
                  let submittedPlan = arguments["plan"],
                  try exactRecordingJSON(submittedPlan) == exactRecordingJSON(recording.plan)
            else { throw MacAutomationFailure("recording_plan_changed") }
            return await reproduce(recording, digest: digest, operationID: operationID, epoch: epoch)
        default: throw MacAutomationFailure("invalid_arguments")
        }
    }

    private func exactRecordingJSON(_ value: RPCValue) throws -> Data {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        return try encoder.encode(value)
    }

    private func recordingState(_ recording: Recording, status: String) -> RPCValue {
        var payload: [String: RPCValue] = ["recording_id": .string(recording.id), "status": .string(status),
            "completed_steps": .number(Double(recording.steps.count))]
        if let digest = recording.digest {
            payload["plan"] = recording.plan
            payload["plan_digest"] = .string(digest)
        }
        return success(payload)
    }

    private func reproduce(_ recording: Recording, digest: String, operationID: String, epoch: Int) async -> RPCValue {
        let target = recording.target, window = recording.window
        var completed = 0
        var dispatched = false
        var foreground: pid_t?
        var failure: MacAutomationFailure?
        for step in recording.steps {
            var enteredEffect = false
            do {
                try current(operationID, epoch: epoch)
                try requireRecordingTime(recording)
                try driver.validate(target)
                let tree = try checkedTree(driver.read(target, windowID: window))
                let action = try recordedAction(step, tree: tree)
                let effect = try await driver.perform(target, windowID: window, nodeID: step.nodeID, action: action) { [self] in
                    try await authorize(operationID, epoch: epoch)
                    try driver.validate(target)
                    if !enteredEffect {
                        try requireRecordingTime(recording)
                        try requireTreeDigest(step.before, target: target, window: window)
                        let currentForeground = try driver.validateReplayWindow(target, windowID: window)
                        if let foreground, foreground != currentForeground {
                            throw MacAutomationFailure("recording_window_changed")
                        }
                        foreground = currentForeground
                        if !dispatched {
                            try requireRecording(recording)
                            // A claimed first effect consumes the sealed plan.
                            recordings.removeValue(forKey: recording.id)
                            snapshots = snapshots.filter { _, snapshot in snapshot.target != target || snapshot.windowID != window }
                            dispatched = true
                        }
                        enteredEffect = true
                    }
                }
                guard enteredEffect else { throw MacAutomationFailure("result_unconfirmed", dispatched: true) }
                try current(operationID, epoch: epoch)
                guard effect.effectStatus == "known", effect.verified
                else { throw MacAutomationFailure("result_unconfirmed", dispatched: true) }
                try requireTreeDigest(step.after, target: target, window: window)
                completed += 1
            } catch {
                let reason = error as? MacAutomationFailure ?? MacAutomationFailure("native_operation_unconfirmed")
                let uncertain = enteredEffect || reason.dispatched
                if uncertain {
                    recordings.removeValue(forKey: recording.id)
                    dispatched = true
                }
                failure = MacAutomationFailure(reason.code, dispatched: uncertain)
                break
            }
        }
        var receipt: [String: RPCValue] = [
            "schema": .string("jarvis.desktop.v1"), "recording_id": .string(recording.id),
            "plan_digest": .string(digest), "completed_steps": .number(Double(completed)),
            "failed_index": failure == nil ? .null : .number(Double(completed)),
            "succeeded": .bool(failure == nil), "verified": .bool(failure == nil),
            "effect_status": .string(failure?.dispatched == true ? "unknown" : "known"),
            "dispatched": .bool(dispatched), "permits_replay": .bool(false)]
        if let failure {
            receipt["error"] = .string(failure.code)
            receipt["error_code"] = .string(failure.code)
        }
        return .object(receipt)
    }

    private func recordedAction(_ step: RecordedStep, tree: MacAutomationTree) throws -> MacAutomationAction {
        guard !tree.truncated, tree.digest == step.before,
              let node = tree.nodes.first(where: { $0.id == step.nodeID }), !node.secure, node.enabled,
              let action = step.preview["action"].string, node.actions.contains(action)
        else { throw MacAutomationFailure("recording_state_changed") }
        return MacAutomationAction(name: action, value: step.preview["value"].string,
            expectedValue: node.value, expectedSelection: node.selectedRange,
            verificationNodeID: step.verificationNodeID, expectedResult: step.preview["expected_value"].string,
            expectedBounds: tree.bounds)
    }
}
