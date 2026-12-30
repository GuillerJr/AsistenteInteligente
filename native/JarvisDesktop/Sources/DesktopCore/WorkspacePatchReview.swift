import Foundation

/// One change per approval. Binary bytes can never carry an execution grant.
public struct WorkspacePatchReview: Sendable {
    public static let toolName = "workspace_patch"
    public let title: String
    public let approvalButtonTitle: String
    public let detail: String
    public let isText: Bool

    public init?(argumentsJSON: String) {
        guard argumentsJSON.utf8.count <= 131_072,
              let root = try? JSONDecoder().decode(RPCValue.self, from: Data(argumentsJSON.utf8)),
              let fields = root.object, fields.count == 2,
              let hashes = root["expected_sha256"].object, (1...32).contains(hashes.count) else { return nil }
        if let text = fields["patch"]?.string {
            guard (1...96_000).contains(text.utf8.count) else { return nil }
            title = "Aplicar parche de texto"
            approvalButtonTitle = "Aplicar parche"
            detail = "Se comprobará cada archivo antes de publicar los cambios."
            isText = true
            return
        }
        isText = false
        let binary = fields["binary"] != nil
        let value = binary ? root["binary"] : root["git_mode"]
        guard let keys = value.object?.keys, let path = value["path"].string,
              ManagementValidation.text(path, limit: 2048), !path.contains("\\"),
              !path.split(separator: "/", omittingEmptySubsequences: false).contains(where: {
                  $0.isEmpty || $0 == "." || $0 == ".."
              }), hashes.count == 1, let previous = hashes[path] else { return nil }
        var lines = ["Archivo · \(ManagementValidation.visibleApprovalText(path))"]
        let mode: Int
        if binary && previous == .null && value["expected_permissions"] == .null {
            mode = 0o600
            lines.append("Archivo nuevo")
        } else {
            guard let digest = previous.string, ManagementValidation.hash(digest),
                  let permissions = value["expected_permissions"].string,
                  permissions.utf8.count == 4, permissions.first == "0",
                  permissions.utf8.allSatisfy({ (48...55).contains($0) }),
                  let current = Int(permissions, radix: 8),
                  current & 0o622 == 0o600 else { return nil }
            mode = current
            lines.append("SHA-256 inicial esperado · \(digest)")
            lines.append("Permisos esperados · \(permissions)")
        }
        if binary {
            guard Set(keys) == ["path", "offset", "remove_bytes", "base64", "result_sha256", "expected_permissions"],
                  mode & 0o111 == 0, let offset = value["offset"].integer, (0...32_000).contains(offset),
                  let removed = value["remove_bytes"].integer, (0...(32_000 - offset)).contains(removed),
                  previous != .null || (offset == 0 && removed == 0),
                  let encoded = value["base64"].string, encoded.utf8.count <= 42_668,
                  let data = Data(base64Encoded: encoded), data.count <= 32_000,
                  offset + data.count <= 32_000, data.base64EncodedString() == encoded,
                  let final = value["result_sha256"].string, ManagementValidation.hash(final)
            else { return nil }
            title = "Aplicar parche binario"
            approvalButtonTitle = "Aplicar parche"
            func bytes(_ count: Int) -> String { count == 1 ? "1 byte" : "\(count) bytes" }
            lines.append("Desde el byte \(offset) (base 0) · Quitar \(bytes(removed)) · Insertar \(bytes(data.count))")
            lines.append("SHA-256 final esperado · \(final)")
            lines.append("Permisos finales · \(String(format: "%04o", mode)) · Sin ejecución")
        } else {
            guard Set(keys) == ["path", "expected_permissions", "old_mode", "new_mode"],
                  let old = value["old_mode"].string, let new = value["new_mode"].string,
                  old == (mode & 0o100 == 0 ? "100644" : "100755"),
                  new == (old == "100644" ? "100755" : "100644") else { return nil }
            let grant = new == "100755"
            title = grant ? "Permitir la ejecución al dueño" : "Retirar el permiso de ejecución a todos"
            approvalButtonTitle = "Cambiar permisos"
            let permissions = grant ? (mode | 0o100) : (mode & ~0o111)
            lines.append("Modo Git · \(old) → \(new)")
            lines.append("Permisos finales · \(String(format: "%04o", permissions))")
            lines.append("Jarvis conservará los bytes y no ejecutará el archivo.")
        }
        detail = lines.joined(separator: "\n")
    }
}
