import DesktopCore
import Foundation
import XCTest
@testable import JarvisApp

private enum ExtensionReadFixture {
    static let pluginID = "plugin_" + String(repeating: "a", count: 32)
    static let skillID = "skill_" + String(repeating: "b", count: 32)
    static func skillText(_ revision: Int) -> String { "SKILL PROPIA JARVIS V\(revision)" }
    static func plugin(_ revision: Int) -> RPCValue {
        .object(["plugin_id": .string(pluginID), "agent_id": .string("jarvis"),
            "package_id": .string("jarvis.qualification"), "name": .string("Plugin propio"),
            "description": .string("Datos de prueba"), "version": .string("\(revision).0.0"),
            "revision": .number(Double(revision)), "sha256": .string(ManagementValidation.digest("PACKAGE \(revision)")),
            "enabled": .bool(true), "skills_count": .number(1), "resources_count": .number(1),
            "hooks_count": .number(0), "mcp_count": .number(0),
            "source_uri": .string("https://example.com/jarvis"), "publisher": .string("Pruebas Jarvis"),
            "source_verified": .bool(false)])
    }
    static func skill(_ revision: Int) -> RPCValue {
        .object(["skill_id": .string(skillID), "agent_id": .string("jarvis"),
            "name": .string("Skill propia"), "description": .string("Datos de prueba"),
            "revision": .number(Double(revision)), "sha256": .string(ManagementValidation.digest(skillText(revision))),
            "enabled": .bool(true), "source_path": .string("/private/tmp/jarvis-synthetic-skill"),
            "source_verified": .bool(false), "resources": .array([.string("data.txt")])])
    }
    static func resource(_ revision: Int) -> RPCValue {
        let text = "RECURSO PROPIO JARVIS V\(revision)"
        return .object(["path": .string("data.txt"), "bytes": .number(Double(text.utf8.count)),
            "sha256": .string(ManagementValidation.digest(text)),
            "content_base64": .string(Data(text.utf8).base64EncodedString())])
    }
    static func response(_ method: String, revision: Int, params: [String: RPCValue]) throws -> RPCValue {
        switch method {
        case "plugins.resource", "skills.resource": return .object(["resource": resource(revision)])
        case "plugins.catalog":
            return .object(["catalog": .object(["files": .array([resource(revision)]),
                "skills": .array([]), "prompts": .array([]), "hooks": .array([]), "mcp": .array([])])])
        case "plugins.versions", "skills.versions":
            let row = method.hasPrefix("plugins") ? plugin(revision) : skill(revision)
            return .object(["versions": .array([.object(["version": .string("\(revision).0.0"),
                "sha256": row["sha256"], "current": .bool(true),
                "revision": method.hasPrefix("plugins") ? .null : .number(Double(revision))])])])
        case "skills.metadata":
            return .object(["metadata": .object(["version": .string("\(revision).0.0"),
                "argument_hint": .string(""), "user_invocable": .bool(true),
                "arguments": .array([]), "metadata": .object([:])])])
        case "skills.invoke":
            return .object(["invocation": .object(["skill_id": .string(skillID),
                "revision": .number(Double(revision)), "sha256": skill(revision)["sha256"],
                "context": .string("CONTEXTO PROPIO JARVIS V\(revision)"),
                "arguments": params["arguments"] ?? .object([:]), "executed_code": .bool(false)])])
        case "skills.get": return .object(["skill": skill(revision), "text": .string(skillText(revision))])
        default: throw RPCFailure.invalidResponse
        }
    }
}

private actor ExtensionReadGate {
    private var continuation: CheckedContinuation<Void, Never>?
    private var entered = false
    private var released = false
    func hold() async {
        entered = true
        guard !released, !Task.isCancelled else { return }
        await withTaskCancellationHandler {
            await withCheckedContinuation { continuation = $0 }
        } onCancel: {
            Task { await self.release() }
        }
    }
    func waitUntilHeld() async throws {
        let deadline = ContinuousClock.now.advanced(by: .seconds(2))
        while !entered {
            try Task.checkCancellation()
            guard ContinuousClock.now < deadline else { throw RPCFailure.unavailable }
            await Task.yield()
        }
    }
    func release() {
        released = true
        continuation?.resume(); continuation = nil
    }
}

private actor ExtensionReadWire {
    private var revision = 1
    private var gate: ExtensionReadGate?
    private var methods: [String] = []
    func holdNext(_ gate: ExtensionReadGate) { self.gate = gate }
    func update() { revision = 2 }
    func requests() -> [String] { methods }
    func request(_ method: String, _ params: [String: RPCValue]) async throws -> RPCValue {
        methods.append(method)
        let response = try ExtensionReadFixture.response(method, revision: revision, params: params)
        if let gate { self.gate = nil; await gate.hold() }
        return response
    }
}

