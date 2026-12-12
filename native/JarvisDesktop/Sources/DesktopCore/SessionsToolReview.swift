import Foundation

/// The exact session administration arguments shown before a one-use approval.
public struct SessionsToolReview: Equatable, Sendable {
    public struct Target: Identifiable, Equatable, Sendable {
        public let id: String
        public let revision: Int
        public let title: String
        public var displayTitle: String { ManagementValidation.visibleApprovalText(title) }

        fileprivate init(_ value: RPCValue) throws {
            guard SessionsToolReview.keys(value, ["session_id", "expected_revision", "expected_title"]),
                  let id = value["session_id"].string, ManagementValidation.identifier(id),
                  let revision = value["expected_revision"].integer, revision > 0,
                  let title = value["expected_title"].string, ManagementValidation.text(title, limit: 512)
            else { throw RPCFailure.invalidResponse }
            self.id = id
            self.revision = revision
            self.title = title
        }
    }

    public static let toolName = "sessions"
    public let title: String
    public let effect: String
    public let fields: [String]
    public let targets: [Target]

    public init?(argumentsJSON: String) {
        guard argumentsJSON.utf8.count <= 32_768,
              let value = try? JSONDecoder().decode(RPCValue.self, from: Data(argumentsJSON.utf8)),
              let review = try? Self(value) else { return nil }
        self = review
    }

