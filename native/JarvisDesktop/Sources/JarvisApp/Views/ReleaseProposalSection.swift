import AppKit
import DesktopCore
import SwiftUI

struct ReleaseProposalIdentifiers: View {
    let sessionID: String
    let runID: String
    let requestID: String

    var body: some View {
        DisclosureGroup("Identificar chat y turno de origen") {
            Text("Chat · \(sessionID)")
            Text("Turno · \(runID)")
            Text("Propuesta · \(requestID)")
        }
        .font(.caption).textSelection(.enabled)
    }
}

@MainActor struct ReleaseProposalSection: View {
    let origin: ReleaseProposalOrigin
    let recovery: RecoveryExtensionStore
    let maintenance: MaintenanceStore
    let navigation: SettingsOwnerNavigation
    let mayBegin: Bool

    var body: some View {
        Section(origin.action == .rollbackLocal ? "Reversión desde este chat" : "Actualización desde este chat") {
            if let ticket = recovery.proposal, origin.matches(ticket) {
                ReleaseProposalSelectionView(ticket: ticket, recovery: recovery, maintenance: maintenance,
                                             navigation: navigation)
            } else if recovery.hasReviewedProposal {
                Text("Ya revisaste esta propuesta. Para otra revisión, pide una propuesta nueva en el chat.")
                    .font(.callout)
            } else {
                if let notice = recovery.proposalNotice {
                    Text(notice)
                } else {
                    Text("Las propuestas pendientes caducan cinco minutos después de su creación.")
                        .font(.callout)
                }
                Button("Consultar propuesta del chat") { Task { await recovery.loadProposal() } }
            }
            ReleaseProposalIdentifiers(sessionID: origin.sessionID, runID: origin.runID, requestID: origin.requestID)
        }
        .disabled(!mayBegin || !recovery.mayPrepare)
    }
}

/// This selection starts empty on every consultation. Manual recovery fields
/// and model-authored text never provide defaults for a chat proposal.
struct ReleaseProposalSelection {
    var artifact: String?
    var installation: String?
    var verificationID: String?

    func ready(for ticket: RecoveryReleaseProposal, verifiedID: String?) -> Bool {
        guard let verifiedID, verificationID == verifiedID, let installation,
              MaintenanceValidation.path(installation) else { return false }
        if ticket.isRollback { return artifact == nil }
        guard let artifact else { return false }
        return MaintenanceValidation.path(artifact) && artifact != installation
    }
}

@MainActor private struct ReleaseProposalSelectionView: View {
    let ticket: RecoveryReleaseProposal
    let recovery: RecoveryExtensionStore
    let maintenance: MaintenanceStore
    let navigation: SettingsOwnerNavigation
    @State private var choice = ReleaseProposalSelection()
    @State private var folderError: String?

    var body: some View {
        Text(ticket.isRollback
             ? "Jarvis comprobará la versión anterior conservada en la instalación que elijas."
             : "Elige el paquete de desarrollo y la instalación local que quieres actualizar.")
        if !ticket.isRollback {
            folder("Elegir carpeta del paquete…", field: \.artifact)
        }
        folder("Elegir carpeta de instalación…", field: \.installation)
        if let folderError { Text(folderError).foregroundStyle(.red) }
        if let verification = maintenance.verification, let path = maintenance.verificationPath {
            Toggle("Usar este respaldo verificado", isOn: Binding(
                get: { choice.verificationID == verification.id },
                set: { choice.verificationID = $0 ? verification.id : nil }
            )).toggleStyle(.checkbox)
            Text(verbatim: path).font(.caption).textSelection(.enabled)
            Text("SHA-256 · \(verification.manifestHash)").font(.caption.monospaced()).textSelection(.enabled)
        } else {
            Text("Crea y verifica un respaldo del perfil después de este turno. Después vuelve aquí y consulta la propuesta.")
                .font(.callout)
        }
        Button("Ir a Mantenimiento") { navigation.select("maintenance") }
        Text("La revisión utiliza la propuesta una sola vez. Podrás aprobar o rechazar el cambio después de ver la versión y sus huellas.")
            .font(.caption).foregroundStyle(.secondary)
        HStack {
            Button(ticket.isRollback ? "Revisar reversión" : "Revisar actualización") {
                let selected = choice
                Task {
                    guard let verification = maintenance.verification, !maintenance.blocksInteraction,
                          maintenance.verificationPath != nil, let installation = selected.installation,
                          selected.ready(for: ticket, verifiedID: verification.id) else { return }
                    await recovery.prepareProposal(ticket, artifact: selected.artifact, installation: installation,
                                                   verification: verification)
                }
            }.disabled(maintenance.verificationPath == nil || !choice.ready(for: ticket, verifiedID: maintenance.verification?.id))
            Button("Descartar propuesta") { Task { await recovery.dismissProposal(ticket) } }
        }
    }

    @ViewBuilder private func folder(_ title: String, field: WritableKeyPath<ReleaseProposalSelection, String?>) -> some View {
        Button(title) {
            let panel = NSOpenPanel()
            panel.title = title
            panel.canChooseDirectories = true
            panel.canChooseFiles = false
            panel.canCreateDirectories = false
            panel.allowsMultipleSelection = false
            panel.resolvesAliases = false
            guard panel.runModal() == .OK, let path = panel.url?.path, recovery.proposal == ticket else { return }
            guard let selected = try? ManagementValidation.physicalPath(path), MaintenanceValidation.path(selected) else {
                choice[keyPath: field] = nil
                folderError = "No se pudo confirmar la carpeta. Vuelve a elegirla."
                return
            }
            choice[keyPath: field] = selected
            folderError = choice.artifact == choice.installation
                ? "Elige carpetas distintas para el paquete y la instalación." : nil
        }
        if let path = choice[keyPath: field] {
            Text(verbatim: path).font(.caption).textSelection(.enabled)
        }
    }
}
