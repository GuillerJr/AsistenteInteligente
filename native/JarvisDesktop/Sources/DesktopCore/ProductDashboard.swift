import Foundation

public struct ProductDashboardTab: Identifiable, Equatable, Sendable {
    public let id: String
    public let title: String
    public let widgetIDs: [String]

    fileprivate init(id: String, title: String, widgetIDs: [String]) {
        self.id = id
        self.title = title
        self.widgetIDs = widgetIDs
    }

    fileprivate init(_ value: RPCValue) throws {
        guard let object = value.object, Set(object.keys) == ["id", "title", "widgets"] else {
            throw RPCFailure.invalidResponse
        }
        guard let id = value["id"].string, ProductDashboard.validTabID(id) else {
            throw RPCFailure.invalidResponse
        }
        self.id = id
        title = try ProductInteractionValidation.text(value["title"], limit: ProductDashboard.titleLimit)
        widgetIDs = try ManagementValidation.rows(value["widgets"], limit: 24,
                                                   parse: ProductInteractionValidation.identity)
    }
}

public struct ProductDashboardWidgetSize: Equatable, Sendable {
    public static let widths = 1...12
    public static let heights = 1...20
    public static let standard = Self(width: 12, height: 1)
    public let width: Int
    public let height: Int

    private init(width: Int, height: Int) {
        self.width = width
        self.height = height
    }

    fileprivate init(_ value: RPCValue) throws {
        guard let object = value.object, Set(object.keys) == ["width", "height"],
              let width = value["width"].integer, Self.widths.contains(width),
              let height = value["height"].integer, Self.heights.contains(height) else {
            throw RPCFailure.invalidResponse
        }
        self.init(width: width, height: height)
    }
}

public struct ProductDashboard: Equatable, Sendable {
    public static let tabLimit = 8
    public static let titleLimit = 80
    public let tabs: [ProductDashboardTab]
    public let focusedTab: ProductDashboardTab
    private let sizes: [String: ProductDashboardWidgetSize]

    public func size(for widgetID: String) -> ProductDashboardWidgetSize {
        sizes[widgetID] ?? .standard
    }

    fileprivate static func validTabID(_ id: String) -> Bool {
        id.range(of: "^[a-z0-9-]{1,40}\\z", options: .regularExpression) != nil
    }

    init(_ value: RPCValue, widgetIDs: Set<String>) throws {
        guard let object = value.object, Set(object.keys) == ["tabs", "sizes", "focused_tab_id"],
              let sizes = value["sizes"].object, Set(sizes.keys).isSubset(of: widgetIDs) else {
            throw RPCFailure.invalidResponse
        }
        let tabs = try ManagementValidation.rows(value["tabs"], limit: Self.tabLimit,
                                                  parse: ProductDashboardTab.init)
        let assigned = tabs.flatMap(\.widgetIDs)
        guard Set(tabs.map(\.id)).count == tabs.count, assigned.count == widgetIDs.count,
              Set(assigned) == widgetIDs,
              let focused = tabs.first(where: { $0.id == value["focused_tab_id"].string }) else {
            throw RPCFailure.invalidResponse
        }
        self.tabs = tabs
        focusedTab = focused
        self.sizes = try sizes.mapValues(ProductDashboardWidgetSize.init)
    }

    init(legacyWidgets: [String]) {
        focusedTab = ProductDashboardTab(id: "principal", title: "Principal", widgetIDs: legacyWidgets)
        tabs = [focusedTab]
        sizes = [:]
    }
}

public enum ProductDashboardAction: Equatable, Sendable {
    case createTab(id: String, title: String)
    case reorderTabs([String])
    case focusTab(String)
    case moveWidget(id: String, tabID: String, position: Int)
    case resizeWidget(id: String, width: Int, height: Int)

    public static func validTitle(_ title: String) -> Bool {
        ManagementValidation.text(title, limit: ProductDashboard.titleLimit)
    }

    func arguments(for dashboard: ProductDashboard?) -> [String: RPCValue]? {
        switch self {
        case let .createTab(id, title):
            guard ProductDashboard.validTabID(id), Self.validTitle(title),
                  (dashboard?.tabs.count ?? 0) < ProductDashboard.tabLimit,
                  dashboard?.tabs.contains(where: { $0.id == id }) != true else { return nil }
            return ["action": .string("tab_create"), "tab_id": .string(id), "title": .string(title)]
        case let .reorderTabs(ids):
            guard let dashboard, ids.count == dashboard.tabs.count,
                  Set(ids) == Set(dashboard.tabs.map(\.id)) else { return nil }
            return ["action": .string("tabs_reorder"), "tab_ids": .array(ids.map(RPCValue.string))]
        case let .focusTab(id):
            guard dashboard?.tabs.contains(where: { $0.id == id }) == true else { return nil }
            return ["action": .string("focus_tab"), "tab_id": .string(id)]
        case let .moveWidget(id, tabID, position):
            guard let dashboard, dashboard.tabs.contains(where: { $0.widgetIDs.contains(id) }),
                  let tab = dashboard.tabs.first(where: { $0.id == tabID }), position >= 0,
                  position <= tab.widgetIDs.filter({ $0 != id }).count else { return nil }
            return ["action": .string("widget_move"), "widget_id": .string(id),
                    "tab_id": .string(tabID), "position": .number(Double(position))]
        case let .resizeWidget(id, width, height):
            guard dashboard?.tabs.contains(where: { $0.widgetIDs.contains(id) }) == true,
                  ProductDashboardWidgetSize.widths.contains(width),
                  ProductDashboardWidgetSize.heights.contains(height) else { return nil }
            return ["action": .string("widget_resize"), "widget_id": .string(id),
                    "width": .number(Double(width)), "height": .number(Double(height))]
        }
    }
}