    private init(_ value: RPCValue) throws {
        guard let action = value["action"].string, let object = value.object else {
            throw RPCFailure.invalidResponse
        }
        if action == "group_folders" {
            guard Self.keys(value, ["action"]) else { throw RPCFailure.invalidResponse }
            title = "Consultar carpetas disponibles para el grupo"
            effect = "Codex verá el nombre, identificador y revisión de cada carpeta registrada por ti."
            fields = ["Las rutas y el contenido de las carpetas se mantienen privados."]
            targets = []
            return
        }
        if action == "list" {
            let offset = object["offset"] ?? .number(0)
            let limit = object["limit"] ?? .number(8)
            guard Set(object.keys).isSubset(of: ["action", "offset", "limit", "group_name"]),
                  let start = offset.integer, (0...20_000).contains(start),
                  let count = limit.integer, (1...8).contains(count) else { throw RPCFailure.invalidResponse }
            title = "Consultar conversaciones y grupos"
            effect = "Codex recibirá metadatos de esta carpeta, incluidos títulos, grupos y responsables."
            var lines = ["Desde la posición \(start + 1) · hasta \(count) conversaciones"]
            if let group = object["group_name"] { lines.append("Grupo · \(try Self.reviewedLabel(group))") }
            fields = lines
            targets = []
            return
        }

        let base: Set<String> = ["action", "workspace_id", "security_generation"]
        guard let workspace = value["workspace_id"].string, ManagementValidation.identifier(workspace),
              let generation = value["security_generation"].integer, generation >= 0 else {
            throw RPCFailure.invalidResponse
        }
        var lines = ["Carpeta \(workspace) · generación \(generation)"]
        switch action {
        case "order":
            guard Self.keys(value, base.union(["targets"])) else { throw RPCFailure.invalidResponse }
            title = "Ordenar conversaciones"
            effect = "Jarvis adelantará estas conversaciones en el orden indicado dentro de su sección. Se respetarán las fijaciones."
            targets = try Self.targetRows(value["targets"], minimum: 1)
        case "group_order":
            guard Self.keys(value, base.union(["groups"])), let groups = value["groups"].array,
                  (1...24).contains(groups.count) else { throw RPCFailure.invalidResponse }
            var seen = Set<String>()
            for (index, group) in groups.enumerated() {
                guard Self.keys(group, ["name", "group_id", "expected_group_revision"]),
                      let id = group["group_id"].string, ManagementValidation.identifier(id),
                      seen.insert(id).inserted, let revision = group["expected_group_revision"].integer,
                      revision > 0 else { throw RPCFailure.invalidResponse }
                lines.append("\(index + 1). \(try Self.reviewedLabel(group["name"])) · revisión \(revision)\n\(id)")
            }
            title = "Ordenar grupos de la carpeta"
            effect = "Jarvis mostrará los grupos en este orden. Cada conversación conservará su grupo."
            targets = []
        case "group_workspace", "group_start":
            let starting = action == "group_start"
            var expected = base.union(["name", "group_id", "expected_group_revision", "directory"])
            if starting { expected.formUnion(["title", "default_pinned"]) }
            guard Self.keys(value, expected), let revision = value["expected_group_revision"].integer,
                  revision > 0, value["group_id"].string != nil else { throw RPCFailure.invalidResponse }
            let group = try Self.reviewedLabel(value["name"])
            lines = ["Grupo de origen · \(group)",
                     "\(try Self.groupIdentity(value["group_id"])) · revisión \(revision)",
                     "Carpeta de origen · \(workspace) · generación \(generation)"]
            let directory = value["directory"]
            if directory == .null {
                guard !starting else { throw RPCFailure.invalidResponse }
                title = "Quitar la carpeta preferida del grupo"
                effect = "Jarvis retirará la preferencia. La carpeta y las conversaciones actuales se conservarán."
            } else {
                lines.append(contentsOf: try Self.directoryFields(directory))
                if starting {
                    title = "Crear una conversación privada en la carpeta del grupo"
                    effect = "Jarvis creará un chat vacío. No copiará historial, miembros ni credenciales. No ejecutará tareas ni creará ramas."
                    lines.insert("Título · \(try Self.reviewedLabel(value["title"]))", at: 0)
                    if directory["workspace_id"].string != workspace {
                        lines.append("La etiqueta «\(group)» pertenecerá al espacio de destino.")
                    }
                    if let pinned = value["default_pinned"].bool {
                        lines.append(pinned ? "Fijar la conversación nueva" : "Dejar la conversación nueva sin fijar")
                    } else if value["default_pinned"] == .null {
                        lines.append("Sin preferencia de fijación")
                    } else { throw RPCFailure.invalidResponse }
                } else {
                    title = "Elegir la carpeta preferida del grupo"
                    effect = "Se guardará la carpeta para nuevos chats. Crearlos requerirá otra aprobación. Las conversaciones actuales no se moverán."
                }
            }
            targets = []
        case "group_defaults", "group_join":
            let joining = action == "group_join"
            var expected = base.union(["name", "group_id", "expected_group_revision", "default_pinned"])
            if joining { expected.insert("targets") }
            guard Self.keys(value, expected), let revision = value["expected_group_revision"].integer,
                  revision > 0, value["group_id"].string != nil else { throw RPCFailure.invalidResponse }
            lines.append("Grupo · \(try Self.reviewedLabel(value["name"]))")
            lines.append("\(try Self.groupIdentity(value["group_id"])) · revisión \(revision)")
            if let pinned = value["default_pinned"].bool {
                lines.append(pinned ? "Fijar conversaciones" : "Desfijar conversaciones")
            } else if value["default_pinned"] == .null {
                lines.append("Conservar la fijación de cada conversación")
            } else { throw RPCFailure.invalidResponse }
            title = joining ? "Incorporar conversaciones al grupo" : "Cambiar la preferencia del grupo"
            if joining {
                effect = "Jarvis moverá las conversaciones indicadas y aplicará la preferencia revisada del grupo."
                targets = try Self.targetRows(value["targets"], minimum: 1)
            } else {
                effect = "Esta preferencia se aplicará al incorporar conversaciones con tu aprobación. Las actuales se conservan."
                targets = []
            }
        case "patch_many":
            let changes = value["changes"]
            guard let patch = changes.object, !patch.isEmpty,
                  Set(patch.keys).isSubset(of: ["pinned", "group"]) else { throw RPCFailure.invalidResponse }
            let group = patch["group"]
            let changesGroup = group?.string != nil
            var fields = base.union(["targets", "changes"])
            if changesGroup { fields.insert("group_id") }
            guard Self.keys(value, fields) else { throw RPCFailure.invalidResponse }
            if let pinned = patch["pinned"] {
                guard let enabled = pinned.bool else { throw RPCFailure.invalidResponse }
                lines.append(enabled ? "Fijar conversaciones" : "Desfijar conversaciones")
            }
            if let group {
                if group == .null { lines.append("Quitar del grupo actual") }
                else {
                    lines.append("Mover al grupo · \(try Self.reviewedLabel(group))")
                    lines.append(try Self.groupIdentity(value["group_id"]))
                }
            }
            title = "Cambiar configuración de conversaciones"
            effect = "Jarvis aplicará el cambio al lote completo si todas las revisiones siguen vigentes."
            targets = try Self.targetRows(value["targets"], minimum: 1)
        case "group_create":
            guard Self.keys(value, base.union(["name"])) else { throw RPCFailure.invalidResponse }
            lines.append("Grupo · \(try Self.reviewedLabel(value["name"]))")
            title = "Crear grupo"
            effect = "Jarvis añadirá el grupo vacío a esta carpeta."
            targets = []
        case "group_rename", "group_delete":
            let rename = action == "group_rename"
            var expected = base.union(["name", "group_id", "expected_group_revision", "targets"])
            if rename { expected.insert("new_name") }
            let id = value["group_id"]
            guard Self.keys(value, expected), let revision = value["expected_group_revision"].integer,
                  id == .null ? revision == 0 : revision > 0 else { throw RPCFailure.invalidResponse }
            lines.append("Grupo · \(try Self.reviewedLabel(value["name"]))")
            lines.append("\(try Self.groupIdentity(id)) · revisión \(revision)")
            if rename { lines.append("Nuevo nombre · \(try Self.reviewedLabel(value["new_name"]))") }
            title = rename ? "Renombrar grupo" : "Eliminar grupo"
            effect = rename ? "Las conversaciones indicadas pasarán al grupo con el nuevo nombre."
                : "Las conversaciones indicadas se conservarán sin grupo."
            targets = try Self.targetRows(value["targets"], minimum: 0)
        case "assign_owner":
            guard Self.keys(value, base.union(["target", "assignee"])) else { throw RPCFailure.invalidResponse }
            let assignee = value["assignee"]
            if assignee == .null {
                title = "Retirar responsable"
            } else {
                guard Self.keys(assignee, ["kind", "id"]), let kind = assignee["kind"].string,
                      let id = assignee["id"].string else { throw RPCFailure.invalidResponse }
                switch kind {
                case "client" where ProductCoordinationValidation.clientID(id):
                    lines.append("Cliente responsable · \(id)")
                case "agent" where ManagementValidation.identifier(id, agent: true)
                    && !id.contains(where: \.isNewline):
                    lines.append("Agente responsable · \(id)")
                default: throw RPCFailure.invalidResponse
                }
                title = "Asignar responsable"
            }
            effect = "La asignación registra la responsabilidad. El acceso sigue bajo los permisos de la conversación."
            targets = [try Target(value["target"])]
        default: throw RPCFailure.invalidResponse
        }
        fields = lines
    }

