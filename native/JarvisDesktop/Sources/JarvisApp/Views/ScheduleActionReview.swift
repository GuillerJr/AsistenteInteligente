import DesktopCore
import Foundation
import SwiftUI

/// The signed arguments remain visible on the card, including the exact prompt.
struct ScheduleActionReview {
    let title: String
    let consequence: String

    init?(argumentsJSON: String) {
        guard let args = try? JSONDecoder().decode(RPCValue.self, from: Data(argumentsJSON.utf8))
        else { return nil }
        switch args["action"].string {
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
