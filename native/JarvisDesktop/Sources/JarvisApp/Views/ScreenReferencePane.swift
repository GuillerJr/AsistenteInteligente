import AppKit
import DesktopCore
import SwiftUI

/// Identify a rendered transcript by pane, independently of SwiftUI's scroll
/// hierarchy. The marker has no chat content and receives neither focus nor clicks.
@MainActor struct ScreenTranscriptRegion: View {
    let pane: ScreenPane

    final class RegionView: NSView {
        var transcriptFrame: CGRect = .zero
        override func hitTest(_ point: NSPoint) -> NSView? { nil }
    }

    var body: some View {
        // AppKit can give all background representables the hosting window's
        // visibleRect. Measure the SwiftUI transcript before crossing that bridge.
        GeometryReader { geometry in
            Marker(pane: pane, measured: geometry.frame(in: .global))
                .frame(width: 1, height: 1)
        }
    }

    private struct Marker: NSViewRepresentable {
        let pane: ScreenPane
        let measured: CGRect

        func makeNSView(context: Context) -> RegionView {
            let view = RegionView()
            view.setAccessibilityElement(false)
            return view
        }

        func updateNSView(_ view: RegionView, context: Context) {
            view.identifier = NSUserInterfaceItemIdentifier("jarvis.transcript." + pane.rawValue)
            view.transcriptFrame = measured
        }
    }
}

/// Right-hand references share a column. Lower references share a row.
/// Preserve space for the composer and pan only when the window cannot fit.
struct ScreenWorkspaceLayout {
    let right: [ScreenPane]
    let bottom: [ScreenPane]
    let size: CGSize
    let rightWidth: CGFloat
    let bottomHeight: CGFloat
    let overflow: Axis.Set

    init(available: CGSize, docks: [ScreenPane: ScreenDock]) {
        right = ScreenPane.allCases.filter { docks[$0]?.split == .right }
        bottom = ScreenPane.allCases.filter { docks[$0]?.split == .down }
        let width = max(available.width, right.isEmpty ? 480 : 760, CGFloat(bottom.count) * 248)
        let topMinimum = max(388, CGFloat(right.count) * 174)
        let height = max(available.height, topMinimum + (bottom.isEmpty ? 0 : 176))
        size = CGSize(width: width, height: height)
        rightWidth = right.isEmpty ? 0 : min(380, width - 481, (width - 1) * 0.39)
        bottomHeight = bottom.isEmpty ? 0 : min(300, height - topMinimum, max(176, height * 0.36))
        var axes: Axis.Set = []
        if width > available.width { axes.insert(.horizontal) }
        if height > available.height { axes.insert(.vertical) }
        overflow = axes
    }
}

@MainActor struct ScreenReferencePane: View {
    let pane: ScreenPane
    let reference: ScreenReference
    let sessions: [ChatSession]
    let isFocused: Bool
    let canNavigate: Bool
    let navigate: (SessionScope) -> Void
    let close: () -> Void
    @Environment(\.profilePalette) private var palette

    private var secondary: Color { palette?.color(.secondaryForeground) ?? .secondary }

    var body: some View {
        VStack(spacing: 0) {
            HStack(alignment: .center, spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(verbatim: reference.title)
                        .font(.callout.weight(.semibold)).lineLimit(1)
                        .accessibilityAddTraits(.isHeader)
                    Text(verbatim: "\(pane.label) · Solo lectura" + (isFocused ? " · Activo" : ""))
                        .font(.caption).foregroundStyle(secondary)
                        .lineLimit(2)
                }
                Spacer(minLength: 4)
                Menu {
                    ForEach(sessions.filter { !$0.archived }) { session in
                        Button {
                            navigate(session.scope)
                        } label: {
                            Label(session.title, systemImage: session.temporary ? "clock" : "bubble.left")
                        }
                        .disabled(session.scope == reference.scope)
                    }
                } label: {
                    Image(systemName: "bubble.left.and.bubble.right")
                }
                .menuStyle(.borderlessButton)
                .fixedSize()
                .help("Cambiar conversación · \(pane.label)")
                .accessibilityLabel("Cambiar conversación · \(pane.label)")
                .disabled(!canNavigate)
                Button("Cerrar · \(pane.label)", systemImage: "xmark", action: close)
                    .labelStyle(.iconOnly)
                    .help("Cerrar · \(pane.label)")
            }.padding(12)
            Divider()
            if reference.truncated {
                Text("Vista parcial de la conversación")
                    .font(.caption).foregroundStyle(secondary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 14).padding(.top, 8)
            }
            if reference.messages.isEmpty {
                ContentUnavailableView("Sin mensajes", systemImage: "bubble.left",
                    description: Text("Elige otra conversación en este panel para consultar sus mensajes."))
            } else {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 16) {
                        ForEach(reference.messages) { message in
                            VStack(alignment: .leading, spacing: 4) {
                                Text(message.role == "user" ? "Tú" : message.role == "assistant" ? "Jarvis" : "Sistema")
                                    .font(.caption.weight(.semibold)).foregroundStyle(secondary)
                                Text(verbatim: message.text)
                                    .font(.callout).textSelection(.enabled)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                        }
                    }.padding(14)
                }
                .background(ScreenTranscriptRegion(pane: pane).allowsHitTesting(false))
                .id(reference.scope)
            }
        }
        .background {
            if let palette { palette.color(.background) }
            else { Rectangle().fill(.background) }
        }
        .foregroundStyle(palette?.color(.foreground) ?? .primary)
        .overlay(alignment: .top) {
            if isFocused { Rectangle().fill(palette?.color(.accent) ?? .accentColor).frame(height: 2).allowsHitTesting(false) }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(Text(verbatim: pane.label))
        .accessibilityIdentifier("jarvis.screen.\(pane.rawValue)")
        .privacySensitive()
    }
}

@MainActor struct ScreenBrowserStatusView: View {
    let host: NativeAutomationHost

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text("Pestañas del navegador").font(.headline)
                if let tabs = host.browserStatus["tabs"].array {
                    let managed = tabs.filter { $0["mode"].string == "managed" }.count
                    let attached = tabs.filter { $0["mode"].string == "attached" }.count
                    LabeledContent("Administradas por Jarvis", value: managed.formatted())
                    LabeledContent("Adjuntas", value: attached.formatted())
                    if tabs.isEmpty {
                        Text("Cuando una operación aprobada abra o adjunte una pestaña, aparecerá en el recuento.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                } else {
                    Text("Estado del navegador sin confirmar.").font(.callout).foregroundStyle(.secondary)
                }
                Button("Actualizar estado") { Task { await host.refreshLocalStatus() } }
                    .disabled(!host.connected || host.lifecycleBusy)
            }.padding()
        }.task { await host.refreshLocalStatus() }
    }
}
