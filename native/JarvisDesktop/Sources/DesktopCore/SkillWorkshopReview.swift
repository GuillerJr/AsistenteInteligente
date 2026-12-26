import CryptoKit
import Foundation

public struct SkillWorkshopReview: Equatable, Sendable {
    public enum Action: String, Equatable, Sendable {
        case list, create, view, versions, patch, archive, restore
        case editManifest = "edit_manifest"
        case addFile = "add_file"
        case addBinary = "add_binary"
        case writeFile = "write_file"
        case writeBinary = "write_binary"
        case removeFile = "remove_file"

        public var addsResource: Bool { self == .addFile || self == .addBinary }
        public var writesTextResource: Bool { self == .writeFile || self == .addFile }
        fileprivate var writesBinaryResource: Bool { self == .writeBinary || self == .addBinary }

        public var title: String {
            switch self {
            case .list: "Consultar habilidades del agente"
            case .create: "Crear habilidad deshabilitada"
            case .view: "Consultar una habilidad"
            case .versions: "Consultar historial de versiones"
            case .patch: "Sustituir un fragmento de texto"
            case .editManifest: "Editar manifiesto de una habilidad"
            case .archive: "Archivar habilidad"
            case .restore: "Restaurar habilidad deshabilitada"
            case .addFile: "Añadir un recurso de texto a la habilidad"
            case .addBinary: "Añadir un recurso binario a la habilidad"
            case .writeFile: "Guardar recurso de una habilidad"
            case .writeBinary: "Guardar un recurso binario"
            case .removeFile: "Retirar recurso de una habilidad"
            }
        }

        public var buttonTitle: String {
            switch self {
            case .list, .view, .versions: "Autorizar consulta"
            case .patch: "Aplicar sustitución"
            case .create: "Crear habilidad"
            case .editManifest: "Guardar manifiesto"
            case .archive: "Archivar habilidad"
            case .restore: "Restaurar habilidad"
            case .addFile: "Añadir recurso"
            case .addBinary: "Añadir binario"
            case .writeFile: "Guardar recurso"
            case .writeBinary: "Guardar binario"
            case .removeFile: "Retirar recurso"
            }
        }
    }

    public struct Patch: Equatable, Sendable {
        public let oldText: String
        public let newText: String
        public var displayOldText: String { Self.visible(oldText) }
        public var displayNewText: String { Self.visible(newText) }

        fileprivate init(_ value: RPCValue) throws {
            guard let old = value["old_text"].string, let new = value["new_text"].string,
                  (1...4000).contains(old.utf8.count), new.utf8.count <= 4000,
                  !old.utf8.contains(0), !new.utf8.contains(0), !old.utf8.elementsEqual(new.utf8)
            else { throw RPCFailure.invalidResponse }
            oldText = old
            newText = new
        }

        // Swift String equality merges canonically equivalent forms. A literal patch must not.
        public static func == (lhs: Self, rhs: Self) -> Bool {
            lhs.oldText.utf8.elementsEqual(rhs.oldText.utf8) && lhs.newText.utf8.elementsEqual(rhs.newText.utf8)
        }

        private static func visible(_ text: String) -> String {
            text.unicodeScalars.map { scalar in
                switch scalar {
                case " ": return "␠"
                case "\\": return "\\\\"
                case "\n": return "\\n\n"
                case "\r": return "\\r"
                case "\t": return "\\t"
                default:
                    if scalar == "␠" || scalar.properties.isWhitespace || scalar.properties.isDefaultIgnorableCodePoint
                        || [.control, .format, .nonspacingMark, .enclosingMark].contains(scalar.properties.generalCategory) {
                        return "\\u{\(String(scalar.value, radix: 16))}"
                    }
                    return String(scalar)
                }
            }.joined()
        }
    }

    public struct Binary: Equatable, Sendable {
        public let bytes: Int
        public let hash: String
        public let contentBase64: String

        fileprivate static func acceptsPath(_ path: String) -> Bool {
            let extensions: Set<String> = [
                "bin", "dat", "gif", "ico", "jpeg", "jpg", "mp3", "ogg", "otf", "png",
                "ttf", "wav", "webp", "woff", "woff2"
            ]
            guard let leaf = path.split(separator: "/").last, let index = leaf.lastIndex(of: ".")
            else { return false }
            return extensions.contains(leaf[leaf.index(after: index)...].lowercased())
        }

        fileprivate init(_ value: RPCValue, path: String) throws {
            guard Self.acceptsPath(path),
                  let encoded = value["content_base64"].string, (4...10_924).contains(encoded.utf8.count),
                  let data = Data(base64Encoded: encoded), (1...8192).contains(data.count),
                  data.base64EncodedString() == encoded else { throw RPCFailure.invalidResponse }
            let digest = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
            if let expected = value.object?["content_sha256"], expected.string != digest {
                throw RPCFailure.invalidResponse
            }
            bytes = data.count
            hash = digest
            contentBase64 = encoded
        }
    }

    public struct Target: Equatable, Sendable {
        public let id: String
        public let name: String?
        public let revision: Int
        public let hash: String
        public var displayName: String? { name.map { ManagementValidation.visibleApprovalText($0) } }

