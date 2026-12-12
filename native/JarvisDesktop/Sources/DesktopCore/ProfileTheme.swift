import Foundation

public enum ProfileThemeMode: String, Sendable {
    case system, light, dark

    public var title: String {
        switch self {
        case .system: "Según el sistema"
        case .light: "Claro"
        case .dark: "Oscuro"
        }
    }

    public func usesDarkPalette(systemIsDark: Bool) -> Bool {
        self == .dark || (self == .system && systemIsDark)
    }
}

public enum ProfileThemeFont: String, Sendable {
    case system, rounded, serif

    public var title: String {
        switch self {
        case .system: "Del sistema"
        case .rounded: "Redondeada"
        case .serif: "Con remates"
        }
    }
}

public struct ProfileThemePalette: Equatable, Sendable {
    public enum Role: String, CaseIterable, Sendable {
        case background, foreground, surface, accent, border
        case surfaceForeground = "surface_foreground"
        case secondaryForeground = "secondary_foreground"
        case accentForeground = "accent_foreground"

        public var title: String {
            switch self {
            case .background: "Fondo"
            case .foreground: "Texto principal"
            case .surface: "Panel"
            case .surfaceForeground: "Texto del panel"
            case .secondaryForeground: "Texto secundario"
            case .accent: "Acento"
            case .accentForeground: "Texto sobre acento"
            case .border: "Borde"
            }
        }
    }

    private let colors: [Role: UInt32]

    public func rgb(_ role: Role) -> UInt32 { colors[role, default: 0] }
    public func hex(_ role: Role) -> String { String(format: "#%06X", rgb(role)) }

    public init(_ value: RPCValue) throws {
        guard let fields = value.object, Set(fields.keys) == Set(Role.allCases.map(\.rawValue)) else {
            throw RPCFailure.invalidResponse
        }
        var decoded: [Role: UInt32] = [:]
        for role in Role.allCases {
            guard let hex = fields[role.rawValue]?.string, hex.utf8.count == 7,
                  hex.utf8.first == 35, hex.utf8.dropFirst().allSatisfy(Self.isHex),
                  let color = UInt32(hex.dropFirst(), radix: 16) else { throw RPCFailure.invalidResponse }
            decoded[role] = color
        }
        colors = decoded
        let pairs: [(Role, Role)] = [
            (.foreground, .background), (.surfaceForeground, .surface),
            (.secondaryForeground, .background), (.secondaryForeground, .surface),
            (.accentForeground, .accent), (.accent, .background), (.accent, .surface),
        ]
        guard pairs.allSatisfy({ contrast($0.0, $0.1) >= 4.5 }) else { throw RPCFailure.invalidResponse }
    }

    private static func isHex(_ byte: UInt8) -> Bool {
        (48...57).contains(byte) || (65...70).contains(byte) || (97...102).contains(byte)
    }

    private func contrast(_ left: Role, _ right: Role) -> Double {
        let a = Self.luminance(rgb(left)), b = Self.luminance(rgb(right))
        return (max(a, b) + 0.05) / (min(a, b) + 0.05)
    }

    private static func luminance(_ color: UInt32) -> Double {
        func linear(_ shift: UInt32) -> Double {
            let channel = Double((color >> shift) & 255) / 255
            return channel <= 0.04045 ? channel / 12.92 : pow((channel + 0.055) / 1.055, 2.4)
        }
        return 0.2126 * linear(16) + 0.7152 * linear(8) + 0.0722 * linear(0)
    }
}

public struct ProfileThemeDefinition: Equatable, Sendable {
    public let name: String
    public let description: String
    public let light: ProfileThemePalette
    public let dark: ProfileThemePalette
    public let font: ProfileThemeFont

    public init(_ value: RPCValue) throws {
        let required: Set<String> = ["name", "description", "light", "dark"]
        guard let fields = value.object, required.isSubset(of: Set(fields.keys)),
              Set(fields.keys).isSubset(of: required.union(["font"])),
              let name = value["name"].string, Self.validText(name, limit: 80),
              let description = value["description"].string, Self.validText(description, limit: 256)
        else { throw RPCFailure.invalidResponse }
        self.name = name
        self.description = description
        light = try ProfileThemePalette(value["light"])
        dark = try ProfileThemePalette(value["dark"])
        if let encoded = fields["font"] {
            guard let raw = encoded.string, let font = ProfileThemeFont(rawValue: raw) else {
                throw RPCFailure.invalidResponse
            }
            self.font = font
        } else { font = .system }
    }

    public func palette(mode: ProfileThemeMode, systemIsDark: Bool) -> ProfileThemePalette {
        mode.usesDarkPalette(systemIsDark: systemIsDark) ? dark : light
    }