private actor PluginRemoteWire {
    static let catalogURL = "https://example.com/catalog.json"
    static let archiveURL = "https://example.com/fixture.zip"
    static let catalogID = String(repeating: "c", count: 32)
    static let downloadID = String(repeating: "d", count: 32)
    static let catalogHash = ManagementValidation.digest("CATALOG")
    static let archiveHash = ManagementValidation.digest("ARCHIVE")
    static let release: RPCValue = .object([
        "package_id": .string("jarvis.qualification"), "version": .string("1.0.0"),
        "archive_url": .string(archiveURL), "archive_sha256": .string(archiveHash),
    ])
    static let provenance: RPCValue = .object([
        "catalog_url": .string(catalogURL), "catalog_sha256": .string(catalogHash),
        "archive_url": .string(archiveURL),
    ])
    static let package: RPCValue = .object([
        "package_id": release["package_id"], "name": .string("Plugin propio"), "version": release["version"],
        "sha256": .string(archiveHash), "source_verified": .bool(false), "files": .array([]),
        "remote_source": provenance,
    ])
    private let invalidReview: Bool
    private var calls: [(String, [String: RPCValue])] = []
    private var review: [String: RPCValue] = [:]
    private var plugin: [String: RPCValue]?
    private var gate: (String, ExtensionReadGate)?

    init(invalidReview: Bool = false) { self.invalidReview = invalidReview }

    func hold(_ method: String, _ gate: ExtensionReadGate) { self.gate = (method, gate) }
    func requests() -> [(String, [String: RPCValue])] { calls }
    func request(_ method: String, _ params: [String: RPCValue]) async throws -> RPCValue {
        calls.append((method, params))
        let result = try respond(method, params)
        if let (held, gate) = gate, held == method { self.gate = nil; await gate.hold() }
        return result
    }

    private func respond(_ method: String, _ params: [String: RPCValue]) throws -> RPCValue {
        switch method {
        case "plugins.remote.review", "plugins.review":
            review = params
            review["review_id"] = .string(String(repeating: "a", count: 32))
            review["digest"] = .string(ManagementValidation.digest(method))
            review["expires_ns"] = .number(Date().addingTimeInterval(120).timeIntervalSince1970 * 1_000_000_000)
            switch params["action"]?.string {
            case "catalog_load":
                if invalidReview { review["url"] = .string("https://example.com/different.json") }
            case "catalog_download":
                review["url"] = Self.release["archive_url"]
                review["sha256"] = Self.release["archive_sha256"]
            case "install":
                review["package"] = Self.package
                review["plugin_id"] = .string(ExtensionReadFixture.pluginID)
            case "configure": break
            default: throw RPCFailure.invalidResponse
            }
            return .object(["review": .object(review)])
        case "plugins.remote.decide", "plugins.decide":
            guard params["review_id"] == review["review_id"], params["digest"] == review["digest"],
                  let allow = params["allow"]?.bool else { throw RPCFailure.invalidResponse }
            if !allow { return .object(["denied": .bool(true)]) }
            switch review["action"]?.string {
            case "catalog_load":
                return .object(["catalog": .object([
                    "catalog_id": .string(Self.catalogID), "url": .string(Self.catalogURL),
                    "sha256": .string(Self.catalogHash), "source_verified": .bool(false),
                    "releases": .array([Self.release]),
                ])])
            case "catalog_download":
                return .object(["download_id": .string(Self.downloadID), "package": Self.package])
            case "install":
                var row = ExtensionReadFixture.plugin(1).object ?? [:]
                row["enabled"] = .bool(false)
                row["sha256"] = .string(Self.archiveHash)
                row["remote_source"] = Self.provenance
                plugin = row
                return .object(["plugin": .object(row), "removed": .bool(false)])
            case "configure":
                guard var row = plugin else { throw RPCFailure.invalidResponse }
                row["disabled_contributions"] = review["disabled_contributions"]
                row["revision"] = .number(2)
                plugin = row
                return .object(["plugin": .object(row), "removed": .bool(false)])
            default: throw RPCFailure.invalidResponse
            }
        case "plugins.list": return .object(["plugins": .array(plugin.map { [.object($0)] } ?? [])])
        default: throw RPCFailure.invalidResponse
        }
    }
}

