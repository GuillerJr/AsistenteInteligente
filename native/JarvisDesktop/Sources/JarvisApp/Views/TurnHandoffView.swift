import DesktopCore
import SwiftUI

struct TurnHandoffView: View {
    let receipt: TurnHandoffReceipt
    let sourceSessionID: String
    let canOpenController: Bool
    let onOpenController: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Cesión confirmada").font(.callout.weight(.semibold))
            Text(receipt.goalID == nil
                 ? "La conversación autorizada puede usar esta referencia para solicitar la continuación."
                 : "Se autorizó una continuación automática si la delegación termina bien dentro del plazo. Cancelarla o cerrar el servicio anula la espera.")
                .font(.caption).foregroundStyle(.secondary)
            Text("Plazo original hasta \(receipt.expiresAt.formatted(date: .abbreviated, time: .shortened))")
                .font(.caption).foregroundStyle(.secondary)
            if canOpenController && receipt.goalID == nil {
                Button("Abrir conversación autorizada", action: onOpenController).buttonStyle(.borderless)
            }
            DisclosureGroup("Referencia de la cesión") {
                VStack(alignment: .leading, spacing: 3) {
                    Text("Conversación que cedió · \(sourceSessionID)")
                    Text("Turno cedido · \(receipt.sourceRunID)")
                    Text("Cesión · \(receipt.yieldID)")
                    if let goal = receipt.goalID, let child = receipt.childRunID {
                        Text("Delegación · \(goal)")
                        Text("Conversación hija · \(receipt.controllerSessionID)")
                        Text("Turno de la tarea · \(child)")
                    } else {
                        Text("Conversación autorizada · \(receipt.controllerSessionID)")
                    }
                }.font(.caption.monospaced()).textSelection(.enabled)
            }.font(.caption)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("jarvis.turn-handoff")
    }
}
