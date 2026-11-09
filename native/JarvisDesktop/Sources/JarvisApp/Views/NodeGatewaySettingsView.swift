import DesktopCore
import SwiftUI

struct NodeGatewaySettingsView: View {
    let stateDirectory: String
    let runtime: ProfileRuntimeGuard

    @State private var endpoint: NodeGatewayEndpoint?
    @State private var cleanupAvailable = false
    @State private var address = ""
    @State private var port = "0"
    @State private var peers = ""
    @State private var announce = false
    @State private var loaded = false
    @State private var busy = false
    @State private var status: String?

    private enum Change { case start, stop, restart, cleanup }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Acceso remoto para nodos").font(.subheadline.bold())
            Text("Conecta otro Mac a este perfil desde una red privada. El acceso se apaga al cerrar el servicio.")
                .font(.caption).foregroundStyle(.secondary)
            if let endpoint {
                active(endpoint)
            } else if loaded && cleanupAvailable {
                Text("El acceso está apagado y queda un recurso de red por cerrar.")
                    .font(.caption).foregroundStyle(.secondary)
                Button("Revisar limpieza…") { Task { await change(.cleanup) } }.disabled(busy)
            } else if loaded {
                configuration
            }
            HStack {
                Button("Consultar estado") { Task { await refresh() } }.disabled(busy)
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
            Button("Revisar activación…") { Task { await change(.start) } }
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
            HStack {
                Button("Revisar reinicio…") { Task { await change(.restart) } }
                Button("Revisar cierre…") { Task { await change(.stop) } }
            }.disabled(busy)
        }
    }

    private func refresh() async {
        guard !busy, runtime.isActive else { return }
        busy = true
        let client = NodeGatewaySettings(stateDirectory: stateDirectory, runtime: runtime)
        defer { busy = false }
        do {
            let current = try await client.maintenanceStatus()
            if runtime.isActive {
                endpoint = current.endpoint; cleanupAvailable = current.cleanupAvailable
                loaded = true; status = nil
            }
        } catch {
            if runtime.isActive { loaded = false; endpoint = nil; status = "No se pudo consultar el acceso remoto." }
        }
        await client.close()
    }

    private func change(_ change: Change) async {
        guard !busy, loaded, runtime.isActive else { return }
        busy = true; status = nil
        let client = NodeGatewaySettings(stateDirectory: stateDirectory, runtime: runtime)
        let chosen = (address, port, peers, announce)
        defer { busy = false }
        do {
            let review: NodeGatewaySettings.Review
            let title: String, action: String, detail: String
            switch change {
            case .start:
                guard let portNumber = Int(chosen.1) else { throw RPCFailure.configuration }
                review = try await client.review(address: chosen.0, port: portNumber,
                                                 peers: chosen.2, announce: chosen.3)
                let shownPort = portNumber == 0 ? "uno libre" : String(portNumber)
                title = "Activar acceso remoto"
                action = "Activar esta dirección"
                detail = "Dirección: \(chosen.0)\nPuerto: \(shownPort)\nOrigen: \(chosen.2)\nBonjour: \(chosen.3 ? "sí" : "no")\n\n"
                    + "Cada nodo necesitará su propio emparejamiento. El otro Mac debe verificar la huella TLS."
            case .stop:
                review = try await client.reviewStop()
                guard let current = review.endpoint else { throw RPCFailure.configuration }
                title = "Cerrar acceso remoto"
                action = "Cerrar este acceso"
                detail = "Se cerrará \(current.address):\(current.port) y dejará de anunciarse. Los emparejamientos se conservan."
            case .restart:
                review = try await client.reviewRestart()
                guard let current = review.endpoint else { throw RPCFailure.configuration }
                title = "Reiniciar acceso remoto"
                action = "Reiniciar este acceso"
                detail = "Se interrumpirán las conexiones a \(current.address):\(current.port). "
                    + "Jarvis volverá a abrir el mismo destino y conservará los emparejamientos."
            case .cleanup:
                review = try await client.reviewCleanup()
                title = "Limpiar acceso remoto"
                action = "Cerrar el recurso pendiente"
                detail = "Jarvis intentará cerrar el recurso de red retenido de este perfil. "
                    + "El acceso quedará apagado y los emparejamientos se conservarán."
            }
            if runtime.isActive, review.endpoint == endpoint,
               OwnerManagementReview.confirm(title: title, action: action, detail: detail,
                    isCurrent: { runtime.isActive && chosen == (address, port, peers, announce) }) {
                let updated = try await client.authorize(review)
                if runtime.isActive { endpoint = updated; cleanupAvailable = false }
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
