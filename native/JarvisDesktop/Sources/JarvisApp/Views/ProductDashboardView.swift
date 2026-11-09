import DesktopCore
import SwiftUI

struct ProductDashboardControls: View {
    let store: ProductInteractionStore
    let interaction: ProductInteractionRecord?
    @State private var addingTab = false
    @State private var title = ""
    @FocusState private var editingTitle: Bool

    private var canEdit: Bool { !store.blocksInteraction && store.connected }

    var body: some View {
        let dashboard = interaction?.panel?.effectiveDashboard
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                if let dashboard {
                    Picker("Pestaña", selection: Binding(get: { dashboard.focusedTab.id }, set: { id in
                        guard id != dashboard.focusedTab.id else { return }
                        submit(.focusTab(id))
                    })) {
                        ForEach(dashboard.tabs) { tab in Text(verbatim: tab.title).tag(tab.id) }
                    }
                    .pickerStyle(.menu)
                    .accessibilityIdentifier("jarvis.dashboard.tab")
                    if dashboard.tabs.count > 1 {
                        tabOrderMenu(dashboard)
                    }
                }
                Button {
                    addingTab = true
                    editingTitle = true
                } label: {
                    if dashboard == nil {
                        Label("Nueva pestaña", systemImage: "plus")
                    } else {
                        Label("Nueva pestaña", systemImage: "plus").labelStyle(.iconOnly)
                    }
                }
                .help("Nueva pestaña")
                .accessibilityIdentifier("jarvis.dashboard.create_tab")
                .disabled(addingTab || (dashboard?.tabs.count ?? 0) >= ProductDashboard.tabLimit)
            }
            if addingTab {
                TextField("Nombre de la pestaña", text: $title)
                    .textFieldStyle(.roundedBorder)
                    .focused($editingTitle)
                    .onSubmit(createTab)
                HStack {
                    Button("Crear pestaña", action: createTab)
                        .disabled(!ProductDashboardAction.validTitle(title))
                    Button("Cancelar") { resetDraft() }
                }
                if title.utf8.count > ProductDashboard.titleLimit {
                    Text("El nombre de la pestaña es demasiado largo.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
        }
        .controlSize(.small)
        .disabled(!canEdit)
    }

    private func tabOrderMenu(_ dashboard: ProductDashboard) -> some View {
        let ids = dashboard.tabs.map(\.id)
        let position = ids.firstIndex(of: dashboard.focusedTab.id) ?? 0
        return Menu("Ordenar pestaña", systemImage: "arrow.left.arrow.right") {
            Button("Mover a la posición anterior", systemImage: "arrow.left") {
                reorder(ids, from: position, to: position - 1)
            }.disabled(position == 0)
            Button("Mover a la posición siguiente", systemImage: "arrow.right") {
                reorder(ids, from: position, to: position + 1)
            }.disabled(position == ids.count - 1)
        }
        .labelStyle(.iconOnly)
        .help("Ordenar pestaña")
        .accessibilityIdentifier("jarvis.dashboard.reorder_tab")
    }

    private func reorder(_ ids: [String], from source: Int, to destination: Int) {
        guard ids.indices.contains(destination) else { return }
        var ordered = ids
        ordered.swapAt(source, destination)
        submit(.reorderTabs(ordered))
    }

    private func createTab() {
        guard canEdit, ProductDashboardAction.validTitle(title) else { return }
        let action = ProductDashboardAction.createTab(id: "tab-\(UUID().uuidString.lowercased())", title: title)
        let identity = store.viewIdentity
        Task {
            if await store.editDashboard(action, interaction: interaction, expectedIdentity: identity) { resetDraft() }
        }
    }

    private func resetDraft() {
        title = ""
        addingTab = false
    }

    private func submit(_ action: ProductDashboardAction) {
        let identity = store.viewIdentity
        Task { _ = await store.editDashboard(action, interaction: interaction, expectedIdentity: identity) }
    }
}

struct ProductDashboardWidgetControls: View {
    let store: ProductInteractionStore
    let interaction: ProductInteractionRecord
    let widget: ProductCanvasWidget
    let dashboard: ProductDashboard
    @State private var editingSize = false

