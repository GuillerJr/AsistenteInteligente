import Foundation

/// Only the signed inventory can supply a candidate for the review. It confers no approval.
public struct RecoveryRetainedReleases: Equatable, Sendable {
    public struct Candidate: Identifiable, Hashable, Sendable {
        public var id: String { versionKey }
        public let versionKey: String
        public let manifestSHA: String
        public let files: Int
        public let bytes: Int

        fileprivate init(_ value: RPCValue) throws {
            try MaintenanceValidation.keys(value, ["version_key", "manifest_sha256", "files", "bytes"])
            versionKey = try RecoveryReleaseDetails.key(value["version_key"])
            manifestSHA = try RecoveryExtensionValidation.hash(value["manifest_sha256"])
            files = try MaintenanceValidation.integer(value["files"], max: 2048)
            bytes = try MaintenanceValidation.integer(value["bytes"], max: 268_435_456)
            guard files > 0, bytes > 0 else { throw RPCFailure.invalidResponse }
        }
    }

    public let installRoot: String
    public let currentKey: String
    public let previousKey: String?
    public let candidates: [Candidate]
    public let interrupted: Int

    public init(_ result: RPCValue) throws {
        try MaintenanceValidation.keys(result, ["retained"])
        let row = result["retained"]
        try MaintenanceValidation.keys(row, ["install_root", "current_key", "previous_key", "candidates", "interrupted"])
        installRoot = try Self.installation(row["install_root"])
        currentKey = try RecoveryReleaseDetails.key(row["current_key"])
        previousKey = row["previous_key"] == .null ? nil : try RecoveryReleaseDetails.key(row["previous_key"])
        candidates = try ManagementValidation.rows(row["candidates"], limit: 14, parse: Candidate.init)
        interrupted = try MaintenanceValidation.integer(row["interrupted"], max: 16)
        let keys = [currentKey] + [previousKey].compactMap { $0 } + candidates.map(\.versionKey)
        guard previousKey != nil || candidates.isEmpty, Set(keys.map { $0.lowercased() }).count == keys.count
        else { throw RPCFailure.invalidResponse }
    }

    static func installation(_ value: RPCValue) throws -> String {
        let root = try RecoveryExtensionValidation.path(value)
        let parts = root.dropFirst().split(separator: "/", omittingEmptySubsequences: false)
        guard root != "/", parts.allSatisfy({ !$0.isEmpty && $0 != "." && $0 != ".." }) else {
            throw RPCFailure.invalidResponse
        }
        return root
    }

    public func canRetire(_ candidate: Candidate) -> Bool {
        previousKey != nil && candidates.contains(candidate)
            && !Self.containsRunningBundle(installRoot + "/releases/" + candidate.versionKey)
    }

    /// Check both the bundle and its executable, including symlinked paths. A version may
    /// still be running even if CURRENT and the rollback slot have both moved on.
    static func containsRunningBundle(_ artifact: String, bundle: URL = Bundle.main.bundleURL,
                                      executable: URL? = Bundle.main.executableURL) -> Bool {
        let root = URL(fileURLWithPath: artifact, isDirectory: true)
        func components(_ url: URL) -> [String] { url.standardizedFileURL.pathComponents.map { $0.lowercased() } }
        let direct = components(root), resolved = components(root.resolvingSymlinksInPath())
        let running: [URL?] = [bundle, executable]
        return running.compactMap { $0 }.contains { url in
            components(url).starts(with: direct) || components(url.resolvingSymlinksInPath()).starts(with: resolved)
        }
    }

    func validate(_ review: RecoveryExtensionReview, selecting candidate: Candidate) throws {
        guard review.isRetirement, canRetire(candidate), let release = review.release,
              release.installRoot.utf8.elementsEqual(installRoot.utf8),
              release.previousKey == currentKey, release.protectedPreviousKey == previousKey,
              release.versionKey == candidate.versionKey, release.manifestSHA == candidate.manifestSHA,
              release.files == candidate.files, release.bytes == candidate.bytes else {
            throw RPCFailure.invalidResponse
        }
    }
}