final class ExtensionSelectionRaceTests: XCTestCase {
    func testThemeSourcePinsEnabledPackageRevisionAndFileHash() throws {
        let plugin = try PluginDescriptor(ExtensionReadFixture.plugin(1))
        let digest = ManagementValidation.digest("tema")
        func file(_ path: String, bytes: Int = 128, mediaType: String? = "application/json") throws -> ExtensionFileDescriptor {
            var row: [String: RPCValue] = ["path": .string(path), "sha256": .string(digest),
                                          "bytes": .number(Double(bytes))]
            if let mediaType { row["media_type"] = .string(mediaType) }
            return try ExtensionFileDescriptor(.object(row))
        }
        let valid = try file("themes/papel-1.json")
        let selection = try XCTUnwrap(PluginThemeSource(plugin: plugin, file: valid))
        XCTAssertEqual(selection.parameters["expected_revision"].integer, 1)
        XCTAssertEqual(selection.parameters["expected_sha256"].string, plugin.hash)
        XCTAssertEqual(selection.parameters["resource_sha256"].string, digest)
        let newer = try PluginDescriptor(ExtensionReadFixture.plugin(2))
        XCTAssertNotEqual(selection.id, PluginThemeSource(plugin: newer, file: valid)?.id)
        var disabled = try XCTUnwrap(ExtensionReadFixture.plugin(1).object)
        disabled["enabled"] = .bool(false)
        XCTAssertNil(PluginThemeSource(plugin: try PluginDescriptor(.object(disabled)), file: valid))
        for other in ["widgets/papel.json", "themes/archivo.html", "themes/sub/tema.json"] {
            XCTAssertNil(PluginThemeSource(plugin: plugin, file: try file(other)))
        }
        let invalidTypes: [String?] = [nil, "text/plain", "text/markdown", "application/octet-stream",
                                       "application/json; charset=utf-8"]
        for type in invalidTypes {
            let readable = try file(valid.path, mediaType: type)
            XCTAssertEqual(readable.path, valid.path)
            XCTAssertNil(PluginThemeSource(plugin: plugin, file: readable))
        }
        XCTAssertNil(PluginThemeSource(plugin: plugin, file: try file(valid.path, bytes: 16385)))
    }

    @MainActor private func withHeldReply<Value: Sendable>(
        _ gate: ExtensionReadGate, pending: Task<Value, Never>,
        change: @MainActor () async throws -> Void
    ) async throws -> Value {
        do {
            try await gate.waitUntilHeld()
            try Task.checkCancellation()
            try await change()
        } catch {
            pending.cancel()
            await gate.release()
            _ = await pending.value
            throw error
        }
        await gate.release()
        return await pending.value
    }

    @MainActor func testRemoteCatalogRequiresSeparateDecisionsForLoadDownloadInstallAndConfigure() async throws {
        let wire = PluginRemoteWire()
        var allow = false
        var titles: [String] = []
        let store = PluginStore(confirmReview: { title, _, _, current in
            titles.append(title)
            return current() && allow
        })
        store.configure(PluginManagementClient(request: { try await wire.request($0, $1) }), runtimeIsActive: { true })
        await store.loadRemoteCatalog(url: PluginRemoteWire.catalogURL, hash: PluginRemoteWire.catalogHash)
        XCTAssertNil(store.remoteCatalog)
        allow = true
        await store.loadRemoteCatalog(url: PluginRemoteWire.catalogURL, hash: PluginRemoteWire.catalogHash)
        let release = try XCTUnwrap(store.remoteCatalog?.releases.first)
        XCTAssertTrue(store.plugins.isEmpty)
        allow = false
        let declined = await store.downloadRemoteRelease(release)
        XCTAssertNil(declined)
        XCTAssertNil(store.remoteDownload)
        allow = true
        let downloaded = await store.downloadRemoteRelease(release)
        let download = try XCTUnwrap(downloaded)
        XCTAssertEqual(download.package.remoteSource?.archiveURL, PluginRemoteWire.archiveURL)
        XCTAssertTrue(store.plugins.isEmpty)
        let installed = await store.change("install", package: download.package, download: download)
        XCTAssertTrue(installed)
        XCTAssertNil(store.remoteCatalog)
        XCTAssertNil(store.remoteDownload)
        let plugin = try XCTUnwrap(store.plugins.first)
        XCTAssertFalse(plugin.enabled)
        XCTAssertEqual(plugin.remoteSource, download.package.remoteSource)
        let configured = await store.change("configure", plugin: plugin, disabled: [.hooks, .mcp])
        XCTAssertTrue(configured)
        XCTAssertEqual(store.plugins.first?.disabledContributions, [.hooks, .mcp])
        XCTAssertEqual(titles, ["Consultar catálogo remoto", "Consultar catálogo remoto",
            "Descargar paquete para inspección", "Descargar paquete para inspección",
            "Revisar instalación de plugin", "Revisar configuración de contribuciones"])
        let requests = await wire.requests()
        XCTAssertEqual(requests.map(\.0), ["plugins.remote.review", "plugins.remote.decide",
            "plugins.remote.review", "plugins.remote.decide", "plugins.remote.review", "plugins.remote.decide",
            "plugins.remote.review", "plugins.remote.decide", "plugins.review", "plugins.decide", "plugins.list",
            "plugins.review", "plugins.decide", "plugins.list"])
        XCTAssertEqual(requests.filter { $0.0 == "plugins.remote.decide" }.compactMap { $0.1["allow"]?.bool },
                       [false, true, false, true])
        let install = try XCTUnwrap(requests.first { $0.1["action"]?.string == "install" }?.1)
        XCTAssertEqual(install["download_id"], .string(PluginRemoteWire.downloadID))
        XCTAssertEqual(install["package_sha256"], .string(PluginRemoteWire.archiveHash))
        XCTAssertNil(install["path"])
        let configure = try XCTUnwrap(requests.first { $0.1["action"]?.string == "configure" }?.1)
        XCTAssertEqual(configure["expected_revision"], .number(1))
        XCTAssertEqual(configure["expected_sha256"], install["package_sha256"])
        XCTAssertEqual(configure["disabled_contributions"], .array([.string("hooks"), .string("mcp")]))
    }

