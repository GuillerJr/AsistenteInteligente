import DesktopCore
import SwiftUI
import UniformTypeIdentifiers

struct SystemAssistantSection: View {
    let assistant: SystemAssistantStore
    let doctor: DoctorSummary?
    let navigation: SettingsOwnerNavigation
    let mayBegin: Bool
    let mayPrepare: Bool
    let mayConfigure: Bool
    let diagnose: () async -> Void
    @State private var choosingFolder = false
    @State private var chooserContext: UUID?

    private var repairRole: String? {
        doctor?.checks.first { check in
            check.status == "corrupt" && ["memory", "state", "schedules"].contains(check.role)
        }?.role
    }

    var body: some View {
        Section("Asistente del sistema") {
            Text("Comprueba la configuración y el perfil de Jarvis. Puedes revisar una carpeta de trabajo o preparar una copia reparada desde Recuperación.")
                .font(.callout)
            if let status = assistant.status {
                LabeledContent("Carpeta predeterminada", value: workspaceLabel(status))
                LabeledContent("Proveedor local", value: providerLabel(status))
                if status.maintenanceBlocked {
                    Text("Termina la operación pendiente antes de revisar cambios.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            HStack {
                Button("Actualizar configuración") { Task { await assistant.refreshStatus() } }
                    .disabled(assistant.isRequesting || assistant.awaitingResult)
                Button("Ir a cuenta de ChatGPT") { navigation.select("general") }
            }
            if mayConfigure {
                Button("Elegir carpeta predeterminada…") {
                    chooserContext = assistant.context
                    choosingFolder = true
                }.disabled(!mayBegin || !mayPrepare || assistant.status?.maintenanceBlocked == true)
            }
            if assistant.isRequesting { ProgressView("Consultando revisión").controlSize(.small) }
            if let error = assistant.errorMessage {
                Text(error).foregroundStyle(.orange).textSelection(.enabled)
            }
            if let review = assistant.review {
                SystemWorkspaceReviewView(assistant: assistant, review: review, mayDecide: mayConfigure && mayBegin)
            }
            if let result = assistant.result {
                Text(resultLabel(result))
                    .foregroundStyle(result.state == .unknown ? Color.orange : Color.secondary)
                if let code = result.errorCode { Text(code).font(.caption.monospaced()).textSelection(.enabled) }
            }
            if assistant.awaitingResult {
                Button("Consultar resultado de esta revisión") { Task { await assistant.refreshResult() } }
                    .disabled(assistant.isRequesting)
            }
        }
        .task(id: assistant.context) { await assistant.refreshStatus() }
        .fileImporter(isPresented: $choosingFolder, allowedContentTypes: [.folder], allowsMultipleSelection: false) { selection in
            guard let version = chooserContext, version == assistant.context,
                  case .success(let urls) = selection, let url = urls.first else { return }
            chooserContext = nil
            Task {
                guard version == assistant.context else { return }
                let access = url.startAccessingSecurityScopedResource()
                defer { if access { url.stopAccessingSecurityScopedResource() } }
                await assistant.prepareWorkspace(path: url.resolvingSymlinksInPath().path)
            }
        }
        .fileDialogMessage("Selecciona una carpeta para revisar su uso como predeterminada del perfil.")
        .fileDialogConfirmationLabel("Revisar carpeta")
        .onDisappear { chooserContext = nil; choosingFolder = false }

        Section("Diagnóstico y reparación") {
            Text("El diagnóstico lee permisos, formato e integridad. Si detecta un WAL compatible, examina sus transacciones confirmadas en una copia privada.")
                .font(.caption).foregroundStyle(.secondary)
            Button("Revisar perfil actual") { Task { await diagnose() } }.disabled(!mayBegin || !mayPrepare)
            if let doctor {
                Text(doctor.status == "ok" ? "Comprobaciones acreditadas" : "Hay comprobaciones pendientes de resolver")
                    .font(.callout.weight(.semibold))
                ForEach(doctor.checks) { check in
                    LabeledContent(MaintenancePresentation.role(check.role), value: checkLabel(check.status))
                        .foregroundStyle(check.status == "ok" ? Color.primary : Color.orange)
                }
            }
            Text("Recuperación verifica si puede preparar una copia con la reparación elegida y detalla el efecto antes de pedir tu autorización.")
                .font(.caption).foregroundStyle(.secondary)
            Button("Abrir reparación en Recuperación") { navigation.revealRepair(role: repairRole) }
                .disabled(assistant.blocksInteraction)
        }
    }

    private func workspaceLabel(_ status: SystemAssistantStatus) -> String {
        guard status.workspaceAvailable else { return "No disponible" }
        return status.privateWorkspace ? "Privada de Jarvis" : "Carpeta configurada"
    }

    private func providerLabel(_ status: SystemAssistantStatus) -> String {
        if status.providerSelected { return "Codex con ChatGPT elegido" }
        return status.providerRequired ? "Pendiente de elegir" : "Sin elección guardada"
    }

    private func checkLabel(_ status: String) -> String {
        ["ok": "Correcto", "absent": "Ausente", "uninitialized": "Sin inicializar",
         "unsafe": "Acceso inseguro", "corrupt": "Integridad inválida", "blocked": "Bloqueado"][status]
         ?? "Sin acreditar"
    }

    private func resultLabel(_ result: SystemWorkspaceResult) -> String {
        switch result.state {
        case .pending: "La decisión sigue pendiente de confirmación."
        case .applying: "Jarvis está guardando la carpeta predeterminada."
        case .applied: result.workspace?.available == true
            ? "Carpeta predeterminada guardada."
            : "Carpeta guardada. La ruta ya no está disponible."
        case .denied: "La carpeta quedó sin autorizar."
        case .failed: "Jarvis no pudo guardar la carpeta predeterminada."
        case .unknown: "El resultado quedó sin confirmar. Reinicia Jarvis y comprueba la carpeta predeterminada."
        case .expired: "La revisión caducó. Elige la carpeta de nuevo para revisarla."
        case .cancelled: "La revisión se canceló."
        }
    }
}

private struct SystemWorkspaceReviewView: View {
    let assistant: SystemAssistantStore
    let review: SystemWorkspaceReview
    let mayDecide: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Revisión de carpeta predeterminada").font(.headline)
            LabeledContent("Carpeta actual") {
                Text(review.before.path).textSelection(.enabled)
            }
            LabeledContent("Carpeta elegida") {
                Text(review.path).textSelection(.enabled)
            }
            Text("Las conversaciones vinculadas a una carpeta propia conservan esa selección.")
                .font(.caption).foregroundStyle(.secondary)
            DisclosureGroup("Identidad de la revisión") {
                Text("Perfil \(review.scope.profileID) · generación \(review.scope.generation)")
                Text("Dispositivo \(review.identity.device) · inodo \(review.identity.inode)")
                Text(review.digest).font(.caption.monospaced())
            }.font(.caption).textSelection(.enabled)
            if !assistant.decisionSent {
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    if context.date >= review.expiresAt {
                        Text("La revisión caducó. Elige la carpeta de nuevo.").font(.caption)
                        Button("Descartar revisión") { assistant.discardReview() }
                    } else {
                        HStack {
                            Button("Autorizar esta carpeta") { Task { await assistant.decide(review, allow: true) } }
                                .buttonStyle(.borderedProminent)
                            Button("No autorizar") { Task { await assistant.decide(review, allow: false) } }
                        }.disabled(!mayDecide || !assistant.canDecide(review, at: context.date))
                    }
                }
            }
        }.accessibilityElement(children: .contain)
    }
}
