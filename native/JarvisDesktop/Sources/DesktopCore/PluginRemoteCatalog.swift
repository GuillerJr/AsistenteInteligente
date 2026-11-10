import Foundation

public struct PluginRemoteSource: Equatable, Sendable {
    public let catalogURL: String
    public let catalogHash: String
    public let archiveURL: String

    init(_ value: RPCValue) throws {
        guard let catalogURL = value["catalog_url"].string,
              let authority = ReviewedPublicHTTPSURL.authority(catalogURL),
              let catalogHash = value["catalog_sha256"].string, ManagementValidation.hash(catalogHash),
              let archiveURL = value["archive_url"].string,
              archiveURL != catalogURL, ReviewedPublicHTTPSURL.authority(archiveURL) == authority else {
            throw RPCFailure.invalidResponse
        }
        self.catalogURL = catalogURL
        self.catalogHash = catalogHash
        self.archiveURL = archiveURL
    }
}

public struct PluginRemoteRelease: Identifiable, Equatable, Sendable {
    public let packageID: String
    public let version: String
    public let archiveURL: String
    public let archiveHash: String
    public var id: String { packageID + ":" + version }

    init(_ value: RPCValue, authority: String) throws {
        guard let packageID = value["package_id"].string, packageID.utf8.count <= 64,
              packageID.range(of: #"^[a-z][a-z0-9_.-]{0,63}\z"#, options: .regularExpression) != nil,
              let version = value["version"].string, ManagementValidation.text(version, limit: 80),
              version.range(of: #"^(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}(?:-[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)*)?\z"#,
                            options: .regularExpression) != nil,
              let archiveHash = value["archive_sha256"].string, ManagementValidation.hash(archiveHash),
              let archiveURL = value["archive_url"].string,
              ReviewedPublicHTTPSURL.authority(archiveURL) == authority else {
            throw RPCFailure.invalidResponse
        }
        self.packageID = packageID
        self.version = version
        self.archiveURL = archiveURL
        self.archiveHash = archiveHash
    }
}

public struct PluginRemoteCatalog: Equatable, Sendable {
    public let id: String
    public let url: String
    public let hash: String
    public let releases: [PluginRemoteRelease]

    public static func validSource(_ url: String, hash: String) -> Bool {
        ReviewedPublicHTTPSURL.authority(url) != nil && ManagementValidation.hash(hash)
    }

    init(_ value: RPCValue, url: String, hash: String) throws {
        guard let id = value["catalog_id"].string, ManagementValidation.identifier(id),
              value["url"].string == url, let authority = ReviewedPublicHTTPSURL.authority(url),
              value["sha256"].string == hash, value["source_verified"].bool == false else {
            throw RPCFailure.invalidResponse
        }
        let releases = try ManagementValidation.rows(value["releases"], limit: 32) {
            try PluginRemoteRelease($0, authority: authority)
        }
        guard Set(releases.map(\.id)).count == releases.count,
              releases.allSatisfy({ $0.archiveURL != url }) else { throw RPCFailure.invalidResponse }
        self.id = id
        self.url = url
        self.hash = hash
        self.releases = releases
    }
}

public struct PluginRemoteDownload: Equatable, Sendable {
    public let id: String
    public let package: PluginPackagePreview

    init(_ value: RPCValue, catalog: PluginRemoteCatalog, release: PluginRemoteRelease) throws {
        let package = try PluginPackagePreview(value["package"])
        guard let id = value["download_id"].string, ManagementValidation.identifier(id),
              package.value["package_id"].string == release.packageID,
              package.version == release.version, package.hash == release.archiveHash,
              let source = package.remoteSource, source.catalogURL == catalog.url,
              source.catalogHash == catalog.hash, source.archiveURL == release.archiveURL else {
            throw RPCFailure.invalidResponse
        }
        self.id = id
        self.package = package
    }
}

public enum PluginRemoteRequest: Equatable, Sendable {
    case load(url: String, hash: String)
    case download(catalog: PluginRemoteCatalog, release: PluginRemoteRelease)

    var action: String {
        switch self {
        case .load: return "catalog_load"
        case .download: return "catalog_download"
        }
    }

    func parameters(agent: String) throws -> [String: RPCValue] {
        guard ManagementValidation.identifier(agent, agent: true) else { throw RPCFailure.configuration }
        var params: [String: RPCValue] = ["action": .string(action), "agent_id": .string(agent)]
        switch self {
        case let .load(url, hash):
            guard PluginRemoteCatalog.validSource(url, hash: hash) else { throw RPCFailure.configuration }
            params["url"] = .string(url)
            params["sha256"] = .string(hash)
        case let .download(catalog, release):
            guard catalog.releases.contains(release) else { throw RPCFailure.configuration }
            params["catalog_id"] = .string(catalog.id)
            params["package_id"] = .string(release.packageID)
            params["version"] = .string(release.version)
        }
        return params
    }
}

public struct PluginRemoteReview: Equatable, Sendable {
    public let expiresAt: Date
    let review: PluginReview
    let request: PluginRemoteRequest

    init(_ value: RPCValue, agent: String, request: PluginRemoteRequest) throws {
        let review = try PluginReview(value, expectedAgent: agent, expectedAction: request.action)
        switch request {
        case let .load(url, hash):
            guard value["url"].string == url, value["sha256"].string == hash,
                  value["catalog_id"] == .null, value["package_id"] == .null,
                  value["version"] == .null else { throw RPCFailure.invalidResponse }
        case let .download(catalog, release):
            guard value["catalog_id"].string == catalog.id, value["package_id"].string == release.packageID,
                  value["version"].string == release.version, value["url"].string == release.archiveURL,
                  value["sha256"].string == release.archiveHash else { throw RPCFailure.invalidResponse }
        }
        self.review = review
        self.request = request
        expiresAt = review.expiresAt
    }
}

public enum PluginRemoteDecision: Equatable, Sendable {
    case denied
    case catalog(PluginRemoteCatalog)
    case download(PluginRemoteDownload)
}