    @MainActor func testSubstitutedRemoteReviewCannotReachDecision() async {
        let wire = PluginRemoteWire(invalidReview: true)
        let store = PluginStore(confirmReview: { _, _, _, _ in
            XCTFail("La revisión no coincide con la URL elegida")
            return true
        })
        store.configure(PluginManagementClient(request: { try await wire.request($0, $1) }), runtimeIsActive: { true })
        await store.loadRemoteCatalog(url: PluginRemoteWire.catalogURL, hash: PluginRemoteWire.catalogHash)
        let requests = await wire.requests()
        XCTAssertEqual(requests.map(\.0), ["plugins.remote.review"])
        XCTAssertNil(store.remoteCatalog)
        XCTAssertNotNil(store.errorMessage)
    }

    @MainActor func testRemoteCatalogReplyCannotOutliveRuntimeReplacement() async throws {
        for method in ["plugins.remote.review", "plugins.remote.decide"] {
            let wire = PluginRemoteWire(), gate = ExtensionReadGate()
            var decisions = 0
            let store = PluginStore(confirmReview: { _, _, _, current in decisions += 1; return current() })
            store.configure(PluginManagementClient(request: { try await wire.request($0, $1) }), runtimeIsActive: { true })
            await wire.hold(method, gate)
            let pending = Task { @MainActor in
                await store.loadRemoteCatalog(url: PluginRemoteWire.catalogURL, hash: PluginRemoteWire.catalogHash)
            }
            try await withHeldReply(gate, pending: pending) { await store.close() }
            XCTAssertNil(store.remoteCatalog)
            XCTAssertNil(store.errorMessage)
            let requests = await wire.requests()
            XCTAssertEqual(requests.map(\.0), method == "plugins.remote.review" ? [method] : ["plugins.remote.review", method])
            XCTAssertEqual(decisions, method == "plugins.remote.review" ? 0 : 1)
        }
    }

    @MainActor func testPluginReadsCannotRepopulateOldVersionAfterUpdate() async throws {
        for method in ["plugins.resource", "plugins.catalog", "plugins.versions"] {
            let store = PluginStore(), wire = ExtensionReadWire(), gate = ExtensionReadGate()
            let old = try PluginDescriptor(ExtensionReadFixture.plugin(1))
            let current = try PluginDescriptor(ExtensionReadFixture.plugin(2))
            store.configure(PluginManagementClient(request: { try await wire.request($0, $1) }), runtimeIsActive: { true })
            store.plugins = [old]
            await wire.holdNext(gate)
            let pending = Task { @MainActor in await self.readPlugin(method, store: store, plugin: old) }
            _ = try await withHeldReply(gate, pending: pending) {
                store.plugins = [current]
                await wire.update()
            }
            XCTAssertNil(store.resource, method)
            XCTAssertTrue(store.catalogs.isEmpty, method)
            XCTAssertTrue(store.versions.isEmpty, method)
            await readPlugin(method, store: store, plugin: current)
            switch method {
            case "plugins.resource": XCTAssertEqual(store.resource?.text, "RECURSO PROPIO JARVIS V2")
            case "plugins.catalog": XCTAssertNotNil(store.catalogs[current.id])
            default: XCTAssertEqual(store.versions[current.id]?.first?.version, "2.0.0")
            }
            let requests = await wire.requests()
            XCTAssertEqual(requests, [method, method])
            await store.close()
        }
    }