    private static func validText(_ text: String, limit: Int) -> Bool {
        !text.isEmpty && text.utf8.count <= limit && text == text.trimmingCharacters(in: .whitespacesAndNewlines)
            && !text.unicodeScalars.contains {
                switch $0.properties.generalCategory {
                case .control, .format, .lineSeparator, .paragraphSeparator, .surrogate: true
                default: false
                }
            }
    }
}

public struct ProfileThemeStatus: Equatable, Sendable {
    public let revision: Int
    public let selectedID: String?
    public let mode: ProfileThemeMode
    public let themes: [String: ProfileThemeDefinition]
    public var active: ProfileThemeDefinition? { selectedID.flatMap { themes[$0] } }

    public init(_ value: RPCValue) throws {
        guard let fields = value.object, Set(fields.keys) == ["revision", "selection", "themes"],
              let revision = Self.revision(value["revision"]),
              let selection = value["selection"].object, Set(selection.keys) == ["id", "mode"],
              let rawMode = selection["mode"]?.string, let mode = ProfileThemeMode(rawValue: rawMode),
              let rows = value["themes"].array, rows.count <= 16
        else { throw RPCFailure.invalidResponse }
        var themes: [String: ProfileThemeDefinition] = [:]
        for row in rows {
            guard let object = row.object, Set(object.keys) == ["id", "definition"],
                  let id = row["id"].string, Self.validID(id), themes[id] == nil else {
                throw RPCFailure.invalidResponse
            }
            themes[id] = try ProfileThemeDefinition(row["definition"])
        }
        if selection["id"] == .null {
            selectedID = nil
        } else {
            guard let id = selection["id"]?.string, themes[id] != nil else { throw RPCFailure.invalidResponse }
            selectedID = id
        }
        self.revision = revision
        self.mode = mode
        self.themes = themes
    }

    fileprivate static func revision(_ value: RPCValue) -> Int? {
        guard let number = value.integer, (0...((1 << 52) - 1)).contains(number) else { return nil }
        return number
    }

    fileprivate static func validID(_ id: String) -> Bool {
        func alphaNumeric(_ byte: UInt8) -> Bool { (48...57).contains(byte) || (97...122).contains(byte) }
        return (1...32).contains(id.utf8.count) && id.utf8.first.map(alphaNumeric) == true
            && id.utf8.dropFirst().allSatisfy { alphaNumeric($0) || $0 == 45 || $0 == 95 }
    }
}

public struct ProfileThemeReview: Equatable, Sendable {
    public enum Action: String, Sendable { case install = "import", set }
    public static let toolName = "theme"
    public let action: Action
    public let id: String?
    public let expectedRevision: Int
    public let definition: ProfileThemeDefinition?
    public let apply: Bool
    public let mode: ProfileThemeMode?

    public init?(argumentsJSON: String, source: SessionScope) {
        guard !source.temporary, argumentsJSON.utf8.count <= 8_192,
              let value = try? JSONDecoder().decode(RPCValue.self, from: Data(argumentsJSON.utf8))
        else { return nil }
        self.init(value)
    }

    fileprivate init?(_ value: RPCValue) {
        guard let fields = value.object, let raw = value["action"].string,
              let action = Action(rawValue: raw),
              let revision = ProfileThemeStatus.revision(value["expected_revision"]),
              let rawID = fields["id"] else { return nil }
        self.action = action
        expectedRevision = revision
        if rawID == .null, action == .set { id = nil }
        else if let identifier = rawID.string, ProfileThemeStatus.validID(identifier) { id = identifier }
        else { return nil }
        if let encoded = fields["mode"] {
            guard let rawMode = encoded.string, let selected = ProfileThemeMode(rawValue: rawMode) else {
                return nil
            }
            mode = selected
        } else { mode = nil }
        let base: Set<String> = ["action", "id", "expected_revision", "mode"]
        switch action {
        case .set:
            guard Set(fields.keys) == base else { return nil }
            apply = true
            definition = nil
        case .install:
            guard Set(fields.keys).isSubset(of: base.union(["apply", "definition"])),
                  let candidate = try? ProfileThemeDefinition(value["definition"]) else { return nil }
            if let encoded = fields["apply"] {
                guard let flag = encoded.bool else { return nil }
                apply = flag
            } else { apply = false }
            guard mode == nil || apply else { return nil }
            definition = candidate
        }
    }

    public struct Preview: Equatable, Sendable {
        public let action: Action
        public let id: String?
        public let definition: ProfileThemeDefinition?
        public let apply: Bool
        public let mode: ProfileThemeMode?
        public let previousID: String?
        public let previousName: String?
        public let previousMode: ProfileThemeMode
    }

