import Foundation

/// A node worker owns one ephemeral canvas. Its browser transport never exposes
/// DOM, browser history, or arbitrary input to the host.
@MainActor
public final class MacDeviceCanvas {
    private struct State {
        let id: String
        let revision: Int
    }

    private let policy: BrowserAutomationPolicy
    private let browser: BrowserAutomationExecutor
    private var state: State?
    private var presentedIDs: Set<String> = []
    private var generation = 0
    private var activeOperation: UUID?
    private var activeEffect: UUID?
    private var cleanup: Task<Void, Never>?

    public init(testOrigins: Set<String> = [], showWindows: Bool = true) {
        policy = BrowserAutomationPolicy(testOrigins: testOrigins)
        browser = BrowserAutomationExecutor(testOrigins: testOrigins, showWindows: showWindows, canvasOnly: true)
    }

    public func review(_ command: MacDeviceCommand, arguments: [String: RPCValue]) throws -> String {
        let (id, _) = try checked(command, arguments: arguments)
        var details = "Canvas: \(id)"
        if let revision = arguments["expected_revision"]?.integer { details += "\nRevisión actual: \(revision)" }
        if let url = arguments["url"]?.string { details += "\nDirección: \(url)" }
        return details
    }

    public func execute(_ command: MacDeviceCommand, arguments: [String: RPCValue], operationID: String,
                        beforeEffect: @escaping @MainActor () async throws -> Void = {}) async throws -> [String: RPCValue] {
        guard activeOperation == nil else { throw BrowserAutomationError.busy }
        let (id, revision) = try checked(command, arguments: arguments)
        let operation = UUID()
        let currentGeneration = generation
        activeOperation = operation
        defer {
            if activeEffect == operation, command == .canvasPresent { presentedIDs.insert(id) }
            activeOperation = nil
            activeEffect = nil
            browser.beforeEffect = nil
        }
        await cleanup?.value
        try Task.checkCancellation()
        guard generation == currentGeneration else { throw MacDeviceFailure.targetChanged }
        cleanup = nil

        browser.beforeEffect = { [weak self] browserOperation in
            guard let self, browserOperation == operationID, generation == currentGeneration else {
                throw MacDeviceFailure.targetChanged
            }
            _ = try checked(command, arguments: arguments)
            try await beforeEffect()
            try Task.checkCancellation()
            guard generation == currentGeneration else { throw MacDeviceFailure.targetChanged }
            _ = try checked(command, arguments: arguments)
            activeEffect = operation
        }
        var payload = arguments
        payload["operation_id"] = .string(operationID)
        let visible = command != .canvasHide
        do {
            _ = try await withTaskCancellationHandler {
                try await browser.execute(command.rawValue, arguments: payload)
            } onCancel: { [weak self] in
                Task { @MainActor [weak self] in
                    guard let self, activeEffect == operation, generation == currentGeneration else { return }
                    close()
                }
            }
            try Task.checkCancellation()
            guard generation == currentGeneration, browser.containsCanvas(id) == visible else {
                throw MacDeviceFailure.deliveryUnconfirmed
            }
            state = visible ? State(id: id, revision: revision) : nil
            return ["canvas_id": .string(id), "revision": .number(Double(revision)),
                    "visible": .bool(visible), "url": arguments["url"] ?? .null]
        } catch {
            guard activeEffect == operation else { throw error }
            if generation == currentGeneration { close() }
            throw MacDeviceFailure.deliveryUnconfirmed
        }
    }

    /// Revocation dismisses the window immediately. Transport cleanup waits
    /// for the interrupted operation to settle before another render can start.
    public func close() {
        generation += 1
        state = nil
        browser.dismissCanvas()
        if cleanup == nil { cleanup = Task { [browser] in await browser.disposeCanvas() } }
    }

    public func reset() async {
        close()
        await cleanup?.value
    }

    private func checked(_ command: MacDeviceCommand, arguments: [String: RPCValue]) throws -> (String, Int) {
        guard command.isCanvas, let id = arguments["canvas_id"]?.string else { throw RPCFailure.invalidResponse }
        try command.validate(arguments, canvasPolicy: policy)
        if let state, !browser.containsCanvas(state.id) { self.state = nil }
        if command == .canvasPresent {
            guard state == nil, !presentedIDs.contains(id) else { throw MacDeviceFailure.targetChanged }
            return (id, 1)
        }
        guard let state, id == state.id, arguments["expected_revision"]?.integer == state.revision else {
            throw MacDeviceFailure.targetChanged
        }
        return (id, state.revision + 1)
    }
}
