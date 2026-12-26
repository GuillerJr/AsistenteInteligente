import AppKit
import CryptoKit
import Foundation
import Network
import WebKit

/// Own browser and explicitly attached page transports. The host admits the
/// operation before calling this executor; no operation is retried here.
@MainActor
public final class BrowserAutomationExecutor {
    public var beforeEffect: (@MainActor (String) async throws -> Void)?
    private let policy: BrowserAutomationPolicy
    private let showWindows: Bool
    private let canvasOnly: Bool
    private let extensionRelay: BrowserExtensionRelay?
    private var relayOwnerID: String?
    private var activeSessionID: String?
    private var tabs: [String: BrowserAutomationTab] = [:]
    private var submitted: Set<String> = []
    private var cancelled: Set<String> = []
    private var activeOperation: String?
    private var activeTab: String?
    private var idleWaiters: [CheckedContinuation<Void, Never>] = []
    private var epoch = 0
    private var proxy: BrowserAutomationProxy?
    private var proxyConfiguration: ProxyConfiguration?
    private var contentRules: WKContentRuleList?
    private var ruleStore: WKContentRuleListStore?
    private var rulesDirectory: URL?
    private let worldName = "JarvisBrowser." + UUID().uuidString
    private lazy var contentWorld: WKContentWorld = .world(name: worldName)
    private var downloadSession: URLSession?

    public convenience init(testOrigins: Set<String> = [], showWindows: Bool = true) {
        self.init(testOrigins: testOrigins, showWindows: showWindows, canvasOnly: false, extensionRelay: nil)
    }

    init(testOrigins: Set<String>, showWindows: Bool, canvasOnly: Bool, extensionRelay: BrowserExtensionRelay? = nil) {
        policy = BrowserAutomationPolicy(testOrigins: testOrigins)
        self.showWindows = showWindows
        self.canvasOnly = canvasOnly
        self.extensionRelay = extensionRelay
    }

    func beginExtensionLink(sessionID: String) async throws {
        guard ManagementValidation.identifier(sessionID), let extensionRelay,
              activeOperation == nil else { throw BrowserAutomationError.busy }
        endExtensionLink()
        relayOwnerID = sessionID
        do { _ = try await extensionRelay.start() }
        catch { endExtensionLink(); throw error }
    }

    func endExtensionLink() {
        relayOwnerID = nil
        extensionRelay?.stop()
        for tab in tabs.values.filter({ $0.relayOwnerID != nil }) {
            if activeTab == tab.id { downloadSession?.invalidateAndCancel() }
            tab.cdp?.close()
            tabs.removeValue(forKey: tab.id)
        }
    }

    public func execute(_ command: String, arguments raw: [String: RPCValue]) async throws -> RPCValue {
        var arguments = raw
        let sessionID = arguments.removeValue(forKey: "browser_session_id")?.string
        if command == "browser_status", !canvasOnly {
            guard sessionID == nil, arguments.isEmpty || Set(arguments.keys) == ["operation_id"] else {
                throw BrowserAutomationError.invalidArguments
            }
            return .object(["tabs": .array(tabs.values.filter { $0.relayOwnerID == nil }.sorted { $0.id < $1.id }.map { tab in
                .object(["tab_id": .string(tab.id), "mode": .string(tab.mode),
                         "connected": .bool(true), "snapshot_available": .bool(tab.snapshotID != nil)])
            }), "active": .bool(activeOperation != nil), "private_managed_profile": .bool(true)])
        }
        let closesCanvas = canvasOnly && command == MacDeviceCommand.canvasHide.rawValue
        guard let operation = arguments["operation_id"]?.string,
              operation.range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil,
              closesCanvas || submitted.count < 512 else { throw BrowserAutomationError.invalidArguments }
        guard !submitted.contains(operation) else { throw BrowserAutomationError.alreadySubmitted }
        guard activeOperation == nil else { throw BrowserAutomationError.busy }
        // Closing stays available at capacity. The node claim and the live
        // canvas revision already make the close effect one-shot.
        if !closesCanvas { submitted.insert(operation) }
        activeOperation = operation
        activeSessionID = sessionID
        let currentEpoch = epoch
        defer {
            activeOperation = nil; activeTab = nil; activeSessionID = nil; cancelled.remove(operation)
            let waiters = idleWaiters
            idleWaiters.removeAll()
            for waiter in waiters { waiter.resume() }
        }
        do {
            let result: RPCValue
            if canvasOnly { result = try await performCanvas(command, arguments: arguments) }
            else { result = try await perform(command, arguments: arguments) }
            guard !cancelled.contains(operation), currentEpoch == epoch, !Task.isCancelled else {
                if command == "browser_action_batch", var receipt = result.object {
                    receipt["succeeded"] = .bool(false)
                    receipt["verified"] = .bool(false)
                    receipt["effect_status"] = .string("unknown")
                    receipt["error"] = .string("browser_batch_unconfirmed")
                    return .object(receipt)
                }
                throw BrowserAutomationError.uncertainEffect
            }
            return result
        } catch {
            if cancelled.contains(operation) || currentEpoch != epoch || Task.isCancelled {
                throw BrowserAutomationError.uncertainEffect
            }
            throw error
        }
    }

    public func cancel(operationID: String) async {
        guard activeOperation == operationID else { return }
        cancelled.insert(operationID)
        if let activeTab, let tab = tabs[activeTab] {
            tab.snapshotID = nil
            tab.page?.stop()
            tab.cdp?.close()
            if tab.cdp != nil { tabs.removeValue(forKey: activeTab) }
        }
        downloadSession?.invalidateAndCancel(); downloadSession = nil
    }

    public func reset() async {
        epoch += 1
        if let activeOperation { cancelled.insert(activeOperation) }
        endExtensionLink()
        let closing = Array(tabs.values)
        for tab in closing { tab.page?.close(); tab.cdp?.close() }
        for tab in closing { await tab.page?.waitForEvaluationCleanup() }
        tabs.removeAll()
        downloadSession?.invalidateAndCancel(); downloadSession = nil
        await proxy?.stop(); proxy = nil; proxyConfiguration = nil
        contentRules = nil; ruleStore = nil
        if let rulesDirectory { try? FileManager.default.removeItem(at: rulesDirectory) }
        rulesDirectory = nil
        // Submitted IDs stay consumed across reset. The durable host ledger owns
        // rediscovery; reset cannot make an uncertain operation replayable.
    }

    private func checkEffect() async throws {
        guard let operation = activeOperation, !cancelled.contains(operation), !Task.isCancelled,
              activeTab.map({ tabs[$0] != nil }) != false else {
            throw BrowserAutomationError.cancelled
        }
        try await beforeEffect?(operation)
        guard activeOperation == operation, !cancelled.contains(operation), !Task.isCancelled,
              activeTab.map({ tabs[$0] != nil }) != false else {
            throw BrowserAutomationError.cancelled
        }
    }

    func networkStatistics() async -> Int { await proxy?.authorizedCount() ?? 0 }

    func containsCanvas(_ id: String) -> Bool {
        canvasOnly && tabs[id]?.page?.isClosed == false
    }

    func dismissCanvas() {
        guard canvasOnly else { return }
        epoch += 1
        if let activeOperation { cancelled.insert(activeOperation) }
        for tab in Array(tabs.values) { tab.page?.close() }
        tabs.removeAll()
    }

    func disposeCanvas() async {
        guard canvasOnly else { return }
        if activeOperation != nil { await withCheckedContinuation { idleWaiters.append($0) } }
        await reset()
    }

    private func check(_ args: [String: RPCValue], _ allowed: Set<String>, required: Set<String>) throws {
        guard Set(args.keys).isSubset(of: allowed.union(["operation_id"])),
              required.isSubset(of: Set(args.keys)) else { throw BrowserAutomationError.invalidArguments }
    }

    private func string(_ args: [String: RPCValue], _ key: String, max: Int = 4096) throws -> String {
        guard let text = args[key]?.string, !text.isEmpty, text.utf8.count <= max,
              !text.contains("\0") else { throw BrowserAutomationError.invalidArguments }
        return text
    }