    @MainActor func testPromptReplyCannotBeAddedAfterAgentSelectionChanges() async throws {
        let store = PluginStore(), wire = ExtensionReadWire(), gate = ExtensionReadGate()
        let plugin = try PluginDescriptor(ExtensionReadFixture.plugin(1))
        store.configure(PluginManagementClient(request: { try await wire.request($0, $1) }), runtimeIsActive: { true })
        store.plugins = [plugin]
        await wire.holdNext(gate)
        let pending = Task { @MainActor in await store.promptContext(plugin, path: "data.txt") }
        let stale = try await withHeldReply(gate, pending: pending) {
            store.selectAgent("otro")
        }
        XCTAssertNil(stale)
        store.selectAgent("jarvis"); store.plugins = [plugin]
        let fresh = await store.promptContext(plugin, path: "data.txt")
        XCTAssertTrue(fresh?.contains("RECURSO PROPIO JARVIS V1") == true)
        let requests = await wire.requests()
        XCTAssertEqual(requests, ["plugins.resource", "plugins.resource"])
        await store.close()
    }

    @MainActor func testSkillRepliesAreDiscardedAfterAgentSelectionChanges() async throws {
        for method in ["skills.metadata", "skills.versions", "skills.resource", "skills.invoke", "skills.get"] {
            let store = ManagementStore(), wire = ExtensionReadWire(), gate = ExtensionReadGate()
            let skill = try SkillDescriptor(ExtensionReadFixture.skill(1))
            store.configure(ManagementClient(request: { try await wire.request($0, $1) }), runtimeIsActive: { true })
            store.skills = [skill]
            await wire.holdNext(gate)
            let pending = Task { @MainActor in await self.readSkill(method, store: store, skill: skill) }
            let stale = try await withHeldReply(gate, pending: pending) {
                store.selectedAgentID = "otro"
            }
            XCTAssertNil(stale, method)
            XCTAssertNil(store.errorMessage, method)
            store.selectedAgentID = "jarvis"
            let fresh = await readSkill(method, store: store, skill: skill)
            XCTAssertNotNil(fresh, method)
            let requests = await wire.requests()
            XCTAssertEqual(requests, [method, method])
            await store.close()
        }
    }

    @MainActor func testOldSkillResourceAndInvocationCannotSurviveVersionReplacement() async throws {
        for method in ["skills.resource", "skills.invoke"] {
            let store = ManagementStore(), wire = ExtensionReadWire(), gate = ExtensionReadGate()
            let old = try SkillDescriptor(ExtensionReadFixture.skill(1))
            let current = try SkillDescriptor(ExtensionReadFixture.skill(2))
            store.configure(ManagementClient(request: { try await wire.request($0, $1) }), runtimeIsActive: { true })
            store.skills = [old]
            await wire.holdNext(gate)
            let pending = Task { @MainActor in await self.readSkill(method, store: store, skill: old) }
            let stale = try await withHeldReply(gate, pending: pending) {
                store.skills = [current]
                await wire.update()
            }
            XCTAssertNil(stale, method)
            let fresh = await readSkill(method, store: store, skill: current)
            XCTAssertTrue(fresh?.contains("V2") == true, method)
            let requests = await wire.requests()
            XCTAssertEqual(requests, [method, method])
            await store.close()
        }
    }

    @MainActor private func readPlugin(_ method: String, store: PluginStore, plugin: PluginDescriptor) async {
        switch method {
        case "plugins.resource": await store.readResource(plugin, path: "data.txt")
        case "plugins.catalog": await store.loadCatalog(plugin)
        default: await store.loadVersions(plugin)
        }
    }
    @MainActor private func readSkill(_ method: String, store: ManagementStore, skill: SkillDescriptor) async -> String? {
        switch method {
        case "skills.metadata": return await store.metadata(skill)?.version
        case "skills.versions": return await store.versions(skill)?.first?.version
        case "skills.resource": return await store.resource(skill, path: "data.txt")?.text
        case "skills.invoke": return await store.invoke(skill, arguments: [:])?.quotedDraft
        default: return await store.skillText(skill)
        }
    }
}
