import DesktopCore
import Foundation

/// Filter the visible catalog, never message content or local file paths.
struct SessionCatalog {
    struct Group: Hashable {
        let workspaceID: String?
        let temporary: Bool
        let workspace: String?
        let name: String?
        let registeredGit: Bool

        var title: String {
            guard let workspace else { return temporary ? "Temporales" : "Conversaciones" }
            return [workspace, name, temporary ? "Temporal" : nil].compactMap { $0 }.joined(separator: " · ")
        }
    }

    private(set) var pinned: [ChatSession] = []
    private(set) var archived: [ChatSession] = []
    private(set) var groups: [Group] = []
    private(set) var rows: [Group: [ChatSession]] = [:]
    private(set) var location: [SessionScope: Group] = [:]

    init(sessions: [ChatSession], bindings: [SessionScope: ProductSessionBinding],
         query: String, showArchived: Bool, workspaceName: (String, Bool) -> String?,
         hasGit: (String, Bool) -> Bool) {
        let key = query.trimmingCharacters(in: .whitespacesAndNewlines)
        for chat in sessions where showArchived || !chat.archived {
            let link = bindings[chat.scope]
            let folder = link.flatMap { workspaceName($0.workspaceID, chat.temporary) }
            guard key.isEmpty || [chat.title, link?.group, folder].compactMap({ $0 }).contains(where: {
                $0.range(of: key, options: [.caseInsensitive, .diacriticInsensitive],
                         locale: Locale(identifier: "es")) != nil
            }) else { continue }
            let group = Group(workspaceID: link?.workspaceID, temporary: chat.temporary,
                              workspace: folder, name: link?.group,
                              registeredGit: link.map { hasGit($0.workspaceID, chat.temporary) } ?? false)
            location[chat.scope] = group
            if chat.archived { archived.append(chat) }
            else if link?.pinned == true { pinned.append(chat) }
            else {
                if rows[group] == nil { groups.append(group) }
                rows[group, default: []].append(chat)
            }
        }
        groups.sort { $0.title.localizedStandardCompare($1.title) == .orderedAscending }
    }
}
