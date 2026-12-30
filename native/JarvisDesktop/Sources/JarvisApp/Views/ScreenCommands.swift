import DesktopCore
import SwiftUI

/// Commands follow the scene, never a global last-used chat or window.
struct ScreenKeyboardActions {
    enum Command {
        case focus(ScreenPane), toggleInspector, previousSurface, nextSurface
    }

    let panes: [ScreenPane]
    let showingInspector: Bool
    let inspectorAvailable: Bool
    let perform: @MainActor (Command) -> Void
}

private struct ScreenKeyboardKey: FocusedValueKey {
    typealias Value = ScreenKeyboardActions
}

extension FocusedValues {
    var screenKeyboard: ScreenKeyboardActions? {
        get { self[ScreenKeyboardKey.self] }
        set { self[ScreenKeyboardKey.self] = newValue }
    }
}

struct ScreenCommands: Commands {
    @FocusedValue(\.screenKeyboard) private var actions

    var body: some Commands {
        CommandMenu("Paneles") {
            ForEach(Array(ScreenPane.allCases.enumerated()), id: \.element) { index, pane in
                Button(pane.label) { actions?.perform(.focus(pane)) }
                    .keyboardShortcut(KeyEquivalent(Character(String(index + 1))), modifiers: [.command, .option])
                    .disabled(actions?.panes.contains(pane) != true)
            }
            Divider()
            Button(actions?.showingInspector == true ? "Ocultar inspector" : "Mostrar inspector") {
                actions?.perform(.toggleInspector)
            }
            .keyboardShortcut("i", modifiers: [.command, .option])
            .disabled(actions?.inspectorAvailable != true)
            Button("Vista anterior del inspector") { actions?.perform(.previousSurface) }
                .keyboardShortcut(.upArrow, modifiers: [.command, .option])
                .disabled(actions?.inspectorAvailable != true || actions?.showingInspector != true)
            Button("Vista siguiente del inspector") { actions?.perform(.nextSurface) }
                .keyboardShortcut(.downArrow, modifiers: [.command, .option])
                .disabled(actions?.inspectorAvailable != true || actions?.showingInspector != true)
        }
    }
}
