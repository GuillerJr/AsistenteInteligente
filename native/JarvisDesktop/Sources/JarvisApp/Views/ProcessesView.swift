import DesktopCore
import SwiftUI

struct ProcessesView: View {
    @Bindable var store: ChatStore
    @State private var executable = ""
    @State private var arguments = ""

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("Procesos de esta conversación").font(.title2.weight(.semibold))
                Button("Actualizar") { Task { await store.management.loadProcesses() } }
                if let catalog = store.management.processCatalog {
                    Label(catalog.available ? "Aislamiento disponible" : "Aislamiento no disponible",
                          systemImage: catalog.available ? "shield.lefthalf.filled" : "exclamationmark.shield")
                    if let backend = catalog.backend { Text("Backend: \(backend)").font(.caption).foregroundStyle(.secondary) }
                    Text("La red está denegada. Sólo se muestran procesos del ámbito seleccionado. Un código de salida no verifica los cambios que el programa afirme realizar.")
                        .font(.caption).foregroundStyle(.secondary)
                    if catalog.available && catalog.backend == "macos_seatbelt" { terminalLauncher }
                    ForEach(catalog.processes) { listed in
                        let process = store.management.polled[listed.id] ?? listed
                        VStack(alignment: .leading, spacing: 10) {
                            Text(listed.operatorOpenedTerminal ? "Terminal del dueño" : "Proceso del chat").font(.headline)
                            Text(ManagementPresentation.state(listed.state)).font(.caption).foregroundStyle(.secondary)
                            Text(process.id).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                            if let exit = listed.exitCode { Text("Código de salida: \(exit)").font(.caption) }
                            Text("Salida: \(listed.outputBytes) bytes · \(listed.truncated ? "vista truncada" : "retenida")")
                                .font(.caption).foregroundStyle(.secondary)
                            Text(store.management.processOutput[process.id] ?? process.output)
                                .font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                            DisclosureGroup("Hash del flujo de salida") { Text(listed.hash).font(.system(.caption2, design: .monospaced)).textSelection(.enabled) }
                            HStack {
                                Button("Releer salida") { Task { await store.management.poll(process, more: false) } }
                                if process.nextCursor < listed.retainedBytes { Button("Leer más") { Task { await store.management.poll(process, more: true) } } }
                            }
                            if listed.running {
                                if listed.operatorOpenedTerminal {
                                    TerminalProcessControls(enabled: store.canChangeSession) { tool, args in
                                        if let run = await store.management.controlTerminal(listed, tool: tool, arguments: args) {
                                            store.observeProductRun(run)
                                        }
                                    }
                                } else {
                                    Button("Solicitar detención en el chat") { store.prepareProcessStop(listed) }
                                        .disabled(!store.canChangeSession || !store.draft.isEmpty)
                                }
                            }
                        }.padding(14).background(.quaternary, in: .rect(cornerRadius: 10))
                    }
                    if catalog.processes.isEmpty { Text("No hay procesos registrados en esta conversación.").foregroundStyle(.secondary) }
                }
                Text("Las operaciones de terminal se revisan en la tarjeta de aprobación del chat. Los demás procesos se controlan desde el chat.")
                    .font(.caption).foregroundStyle(.secondary)
                if let error = store.management.errorMessage { Text(error).foregroundStyle(.red).textSelection(.enabled) }
            }.padding(20)
        }
        .task { await store.management.loadProcesses() }
        .onChange(of: store.selectedID) { _, _ in
            executable = ""
            arguments = ""
            Task { await store.management.loadProcesses() }
        }
        .onChange(of: store.activeRunID) { _, run in
            if run == nil { Task { await store.management.loadProcesses() } }
        }
    }

    private var terminalLauncher: some View {
        DisclosureGroup("Abrir terminal aislada") {
            VStack(alignment: .leading, spacing: 8) {
                Text("Programa y argumentos exactos. La terminal pertenece a este chat privado y dura hasta dos minutos.")
                    .font(.caption).foregroundStyle(.secondary)
                TextField("Ruta absoluta del programa", text: $executable, prompt: Text("/bin/cat"))
                    .textFieldStyle(.roundedBorder)
                TextField("Un argumento por línea", text: $arguments, axis: .vertical)
                    .lineLimit(2...5).textFieldStyle(.roundedBorder)
                Button("Revisar apertura") {
                    let argv = [executable] + (arguments.isEmpty ? [] : arguments.components(separatedBy: "\n"))
                    Task {
                        if let run = await store.management.openTerminal(argv: argv) {
                            store.observeProductRun(run)
                            executable = ""
                            arguments = ""
                        }
                    }
                }
                .disabled(!store.canChangeSession || !executable.hasPrefix("/"))
            }
            .padding(.top, 6)
        }
    }
}

@MainActor private struct TerminalProcessControls: View {
    let enabled: Bool
    let submit: @MainActor (String, [String: RPCValue]) async -> Void
    @State private var input = ""
    @State private var rows = 24
    @State private var columns = 80

    var body: some View {
        DisclosureGroup("Controles de terminal") {
            VStack(alignment: .leading, spacing: 8) {
                TextField("Entrada exacta", text: $input, axis: .vertical)
                    .lineLimit(2...5).textFieldStyle(.roundedBorder)
                Text("No introduzcas credenciales en la terminal ni en sus argumentos.")
                    .font(.caption).foregroundStyle(.secondary)
                Button("Revisar entrada") {
                    let text = input
                    Task { await submit("terminal_input", ["text": .string(text)]) }
                }
                .disabled(input.isEmpty || input.utf8.count > 4096)
                Stepper("Filas: \(rows)", value: $rows, in: 1...500)
                Stepper("Columnas: \(columns)", value: $columns, in: 1...500)
                Button("Revisar tamaño") {
                    let args: [String: RPCValue] = ["rows": .number(Double(rows)), "cols": .number(Double(columns))]
                    Task { await submit("terminal_resize", args) }
                }
                Button("Revisar cierre") { Task { await submit("terminal_close", [:]) } }
            }
            .padding(.top, 6)
            .disabled(!enabled)
        }
    }
}