    public func preview(in status: ProfileThemeStatus) -> Preview? {
        guard expectedRevision == status.revision else { return nil }
        let candidate: ProfileThemeDefinition?
        switch action {
        case .install:
            guard let id, status.themes[id] == nil, status.themes.count < 16 else { return nil }
            candidate = definition
        case .set:
            candidate = id.flatMap { status.themes[$0] }
            guard id == nil || candidate != nil else { return nil }
        }
        return Preview(action: action, id: id, definition: candidate, apply: apply,
                       mode: apply ? (mode ?? status.mode) : nil,
                       previousID: status.selectedID, previousName: status.active?.name,
                       previousMode: status.mode)
    }
}

public struct PluginThemeSource: Identifiable, Sendable {
    public let plugin: PluginDescriptor
    public let file: ExtensionFileDescriptor
    public var id: String { plugin.id + "/" + String(plugin.revision) + "/" + file.hash + "/" + file.path }
    public var parameters: RPCValue {
        var args = plugin.revisionParams
        args["path"] = .string(file.path)
        args["resource_sha256"] = .string(file.hash)
        return .object(args)
    }

    public init?(plugin: PluginDescriptor, file: ExtensionFileDescriptor) {
        guard plugin.enabled, file.mediaType == "application/json",
              (1...ProfileThemeImport.limit).contains(file.bytes),
              file.path.range(of: #"^themes/[a-z0-9][a-z0-9_-]{0,31}\.json\z"#,
                              options: .regularExpression) != nil else { return nil }
        self.plugin = plugin
        self.file = file
    }
}

public struct ProfileThemeImport: Sendable {
    public static let limit = 16 * 1024
    public let id: String
    public let digest: String
    public let expires: Date
    public let url: String?
    public let mode: ProfileThemeMode?
    public let preview: ProfileThemeReview.Preview?
    public let hash: String?
    public let bytes: Int?
    public let revision: Int

    public init(_ value: RPCValue, status: ProfileThemeStatus, url: String?, mode: ProfileThemeMode?,
                fileHash: String? = nil, afterDownload: Bool = false,
                plugin: PluginThemeSource? = nil) throws {
        let installing = url == nil || afterDownload
        var keys: Set<String> = ["review_id", "digest", "stage", "expected_revision", "url", "mode", "expires_at"]
        if installing { keys.formUnion(["id", "definition", "bytes", "sha256"]) }
        if let plugin {
            keys.insert("plugin")
            guard url == nil, !afterDownload, fileHash == nil,
                  value["plugin"] == plugin.parameters,
                  value["bytes"].integer == plugin.file.bytes else { throw RPCFailure.invalidResponse }
        }
        guard let fields = value.object, Set(fields.keys) == keys,
              let id = value["review_id"].string, ManagementValidation.identifier(id),
              let digest = value["digest"].string, ManagementValidation.hash(digest),
              let deadline = ManagementValidation.timestamp(value["expires_at"]),
              value["stage"].string == (installing ? "install" : "download"),
              value["expected_revision"].integer == status.revision,
              value["url"] == (url.map(RPCValue.string) ?? .null),
              value["mode"] == (mode.map { RPCValue.string($0.rawValue) } ?? .null)
        else { throw RPCFailure.invalidResponse }
        self.id = id
        self.digest = digest
        self.expires = Date(timeIntervalSince1970: deadline)
        self.url = url
        self.mode = mode
        self.revision = status.revision
        if installing {
            guard let hash = value["sha256"].string, ManagementValidation.hash(hash),
                  url == nil ? hash == (plugin?.file.hash ?? fileHash) : fileHash == nil,
                  let bytes = value["bytes"].integer, (1...Self.limit).contains(bytes)
            else { throw RPCFailure.invalidResponse }
            var args: [String: RPCValue] = ["action": .string("import"), "id": value["id"],
                "definition": value["definition"], "expected_revision": value["expected_revision"]]
            if mode != nil { args["mode"] = value["mode"]; args["apply"] = .bool(true) }
            guard let preview = ProfileThemeReview(.object(args))?.preview(in: status)
            else { throw RPCFailure.invalidResponse }
            self.preview = preview
            self.hash = hash
            self.bytes = bytes
        } else {
            guard fileHash == nil, let url, url.hasPrefix("https://"), url.utf8.count <= 2048,
                  url.utf8.allSatisfy({ (33...126).contains($0) }), !url.contains("?"),
                  !url.contains("#"), !url.contains("@") else { throw RPCFailure.invalidResponse }
            preview = nil
            hash = nil
            bytes = nil
        }
    }

    public func decision(allow: Bool) -> [String: RPCValue] {
        ["review_id": .string(id), "digest": .string(digest), "allow": .bool(allow)]
    }
}
