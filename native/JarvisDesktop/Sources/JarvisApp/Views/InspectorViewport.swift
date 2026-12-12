import DesktopCore
import Observation
import SwiftUI

enum MemoryPanelPage: Hashable { case notes, intelligence }

/// Window-local presentation, independent of service data and permissions.
@MainActor @Observable
final class InspectorPresentation {
    var isPresented: Bool {
        didSet { if isPresented != oldValue { onScreenChange?() } }
    }
    var selection: String {
        didSet { if selection != oldValue { onScreenChange?() } }
    }
    var placement: ScreenPlacement = .right {
        didSet { if placement != oldValue { onScreenChange?() } }
    }
    @ObservationIgnored var onScreenChange: (() -> Void)?
    var memoryPage: MemoryPanelPage
    private var storedWidth: CGFloat = 420
    private var storedHeight: CGFloat = 280
    var height: CGFloat {
        get { storedHeight }
        set { storedHeight = newValue.isFinite ? min(680, max(200, newValue)) : 280 }
    }
    func panelSize(in available: CGSize) -> (width: CGFloat?, height: CGFloat?) {
        switch placement {
        case .right: (min(width, max(320, available.width - 420)), nil)
        case .expanded: (max(320, available.width - 340), nil)
        case .down: (nil, min(height, max(200, available.height - 360)))
        }
    }
    var width: CGFloat {
        get { storedWidth }
        set { storedWidth = newValue.isFinite ? min(560, max(320, newValue)) : 420 }
    }
    init(isPresented: Bool = false, selection: String = "tools", memoryPage: MemoryPanelPage = .notes) {
        self.isPresented = isPresented; self.selection = selection; self.memoryPage = memoryPage
    }
}

/// A SwiftUI divider, not another NSSplitView/inspector hosting child.
struct InspectorResizeHandle: View {
    let presentation: InspectorPresentation
    @State private var initialExtent: CGFloat?
    var body: some View {
        let horizontal = presentation.placement == .down
        Rectangle().fill(.clear)
            .frame(width: horizontal ? nil : 8, height: horizontal ? 8 : nil)
            .overlay {
                Rectangle().fill(Color.secondary.opacity(0.25))
                    .frame(width: horizontal ? nil : 1, height: horizontal ? 1 : nil)
            }
            .contentShape(Rectangle())
            .help(horizontal ? "Arrastra para cambiar el alto del panel" : "Arrastra para cambiar el ancho del panel")
            .gesture(DragGesture(minimumDistance: 0, coordinateSpace: .named("jarvis.chat.layout"))
                .onChanged { value in
                    let start = initialExtent ?? (horizontal ? presentation.height : presentation.width)
                    initialExtent = start
                    if horizontal { presentation.height = start - value.translation.height }
                    else { presentation.width = start - value.translation.width }
                }
                .onEnded { _ in initialExtent = nil })
            .onChange(of: presentation.placement) { initialExtent = nil }
    }
}

/// The column owns its size proposal. Child forms/lists cannot change the
/// hosting split child's minimum/ideal size as asynchronous data arrives.
struct InspectorViewport<Content: View>: View {
    private let content: Content
    init(@ViewBuilder content: () -> Content) { self.content = content() }
    var body: some View {
        GeometryReader { geometry in
            content
                .frame(width: geometry.size.width, height: geometry.size.height, alignment: .topLeading)
        }
        .frame(minWidth: 0, idealWidth: 420, maxWidth: .infinity,
               minHeight: 0, maxHeight: .infinity, alignment: .topLeading)
    }
}