        fileprivate init(_ value: RPCValue, legacy: Bool) throws {
            guard let id = value["skill_id"].string, id.hasPrefix("skill_"),
                  ManagementValidation.identifier(String(id.dropFirst(6))),
                  let revision = value["expected_revision"].integer, revision > 0,
                  let hash = value["expected_sha256"].string, ManagementValidation.hash(hash)
            else { throw RPCFailure.invalidResponse }
            if legacy {
                name = nil
            } else {
                guard let expected = value["expected_name"].string,
                      ManagementValidation.text(expected, limit: 256) else { throw RPCFailure.invalidResponse }
                name = expected
            }
            self.id = id
            self.revision = revision
            self.hash = hash
        }
    }

    public static let toolName = "skill_workshop"
    public let action: Action
    public let agentID: String?
    public let agentRevision: Int?
    public let target: Target?
    public let version: Int?
    public let patch: Patch?
    public let resourcePath: String?
    public let resourceHash: String?
    public let binary: Binary?
    public let text: String?
    public let query: String?
    public let offset: Int?
    public let limit: Int?

    public var displayPath: String? { resourcePath.map { ManagementValidation.visibleApprovalText($0) } }
    public var displayText: String? {
        text.map { ManagementValidation.visibleApprovalText($0, preservingLineBreaks: true) }
    }
    public var displayQuery: String? { query.map { ManagementValidation.visibleApprovalText($0) } }

    public var effect: String {
        switch action {
        case .list:
            "El modelo recibirá los datos de identificación y estado de esta página de habilidades."
        case .versions:
            "El modelo recibirá solo los metadatos de la revisión actual y de las anteriores. Esta consulta no modifica, restaura ni habilita la habilidad."
        case .view:
            if let version {
                (resourcePath == nil ? "El modelo podrá leer el manifiesto de la revisión histórica \(version)."
                    : "El modelo podrá leer el recurso de la revisión histórica \(version). Si es binario, solo recibirá su ruta, tamaño y huella.")
                    + " Esta consulta no modifica, restaura ni habilita la habilidad."
            } else {
                resourcePath == nil ? "El modelo podrá leer el manifiesto de la revisión indicada."
                    : "El modelo podrá leer el texto del recurso indicado. Si es binario, sólo recibirá su ruta, tamaño y huella."
            }
        case .patch:
            (resourcePath == nil ? "Jarvis editará el manifiesto SKILL.md." : "Jarvis editará el recurso de texto indicado.")
                + " Debe haber una sola coincidencia literal. Jarvis conservará la versión anterior."
                + " Esta aprobación no habilita una habilidad desactivada. Si ya estaba habilitada, seguirá activa con los cambios desde el próximo turno."
        case .create:
            "Jarvis guardará una copia local deshabilitada. Habilitarla requiere otra decisión."
        case .editManifest:
            "Jarvis guardará el manifiesto completo como nueva revisión y conservará los recursos."
        case .archive:
            "Jarvis deshabilitará la habilidad y conservará su manifiesto, recursos e historial."
        case .restore:
            "Jarvis devolverá la habilidad al catálogo deshabilitada y conservará su historial."
        case .addFile, .addBinary:
            "Jarvis añadirá la ruta a SKILL.md y guardará el contenido sin ejecutarlo. "
                + "La habilidad quedará deshabilitada. Para habilitarla tendrás que aprobarlo por separado."
        case .writeFile:
            "Jarvis guardará el texto en el recurso indicado y conservará la versión anterior."
        case .writeBinary:
            "Jarvis guardará los datos sin abrirlos ni ejecutarlos. Al cambiar el recurso, conservará la versión anterior y deshabilitará la habilidad."
        case .removeFile:
            "Jarvis conservará el archivo retirado en la versión anterior. Retirar un recurso binario deshabilita la habilidad."
        }
    }

    public init?(argumentsJSON: String, source: SessionScope) {
        guard !source.temporary, argumentsJSON.utf8.count <= 131_072,
              let value = try? JSONDecoder().decode(RPCValue.self, from: Data(argumentsJSON.utf8)),
              let review = try? Self(value) else { return nil }
        self = review
    }

