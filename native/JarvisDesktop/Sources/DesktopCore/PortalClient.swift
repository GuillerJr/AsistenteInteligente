import Foundation

public struct PortalTarget: Equatable, Sendable {
    public let label: String
    public let port: Int
    public let path: String
    public let lifetimeSeconds: Int
    public let subresources: [String]

    public init?(label: String, port: Int, path: String, lifetimeSeconds: Int,
                 subresources: [String] = []) {
        guard Self.validEndpoint(label: label, port: port, path: path),
              Self.validResources(subresources, path: path),
              (15...900).contains(lifetimeSeconds) else { return nil }
        self.label = label
        self.port = port
        self.path = path
        self.lifetimeSeconds = lifetimeSeconds
        self.subresources = subresources
    }

    public var reviewDetail: String {
        let root = "http://127.0.0.1:\(port)"
        let paths = ([path] + subresources).map { "GET \(root)\($0)" }.joined(separator: "\n")
        let scope = subresources.isEmpty ? "Sólo se lee la ruta indicada." :
            "La vista incluirá sólo los recursos indicados que use la página. Límite de 4 MiB por carga."
        return "\(label)\n\(paths)\nDuración de \(lifetimeSeconds) segundos.\n\(scope) El enlace sólo funciona en este equipo."
    }

    fileprivate static func validEndpoint(label: String, port: Int, path: String) -> Bool {
        ManagementValidation.text(label, limit: 120)
            && !label.unicodeScalars.contains(where: {
                [.control, .format, .surrogate, .lineSeparator, .paragraphSeparator].contains($0.properties.generalCategory)
            })
            && (1024...65535).contains(port) && validPath(path)
    }

    public static func validResources(_ resources: [String], path: String) -> Bool {
        resources.count <= 8 && Set(resources).count == resources.count && resources.allSatisfy { resource in
            resource != path && resource.utf8.count <= 160 && validPath(resource)
                && [".css", ".png", ".jpg", ".jpeg"].contains(where: { resource.hasSuffix($0) })
        }
    }

    private static func validPath(_ path: String) -> Bool {
        path.utf8.count <= 1024
            && path.range(of: #"^/(?:[A-Za-z0-9._~-]+(?:/[A-Za-z0-9._~-]+)*/?)?\z"#,
                          options: .regularExpression) != nil
            && !path.split(separator: "/").contains(where: { $0 == "." || $0 == ".." })
    }

    fileprivate var params: [String: RPCValue] {
        var fields: [String: RPCValue] = [
            "label": .string(label), "target_port": .number(Double(port)), "path": .string(path),
            "ttl_seconds": .number(Double(lifetimeSeconds)),
        ]
        if !subresources.isEmpty { fields["subresources"] = .array(subresources.map(RPCValue.string)) }
        return fields
    }
}

public struct PortalDescriptor: Identifiable, Equatable, Sendable {
    public let id: String
    public let scope: SessionScope
    public let label: String
    public let port: Int
    public let path: String
    public let expiresAt: Date
    public let subresources: [String]

    fileprivate init(_ value: RPCValue, scope: SessionScope) throws {
        guard let subresources = PortalWire.resources(value, keys: [
            "portal_id", "session_id", "temporary", "label", "target_port", "path", "expires_ns",
        ]),
              PortalWire.matches(value, scope),
              let id = value["portal_id"].string, ManagementValidation.identifier(id),
              let label = value["label"].string, let port = value["target_port"].integer,
              let path = value["path"].string, PortalTarget.validEndpoint(label: label, port: port, path: path),
              PortalTarget.validResources(subresources, path: path),
              let expiry = PortalWire.expiry(value["expires_ns"]) else { throw RPCFailure.invalidResponse }
        self.id = id
        self.scope = scope
        self.label = label
        self.port = port
        self.path = path
        self.expiresAt = expiry
        self.subresources = subresources
    }

    fileprivate func matches(_ target: PortalTarget) -> Bool {
        label == target.label && port == target.port && path == target.path && subresources == target.subresources
    }
}

public enum PortalAction: Equatable, Sendable {
    case open(PortalTarget)
    case close(PortalDescriptor)
}

public enum PortalToolReview: Equatable, Sendable {
    public static let toolName = "portal"
    case open(PortalTarget)
    case close(String)

    public init?(argumentsJSON: String) {
        guard let value = try? JSONDecoder().decode(RPCValue.self, from: Data(argumentsJSON.utf8)) else { return nil }
        switch value["action"].string {
        case "open":
            guard let resources = PortalWire.resources(value, keys: ["action", "label", "target_port", "path", "ttl_seconds"]),
                  let label = value["label"].string, let port = value["target_port"].integer,
                  let path = value["path"].string, let lifetime = value["ttl_seconds"].integer,
                  let target = PortalTarget(label: label, port: port, path: path, lifetimeSeconds: lifetime,
                                            subresources: resources) else { return nil }
            self = .open(target)
        case "close":
            guard PortalWire.keys(value, ["action", "portal_id"]), let id = value["portal_id"].string,
                  ManagementValidation.identifier(id) else { return nil }
            self = .close(id)
        default:
            return nil
        }
    }
}

public struct PortalReview: Sendable {
    public let expiresAt: Date
    fileprivate let id: String
    fileprivate let digest: String
    fileprivate let scope: SessionScope
    fileprivate let action: PortalAction
}

