import DesktopCore
import Foundation
import SwiftUI

struct DesktopSequenceReview {
    struct Step {
        let action: String
        let element: String
        let value: String?
        let verifyElement: String?
        let expectedValue: String?
    }

    let title: String
    let target: MacAutomationTarget
    let window: String
    let steps: [Step]
    let isReplay: Bool

    init?(_ operation: ApprovalOperation) {
        self.init(toolName: operation.toolName, argumentsJSON: operation.argumentsJSON)
    }

    init?(toolName: String, argumentsJSON: String) {
        guard Self.supports(toolName),
              let args = try? JSONDecoder().decode(RPCValue.self, from: Data(argumentsJSON.utf8)),
              let fields = args.object,
              let target = try? MacAutomationTarget(args["target"]),
              let window = args["window_ref"].string, ManagementValidation.hash(window)
        else { return nil }
        self.target = target
        self.window = window
        if toolName == "desktop_record_action" {
            guard let id = args["recording_id"].string, ManagementValidation.identifier(id)
            else { return nil }
            title = "Ejecutar y registrar una acción"
            steps = []
            isReplay = false
            return
        }
        switch args["action"].string {
        case "start": title = "Iniciar grabación de acciones"
        case "status": title = "Consultar la grabación"
        case "stop": title = "Cerrar la grabación"
        case "replay": title = "Reproducir la secuencia"
        default: return nil
        }
        let replay = args["action"].string == "replay"
        isReplay = replay
        var requestKeys: Set<String> = ["action", "target", "window_ref"]
        if args["action"].string != "start" {
            guard let id = args["recording_id"].string, ManagementValidation.identifier(id)
            else { return nil }
            requestKeys.insert("recording_id")
        }
        if replay { requestKeys.formUnion(["plan", "plan_digest"]) }
        guard Set(fields.keys) == requestKeys else { return nil }
        guard replay else { steps = []; return }
        guard let plan = args["plan"].array, (1...8).contains(plan.count),
              let digest = args["plan_digest"].string, ManagementValidation.hash(digest)
        else { return nil }
        var reviewed: [Step] = []
        for entry in plan {
            guard let row = entry.object,
                  let action = row["action"]?.string, let label = Self.actions[action],
                  let element = row["element"]?.string, !element.isEmpty
            else { return nil }
            var keys: Set<String> = ["action", "element"]
            let value = row["value"]?.string
            if ["set_value", "type_text"].contains(action) {
                guard value != nil else { return nil }
                keys.insert("value")
            }
            let verifyElement = row["verify_element"]?.string
            let expectedValue = row["expected_value"]?.string
            if action == "press" || action.hasPrefix("scroll_") {
                guard let verifyElement, !verifyElement.isEmpty, expectedValue != nil else { return nil }
                keys.formUnion(["verify_element", "expected_value"])
            }
            guard Set(row.keys) == keys else { return nil }
            reviewed.append(Step(action: label, element: element, value: value,
                                 verifyElement: verifyElement, expectedValue: expectedValue))
        }
        steps = reviewed
    }

    static func supports(_ name: String) -> Bool {
        name == "desktop_sequence" || name == "desktop_record_action"
    }

    private static let actions = [
        "press": "Pulsar", "focus": "Dar foco", "set_value": "Cambiar el valor", "type_text": "Escribir",
        "scroll_up": "Desplazar hacia arriba", "scroll_down": "Desplazar hacia abajo",
        "scroll_left": "Desplazar a la izquierda", "scroll_right": "Desplazar a la derecha",
    ]

    static func literal(_ value: String) -> String {
        let encoder = JSONEncoder()
        encoder.outputFormatting = .withoutEscapingSlashes
        let json = (try? encoder.encode(value)).map { String(decoding: $0, as: UTF8.self) } ?? value
        return json.unicodeScalars.map { scalar in
            scalar.properties.generalCategory == .format ? "\\u{\(String(scalar.value, radix: 16))}" : String(scalar)
        }.joined()
    }
}

struct DesktopSequencePlanView: View {
    let review: DesktopSequenceReview

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("\(review.target.bundleID) · PID \(review.target.pid)")
                .font(.callout).textSelection(.enabled)
            Text("Ventana \(review.window.prefix(12))…")
                .font(.caption).foregroundStyle(.secondary).help(review.window)
                .accessibilityLabel("Ventana \(review.window)")
            if review.isReplay {
                Text("La secuencia se detiene si cambia la ventana, se revoca el permiso o un efecto queda sin confirmar.")
                    .font(.caption)
                ForEach(review.steps.indices, id: \.self) { index in
                    let step = review.steps[index]
                    VStack(alignment: .leading, spacing: 3) {
                        Text("\(index + 1). \(step.action) · \(DesktopSequenceReview.literal(step.element))")
                            .font(.callout.weight(.medium))
                        if let value = step.value {
                            Text(verbatim: DesktopSequenceReview.literal(value))
                                .font(.system(.callout, design: .monospaced)).textSelection(.enabled)
                        }
                        if let control = step.verifyElement, let expected = step.expectedValue {
                            Text("Comprobar \(DesktopSequenceReview.literal(control)) con el valor \(DesktopSequenceReview.literal(expected))")
                                .font(.caption).foregroundStyle(.secondary).textSelection(.enabled)
                        }
                    }
                    .accessibilityElement(children: .contain)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