    private init(_ value: RPCValue) throws {
        guard let arguments = value.object else { throw RPCFailure.invalidResponse }
        let keys = Set(arguments.keys)
        let revisionFields: Set<String> = ["skill_id", "expected_revision", "expected_sha256"]
        if keys == revisionFields.union(["text"]) {
            action = .editManifest
            target = try Target(value, legacy: true)
            version = nil
            patch = nil
            text = try Self.boundedText(value["text"])
            agentID = nil
            agentRevision = nil
            resourcePath = nil
            resourceHash = nil
            binary = nil
            query = nil
            offset = nil
            limit = nil
            return
        }
        let common: Set<String> = ["action", "agent_id", "expected_agent_revision"]
        guard let raw = value["action"].string, let action = Action(rawValue: raw),
              let agent = value["agent_id"].string,
              agent.range(of: #"\A[a-z][a-z0-9_-]{0,63}\z"#, options: .regularExpression) != nil,
              let revision = value["expected_agent_revision"].integer, revision > 0
        else { throw RPCFailure.invalidResponse }
        self.action = action
        agentID = agent
        agentRevision = revision

        var selected: Target?
        var historicalVersion: Int?
        var replacement: Patch?
        var path: String?
        var hash: String?
        var binaryResource: Binary?
        var contents: String?
        var filter: String?
        var start: Int?
        var count: Int?
        if action == .list {
            guard keys.isSubset(of: common.union(["query", "offset", "limit"])) else { throw RPCFailure.invalidResponse }
            if let query = arguments["query"] {
                guard let term = query.string, ManagementValidation.text(term, limit: 256, empty: true)
                else { throw RPCFailure.invalidResponse }
                filter = term
            }
            if let offset = arguments["offset"] {
                guard let n = offset.integer, (0...32).contains(n) else { throw RPCFailure.invalidResponse }
                start = n
            }
            if let limit = arguments["limit"] {
                guard let n = limit.integer, (1...16).contains(n) else { throw RPCFailure.invalidResponse }
                count = n
            }
        } else if action == .create {
            guard keys == common.union(["text"]) else { throw RPCFailure.invalidResponse }
            contents = try Self.boundedText(value["text"])
        } else {
            var required = common.union(revisionFields).union(["expected_name"])
            if action == .view {
                if arguments["path"] != nil { required.insert("path") }
                if arguments["version"] != nil { required.insert("version") }
            }
            if action == .patch {
                required.formUnion(["old_text", "new_text"])
                if arguments["path"] != nil { required.formUnion(["path", "expected_resource_sha256"]) }
            }
            if action == .editManifest { required.insert("text") }
            if action.writesTextResource || action.writesBinaryResource || action == .removeFile {
                required.insert("path")
                if !action.addsResource { required.insert("expected_resource_sha256") }
                if action.writesTextResource { required.insert("text") }
                if action.writesBinaryResource {
                    required.insert("content_base64")
                    if arguments["content_sha256"] != nil { required.insert("content_sha256") }
                }
            }
            guard keys == required else { throw RPCFailure.invalidResponse }
            let selector = try Target(value, legacy: false)
            selected = selector
            if let rawVersion = arguments["version"] {
                guard let version = rawVersion.integer, version > 0, version < selector.revision
                else { throw RPCFailure.invalidResponse }
                historicalVersion = version
            }
            if action == .patch { replacement = try Patch(value) }
            if let rawPath = arguments["path"] {
                path = try Self.checkedPath(rawPath, adding: action.addsResource)
            }
            if action.writesBinaryResource, let path {
                binaryResource = try Binary(value, path: path)
            }
            if action.writesTextResource || action == .patch, let path, Binary.acceptsPath(path) {
                throw RPCFailure.invalidResponse
            }
            if let rawHash = arguments["expected_resource_sha256"] {
                if (action != .writeFile && action != .writeBinary) || rawHash != .null {
                    guard let digest = rawHash.string, ManagementValidation.hash(digest)
                    else { throw RPCFailure.invalidResponse }
                    hash = digest
                }
            }
            if let rawText = arguments["text"] {
                contents = try Self.boundedText(rawText, empty: action.writesTextResource)
            }
        }
        target = selected
        version = historicalVersion
        patch = replacement
        resourcePath = path
        resourceHash = hash
        binary = binaryResource
        text = contents
        query = filter
        offset = start
        limit = count
    }

    private static func boundedText(_ value: RPCValue, empty: Bool = false) throws -> String {
        guard let text = value.string, ManagementValidation.text(text, limit: 8000, empty: empty)
        else { throw RPCFailure.invalidResponse }
        return text
    }

    private static func checkedPath(_ value: RPCValue, adding: Bool) throws -> String {
        var privateNames: Set<String> = ["auth.json", "history.json", "history.jsonl", "credentials.json", ".env"]
        if adding { privateNames.insert("skill.md") }
        let forbidden = CharacterSet(charactersIn: "\\:\n\r")
        let locale = Locale(identifier: "en_US_POSIX")
        guard let path = value.string, ManagementValidation.text(path, limit: 512),
              path.folding(options: .caseInsensitive, locale: locale) != "skill.md",
              path.rangeOfCharacter(from: forbidden) == nil
        else { throw RPCFailure.invalidResponse }
        let parts = path.components(separatedBy: "/")
        guard parts.count <= 16, parts.allSatisfy({ part in
            !part.isEmpty && part.unicodeScalars.first != "."
                && !privateNames.contains(part.folding(options: .caseInsensitive, locale: locale))
        }) else { throw RPCFailure.invalidResponse }
        if adding {
            let roots = ["assets", "examples", "references", "scripts", "templates"]
            guard parts.count >= 2, roots.contains(parts[0]),
                  parts.allSatisfy({ $0 == $0.trimmingCharacters(in: .whitespacesAndNewlines) }),
                  !path.unicodeScalars.contains(where: {
                      [.control, .format, .lineSeparator, .paragraphSeparator].contains($0.properties.generalCategory)
                  }) else { throw RPCFailure.invalidResponse }
        }
        return path
    }
}
