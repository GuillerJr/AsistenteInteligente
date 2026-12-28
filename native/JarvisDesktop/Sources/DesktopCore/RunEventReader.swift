import Foundation

/// A page is bound to the run selected by the signed request. Its cursor
/// starts at one for each run and advances only after a validated event.
public struct RunEvent: Sendable {
    public let sequence: Int
    public let kind: String
    public let payload: RPCValue
    public var delta: String? { kind == "answer.delta" ? payload["text"].string : nil }

    fileprivate init(_ value: RPCValue, expectedSequence: Int) throws {
        try MaintenanceValidation.keys(value, ["sequence", "kind", "payload"])
        guard value["sequence"].integer == expectedSequence,
              let name = value["kind"].string, name.utf8.count <= 64,
              name.range(of: #"^[a-z][a-z0-9_.]*\z"#, options: .regularExpression) != nil,
              value["payload"].object != nil else { throw RPCFailure.invalidResponse }
        if name == "answer.delta" {
            guard let text = value["payload"]["text"].string, !text.contains("\0"),
                  text.utf8.count <= 32_000 else { throw RPCFailure.invalidResponse }
        }
        sequence = expectedSequence
        kind = name
        payload = value["payload"]
    }
}

public enum RunEventReader {
    /// Observe status first. A terminal receipt can be presented only after
    /// draining its committed events, including byte-limited short pages.
    @MainActor
    public static func poll(scope: SessionScope, runID: String, after: Int,
                            request: (String, [String: RPCValue]) async throws -> RPCValue,
                            isCurrent: () -> Bool,
                            accept: (RunEvent) async throws -> Void) async throws -> ConversationRun {
        guard ManagementValidation.identifier(scope.sessionID), ManagementValidation.identifier(runID),
              (0...1_000_000).contains(after) else { throw RPCFailure.configuration }
        guard !Task.isCancelled, isCurrent() else { throw CancellationError() }
        var params = scope.params
        params["run_id"] = .string(runID)
        let result = try await request("runs.get", params)
        guard !Task.isCancelled, isCurrent() else { throw CancellationError() }
        let receipt = try ConversationRun(result["run"], expectedID: runID, expectedScope: scope)
        var cursor = after
        while true {
            params["after"] = .number(Double(cursor))
            let page = try await request("events.poll", params)
            guard !Task.isCancelled, isCurrent() else { throw CancellationError() }
            try MaintenanceValidation.keys(page, ["session_id", "temporary", "run_id", "events", "has_more"])
            guard page["session_id"].string == scope.sessionID, page["temporary"].bool == scope.temporary,
                  page["run_id"].string == runID, let rows = page["events"].array, rows.count <= 50,
                  let more = page["has_more"].bool, !more || !rows.isEmpty,
                  cursor + rows.count <= 1_000_000 else { throw RPCFailure.invalidResponse }
            // A malformed suffix must not partially update the user's transcript.
            let events = try rows.enumerated().map { offset, row in
                try RunEvent(row, expectedSequence: cursor + offset + 1)
            }
            for event in events {
                try await accept(event)
                guard !Task.isCancelled, isCurrent() else { throw CancellationError() }
                cursor = event.sequence
            }
            if !more { return receipt }
        }
    }
}