public enum PortalDecision: Equatable, Sendable {
    case denied
    case opened(PortalDescriptor)
    case closed
}

public final class PortalClient: Sendable {
    public typealias Request = @Sendable (String, [String: RPCValue]) async throws -> RPCValue
    private let request: Request

    public convenience init(transport: LocalRPCClient) {
        self.init(request: { try await transport.call($0, params: $1) })
    }

    public init(request: @escaping Request) { self.request = request }

    public func list(scope: SessionScope) async throws -> [PortalDescriptor] {
        let value = try await request("portal.list", scope.params)
        guard PortalWire.keys(value, ["portals"]) else { throw RPCFailure.invalidResponse }
        let rows = try ManagementValidation.rows(value["portals"], limit: 4) {
            try PortalDescriptor($0, scope: scope)
        }
        guard Set(rows.map(\.id)).count == rows.count else { throw RPCFailure.invalidResponse }
        return rows
    }

    public func review(scope: SessionScope, action: PortalAction) async throws -> PortalReview {
        var params = scope.params
        let name: String
        let detailField: String
        switch action {
        case .open(let target):
            name = "open"
            detailField = "target"
            params.merge(target.params) { _, selected in selected }
        case .close(let portal):
            guard portal.scope == scope else { throw RPCFailure.invalidResponse }
            name = "close"
            detailField = "portal"
            params["portal_id"] = .string(portal.id)
        }
        params["action"] = .string(name)
        let result = try await request("portal.review", params)
        let value = result["review"]
        guard PortalWire.keys(result, ["review"]),
              PortalWire.keys(value, ["review_id", "digest", "session_id", "temporary", "action",
                                      "expires_ns", detailField]),
              PortalWire.matches(value, scope), value["action"].string == name,
              let id = value["review_id"].string, ManagementValidation.identifier(id),
              let digest = value["digest"].string, ManagementValidation.hash(digest),
              let expiry = PortalWire.expiry(value["expires_ns"]) else { throw RPCFailure.invalidResponse }
        switch action {
        case .open(let target):
            guard value[detailField].object == target.params else { throw RPCFailure.invalidResponse }
        case .close(let portal):
            guard try PortalDescriptor(value[detailField], scope: scope) == portal else {
                throw RPCFailure.invalidResponse
            }
        }
        return PortalReview(expiresAt: expiry, id: id, digest: digest, scope: scope, action: action)
    }

    public func decide(_ review: PortalReview, allow: Bool) async throws -> PortalDecision {
        var params = review.scope.params
        params["review_id"] = .string(review.id)
        params["digest"] = .string(review.digest)
        params["allow"] = .bool(allow)
        let value = try await request("portal.decide", params)
        if !allow {
            guard PortalWire.keys(value, ["denied"]), value["denied"].bool == true else {
                throw RPCFailure.invalidResponse
            }
            return .denied
        }
        switch review.action {
        case .open(let target):
            guard PortalWire.keys(value, ["portal"]) else { throw RPCFailure.invalidResponse }
            let row = try PortalDescriptor(value["portal"], scope: review.scope)
            guard row.matches(target) else { throw RPCFailure.invalidResponse }
            return .opened(row)
        case .close(let row):
            guard PortalWire.keys(value, ["closed", "portal_id"]), value["closed"].bool == true,
                  value["portal_id"].string == row.id else { throw RPCFailure.invalidResponse }
            return .closed
        }
    }

    public func link(for row: PortalDescriptor) async throws -> URL {
        var params = row.scope.params
        params["portal_id"] = .string(row.id)
        let value = try await request("portal.link", params)
        guard PortalWire.keys(value, ["portal", "url"]),
              try PortalDescriptor(value["portal"], scope: row.scope) == row,
              let raw = value["url"].string, raw.utf8.count <= 89,
              raw.range(of: #"^http://127\.0\.0\.1:[1-9][0-9]{0,4}/p/[0-9a-f]{64}\z"#,
                        options: .regularExpression) != nil,
              let url = URL(string: raw), let port = url.port, (1024...65535).contains(port),
              port != row.port else { throw RPCFailure.invalidResponse }
        return url
    }
}

private enum PortalWire {
    static func resources(_ value: RPCValue, keys expected: Set<String>) -> [String]? {
        if keys(value, expected) { return [] }
        guard keys(value, expected.union(["subresources"])),
              let items = value["subresources"].array, (1...8).contains(items.count) else { return nil }
        let paths = items.compactMap(\.string)
        return paths.count == items.count ? paths : nil
    }

    static func keys(_ value: RPCValue, _ keys: Set<String>) -> Bool {
        guard let fields = value.object else { return false }
        return Set(fields.keys) == keys
    }

    static func matches(_ value: RPCValue, _ scope: SessionScope) -> Bool {
        value["session_id"].string == scope.sessionID && value["temporary"].bool == scope.temporary
    }

    static func expiry(_ value: RPCValue) -> Date? {
        guard case .number(let nanoseconds) = value, nanoseconds.isFinite, nanoseconds > 0,
              let seconds = ManagementValidation.timestamp(.number(nanoseconds / 1_000_000_000)) else {
            return nil
        }
        return Date(timeIntervalSince1970: seconds)
    }
}