    private func selected(_ args: [String: RPCValue]) throws -> BrowserAutomationTab {
        let id = try string(args, "tab_id", max: 32)
        guard let tab = tabs[id], tab.relayOwnerID == nil || tab.relayOwnerID == activeSessionID else {
            throw BrowserAutomationError.unknownTab
        }
        if tab.relayOwnerID != nil, tab.cdp?.closed != false {
            tabs.removeValue(forKey: id)
            throw BrowserAutomationError.unknownTab
        }
        activeTab = id
        return tab
    }

    private func networkConfiguration() async throws -> ProxyConfiguration {
        if let proxyConfiguration { return proxyConfiguration }
        let candidate = BrowserAutomationProxy(policy: policy)
        let config = try await candidate.start()
        guard !Task.isCancelled, activeOperation.map({ !cancelled.contains($0) }) != false else {
            await candidate.stop(); throw BrowserAutomationError.cancelled
        }
        proxy = candidate; proxyConfiguration = config
        return config
    }

    private func networkRules() async throws -> WKContentRuleList {
        if let contentRules { return contentRules }
        // CFNetwork deliberately bypasses CONNECT proxies for loopback HTTP.
        // The exact fixture exceptions must therefore be enforced in WebKit too.
        var rules: [[String: Any]] = [["trigger": ["url-filter": ".*"], "action": ["type": "block"]]]
        func append(_ pattern: String, action: String) {
            rules.append(["trigger": ["url-filter": pattern], "action": ["type": action]])
        }
        // WebKit's content-filter grammar deliberately omits disjunctions.
        for scheme in ["https", "wss", "data", "blob"] {
            append("^" + scheme + ":", action: "ignore-previous-rules")
        }
        for scheme in ["https", "wss"] {
            let prefix = "^" + scheme + "://"
            append(prefix + #"\["#, action: "block")
            for boundary in [":", "/", "$"] {
                append(prefix + "[0-9.]+" + boundary, action: "block")
                append(prefix + "localhost" + boundary, action: "block")
                for domain in ["local", "localhost", "internal"] {
                    append(prefix + #"[^/]*\."# + domain + boundary, action: "block")
                }
            }
        }
        for origin in policy.testOrigins.sorted() {
            let prefix = "^" + NSRegularExpression.escapedPattern(for: origin)
            append(prefix + "/", action: "ignore-previous-rules")
            append(prefix + "$", action: "ignore-previous-rules")
        }
        let directory = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("jarvis-browser-rules-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: false,
            attributes: [.posixPermissions: 0o700])
        rulesDirectory = directory
        guard let store = WKContentRuleListStore(url: directory),
              let json = String(data: try JSONSerialization.data(withJSONObject: rules), encoding: .utf8)
        else { throw BrowserAutomationError.unavailable }
        ruleStore = store
        let list: WKContentRuleList = try await withCheckedThrowingContinuation { continuation in
            store.compileContentRuleList(forIdentifier: "jarvis-browser-network", encodedContentRuleList: json) { value, error in
                if error != nil || value == nil { continuation.resume(throwing: BrowserAutomationError.unavailable) }
                else { continuation.resume(returning: value!) }
            }
        }
        contentRules = list
        return list
    }

    private func perform(_ command: String, arguments args: [String: RPCValue]) async throws -> RPCValue {
        switch command {
        case "browser_open":
            try check(args, ["url"], required: ["url"])
            guard tabs.count < 8 else { throw BrowserAutomationError.busy }
            let url = try policy.validate(string(args, "url"))
            let config = try await networkConfiguration()
            let rules = try await networkRules()
            try await checkEffect()
            let id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
            let tab = BrowserAutomationTab(id: id)
            tab.page = BrowserManagedPage(policy: policy, proxy: config, rules: rules, world: contentWorld,
                windowID: id, showWindow: showWindows,
                onNavigation: { [weak tab] in tab?.snapshotID = nil },
                onClosed: { [weak self] in self?.tabs.removeValue(forKey: id) })
            tabs[id] = tab; activeTab = id
            do { try await tab.page!.navigate(url) }
            catch {
                tab.page?.close(); await tab.page?.waitForEvaluationCleanup()
                tabs.removeValue(forKey: id); throw error
            }
            return try await observe(tab, expectedOrigin: BrowserAutomationPolicy.origin(url))
        case "browser_attach":
            try check(args, ["endpoint", "target_id"], required: ["endpoint", "target_id"])
            guard tabs.count < 8, let url = URL(string: try string(args, "endpoint")) else {
                throw BrowserAutomationError.invalidArguments
            }
            let target = try string(args, "target_id", max: 128)
            try await checkEffect()
            let connection = try BrowserAutomationCDP(endpoint: url, targetID: target)
            return try await attach(connection)
        case "browser_attach_relay":
            try check(args, ["target_id", "expected_origin"], required: ["target_id", "expected_origin"])
            let target = try string(args, "target_id", max: 32)
            let origin = try admittedOrigin(args)
            guard tabs.count < 8, ManagementValidation.identifier(target),
                  let owner = activeSessionID, owner == relayOwnerID, let extensionRelay,
                  extensionRelay.targetID == target else { throw BrowserAutomationError.unknownTab }
            try await checkEffect()
            guard owner == relayOwnerID else { throw BrowserAutomationError.unknownTab }
            let peer = try extensionRelay.take(targetID: target)
            return try await attach(BrowserAutomationCDP(relay: peer, targetID: target),
                                    owner: owner, expectedOrigin: origin)
        case "browser_observe":
            try check(args, ["tab_id", "expected_origin"], required: ["tab_id", "expected_origin"])
            return try await observe(selected(args), expectedOrigin: admittedOrigin(args))
        case "browser_navigate":
            try check(args, ["tab_id", "url", "expected_origin"], required: ["tab_id", "url", "expected_origin"])
            let tab = try selected(args), url = try policy.validate(string(args, "url"))
            if let origin = tab.relayOrigin {
                guard try admittedOrigin(args) == origin, BrowserAutomationPolicy.origin(url) == origin,
                      url.fragment == nil, url.absoluteString == args["url"]?.string else {
                    throw BrowserAutomationError.forbiddenURL
                }
                return try await navigateRelay(tab, origin: origin, url: url)
            }
            try await validatePage(tab, expectedOrigin: admittedOrigin(args))
            tab.snapshotID = nil
            if let page = tab.page { try await checkEffect(); try await page.navigate(url) }
            else if let cdp = tab.cdp {
                try await assertAttachedTarget(tab)
                try await checkEffect()
                let response = try await cdp.call("Page.navigate", params: ["url": .string(url.absoluteString)])
                guard response["errorText"] == .null else { throw BrowserAutomationError.unavailable }
                tab.contextID = nil
                try await waitAttachedReady(tab, expectedURL: url)
            }
            return try await observe(tab, expectedOrigin: BrowserAutomationPolicy.origin(url))
        case "browser_search":
            try check(args, ["query", "search_url_template"], required: ["query", "search_url_template"])
            let query = try string(args, "query", max: 1024)
            let template = try string(args, "search_url_template")
            guard template.components(separatedBy: "{query}").count == 2,
                  let encoded = query.addingPercentEncoding(withAllowedCharacters: .alphanumerics) else {
                throw BrowserAutomationError.invalidArguments
            }
            let url = try policy.validate(template.replacingOccurrences(of: "{query}", with: encoded))
            return try await perform("browser_open", arguments: ["url": .string(url.absoluteString)])
        case "browser_action":
            try check(args, ["tab_id", "snapshot_id", "ref", "action", "text", "value", "key", "expected_origin"],
                required: ["tab_id", "snapshot_id", "ref", "action", "expected_origin"])
            let tab = try selected(args), origin = try admittedOrigin(args)
            let result = try await performAction(args, tab: tab, origin: origin)
            let after = try? await observe(tab, expectedOrigin: origin)
            return .object(["tab_id": .string(tab.id), "action_dispatched": result["dispatched"],
                            "verified": result["verified"], "observation": after ?? .null,
                            "external_unverified": .bool(true)])
        case "browser_action_batch": return try await performBatch(args)
        case "browser_upload": return try await upload(args)
        case "browser_dialog": return try await respondToDialog(args)
        case "browser_history":
            try check(args, ["tab_id", "direction", "expected_origin"], required: ["tab_id", "direction", "expected_origin"])
            let tab = try selected(args), direction = try string(args, "direction", max: 8)
            guard tab.relayOwnerID == nil else { throw BrowserAutomationError.unsupported }
            guard direction == "back" || direction == "forward" else { throw BrowserAutomationError.invalidArguments }
            let origin = try admittedOrigin(args)
            try await validatePage(tab, expectedOrigin: origin)
            tab.snapshotID = nil
            if let page = tab.page { try await checkEffect(); try await page.history(direction) }
            else if let cdp = tab.cdp {
                try await assertAttachedTarget(tab)
                let history = try await cdp.call("Page.getNavigationHistory")
                guard let current = history["currentIndex"].integer, let entries = history["entries"].array else {
                    throw BrowserAutomationError.unavailable
                }
                let index = current + (direction == "back" ? -1 : 1)
                guard entries.indices.contains(index), let url = entries[index]["url"].string,
                      let entry = entries[index]["id"].integer else { throw BrowserAutomationError.unsupported }
                _ = try policy.validate(url)
                try await checkEffect()
                _ = try await cdp.call("Page.navigateToHistoryEntry", params: ["entryId": .number(Double(entry))])
                tab.contextID = nil
                try await waitAttachedReady(tab, expectedURL: policy.validate(url))
            }
            if let value = try? await observe(tab, expectedOrigin: origin) { return value }
            return .object(["tab_id": .string(tab.id), "navigation_dispatched": .bool(true),
                "observation": .null, "verified": .bool(false), "origin_changed": .bool(true)])
        case "browser_close":
            try check(args, ["tab_id", "expected_origin"], required: ["tab_id"])
            let tab = try selected(args)
            if args["expected_origin"] != nil { try await validatePage(tab, expectedOrigin: admittedOrigin(args)) }
            try await checkEffect()
            tab.page?.close(); tab.cdp?.close()
            await tab.page?.waitForEvaluationCleanup()
            tabs.removeValue(forKey: tab.id)
            return .object(["tab_id": .string(tab.id), "closed": .bool(tab.page != nil),
                            "detached": .bool(tab.cdp != nil), "verified": .bool(true)])
        case "browser_download":
            try check(args, ["tab_id", "url", "expected_origin"], required: ["tab_id", "url", "expected_origin"])
            let tab = try selected(args), origin = try admittedOrigin(args)
            let url = try policy.validate(string(args, "url"))
            guard BrowserAutomationPolicy.origin(url) == origin else { throw BrowserAutomationError.staleSnapshot }
            if tab.relayOrigin != nil, url.fragment != nil || url.absoluteString != args["url"]?.string {
                throw BrowserAutomationError.forbiddenURL
            }
            try await validatePage(tab, expectedOrigin: origin)
            return try await download(url, tab: tab)
        default: throw BrowserAutomationError.unsupported
        }
    }

    private func performCanvas(_ name: String, arguments args: [String: RPCValue]) async throws -> RPCValue {
        guard let command = MacDeviceCommand(rawValue: name), command.isCanvas,
              let id = args["canvas_id"]?.string else { throw BrowserAutomationError.invalidArguments }
        try command.validate(args.filter { $0.key != "operation_id" }, canvasPolicy: policy)
        switch command {
        case .canvasPresent:
            guard tabs.isEmpty, let raw = args["url"]?.string else { throw BrowserAutomationError.busy }
            let url = try policy.validate(raw)
            let config = try await networkConfiguration()
            let rules = try await networkRules()
            try await checkEffect()
            let tab = BrowserAutomationTab(id: id)
            let page = BrowserManagedPage(policy: policy, proxy: config, rules: rules, world: contentWorld,
                windowID: id, showWindow: false, canvasOnly: true, onNavigation: {},
                onClosed: { [weak self] in self?.tabs.removeValue(forKey: id) })
            tab.page = page
            tabs[id] = tab; activeTab = id
            try await page.navigate(url)
            try await checkEffect()
            if showWindows { page.show() }
        case .canvasNavigate, .canvasHide:
            guard let page = tabs[id]?.page, !page.isClosed else { throw BrowserAutomationError.unknownTab }
            activeTab = id
            try await checkEffect()
            if command == .canvasHide {
                page.close()
                tabs.removeValue(forKey: id)
            } else if let raw = args["url"]?.string {
                page.conceal()
                try await page.navigate(policy.validate(raw))
                try await checkEffect()
                if showWindows { page.show(takeFocus: false) }
            }
        default: throw BrowserAutomationError.unsupported
        }
        return .null
    }

    private func validateAction(_ args: [String: RPCValue], exact: Bool = false) throws {
        _ = try string(args, "ref", max: 16)
        let action = try string(args, "action", max: 16)
        var keys: Set<String> = ["ref", "action"]
        switch action {
        case "click", "scroll": break
        case "fill":
            guard let text = args["text"]?.string, text.utf8.count <= 8000 else {
                throw BrowserAutomationError.invalidArguments
            }
            keys.insert("text")
        case "select": _ = try string(args, "value", max: 2048); keys.insert("value")
        case "press":
            guard let key = args["key"]?.string,
                  ["Enter", "Tab", "Escape", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End"].contains(key)
            else { throw BrowserAutomationError.invalidArguments }
            keys.insert("key")
        default: throw BrowserAutomationError.invalidArguments
        }
        guard !exact || Set(args.keys) == keys else { throw BrowserAutomationError.invalidArguments }
    }

    private func inspectAction(_ args: [String: RPCValue], tab: BrowserAutomationTab,
                               origin: String) async throws -> RPCValue {
        let snapshot = try string(args, "snapshot_id", max: 32)
        guard tab.snapshotID == snapshot else { throw BrowserAutomationError.staleSnapshot }
        try await validatePage(tab, expectedOrigin: origin)
        guard tab.snapshotID == snapshot else { throw BrowserAutomationError.staleSnapshot }
        let inspected = try await evaluate(BrowserAutomationScripts.inspect, payload: args, tab: tab)
        guard inspected["error"] == .null else { throw BrowserAutomationError.staleSnapshot }
        return inspected
    }

    private func performAction(_ args: [String: RPCValue], tab: BrowserAutomationTab, origin: String,
                               keepSnapshot: Bool = false, dialog: BrowserDialogReview? = nil) async throws -> RPCValue {
        try validateAction(args)
        var payload = args.filter { $0.key != "operation_id" }
        payload["expected_origin"] = .string(origin)
        let inspected = try await inspectAction(payload, tab: tab, origin: origin)
        if tab.relayOwnerID != nil {
            let action = payload["action"]?.string, element = inspected["element"]
            let form = inspected["form_action"].string != nil
            let type = element["type"].string?.lowercased()
            let submits = type == "submit" || type == "image"
                || (element["tag"].string == "button" && type != "button" && type != "reset")
            // The relay operates on this document only. Do not deliberately
            // activate a declared navigation or form submission from it.
            if (action == "click" && (element["href"].string != nil || (form && submits)))
                || (action == "press" && payload["key"]?.string == "Enter" && form) {
                throw BrowserAutomationError.unsupported
            }
        }
        if args["action"]?.string == "click", let href = inspected["element"]["href"].string {
            _ = try policy.validate(href)
        }
        if args["action"]?.string == "press", args["key"]?.string == "Enter",
           let form = inspected["form_action"].string { _ = try policy.validate(form) }
        if keepSnapshot { payload["keep_snapshot"] = .bool(true) }
        // Recheck the committed lease after the asynchronous read, then let the
        // isolated script compare origin, document, snapshot and element again.
        try await checkEffect()
        let result: RPCValue
        if let dialog, let cdp = tab.cdp {
            defer { tab.snapshotID = nil }
            result = try await performAttachedDialogClick(payload, tab: tab, cdp: cdp, review: dialog)
        } else {
            if let dialog {
                guard let page = tab.page else { throw BrowserAutomationError.unknownTab }
                try page.arm(dialog)
                payload["dialog_marker"] = .string(dialog.marker)
            }
            defer { if let dialog { tab.page?.disarm(dialog) } }
            do { result = try await evaluate(BrowserAutomationScripts.action, payload: payload, tab: tab) }
            catch { tab.snapshotID = nil; throw BrowserAutomationError.uncertainEffect }
        }
        if !keepSnapshot { tab.snapshotID = nil }
        try Self.validateActionReply(result)
        return result
    }

    static func validateActionReply(_ result: RPCValue) throws {
        // The isolated script returns these exact objects only before dispatch.
        // A missing or contradictory acknowledgement cannot rule out an effect.
        if result == .object(["error": .string("stale")]) { throw BrowserAutomationError.staleSnapshot }
        if result == .object(["error": .string("unsupported")]) { throw BrowserAutomationError.unsupported }
        guard let reply = result.object, reply["error"] == nil, reply["dispatched"] == .bool(true),
              let verified = reply["verified"]?.bool,
              reply["value_matches"] == nil || reply["value_matches"] == .bool(verified) else {
            throw BrowserAutomationError.uncertainEffect
        }
    }

    private func performAttachedDialogClick(_ payload: [String: RPCValue], tab: BrowserAutomationTab,
                                            cdp: BrowserAutomationCDP, review: BrowserDialogReview) async throws -> RPCValue {
        guard let contextID = tab.contextID, let frameID = tab.frameID, !cdp.navigationObserved else {
            throw BrowserAutomationError.staleSnapshot
        }
        let dialog = BrowserCDPDialog(marker: review.marker, contextID: contextID, frameID: frameID,
                                      url: review.url, kind: review.kind.rawValue, message: review.message,
                                      accept: review.accept, prompt: review.prompt)
        var arguments = payload
        arguments["dialog_binding"] = .string(dialog.binding)
        let expression = try BrowserAutomationScripts.expression(BrowserAutomationScripts.action, payload: arguments)
        _ = try await cdp.call("Runtime.addBinding", params: [
            "name": .string(dialog.binding), "executionContextId": .number(Double(contextID))])
        do {
            try await review.checkAuthority()
            guard !cdp.navigationObserved else { throw BrowserAutomationError.staleSnapshot }
        } catch {
            cdp.close()
            throw error
        }
        do {
            let result = try await cdp.clickHandlingDialog(dialog,
                params: attachedEvaluation(expression, contextID: contextID), authorize: review.checkAuthority)
            let value = try decodedEvaluation(result.evaluation)
            if result.resolved, value["dispatched"].bool != true { throw BrowserAutomationError.uncertainEffect }
            review.resolved = result.resolved
            // Only a finished click can safely issue another renderer command.
            // Failure to remove the binding drops the attachment, not the receipt.
            _ = try? await cdp.call("Runtime.removeBinding", params: ["name": .string(dialog.binding)])
            return value
        } catch let failure as BrowserCDPDialogFailure { throw failure }
        catch {
            cdp.close()
            throw BrowserAutomationError.uncertainEffect
        }
    }

    private func performBatch(_ args: [String: RPCValue]) async throws -> RPCValue {
        let fields: Set<String> = ["tab_id", "snapshot_id", "expected_origin", "actions"]
        try check(args, fields, required: fields)
        let tab = try selected(args), origin = try admittedOrigin(args)
        let snapshot = try string(args, "snapshot_id", max: 32)
        guard let values = args["actions"]?.array, (1...8).contains(values.count) else {
            throw BrowserAutomationError.invalidArguments
        }
        let actions = try values.map { value in
            guard let action = value.object else { throw BrowserAutomationError.invalidArguments }
            try validateAction(action, exact: true)
            return action
        }
        guard tab.snapshotID == snapshot else { throw BrowserAutomationError.staleSnapshot }
        defer { tab.snapshotID = nil }
        var completed: [RPCValue] = []
        var receipt: [String: RPCValue] = ["tab_id": .string(tab.id), "external_unverified": .bool(true),
            "effect_status": .string("known"), "succeeded": .bool(true), "failed_index": .null]
        for (index, action) in actions.enumerated() {
            var payload = action; payload["snapshot_id"] = .string(snapshot)
            let dialogs = tab.page?.dialogCount
            do {
                let result = try await performAction(payload, tab: tab, origin: origin, keepSnapshot: true)
                let kind = action["action"]!, verified = result["verified"].bool == true
                completed.append(.object(["index": .number(Double(index)), "action": kind,
                    "ref": action["ref"]!, "action_dispatched": .bool(true), "verified": .bool(verified)]))
                if !verified && (kind == .string("fill") || kind == .string("select")) {
                    receipt["succeeded"] = .bool(false)
                    receipt["failed_index"] = .number(Double(index))
                    receipt["error"] = .string("browser_batch_postcondition_mismatch")
                    break
                }
                if dialogs != tab.page?.dialogCount, index + 1 < actions.count {
                    receipt["succeeded"] = .bool(false)
                    receipt["failed_index"] = .number(Double(index + 1))
                    receipt["error"] = .string("browser_batch_dialog_interrupted")
                    break
                }
            } catch {
                let uncertain = (error as? BrowserAutomationError) == .uncertainEffect
                receipt["succeeded"] = .bool(false)
                receipt["effect_status"] = .string(uncertain ? "unknown" : "known")
                receipt["error"] = .string(uncertain ? "browser_batch_step_unconfirmed" : "browser_batch_step_rejected")
                receipt["failed_index"] = .number(Double(index))
                break
            }
        }
        receipt["steps"] = .array(completed)
        receipt["completed_steps"] = .number(Double(completed.count))
        receipt["verified"] = .bool(receipt["succeeded"]?.bool == true && completed.allSatisfy { $0["verified"].bool == true })
        return .object(receipt)
    }

    private func upload(_ args: [String: RPCValue]) async throws -> RPCValue {
        let required: Set<String> = ["tab_id", "expected_origin", "snapshot_id", "ref", "expected_form_url",
            "filename", "sha256", "bytes_base64"]
        try check(args, required.union(["bytes"]), required: required)
        let tab = try selected(args), origin = try admittedOrigin(args)
        let formURL = try string(args, "expected_form_url")
        guard BrowserAutomationPolicy.origin(try policy.validate(formURL)) == origin else {
            throw BrowserAutomationError.staleSnapshot
        }
        _ = try string(args, "ref", max: 16)
        let filename = try string(args, "filename", max: 255)
        let digest = try string(args, "sha256", max: 64)
        guard filename != ".", filename != "..", !filename.contains("/"), !filename.contains("\\"),
              filename.unicodeScalars.allSatisfy({ !CharacterSet.controlCharacters.contains($0) }),
              let encoded = args["bytes_base64"]?.string, encoded.utf8.count <= 10_924,
              let bytes = Data(base64Encoded: encoded), bytes.count <= 8192,
              args["bytes"] == nil || args["bytes"]?.integer == bytes.count,
              SHA256.hash(data: bytes).map({ String(format: "%02x", $0) }).joined() == digest
        else { throw BrowserAutomationError.invalidArguments }
        let snapshot = try string(args, "snapshot_id", max: 32)
        let target: [String: RPCValue] = ["ref": args["ref"]!, "snapshot_id": .string(snapshot),
            "expected_origin": .string(origin), "expected_form_url": .string(formURL)]
        let observed = try await inspectAction(target, tab: tab, origin: origin)
        guard observed["element"]["tag"].string == "input", observed["element"]["type"].string == "file",
              observed["form_action"].string == formURL else { throw BrowserAutomationError.staleSnapshot }
        try await checkEffect()
        var payload = target; payload["filename"] = .string(filename); payload["bytes_base64"] = .string(encoded)
        defer { tab.snapshotID = nil }
        let result: RPCValue
        do { result = try await evaluate(BrowserAutomationScripts.upload, payload: payload, tab: tab) }
        catch { throw BrowserAutomationError.uncertainEffect }
        guard result["error"] == .null, result["dispatched"].bool == true else {
            throw BrowserAutomationError.staleSnapshot
        }
        let selected = result["verified"].bool == true
        var receipt: [String: RPCValue] = ["tab_id": .string(tab.id), "upload_dispatched": .bool(true),
            "file_selected": result["verified"], "verified": result["verified"], "filename": .string(filename),
            "sha256": .string(digest), "bytes": .number(Double(bytes.count)), "external_unverified": .bool(true),
            "succeeded": .bool(selected), "effect_status": .string("known")]
        if !selected { receipt["error"] = .string("browser_upload_not_selected") }
        return .object(receipt)
    }

    private func respondToDialog(_ args: [String: RPCValue]) async throws -> RPCValue {
        let fields: Set<String> = ["tab_id", "snapshot_id", "ref", "expected_origin", "dialog_type", "expected_message", "accept"]
        try check(args, fields.union(["prompt_text"]), required: fields)
        let tab = try selected(args), origin = try admittedOrigin(args)
        defer { if tab.cdp?.closed == true { tabs.removeValue(forKey: tab.id) } }
        guard let kind = args["dialog_type"]?.string.flatMap(BrowserDialogKind.init(rawValue:)),
              let message = args["expected_message"]?.string, message.utf8.count <= 512, !message.contains("\0"),
              let accept = args["accept"]?.bool, kind != .alert || accept else {
            throw BrowserAutomationError.invalidArguments
        }
        let prompt = args["prompt_text"]?.string
        if kind == .prompt && accept {
            guard let prompt, prompt.utf8.count <= 2048, !prompt.contains("\0") else {
                throw BrowserAutomationError.invalidArguments
            }
        } else if args["prompt_text"] != nil { throw BrowserAutomationError.invalidArguments }
        let snapshot = try string(args, "snapshot_id", max: 32)
        guard let url = tab.snapshotURL else { throw BrowserAutomationError.staleSnapshot }
        let review = BrowserDialogReview(kind: kind, message: message, origin: origin, url: url,
                                         accept: accept, prompt: prompt) { [weak self, weak tab] in
            guard let self else { throw BrowserAutomationError.cancelled }
            try await self.checkEffect()
            guard tab?.snapshotID == snapshot else { throw BrowserAutomationError.staleSnapshot }
        }
        let click: [String: RPCValue] = ["snapshot_id": .string(snapshot), "ref": args["ref"]!, "action": .string("click")]
        do { _ = try await performAction(click, tab: tab, origin: origin, dialog: review) }
        catch let failure as BrowserCDPDialogFailure {
            return .object(["tab_id": .string(tab.id), "action_dispatched": .bool(false),
                "dialog_resolved": .bool(false), "dialog_type": .string(kind.rawValue), "accepted": .null,
                "external_unverified": .bool(true), "succeeded": .bool(false), "verified": .bool(false),
                "effect_status": .string("unknown"), "error": .string(failure.rawValue)])
        }
        let resolved = review.resolved, succeeded = resolved && review.error == nil
        var receipt: [String: RPCValue] = ["tab_id": .string(tab.id), "action_dispatched": .bool(true),
            "dialog_resolved": .bool(resolved), "dialog_type": .string(kind.rawValue), "accepted": resolved ? .bool(accept) : .null,
            "external_unverified": .bool(true), "succeeded": .bool(succeeded), "verified": .bool(succeeded),
            "effect_status": .string("known")]
        if !succeeded { receipt["error"] = .string(review.error ?? "browser_dialog_not_seen") }
        if let mismatch = review.mismatch, policy.testOrigins.contains(origin) {
            receipt["dialog_mismatch_reason"] = .string(mismatch.rawValue)
        }
        return .object(receipt)
    }

    private func navigateRelay(_ tab: BrowserAutomationTab, origin: String, url: URL) async throws -> RPCValue {
        try await validatePage(tab, expectedOrigin: origin)
        guard let cdp = tab.cdp, let source = tab.currentURL?.absoluteString,
              source == tab.snapshotURL, source != url.absoluteString,
              let frame = tab.frameID, let context = tab.contextID else {
            throw BrowserAutomationError.staleSnapshot
        }
        try await checkEffect()
        tab.snapshotID = nil; tab.contextID = nil; tab.frameID = nil; tab.snapshotURL = nil
        do {
            // The relay correlates the top-frame commit and the Chrome loader
            // before allowing another isolated world. Never forward raw CDP.
            let reply = try await cdp.call("Jarvis.navigate", params: [
                "targetId": .string(cdp.targetID), "frameId": .string(frame), "contextId": .number(Double(context)),
                "from": .string(source), "url": .string(url.absoluteString),
            ])
            guard reply["committed"].bool == true, reply["frameId"].string == frame,
                  reply["url"].string == url.absoluteString else { throw BrowserAutomationError.staleSnapshot }
            let value = try await observe(tab, expectedOrigin: origin)
            guard !cdp.closed, tab.frameID == frame, tab.currentURL?.absoluteString == url.absoluteString,
                  value["url"].string == url.absoluteString else { throw BrowserAutomationError.staleSnapshot }
            return value
        } catch {
            cdp.close()
            tabs.removeValue(forKey: tab.id)
            throw BrowserAutomationError.uncertainEffect
        }
    }

    private func admittedOrigin(_ args: [String: RPCValue]) throws -> String {
        let url = try policy.validate(string(args, "expected_origin"))
        guard url.path.isEmpty || url.path == "/", url.query == nil, url.fragment == nil else { throw BrowserAutomationError.invalidArguments }
        return BrowserAutomationPolicy.origin(url)
    }

    private func validatePage(_ tab: BrowserAutomationTab, expectedOrigin: String) async throws {
        if let admitted = tab.relayOrigin, admitted != expectedOrigin {
            throw BrowserAutomationError.staleSnapshot
        }
        if let page = tab.page {
            guard let url = page.webView.url else { throw BrowserAutomationError.unavailable }
            _ = try policy.validate(url.absoluteString)
            guard BrowserAutomationPolicy.origin(url) == expectedOrigin else { throw BrowserAutomationError.staleSnapshot }
        } else { try await assertAttachedTarget(tab)
            guard let url = tab.currentURL, BrowserAutomationPolicy.origin(url) == expectedOrigin else { throw BrowserAutomationError.staleSnapshot }
        }
    }

    private func attach(_ connection: BrowserAutomationCDP, owner: String? = nil,
                        expectedOrigin: String? = nil) async throws -> RPCValue {
        let target = connection.targetID
        let id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        do {
            let info = try await connection.call("Target.getTargetInfo", params: ["targetId": .string(target)])
            guard info["targetInfo"]["targetId"].string == target,
                  info["targetInfo"]["type"].string == "page",
                  let location = info["targetInfo"]["url"].string else { throw BrowserAutomationError.unknownTab }
            let origin = BrowserAutomationPolicy.origin(try policy.validate(location))
            guard expectedOrigin == nil || origin == expectedOrigin else {
                throw BrowserAutomationError.staleSnapshot
            }
            try await checkEffect()
            _ = try await connection.call("Page.enable")
            let tab = BrowserAutomationTab(id: id)
            tab.cdp = connection; tab.relayOwnerID = owner; tab.relayOrigin = expectedOrigin
            tabs[id] = tab; activeTab = id
            return try await observe(tab, expectedOrigin: origin)
        } catch {
            connection.close()
            tabs.removeValue(forKey: id)
            throw error
        }
    }

    private func assertAttachedTarget(_ tab: BrowserAutomationTab) async throws {
        guard let cdp = tab.cdp else { throw BrowserAutomationError.unknownTab }
        let info = try await cdp.call("Target.getTargetInfo", params: ["targetId": .string(cdp.targetID)])
        guard info["targetInfo"]["targetId"].string == cdp.targetID,
              info["targetInfo"]["type"].string == "page", let raw = info["targetInfo"]["url"].string else {
            throw BrowserAutomationError.unknownTab
        }
        tab.currentURL = try policy.validate(raw)
        if let old = tab.snapshotURL, old != raw { tab.snapshotID = nil; tab.contextID = nil }
    }

    private func observe(_ tab: BrowserAutomationTab, expectedOrigin: String) async throws -> RPCValue {
        try await validatePage(tab, expectedOrigin: expectedOrigin)
        let token = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        try await checkEffect()
        let value = try await evaluate(BrowserAutomationScripts.observe, payload: ["snapshot": .string(token), "expected_origin": .string(expectedOrigin)], tab: tab)
        guard value["snapshot_id"].string == token, let url = value["url"].string,
              let rows = value["elements"].array, rows.count <= 128,
              value["external_unverified"] == .bool(true),
              let object = value.object else { throw BrowserAutomationError.unavailable }
        _ = try policy.validate(url)
        let encoded = try JSONEncoder().encode(value)
        guard encoded.count <= 96 * 1024 else { throw BrowserAutomationError.oversized }
        tab.snapshotID = token; tab.snapshotURL = url
        tab.cdp?.clearNavigationObservation()
        var result = object
        result["tab_id"] = .string(tab.id)
        result["mode"] = .string(tab.mode)
        result["network_scope"] = .string(tab.cdp == nil ? "private_pinned_proxy" : "existing_browser_owner_network")
        result["synthetic_origin_exception"] = .bool(policy.testOrigins.contains(BrowserAutomationPolicy.origin(try policy.validate(url))))
        return .object(result)
    }

    private func evaluate(_ script: String, payload: [String: RPCValue], tab: BrowserAutomationTab) async throws -> RPCValue {
        guard !Task.isCancelled, activeOperation.map({ !cancelled.contains($0) }) != false else {
            throw BrowserAutomationError.cancelled
        }
        let expression = try BrowserAutomationScripts.expression(script, payload: payload)
        let raw: String
        if let page = tab.page {
            let result = try await page.evaluate(expression, world: contentWorld)
            guard let text = result as? String else { throw BrowserAutomationError.unavailable }
            raw = text
        } else if let cdp = tab.cdp {
            if tab.contextID == nil {
                let tree = try await cdp.call("Page.getFrameTree")
                guard let frame = tree["frameTree"]["frame"]["id"].string else { throw BrowserAutomationError.unavailable }
                let context = try await cdp.call("Page.createIsolatedWorld", params: [
                    "frameId": .string(frame), "worldName": .string(worldName), "grantUniveralAccess": .bool(false)])
                guard let id = context["executionContextId"].integer else { throw BrowserAutomationError.unavailable }
                tab.contextID = id; tab.frameID = frame
            }
            guard let contextID = tab.contextID else { throw BrowserAutomationError.unavailable }
            let result = try await cdp.call("Runtime.evaluate", params: attachedEvaluation(expression, contextID: contextID))
            guard result["exceptionDetails"] == .null, let text = result["result"]["value"].string else {
                tab.contextID = nil; throw BrowserAutomationError.unavailable
            }
            raw = text
        } else { throw BrowserAutomationError.unknownTab }
        return try decodeEvaluationText(raw)
    }

    private func attachedEvaluation(_ expression: String, contextID: Int) -> [String: RPCValue] {
        ["expression": .string(expression), "contextId": .number(Double(contextID)), "returnByValue": .bool(true),
         "awaitPromise": .bool(false), "includeCommandLineAPI": .bool(false)]
    }

    private func decodedEvaluation(_ result: RPCValue) throws -> RPCValue {
        guard result["exceptionDetails"] == .null, let raw = result["result"]["value"].string else {
            throw BrowserAutomationError.unavailable
        }
        return try decodeEvaluationText(raw)
    }

    private func decodeEvaluationText(_ raw: String) throws -> RPCValue {
        guard raw.utf8.count <= 96 * 1024, let bytes = raw.data(using: .utf8) else { throw BrowserAutomationError.oversized }
        return try JSONDecoder().decode(RPCValue.self, from: bytes)
    }

    private func waitAttachedReady(_ tab: BrowserAutomationTab, expectedURL: URL) async throws {
        for _ in 0..<30 {
            try Task.checkCancellation()
            guard let cdp = tab.cdp else { throw BrowserAutomationError.unknownTab }
            let tree = try await cdp.call("Page.getFrameTree")
            if tree["frameTree"]["frame"]["url"].string == expectedURL.absoluteString { return }
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        throw BrowserAutomationError.unavailable
    }

    private func validateRelayDownload(_ tab: BrowserAutomationTab) async throws {
        guard let origin = tab.relayOrigin else { return }
        try await validatePage(tab, expectedOrigin: origin)
        guard tab.cdp?.closed == false, let snapshotURL = tab.snapshotURL,
              snapshotURL == tab.currentURL?.absoluteString else { throw BrowserAutomationError.staleSnapshot }
    }

    private func download(_ url: URL, tab: BrowserAutomationTab) async throws -> RPCValue {
        let proxy = try await networkConfiguration()
        let config = URLSessionConfiguration.ephemeral
        config.proxyConfigurations = [proxy]
        config.httpShouldSetCookies = false; config.httpCookieStorage = nil; config.urlCredentialStorage = nil
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.timeoutIntervalForRequest = 10; config.timeoutIntervalForResource = 15
        let session = URLSession(configuration: config, delegate: BrowserAutomationNoRedirect(), delegateQueue: nil)
        downloadSession = session
        defer { session.invalidateAndCancel(); downloadSession = nil }
        try await checkEffect()
        try await validateRelayDownload(tab)
        let (stream, response) = try await session.bytes(from: url)
        guard let http = response as? HTTPURLResponse, (200...299).contains(http.statusCode),
              http.url == url, http.expectedContentLength <= 65_536 else { throw BrowserAutomationError.unavailable }
        var data = Data()
        for try await byte in stream {
            try Task.checkCancellation()
            guard data.count < 65_536, activeOperation.map({ !cancelled.contains($0) }) != false else {
                throw BrowserAutomationError.oversized
            }
            data.append(byte)
        }
        try await validateRelayDownload(tab)
        let digest = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
        let suggested = http.suggestedFilename ?? "archivo-descargado"
        let filename = String(suggested.filter { $0.isLetter || $0.isNumber || "._-".contains($0) }.prefix(128))
        return .object(["url": .string(url.absoluteString), "bytes": .number(Double(data.count)),
            "bytes_base64": .string(data.base64EncodedString()), "sha256": .string(digest),
            "filename": .string(filename.isEmpty ? "archivo-descargado" : filename),
            "media_type": .string(http.mimeType ?? "application/octet-stream"),
            "external_unverified": .bool(true), "written_to_workspace": .bool(false)])
    }
}

@MainActor
private final class BrowserAutomationTab {
    let id: String
    var page: BrowserManagedPage?
    var cdp: BrowserAutomationCDP?
    var snapshotID: String?
    var snapshotURL: String?
    var contextID: Int?
    var frameID: String?
    var currentURL: URL?
    var relayOwnerID: String?
    var relayOrigin: String?
    var mode: String { relayOwnerID != nil ? "extension_relay" : (cdp == nil ? "managed" : "attached") }
    init(id: String) { self.id = id }
}

private enum BrowserDialogKind: String { case alert, confirm, prompt }

private enum BrowserDialogMismatch: String {
    case additional, kind, message, frame
    case beginTimeout = "begin_timeout"
    case signalClosed = "signal_closed"
}

@MainActor
private final class BrowserDialogReview {
    let marker = UUID().uuidString
    let kind: BrowserDialogKind
    let message: String
    let origin: String
    let url: String
    let accept: Bool
    let prompt: String?
    let checkAuthority: @MainActor @Sendable () async throws -> Void
    var signaled = false
    var clickEnded = false
    var seen = false
    var resolved = false
    var error: String?
    var mismatch: BrowserDialogMismatch?
    var reply: ((Bool, String?) -> Void)?
    var onBegin: (() -> Void)?

    init(kind: BrowserDialogKind, message: String, origin: String, url: String, accept: Bool, prompt: String?,
         checkAuthority: @escaping @MainActor @Sendable () async throws -> Void) {
        self.kind = kind; self.message = message; self.origin = origin; self.url = url
        self.accept = accept; self.prompt = prompt; self.checkAuthority = checkAuthority
    }

    func finish(authorized: Bool) {
        onBegin = nil
        guard let reply else { return }
        self.reply = nil
        resolved = authorized
        reply(authorized && accept, authorized && accept ? prompt : nil)
    }

    func markMismatch(_ reason: BrowserDialogMismatch) {
        mismatch = reason
        error = "browser_dialog_mismatch"
    }
}

@MainActor
private final class BrowserDialogSignal: NSObject, WKScriptMessageHandler {
    weak var page: BrowserManagedPage?
    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        page?.recordDialogSignal(message)
    }
}

@MainActor
private final class BrowserManagedPage: NSObject, WKNavigationDelegate, WKUIDelegate, NSWindowDelegate {
    let webView: WKWebView
    let policy: BrowserAutomationPolicy
    let onNavigation: () -> Void
    let onClosed: () -> Void
    private(set) var isClosed = false
    private let window: NSWindow
    private let canvasOnly: Bool
    private var approvedCanvasURL: URL?
    private var canvasRequestAdmitted = false
    private var pendingNavigation: (UUID, WKNavigation?, CheckedContinuation<Void, Error>)?
    private var pendingEvaluation: [UUID: CheckedContinuation<Any?, Error>] = [:]
    private var interruptedEvaluations: Set<UUID> = []
    private var evaluationCleanupWaiters: [CheckedContinuation<Void, Never>] = []
    private var alert: NSAlert?
    private var dialogReview: BrowserDialogReview?
    private(set) var dialogCount = 0

    init(policy: BrowserAutomationPolicy, proxy: ProxyConfiguration, rules: WKContentRuleList, world: WKContentWorld,
         windowID: String, showWindow: Bool, canvasOnly: Bool = false,
         onNavigation: @escaping () -> Void, onClosed: @escaping () -> Void) {
        self.policy = policy; self.onNavigation = onNavigation; self.onClosed = onClosed
        self.canvasOnly = canvasOnly
        _ = NSApplication.shared
        let configuration = WKWebViewConfiguration()
        let store = WKWebsiteDataStore.nonPersistent()
        store.proxyConfigurations = [proxy]
        configuration.websiteDataStore = store
        configuration.userContentController.add(rules)
        let signal = BrowserDialogSignal()
        if canvasOnly { configuration.defaultWebpagePreferences.allowsContentJavaScript = false }
        else { configuration.userContentController.add(signal, contentWorld: world, name: "jarvisDialog") }
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        webView = WKWebView(frame: NSRect(x: 0, y: 0, width: 1000, height: 720), configuration: configuration)
        window = NSWindow(contentRect: NSRect(x: 100, y: 100, width: 1000, height: 720),
            styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        super.init()
        signal.page = self
        window.title = canvasOnly ? "Canvas remoto de Jarvis" : "Navegador privado de Jarvis"
        window.identifier = NSUserInterfaceItemIdentifier((canvasOnly ? "jarvis.node.canvas." : "jarvis.browser.") + windowID)
        window.delegate = self
        window.isReleasedWhenClosed = false
        window.contentView = webView
        webView.navigationDelegate = self; webView.uiDelegate = self
        if showWindow { show() }
    }

    func show(takeFocus: Bool = true) {
        if takeFocus { window.makeKeyAndOrderFront(nil) }
        else { window.orderFront(nil) }
    }

    func conceal() { window.orderOut(nil) }

    func navigate(_ url: URL) async throws {
        _ = try policy.validate(url.absoluteString)
        if canvasOnly {
            approvedCanvasURL = url
            canvasRequestAdmitted = false
        }
        defer { approvedCanvasURL = nil }
        try await navigation { webView.load(URLRequest(url: url)) }
        if canvasOnly {
            guard !isClosed, let current = webView.url, Self.matchesCanvasURL(current, approved: url) else {
                throw BrowserAutomationError.forbiddenURL
            }
        }
    }

    func history(_ direction: String) async throws {
        let item = direction == "back" ? webView.backForwardList.backItem : webView.backForwardList.forwardItem
        guard let item else { throw BrowserAutomationError.unsupported }
        _ = try policy.validate(item.url.absoluteString)
        try await navigation { webView.go(to: item) }
    }

    private func navigation(_ begin: () -> WKNavigation?) async throws {
        guard !isClosed else { throw BrowserAutomationError.unknownTab }
        guard pendingNavigation == nil else { throw BrowserAutomationError.busy }
        let id = UUID()
        try await withCheckedThrowingContinuation { continuation in
            pendingNavigation = (id, nil, continuation)
            guard let navigation = begin() else { pendingNavigation = nil; continuation.resume(throwing: BrowserAutomationError.unavailable); return }
            pendingNavigation = (id, navigation, continuation)
            Task { @MainActor [weak self] in
                try? await Task.sleep(nanoseconds: 12_000_000_000)
                guard let self, pendingNavigation?.0 == id else { return }
                webView.stopLoading(); finishNavigation(BrowserAutomationError.unavailable)
            }
        }
    }

    func evaluate(_ script: String, world: WKContentWorld) async throws -> Any? {
        guard !isClosed else { throw BrowserAutomationError.unknownTab }
        let id = UUID()
        return try await withCheckedThrowingContinuation { continuation in
            pendingEvaluation[id] = continuation
            // Own the page until WebKit's actual reply. stopLoading, a timeout,
            // or closing the window cannot establish that dispatched JS ended.
            webView.evaluateJavaScript(script, in: nil, in: world) { [self] result in
                guard let continuation = pendingEvaluation.removeValue(forKey: id) else { return }
                if interruptedEvaluations.remove(id) != nil {
                    continuation.resume(throwing: BrowserAutomationError.uncertainEffect)
                } else {
                    switch result { case .success(let value): continuation.resume(returning: value)
                    case .failure: continuation.resume(throwing: BrowserAutomationError.unavailable) }
                }
                evaluationDidSettle()
            }
            Task { @MainActor [weak self] in
                try? await Task.sleep(nanoseconds: 8_000_000_000)
                guard let self, pendingEvaluation[id] != nil else { return }
                interruptedEvaluations.insert(id)
                // Keep custody if JavaScript does not return. Its eventual
                // callback or a process-termination notification is required.
                webView.stopLoading()
            }
        }
    }

    func stop() {
        webView.stopLoading(); onNavigation()
        finishNavigation(BrowserAutomationError.cancelled)
        interruptedEvaluations.formUnion(pendingEvaluation.keys)
        dialogReview?.finish(authorized: false)
        if alert != nil { window.endSheet(alert!.window, returnCode: .cancel); alert = nil }
    }

    func close() {
        stop(); window.close()
        if pendingEvaluation.isEmpty { webView.navigationDelegate = nil; webView.uiDelegate = nil }
    }

    func waitForEvaluationCleanup() async {
        guard !pendingEvaluation.isEmpty else { return }
        await withCheckedContinuation { evaluationCleanupWaiters.append($0) }
    }

    private func evaluationDidSettle() {
        guard pendingEvaluation.isEmpty else { return }
        let waiters = evaluationCleanupWaiters; evaluationCleanupWaiters.removeAll()
        if isClosed { webView.navigationDelegate = nil; webView.uiDelegate = nil }
        for waiter in waiters { waiter.resume() }
    }

    func windowWillClose(_ notification: Notification) {
        isClosed = true; stop(); onClosed()
    }

    private func finishNavigation(_ error: Error? = nil) {
        guard let (_, _, continuation) = pendingNavigation else { return }
        pendingNavigation = nil
        if let error { continuation.resume(throwing: error) } else { continuation.resume() }
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        if canvasOnly {
            guard let approvedCanvasURL, !canvasRequestAdmitted, action.targetFrame?.isMainFrame == true,
                  action.navigationType == .other, action.request.httpMethod == "GET",
                  Self.matchesCanvasURL(url, approved: approvedCanvasURL) else {
                decisionHandler(.cancel); return
            }
            canvasRequestAdmitted = true
        }
        if url.absoluteString == "about:blank", action.targetFrame?.isMainFrame == false {
            decisionHandler(.allow); return
        }
        do { _ = try policy.validate(url.absoluteString); decisionHandler(.allow) }
        catch { decisionHandler(.cancel); if action.targetFrame?.isMainFrame != false { finishNavigation(BrowserAutomationError.forbiddenURL) } }
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
        decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if canvasOnly {
            guard response.isForMainFrame else { decisionHandler(.cancel); return }
            guard let approvedCanvasURL, canvasRequestAdmitted,
                  let http = response.response as? HTTPURLResponse, (200..<300).contains(http.statusCode),
                  let url = http.url, Self.matchesCanvasURL(url, approved: approvedCanvasURL, includeFragment: false) else {
                decisionHandler(.cancel); finishNavigation(BrowserAutomationError.forbiddenURL); return
            }
        }
        let attachment = (response.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition")?
            .lowercased().contains("attachment") == true
        guard response.canShowMIMEType, !attachment else {
            decisionHandler(.cancel); if response.isForMainFrame { finishNavigation(BrowserAutomationError.unsupported) }; return
        }
        decisionHandler(.allow)
    }

    private static func matchesCanvasURL(_ actual: URL, approved: URL, includeFragment: Bool = true) -> Bool {
        guard BrowserAutomationPolicy.origin(actual) == BrowserAutomationPolicy.origin(approved),
              let actual = URLComponents(url: actual, resolvingAgainstBaseURL: false),
              let approved = URLComponents(url: approved, resolvingAgainstBaseURL: false),
              actual.user == nil, actual.password == nil else { return false }
        let actualPath = actual.percentEncodedPath.isEmpty ? "/" : actual.percentEncodedPath
        let approvedPath = approved.percentEncodedPath.isEmpty ? "/" : approved.percentEncodedPath
        return actualPath == approvedPath && (actual.percentEncodedQuery ?? "") == (approved.percentEncodedQuery ?? "") &&
            (!includeFragment || actual.percentEncodedFragment == approved.percentEncodedFragment)
    }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) { onNavigation() }
    func webView(_ webView: WKWebView, didReceiveServerRedirectForProvisionalNavigation navigation: WKNavigation!) {
        if canvasOnly, pendingNavigation?.1 === navigation {
            webView.stopLoading(); finishNavigation(BrowserAutomationError.forbiddenURL)
        }
    }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if pendingNavigation?.1 === navigation { finishNavigation() }
    }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        if pendingNavigation?.1 === navigation { finishNavigation(BrowserAutomationError.unavailable) }
    }
    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if pendingNavigation?.1 === navigation { finishNavigation(BrowserAutomationError.unavailable) }
    }
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        stop()
        // Framework evidence that this owned process can no longer execute JS.
        let pending = pendingEvaluation.values; pendingEvaluation.removeAll()
        interruptedEvaluations.removeAll()
        for continuation in pending { continuation.resume(throwing: BrowserAutomationError.uncertainEffect) }
        evaluationDidSettle()
        if canvasOnly { close() }
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
        for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? { nil }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) { completionHandler(nil) }

    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
        initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
        decisionHandler: @escaping (WKPermissionDecision) -> Void) { decisionHandler(.deny) }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        if handleReviewedDialog(.alert, message: message, frame: frame, reply: { _, _ in completionHandler() }) { return }
        showDialog(message, confirm: false, frame: frame) { _ in completionHandler() }
    }
    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
        initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        if handleReviewedDialog(.confirm, message: message, frame: frame, reply: { accepted, _ in completionHandler(accepted) }) { return }
        showDialog(message, confirm: true, frame: frame, completion: completionHandler)
    }
    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
        defaultText: String?, initiatedByFrame frame: WKFrameInfo,
        completionHandler: @escaping (String?) -> Void) {
        if handleReviewedDialog(.prompt, message: prompt, frame: frame, reply: { _, text in completionHandler(text) }) { return }
        completionHandler(nil)
    }

    func arm(_ review: BrowserDialogReview) throws {
        guard !isClosed, dialogReview == nil, alert == nil else { throw BrowserAutomationError.busy }
        dialogReview = review
    }

    func disarm(_ review: BrowserDialogReview) {
        guard dialogReview === review else { return }
        dialogReview = nil
        review.finish(authorized: false)
    }

    func recordDialogSignal(_ signal: WKScriptMessage) {
        guard let review = dialogReview, signal.frameInfo.isMainFrame,
              let value = signal.body as? [String: String], Set(value.keys) == ["marker", "phase"],
              value["marker"] == review.marker else { return }
        if value["phase"] == "end" {
            review.clickEnded = true
            review.signaled = false
            if review.reply != nil {
                review.markMismatch(.signalClosed)
                review.finish(authorized: false)
            }
        } else if value["phase"] == "begin", !review.clickEnded, matchesDialogFrame(signal.frameInfo, review: review) {
            review.signaled = true
            let onBegin = review.onBegin
            review.onBegin = nil
            onBegin?()
        }
    }

    private func matchesDialogFrame(_ frame: WKFrameInfo, review: BrowserDialogReview) -> Bool {
        guard !isClosed, frame.isMainFrame, let source = frame.request.url, let current = webView.url,
              (try? policy.validate(source.absoluteString)) != nil else { return false }
        return current.absoluteString == review.url && BrowserAutomationPolicy.origin(source) == review.origin &&
            BrowserAutomationPolicy.origin(current) == review.origin
    }

    private func handleReviewedDialog(_ kind: BrowserDialogKind, message: String, frame: WKFrameInfo,
                                      reply: @escaping (Bool, String?) -> Void) -> Bool {
        dialogCount &+= 1
        guard let review = dialogReview, !review.clickEnded else { return false }
        let first = !review.seen; review.seen = true
        let mismatch: BrowserDialogMismatch?
        if !first { mismatch = .additional }
        else if review.kind != kind { mismatch = .kind }
        else if review.message != message { mismatch = .message }
        else if !matchesDialogFrame(frame, review: review) { mismatch = .frame }
        else { mismatch = nil }
        if let mismatch {
            review.markMismatch(mismatch)
            reply(false, nil)
            return true
        }
        review.reply = reply
        if review.signaled { authorizeReviewedDialog(review, frame: frame) }
        else {
            // WebKit can deliver these callbacks through distinct paths. An
            // unrelated earlier modal blocks main-frame JS before it can
            // emit the exact begin signal, so the wait cannot admit it.
            review.onBegin = { [weak self, weak review] in
                guard let self, let review else { return }
                authorizeReviewedDialog(review, frame: frame)
            }
            Task { @MainActor [weak review] in
                try? await Task.sleep(for: .milliseconds(250))
                guard let review, !review.signaled, review.reply != nil else { return }
                review.markMismatch(.beginTimeout)
                review.finish(authorized: false)
            }
        }
        return true
    }

    private func authorizeReviewedDialog(_ review: BrowserDialogReview, frame: WKFrameInfo) {
        Task { @MainActor [weak self, weak review] in
            guard let review else { return }
            do { try await review.checkAuthority() }
            catch {
                if review.reply != nil { review.error = "browser_dialog_authority_unavailable" }
                review.finish(authorized: false)
                return
            }
            guard let self, dialogReview === review, review.reply != nil else { return }
            let valid = review.signaled && !review.clickEnded && matchesDialogFrame(frame, review: review)
            if !valid { review.markMismatch(review.clickEnded ? .signalClosed : .frame) }
            review.finish(authorized: valid)
        }
        Task { @MainActor [weak review] in
            try? await Task.sleep(for: .seconds(6))
            guard let review, review.reply != nil else { return }
            review.error = "browser_dialog_authority_unavailable"
            review.finish(authorized: false)
        }
    }

    private func showDialog(_ message: String, confirm: Bool, frame: WKFrameInfo,
                            completion: @escaping (Bool) -> Void) {
        guard frame.isMainFrame, alert == nil else { completion(false); return }
        let dialog = NSAlert()
        dialog.messageText = "La página pide una decisión"
        dialog.informativeText = String(message.prefix(512))
        dialog.addButton(withTitle: confirm ? "Permitir" : "Entendido")
        if confirm { dialog.addButton(withTitle: "No permitir") }
        alert = dialog
        dialog.beginSheetModal(for: window) { [weak self] response in
            self?.alert = nil; completion(response == .alertFirstButtonReturn)
        }
    }
}
