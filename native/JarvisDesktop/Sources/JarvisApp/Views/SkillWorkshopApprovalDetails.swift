import DesktopCore
import SwiftUI

struct SkillWorkshopApprovalDetails: View {
    let review: SkillWorkshopReview

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(verbatim: review.effect).font(.callout)
            if let agent = review.agentID, let revision = review.agentRevision {
                Text("Agente · \(agent) · revisión \(revision)").font(.caption).textSelection(.enabled)
            } else {
                Text("Agente de esta conversación").font(.caption)
            }
            if let target = review.target {
                VStack(alignment: .leading, spacing: 2) {
                    if let name = target.displayName {
                        Text(verbatim: name).fontWeight(.semibold)
                    }
                    Text("Habilidad · \(target.id)").monospaced()
                    Text("Revisión actual · \(String(target.revision))")
                    Text("SHA-256 del manifiesto actual · \(target.hash)").monospaced()
                }
                .font(.caption).textSelection(.enabled).accessibilityElement(children: .combine)
            }
            if let version = review.version {
                Text("Consultar revisión histórica · \(String(version))")
                    .font(.callout.weight(.semibold)).textSelection(.enabled)
            }
            if let path = review.displayPath {
                VStack(alignment: .leading, spacing: 2) {
                    if review.action.addsResource {
                        Text("Ruta nueva en SKILL.md").fontWeight(.semibold)
                        Text(verbatim: path).monospaced().fixedSize(horizontal: false, vertical: true)
                    } else {
                        Text("Recurso · \(path)").fontWeight(.semibold)
                    }
                    if let hash = review.resourceHash {
                        Text("SHA-256 del recurso actual · \(hash)").monospaced()
                    } else if review.action == .writeFile || review.action == .writeBinary {
                        Text("La revisión exige que el recurso aún no tenga contenido guardado.")
                    }
                }
                .font(.caption).textSelection(.enabled).accessibilityElement(children: .combine)
            }
            if let patch = review.patch {
                SkillTextReplacementDetails(patch: patch)
            }
            if let binary = review.binary {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Contenido nuevo · \(binary.bytes.formatted()) bytes").fontWeight(.semibold)
                    Text("SHA-256 · \(binary.hash)").monospaced()
                        .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                    DisclosureGroup("Ver los datos en Base64") {
                        ScrollView {
                            Text(verbatim: binary.contentBase64)
                                .monospaced().textSelection(.enabled)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }.frame(maxHeight: 130)
                    }
                }.font(.caption).accessibilityElement(children: .contain)
            }
            if review.action == .list {
                if let query = review.displayQuery, !query.isEmpty {
                    Text("Búsqueda · \(query)").font(.caption).textSelection(.enabled)
                }
                if let offset = review.offset { Text("Registros anteriores omitidos · \(offset)").font(.caption) }
                if let limit = review.limit { Text("Máximo de registros · \(limit)").font(.caption) }
            }
            if let text = review.displayText, let original = review.text {
                VStack(alignment: .leading, spacing: 4) {
                    Text(review.action.writesTextResource ? "Contenido exacto del recurso" : "Manifiesto SKILL.md completo")
                        .font(.caption.weight(.semibold))
                    Text("\(original.utf8.count) bytes · SHA-256 \(ManagementValidation.digest(original))")
                        .font(.caption.monospaced()).textSelection(.enabled)
                    if text.isEmpty {
                        Text("Contenido vacío").font(.caption).foregroundStyle(.secondary)
                    } else {
                        ScrollView([.horizontal, .vertical]) {
                            Text(verbatim: text)
                                .font(.caption.monospaced())
                                .textSelection(.enabled)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        .frame(maxHeight: 130)
                        .accessibilityLabel("Contenido completo para revisión")
                    }
                }
                .accessibilityElement(children: .contain)
            }
        }
        .accessibilityElement(children: .contain)
    }
}

private struct SkillTextReplacementDetails: View {
    let patch: SkillWorkshopReview.Patch

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            fragment("Antes", text: patch.oldText, display: patch.displayOldText)
            fragment("Después", text: patch.newText, display: patch.displayNewText)
            Text("␠ indica un espacio, \\t una tabulación y \\n un salto de línea. Las barras invertidas se muestran dobles.")
                .font(.caption).foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .contain)
    }

    private func fragment(_ title: String, text: String, display: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(verbatim: title).font(.subheadline.weight(.semibold))
            if text.isEmpty {
                Text("Se eliminará el fragmento.").font(.callout)
            } else {
                ScrollView {
                    Text(verbatim: display)
                        .font(.callout.monospaced()).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxHeight: 130)
                .accessibilityLabel("Fragmento · \(title)")
            }
            Text("\(text.utf8.count) bytes · SHA-256 \(ManagementValidation.digest(text))")
                .font(.caption.monospaced()).textSelection(.enabled)
        }
        .accessibilityElement(children: .contain)
    }
}