    var body: some View {
        let tab = dashboard.focusedTab
        let position = tab.widgetIDs.firstIndex(of: widget.id) ?? 0
        let size = dashboard.size(for: widget.id)
        HStack {
            Text("\(size.width) × \(size.height)")
                .font(.caption).monospacedDigit().foregroundStyle(.secondary)
                .accessibilityLabel("Ancho \(size.width), alto \(size.height)")
            Spacer(minLength: 4)
            Menu("Organizar \(widget.title)", systemImage: "ellipsis.circle") {
                Button("Mover arriba", systemImage: "arrow.up") {
                    move(to: tab, position: position - 1)
                }.disabled(position == 0)
                Button("Mover abajo", systemImage: "arrow.down") {
                    move(to: tab, position: position + 1)
                }.disabled(position == tab.widgetIDs.count - 1)
                if dashboard.tabs.count > 1 {
                    Menu("Mover a otra pestaña") {
                        ForEach(dashboard.tabs.filter { $0.id != tab.id }) { destination in
                            Button(destination.title) { move(to: destination, position: destination.widgetIDs.count) }
                        }
                    }
                }
                Button("Cambiar tamaño…", systemImage: "arrow.up.left.and.arrow.down.right") { editingSize = true }
            }
            .labelStyle(.iconOnly)
            .help("Organizar \(widget.title)")
            .disabled(store.blocksInteraction || !store.connected)
            .popover(isPresented: $editingSize, arrowEdge: .bottom) {
                ProductDashboardSizeEditor(store: store, interaction: interaction, widget: widget, size: size) {
                    editingSize = false
                }
                .id("\(store.viewIdentity):\(interaction.revision):\(widget.id)")
            }
        }
        .controlSize(.small)
    }

    private func move(to tab: ProductDashboardTab, position: Int) {
        let identity = store.viewIdentity
        Task {
            _ = await store.editDashboard(.moveWidget(id: widget.id, tabID: tab.id, position: position),
                                          interaction: interaction, expectedIdentity: identity)
        }
    }
}

private struct ProductDashboardSizeEditor: View {
    let store: ProductInteractionStore
    let interaction: ProductInteractionRecord
    let widget: ProductCanvasWidget
    let size: ProductDashboardWidgetSize
    let close: () -> Void
    @State private var width: Int
    @State private var height: Int

    init(store: ProductInteractionStore, interaction: ProductInteractionRecord, widget: ProductCanvasWidget,
         size: ProductDashboardWidgetSize, close: @escaping () -> Void) {
        self.store = store
        self.interaction = interaction
        self.widget = widget
        self.size = size
        self.close = close
        _width = State(initialValue: size.width)
        _height = State(initialValue: size.height)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Tamaño de \(widget.title)").font(.headline)
            Stepper("Ancho \(width) de 12", value: $width, in: ProductDashboardWidgetSize.widths)
            Stepper("Alto \(height) de 20", value: $height, in: ProductDashboardWidgetSize.heights)
            HStack {
                Button("Cancelar", action: close)
                Spacer()
                Button("Aplicar tamaño", action: submit)
                    .disabled((width == size.width && height == size.height) || store.blocksInteraction || !store.connected)
            }
        }
        .padding(14)
        .frame(width: 270)
    }

    private func submit() {
        let identity = store.viewIdentity
        let action = ProductDashboardAction.resizeWidget(id: widget.id, width: width, height: height)
        Task {
            if await store.editDashboard(action, interaction: interaction, expectedIdentity: identity) { close() }
        }
    }
}

struct ProductDashboardWidgetSizeKey: LayoutValueKey {
    static let defaultValue = ProductDashboardWidgetSize.standard
}

struct ProductDashboardWidgetLayout: Layout {
    let allowsColumns: Bool
    private let spacing: CGFloat = 18
    private let minimumReadableWidth: CGFloat = 144
    private let rowUnit: CGFloat = 24

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width.flatMap { $0.isFinite ? max($0, 0) : nil } ?? 260
        return CGSize(width: width, height: frames(for: width, subviews: subviews).map(\.maxY).max() ?? 0)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        for (view, frame) in zip(subviews, frames(for: bounds.width, subviews: subviews)) {
            view.place(at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY), anchor: .topLeading,
                       proposal: ProposedViewSize(width: frame.width, height: frame.height))
        }
    }

    private func frames(for available: CGFloat, subviews: Subviews) -> [CGRect] {
        var frames: [CGRect] = []
        var x: CGFloat = 0, y: CGFloat = 0, rowHeight: CGFloat = 0
        for view in subviews {
            let size = view[ProductDashboardWidgetSizeKey.self]
            let relativeWidth = (available + spacing) * CGFloat(size.width) / 12 - spacing
            let width = min(available, max(minimumReadableWidth, relativeWidth))
            if x > 0 && (!allowsColumns || x + width > available + 0.001) {
                y += rowHeight + spacing
                x = 0
                rowHeight = 0
            }
            let contentHeight = view.sizeThatFits(ProposedViewSize(width: width, height: nil)).height
            let height = max(contentHeight, CGFloat(size.height) * rowUnit)
            frames.append(CGRect(x: x, y: y, width: width, height: height))
            x += width + spacing
            rowHeight = max(rowHeight, height)
        }
        return frames
    }
}
