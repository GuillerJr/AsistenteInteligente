import DesktopCore
import SwiftUI

struct NodeGatewaySettingsView: View {
    let stateDirectory: String
    let runtime: ProfileRuntimeGuard

    @State private var endpoint: NodeGatewayEndpoint?
    @State private var address = ""
    @State private var port = "0"
    @State private var peers = ""
    @State private var announce = false
    @State private var loaded = false
    @State private var busy = false
    @State private var status: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Acceso remoto para nodos").font(.subheadline.bold())
            Text("Conecta otro Mac a este perfil desde una red privada. El acceso se apaga al cerrar el servicio.")
                .font(.caption).foregroundStyle(.secondary)
            if let endpoint {
                active(endpoint)
            } else if loaded {
                configuration
            }
            HStack {
                Button("Actualizar acceso remoto") { Task { await refresh() } }.disabled(busy)
                if busy { ProgressView().controlSize(.small).accessibilityLabel("Consultando el acceso remoto") }
            }
            if let status { Text(status).font(.caption).textSelection(.enabled) }
        }
        .task(id: runtime.id) { await refresh() }
    }

    private var configuration: some View {
        Group {
            Text("Apagado").font(.callout)
            TextField("Dirección IPv4 de este Mac", text: $address).textFieldStyle(.roundedBorder)
            TextField("Rango de origen (CIDR), p. ej. 192.168.1.0/24", text: $peers)
                .textFieldStyle(.roundedBorder)
            TextField("Puerto (0 para elegir uno libre)", text: $port).textFieldStyle(.roundedBorder)
            Toggle("Anunciar este destino por Bonjour", isOn: $announce)
            Button("Revisar activación…") { Task { await change(start: true) } }
                .disabled(address.isEmpty || peers.isEmpty || Int(port) == nil)
        }.disabled(busy)
    }

    private func active(_ endpoint: NodeGatewayEndpoint) -> some View {
        Group {
            Text("Activo en \(endpoint.address):\(endpoint.port)").font(.callout.bold())
            Text("Origen admitido: \(endpoint.peers) · Bonjour \(endpoint.advertised ? "activo" : "apagado")")
                .font(.caption).foregroundStyle(.secondary)
            Text("Huella TLS").font(.caption.bold())
            Text(endpoint.fingerprint).font(.caption.monospaced()).textSelection(.enabled)
            Text("Comparte esta huella por un canal de confianza. El anuncio Bonjour sólo ayuda a encontrar la dirección.")
                .font(.caption).foregroundStyle(.secondary)
            Button("Revisar cierre…") { Task { await change(start: false) } }.disabled(busy)
        }
    }

    private func refresh() async {
        guard !busy, runtime.isActive else { return }
        busy = true
        let client = NodeGatewaySettings(stateDirectory: stateDirectory, runtime: runtime)
        defer { busy = false }
        do {
            let current = try await client.status()
            if runtime.isActive { endpoint = current; loaded = true; status = nil }
        } catch {
            if runtime.isActive { loaded = false; endpoint = nil; status = "No se pudo consultar el acceso remoto." }
        }
        await client.close()
    }

    private func change(start: Bool) async {
        guard !busy, loaded, runtime.isActive else { return }
        busy = true; status = nil
        let client = NodeGatewaySettings(stateDirectory: stateDirectory, runtime: runtime)
        let chosen = (address, port, peers, announce)
        defer { busy = false }
        do {
            let review: NodeGatewaySettings.Review
            let detail: String
            if start, let portNumber = Int(chosen.1) {
                review = try await client.review(address: chosen.0, port: portNumber,
                                                 peers: chosen.2, announce: chosen.3)
                let shownPort = portNumber == 0 ? "uno libre" : String(portNumber)
                detail = "Dirección: \(chosen.0)\nPuerto: \(shownPort)\nOrigen: \(chosen.2)\nBonjour: \(chosen.3 ? "sí" : "no")\n\n"
                    + "Cada nodo necesitará su propio emparejamiento. El otro Mac debe verificar la huella TLS."
            } else if !start {
                review = try await client.reviewStop()
                guard let current = review.endpoint else { throw RPCFailure.configuration }
                detail = "Se cerrará \(current.address):\(current.port) y dejará de anunciarse. Los emparejamientos se conservan."
            } else {
                throw RPCFailure.configuration
            }
            if runtime.isActive, review.endpoint == endpoint,
               OwnerManagementReview.confirm(title: start ? "Activar acceso remoto" : "Cerrar acceso remoto",
                    action: start ? "Activar esta dirección" : "Cerrar este acceso", detail: detail,
                    isCurrent: { runtime.isActive && chosen == (address, port, peers, announce) }) {
                let updated = try await client.authorize(review)
                if runtime.isActive { endpoint = updated }
            }
        } catch {
            if runtime.isActive {
                status = "No se confirmó el cambio. Actualiza el estado antes de volver a intentarlo."
                loaded = false; endpoint = nil
            }
        }
        await client.close()
    }
}