    fileprivate static func keys(_ value: RPCValue, _ expected: Set<String>) -> Bool {
        value.object.map { Set($0.keys) == expected } == true
    }

    private static func reviewedLabel(_ value: RPCValue) throws -> String {
        guard let name = value.string, ManagementValidation.text(name, limit: 128) else {
            throw RPCFailure.invalidResponse
        }
        return ManagementValidation.visibleApprovalText(name)
    }

    private static func groupIdentity(_ value: RPCValue) throws -> String {
        if value == .null { return "Grupo existente sin identificador" }
        guard let id = value.string, ManagementValidation.identifier(id) else { throw RPCFailure.invalidResponse }
        return "Identificador del grupo \(id)"
    }

    private static func directoryFields(_ value: RPCValue) throws -> [String] {
        guard keys(value, ["workspace_id", "revision", "name", "worktree"]),
              let id = value["workspace_id"].string, ManagementValidation.identifier(id),
              let revision = value["revision"].integer, revision > 0,
              let worktree = value["worktree"].bool else { throw RPCFailure.invalidResponse }
        return ["Carpeta de destino · \(try reviewedLabel(value["name"]))",
                "\(id) · revisión \(revision)",
                worktree ? "Se exige el árbol de trabajo Git ya registrado." : "Carpeta sin requisito de árbol Git"]
    }

    private static func targetRows(_ value: RPCValue, minimum: Int) throws -> [Target] {
        let rows = try ManagementValidation.rows(value, limit: 8, parse: Target.init)
        guard rows.count >= minimum, Set(rows.map(\.id)).count == rows.count else {
            throw RPCFailure.invalidResponse
        }
        return rows
    }
}
