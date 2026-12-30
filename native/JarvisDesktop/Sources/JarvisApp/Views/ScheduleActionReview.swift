import DesktopCore
import Foundation
import SwiftUI

/// Standard buttons can be skipped by Tab when macOS keyboard navigation is off.
/// Space is local to the focused decision. Moving focus never grants permission.
struct ScheduleDecisionFocus: ViewModifier {
    let enabled: Bool
    let action: () -> Void
    @Environment(\.isEnabled) private var isEnabled
    @FocusState private var focused: Bool

    func body(content: Content) -> some View {
        if enabled {
            content.focusable(isEnabled, interactions: .edit)
                .focused($focused)
                .onKeyPress(.space, phases: .down) { key in
                    guard focused, isEnabled, key.modifiers.isEmpty else { return .ignored }
                    action()
                    return .handled
                }
        } else { content }
    }
}

/// The signed arguments remain visible on the card, including the exact prompt.
struct ScheduleActionReview {
    let title: String
    let consequence: String

    init?(argumentsJSON: String) {
        guard let args = try? JSONDecoder().decode(RPCValue.self, from: Data(argumentsJSON.utf8))
        else { return nil }
        switch args["action"].string {
        case "flow_create", "flow_update", "flow_resume":
            guard let steps = args["steps"].array, (2...16).contains(steps.count),
                  steps.last?["pause_after"].bool == false else { return nil }
            var lines: [String] = []
            for (index, step) in steps.enumerated() {
                guard let prompt = step["prompt"].string, let pause = step["pause_after"].bool
                else { return nil }
                let action = pause ? " · Pausa al terminar" : ""
                lines.append("\(index + 1)\(action)\n\(prompt)")
            }
            let summary: String
            if args["action"].string == "flow_update" {
                title = "Editar la secuencia de este chat"
                summary = "Conservará los pasos completados y seguirá en pausa."
            } else if args["action"].string == "flow_resume" {
                title = "Reanudar la secuencia de este chat"
                summary = "Solo se ejecutarán los pasos pendientes, hasta la próxima pausa o el final."
            } else {
                guard let enabled = args["enabled"].bool else { return nil }
                title = enabled ? "Iniciar una secuencia en este chat" : "Guardar una secuencia en pausa"
                summary = enabled ? "Empezará cuando el chat esté libre." : "Iniciarla requiere otra aprobación."
            }
            consequence = ([summary] + lines).joined(separator: "\n\n")
        case "flow_pause":
            title = "Pausar la secuencia de este chat"
            consequence = "Si ya hay un paso en curso, se interrumpirá y no se podrá repetir automáticamente."
        case "flow_cancel":
            title = "Cancelar la secuencia de este chat"
            consequence = "Se detendrán los pasos pendientes. Se conservarán los recibos y los efectos anteriores."
        case "pause":
            title = "Pausar la tarea de este chat"
            consequence = "Se cancelarán las ejecuciones pendientes y se pedirá detener la que esté en curso."
        case "remove":
            title = "Eliminar la tarea de este chat"
            consequence = "Se retirará la programación y se pedirá detener cualquier ejecución en curso."
        case "resume":
            title = "Reactivar la tarea de este chat"
            consequence = "Si hay una ejecución vencida, podrá empezar en cuanto el chat esté libre."
        case "run":
            title = "Ejecutar la tarea en este chat"
            consequence = "Se adelanta la única ejecución pendiente o se añade una ejecución extra a la tarea periódica."
        case "next_check":
            guard let delay = args["delay_seconds"].integer else { return nil }
            title = "Volver a comprobar en \(delay) s"
            consequence = "Solo se programará si el turno actual acaba correctamente. Se conservarán el chat y las instrucciones."
        case "schedule_continuation", "add", "update":
            title = args["action"].string == "update" ? "Modificar la tarea de este chat" : "Programar en este chat"
            let timing: String
            switch args["kind"].string ?? "once" {
            case "interval":
                guard let seconds = args["interval_seconds"].integer else { return nil }
                timing = "Cada \(seconds) s"
            case "daily":
                guard let time = args["local_time"].string, let zone = args["timezone"].string else { return nil }
                timing = "Cada día a las \(time) · \(zone)"
            case "cron":
                guard let rule = args["cron_expression"].string, let zone = args["timezone"].string else { return nil }
                timing = "Regla cron \(rule) · \(zone)"
            case "once":
                guard let delay = args["delay_seconds"].integer else { return nil }
                timing = "Una vez, dentro de \(delay) s"
            default: return nil
            }
            consequence = timing + (args["enabled"].bool == false ? " · Quedará pausada." : " · Quedará activa.")
        default: return nil
        }
    }
}

struct ScheduleActionExplanation: View {
    let review: ScheduleActionReview
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(verbatim: review.consequence).font(.callout)
            Text("Esta aprobación no concede permisos para usar otras herramientas.").font(.caption)
        }
        .fixedSize(horizontal: false, vertical: true)
    }
}
