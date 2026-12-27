import DesktopCore
import Foundation
import Observation

@MainActor @Observable
final class ConversationExport: Identifiable {
    let session: ChatSession
    private let workspace: String?
    private let isCurrent: () -> Bool
    private let request: (String, [String: RPCValue]) async throws -> RPCValue
    private let now: () -> ContinuousClock.Instant
    private var deadline: ContinuousClock.Instant?

    var filename = "Conversación-\(UUID().uuidString.prefix(8)).md"
    private(set) var review: ConversationExportReview?
    private(set) var outcome: ConversationExportReview.Outcome?
    private(set) var errorMessage: String?
    private(set) var busy = false
    private(set) var decided = false

    init(session: ChatSession, workspace: String?, isCurrent: @escaping () -> Bool,
         now: @escaping () -> ContinuousClock.Instant = { .now },
         request: @escaping (String, [String: RPCValue]) async throws -> RPCValue) {
        self.session = session
        self.workspace = workspace
        self.isCurrent = isCurrent
        self.now = now
        self.request = request
    }

    var current: Bool { !session.temporary && isCurrent() }
    var validName: Bool { ConversationExportReview.validFilename(filename) }
    var canPrepare: Bool { review == nil && !busy && current && validName }
    var expired: Bool { deadline.map { now() >= $0 } ?? false }
    var canDecide: Bool { review != nil && !busy && !decided && current && !expired }

    func prepare() async {
        guard canPrepare else { return }
        busy = true
        defer { busy = false }
        errorMessage = nil
        let name = filename
        var params = session.scope.params
        params["filename"] = .string(name)
        // Count service latency against the local preview deadline, never add it.
        let start = now()
        do {
            let value = try await request("sessions.export.review", params)
            let preview = try ConversationExportReview(value, session: session.scope, title: session.title, filename: name)
            if let workspace, !workspace.utf8.elementsEqual(preview.workspace.utf8) { throw RPCFailure.invalidResponse }
            guard !Task.isCancelled, current, name.utf8.elementsEqual(filename.utf8) else { return }
            deadline = start.advanced(by: .seconds(ConversationExportReview.lifetime))
            review = preview
        } catch {
            errorMessage = (error as? RPCFailure)?.localizedDescription ?? "No se pudo preparar la exportación."
        }
    }

    func decide(allow: Bool) async {
        guard canDecide, let review else { return }
        // Consume before the first suspension. Losing a response must never
        // submit a second decision or automatically create a new review.
        decided = true
        busy = true
        defer { busy = false }
        do {
            let value = try await request("sessions.export.decide", review.decision(allow: allow))
            outcome = try review.outcome(value, allow: allow)
        } catch RPCFailure.remote(_, let message) {
            errorMessage = message
        } catch {
            if allow { outcome = .uncertain }
            else { errorMessage = "No se pudo confirmar el descarte. La solicitud caducará sin autorización." }
        }
    }
}
