import AppKit
import DesktopCore
import Foundation
import Observation

@MainActor @Observable
final class ChatStore {
    let screen = ScreenPresentation()
    @ObservationIgnored private var catalogReadID = UUID()
    var sessions: [ChatSession] = [] {
        didSet {
            catalogReadID = UUID()
            screen.synchronizePrimary(selected?.scope)
            screen.retainReference(in: sessions)
            if selected?.archived != false || selected?.temporary != false { releaseReceipt = nil }
        }
    }
    var selectedID: String? {
        didSet {
            screen.synchronizePrimary(selected?.scope)
            if oldValue != selectedID { handoffObservation = nil; restartSelectionID = UUID(); releaseReceipt = nil }
        }
    }
    var messages: [ChatMessage] = []
    var activities: [RunActivity] = []
    var receipts: [ActionReceipt] = []
    private struct HandoffObservation: Equatable {
        let scope: SessionScope
        let receipt: TurnHandoffReceipt
    }
    private var handoffObservation: HandoffObservation?
    var visibleTurnHandoff: TurnHandoffReceipt? {
        guard ready, activeRunID == nil, let handoffObservation,
              handoffObservation.scope == selected?.scope,
              handoffObservation.receipt.sourceRunID == observedConversationRunID else { return nil }
        return handoffObservation.receipt
    }
    private var drafts = SessionDrafts()
    var draft: String {
        get { drafts.value(for: selected?.scope) }
        set { drafts.set(newValue, for: selected?.scope) }
    }
    var streamingText = ""
    private enum CatalogWrite: Equatable {
        case rename(SessionScope)
        case archive(SessionScope)
    }
    private var failedCatalogWrite: CatalogWrite?
    var errorMessage: String? {
        didSet { failedCatalogWrite = nil }
    }

    func renameError(for session: ChatSession) -> String? {
        failedCatalogWrite == .rename(session.scope) ? errorMessage : nil
    }
    var statusText = "Iniciando servicio local…"
    var connected = false {
        didSet {
            if oldValue && !connected { clearProviderAccountData() }
        }
    }
    /// Read on demand from the official provider; informative, never a model choice.
    var providerModels: [ProviderModel] = []
    var providerModelsLoading = false
    var providerLimits: [ProviderLimit] = []
    var providerLimitsLoading = false
    var providerLimitsLoaded = false
    @ObservationIgnored private var providerAccountRevision = UUID()
    var ready = false {
        didSet {
            if oldValue && !ready { screen.resetForConnection(); handoffObservation = nil; restartSelectionID = UUID() }
            if !ready { releaseReceipt = nil }
            else { synchronizeReleaseProposal() }
        }
    }
    var busy = false
    var starting = false
    var activeRunID: String? {
        didSet {
            if let activeRunID, let releaseReceipt, activeRunID != releaseReceipt.runID {
                self.releaseReceipt = nil
            } else if activeRunID != oldValue { synchronizeReleaseProposal() }
        }
    }
    var runPhase = ""
    var capabilities: RPCValue = .null
    let access: AccessStore
    let mcp = MCPStore()
    let plugins = PluginStore()
    let management = ManagementStore()
    let sessionCore = SessionCoreStore()
    let clientIdentities = ClientIdentityStore()
    let delegation = DelegationStore()
    let productInteractions = ProductInteractionStore()
    let productCoordination = ProductCoordinationStore()
    let productProjects = ProductProjectsStore()
    let runTracker = SessionRunTracker()
    var sidebarBindings: [SessionScope: ProductSessionBinding] = [:]
    var sidebarWorkspaces: [String: String] = [:]
    var sidebarGitWorkspaceIDs: Set<String> = []
    private var temporarySidebarWorkspaces: [String: String] = [:]
    private var temporarySidebarGitWorkspaceIDs: Set<String> = []

    func sidebarWorkspaceName(_ id: String, temporary: Bool) -> String? {
        (temporary ? temporarySidebarWorkspaces : sidebarWorkspaces)[id]
    }

    func sidebarHasGit(_ id: String, temporary: Bool) -> Bool {
        (temporary ? temporarySidebarGitWorkspaceIDs : sidebarGitWorkspaceIDs).contains(id)
    }
    private let notificationCenter: MacProductNotificationCenter
    let productNotifications: ProductNotificationDelivery
    let automation = NativeAutomationHost()
    private(set) var macDevices: MacDeviceControls?
    let telegram = TelegramStore()
    let maintenance = MaintenanceStore()
    let restored = RestoreProfileStore()
    let channelRestoration = ChannelReconciliationStore()
    let memoryRestoration: RestoredMemoryStore
    let memoryIntelligence: MemoryIntelligenceStore
    let recovery: RecoveryExtensionStore
    let runtime: ProfileRuntimeGuard
    var localProfileStatus: LocalProfileStatus?
    var handoffPreparing = false
    @ObservationIgnored private let suppliedOptions: LaunchOptions?
    @ObservationIgnored private let openTarget: ProfileOpenTarget?
    let voice: LocalVoiceController
    let attachments: MediaAttachmentsStore
    @ObservationIgnored private let fileTranscriber = MacLocalFileTranscriber()
    @ObservationIgnored private var talkLifecycle: MacLocalVoiceConversationLifecycle?
    @ObservationIgnored private var talkRunID: String?
    @ObservationIgnored private var talkSession: ChatSession?
    @ObservationIgnored lazy var talk = LocalVoiceConversationController(voice: voice,
        currentContext: { [weak self] in self?.voiceConversationContext },
        submit: { [weak self] text, context in
            guard let self else { throw RPCFailure.disconnected }
            return try await self.submitSpokenTurn(text, context: context)
        }, cancelRun: { [weak self] context in await self?.settleSpokenRun(context) ?? false })
    var dictationNotice: String?
    var newAgentID = "jarvis"
    var lostTemporaryRun = false
    var runInputNotice: String?

    @ObservationIgnored private var client: LocalRPCClient?
    @ObservationIgnored private let request: MaintenanceClient.Request?
    typealias ContextConfirmation = @MainActor (String, String, String, () -> Bool) -> Bool
    @ObservationIgnored private let confirmContext: ContextConfirmation
    @ObservationIgnored private let service: ServiceProcess
    private(set) var restartSelectionID = UUID()
    @ObservationIgnored private var reservingRestart = false
    @ObservationIgnored private var ownedCalls = 0
    @ObservationIgnored private var awaitingRestartIdentity = false
    @ObservationIgnored private(set) lazy var serviceRestartClient = ServiceRestartClient(request: { [weak self] method, params in
        guard let self else { throw CancellationError() }
        return try await self.restartRPC(method, params: params)
    })
    @ObservationIgnored private var monitor: Task<Void, Never>?
    @ObservationIgnored private var monitorReadActive = false
    @ObservationIgnored private var polling: Task<Void, Never>?
    @ObservationIgnored private var memoryRecallRefresh: Task<Void, Never>?
    @ObservationIgnored private var memoryRecallRequestedContext: String?
    @ObservationIgnored private var started = false
    @ObservationIgnored private var options: LaunchOptions?
    @ObservationIgnored private var pendingSubmission: PendingSubmission?
    @ObservationIgnored private var pendingQueue: PendingSubmission?
    @ObservationIgnored private var activeSession: ChatSession?
    @ObservationIgnored private var parkedSubmissions: [SessionScope: PendingSubmission] = [:]
    @ObservationIgnored private var runWatchID = UUID()
    @ObservationIgnored private var notificationStores: [String: ProductInteractionStore] = [:]
    @ObservationIgnored private var pendingProductNavigation: PendingProductNavigation?
    @ObservationIgnored private var productNavigationReading = false
    @ObservationIgnored private var productNavigationVersion = 0
    private struct PendingProductNavigation {
        let navigation: ProductNotificationNavigation
        let runtimeID: UUID
        let namespace: String
        let version: Int
    }
    @ObservationIgnored private var stopping = false
    private var nativeCleanupPending = false
    @ObservationIgnored private var awaitingStartupReadiness = false
    @ObservationIgnored private var startupErrorMessage: String?
    @ObservationIgnored private var conversationRefresh: ConversationRefresh?
    @ObservationIgnored private var observedConversationRunID: String? {
        didSet { if observedConversationRunID != oldValue { releaseReceipt = nil } }
    }
    private var releaseReceipt: ReleaseProposalOrigin? {
        didSet { if oldValue != releaseReceipt { synchronizeReleaseProposal() } }
    }

    var releaseProposalOrigin: ReleaseProposalOrigin? {
        guard ready, runtime.isActive, !isRecoveryOnly, activeRunID == nil, let selected,
              !selected.archived, !selected.temporary, let releaseReceipt,
              releaseReceipt.sessionID == selected.id, releaseReceipt.runID == observedConversationRunID else { return nil }
        return releaseReceipt
    }

    private func synchronizeReleaseProposal() {
        let origin = releaseProposalOrigin
        recovery.setProposalContext(sessionID: origin?.sessionID, runID: origin?.runID,
                                    requestID: origin?.requestID, action: origin?.action.rawValue)
    }
    @ObservationIgnored private var recoveringCrash = false
    @ObservationIgnored private var crashRecoveryBlocked = false
    @ObservationIgnored private var coldRecovery = false
    @ObservationIgnored private var nextCrashAttempt = ContinuousClock.now

    var isShuttingDown: Bool { stopping }
    private var lifecycleBlocksInteraction: Bool {
        starting || stopping || recoveringCrash || nativeCleanupPending || automation.lifecycleBusy || attachments.busy
    }
    private var selectedDelegationBlocks: Bool { delegation.scope == selected?.scope && delegation.blocksInteraction }
    private var selectedDelegationBlocksInput: Bool {
        delegation.scope == selected?.scope && delegation.blocksConversationInput
    }
    private var selectedProductBlocks: Bool {
        productInteractions.isChanging || productCoordination.isChanging || productProjects.isChanging
    }
    var coreBlocksHost: Bool { sessionCore.blocksInteraction || clientIdentities.blocksInteraction || selectedDelegationBlocks || hasUnconfirmedQueue || selectedProductBlocks }
    /// Switching the viewer never cancels another conversation's execution.
    var canNavigateSession: Bool {
        !talk.isActive && !lifecycleBlocksInteraction && !isRecoveryOnly && ready && !busy
            && !access.isChangingWorkspace && !mcp.blocksContextChanges && !plugins.isChanging
            && access.decidingIDs.isEmpty
            && !management.isChanging && (!sessionCore.blocksInteraction || sessionCore.isSummarizing)
            && !clientIdentities.blocksInteraction
            && !delegation.isChanging && !delegation.responseUnconfirmed && !hasUnconfirmedQueue
            && !telegram.isChanging && !maintenance.blocksInteraction && !channelRestoration.blocksInteraction
            && !memoryRestoration.blocksInteraction && !memoryIntelligence.blocksInteraction
            && !recovery.blocksInteraction && !restored.blocksInteraction && !handoffPreparing
            && !voice.canStopDictation && !selectedProductBlocks
    }
    var hasBackgroundRuns: Bool { runTracker.active.contains { $0.scope != selected?.scope } }
    var hasUnsettledProductRequests: Bool {
        !productCoordination.unsettledRequests.isEmpty || !productProjects.unsettledRequests.isEmpty
    }
    func isSessionRunning(_ scope: SessionScope) -> Bool {
        (selected?.scope == scope && activeRunID != nil) || runTracker.observations[scope]?.isActive == true
    }
    var hasUnconfirmedQueue: Bool { pendingQueue != nil }
    var canSupplyRunInput: Bool { !lifecycleBlocksInteraction && ready && connected && !busy && !handoffPreparing && !coldRecovery
        && activeRunID != nil && selected?.scope == activeSession?.scope && !coreBlocksHost && !lostTemporaryRun
        && !maintenance.blocksInteraction && !channelRestoration.blocksInteraction && !memoryRestoration.blocksInteraction && !memoryIntelligence.blocksInteraction
        && !recovery.blocksInteraction && !restored.blocksInteraction }
    var launchOptions: LaunchOptions? { options }
    var mayConfigureLoginItem: Bool {
        guard runtime.isActive, !stopping, !starting, !handoffPreparing,
              let options, options.distributionMode == .selfContained,
              options.expectedRestore == nil, !options.recoveryOnly,
              options.bundledRuntime != nil else { return false }
        return true
    }
    func verifyLoginItemBundle() async -> Bool {
        guard mayConfigureLoginItem, let reviewed = options, let bundled = reviewed.bundledRuntime else { return false }
        let expectedRuntime = runtime.id
        let check = Task.detached(priority: .userInitiated) { try bundled.revalidate() }
        do { try await withTaskCancellationHandler(operation: { try await check.value }, onCancel: { check.cancel() }) }
        catch { return false }
        return mayConfigureLoginItem && runtime.id == expectedRuntime && options == reviewed
    }
    var residentServiceRunning: Bool { service.isRunning }
    var residentCleanupUnconfirmed: Bool { service.requiresCleanupConfirmation && !service.isStopping }
    var residentRecoveryBlocked: Bool { crashRecoveryBlocked }
    var isRecoveryOnly: Bool { (options ?? suppliedOptions)?.recoveryOnly == true }
    var serviceOwner: ServiceOwnerIdentity? { service.ownedIdentity }
    var durableDraftSnapshot: SessionDrafts { drafts.durableOnly }
    var mayHandoff: Bool { !handoffPreparing && handoffIdle }
    private var handoffIdle: Bool { !talk.isActive && !lifecycleBlocksInteraction && !isRecoveryOnly && ready && !busy && activeRunID == nil && !runTracker.hasActiveRuns && !hasUnsettledProductRequests && !voice.canStopDictation && !access.isChangingWorkspace && !mcp.blocksContextChanges && !plugins.isChanging && !management.isChanging && !sessionCore.blocksInteraction && !clientIdentities.blocksInteraction && !selectedDelegationBlocks && !hasUnconfirmedQueue && !telegram.isChanging && !maintenance.blocksInteraction && !channelRestoration.blocksInteraction && !memoryRestoration.blocksInteraction && !memoryIntelligence.blocksInteraction && !recovery.blocksInteraction && !restored.isRequesting && !restored.responseUnconfirmed && restored.operation?.workerPending != true && restored.operation?.cleanupOwnerPending != true }
    var shutdownWarning: String? { service.lastStopReport?.warning }
    var latestConversationRunID: String? { observedConversationRunID }
    var mcpSelectionKey: String {
        ManagementValidation.digest([runtime.id.uuidString, options?.state ?? "", localProfileStatus?.identity.device ?? "",
            localProfileStatus?.identity.inode ?? "", selected?.id ?? "", String(selected?.temporary ?? false),
            selected?.agentID ?? "", String(management.agents.first(where: { $0.id == selected?.agentID })?.revision ?? 0),
            access.workspacePath ?? ""].joined(separator: "\0"))
    }

    var selected: ChatSession? { sessions.first { $0.id == selectedID } }
    var canExportConversation: Bool {
        guard let selected, !selected.temporary, !messages.isEmpty, screen.focusedPane == .primary else { return false }
        if let snapshot = productCoordination.snapshot, snapshot.binding.scope == selected.scope,
           !snapshot.isOwner { return false }
        return runtime.isActive && canChangeSession && !isSessionRunning(selected.scope)
    }

    func makeConversationExport() -> ConversationExport? {
        guard canExportConversation, let selected else { return nil }
        let context = mcpSelectionKey, selection = restartSelectionID
        let lastMessage = messages.last?.id, sequence = messages.last?.sequence
        return ConversationExport(session: selected, workspace: access.workspacePath, isCurrent: { [weak self] in
            guard let self else { return false }
            return self.canExportConversation && self.selected == selected && self.restartSelectionID == selection
                && self.mcpSelectionKey == context && self.messages.last?.id == lastMessage
                && self.messages.last?.sequence == sequence
        }, request: { [weak self] method, params in
            guard let self else { throw CancellationError() }
            self.busy = true
            defer { self.busy = false }
            return try await self.rpc(method, params)
        })
    }

    var canSend: Bool { !talk.isActive && submissionEligible }
    private var submissionContextEligible: Bool { !lifecycleBlocksInteraction && !isRecoveryOnly && ready && connected && !busy && !access.isChangingWorkspace && !mcp.blocksContextChanges && !plugins.isChanging && !management.isChanging && !sessionCore.blocksInteraction && !clientIdentities.blocksInteraction && !selectedDelegationBlocksInput && !hasUnconfirmedQueue && !telegram.isChanging && !maintenance.blocksInteraction && !channelRestoration.blocksInteraction && !memoryRestoration.blocksInteraction && !memoryIntelligence.blocksInteraction && !recovery.blocksInteraction && !restored.blocksInteraction && !handoffPreparing && !voice.canStopDictation && activeRunID == nil && !selectedProductBlocks && selected != nil && selected?.archived == false }
    private var submissionEligible: Bool { submissionContextEligible && (!draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !attachments.selectedIDs.isEmpty) }
    private var sessionChangeEligible: Bool { !isRecoveryOnly && ready && !busy && !access.isChangingWorkspace && !mcp.blocksContextChanges && !plugins.isChanging && !management.isChanging && !sessionCore.blocksInteraction && !clientIdentities.blocksInteraction && !selectedDelegationBlocks && !hasUnconfirmedQueue && !telegram.isChanging && !maintenance.blocksInteraction && !channelRestoration.blocksInteraction && !memoryRestoration.blocksInteraction && !memoryIntelligence.blocksInteraction && !recovery.blocksInteraction && !restored.blocksInteraction && !handoffPreparing && !voice.canStopDictation && activeRunID == nil && !selectedProductBlocks }
    var canChangeSession: Bool { !talk.isActive && !lifecycleBlocksInteraction && sessionChangeEligible }
    private var canInitializeSession: Bool {
        starting && !stopping && !recoveringCrash && !nativeCleanupPending && !automation.lifecycleBusy && sessionChangeEligible
    }
    var selectedAgentName: String { management.agents.first(where: { $0.id == selected?.agentID })?.name ?? selected?.agentID ?? "Jarvis" }
    var memoryRecallNotice: String? {
        guard let current = memoryIntelligence.status, current.scope == selected?.scope,
              current.policy.settings.autoRecallEnabled else { return nil }
        return current.lastRecall?.notice(for: observedConversationRunID)
    }
    var canUseVoice: Bool { canChangeSession && connected && selected?.archived == false && selected != nil }
    /// A settled capture remains in RAM, but its diagnostic belongs only to the
    /// originating conversation and runtime. Returning there can reveal it again
    /// until another capture replaces it; selecting another chat never does.
    var selectedVoiceCaptureReceipt: LocalVoiceCaptureReceipt? {
        guard runtime.isActive, let selected, let receipt = voice.lastCaptureReceipt,
              receipt.contextID == LocalVoiceDraftBridge.contextID(selected.scope, runtimeID: runtime.id) else { return nil }
        return receipt
    }

    init(voice: LocalVoiceController? = nil, options: LaunchOptions? = nil, target: ProfileOpenTarget? = nil,
         runtime: ProfileRuntimeGuard = ProfileRuntimeGuard(),
         service: ServiceProcess? = nil,
         confirmContext: @escaping ContextConfirmation = { title, action, detail, current in
             OwnerManagementReview.confirm(title: title, action: action, detail: detail, isCurrent: current)
         }, request: MaintenanceClient.Request? = nil) {
        let center = MacProductNotificationCenter()
        notificationCenter = center
        productNotifications = ProductNotificationDelivery(center: center)
        self.confirmContext = confirmContext
        self.service = service ?? ServiceProcess()
        self.request = request
        access = AccessStore(request: request)
        self.runtime = runtime; memoryRestoration = RestoredMemoryStore(runtime: runtime); memoryIntelligence = MemoryIntelligenceStore(runtime: runtime); recovery = RecoveryExtensionStore(runtime: runtime); suppliedOptions = options; openTarget = target
        self.voice = voice ?? LocalVoiceController(driver: MacLocalVoiceDriver())
        attachments = MediaAttachmentsStore(isActive: { runtime.isActive }, confirmReview: { title, action, detail, current in
            OwnerManagementReview.confirm(title: title, action: action, detail: detail, isCurrent: current)
        })
        self.voice.onTranscript = { [weak self] transcript in guard let self else { return }
            if !self.talk.acceptTranscript(transcript) { self.acceptDictation(transcript) } }
        self.voice.onCaptureCompletion = { [weak self] in self?.talk.captureCompleted($0) }
        self.voice.onPlaybackCompletion = { [weak self] in self?.talk.playbackCompleted($0) }
        mcp.onRunStarted = { [weak self] run, scope in self?.observeMCPRun(run, scope: scope) }
        plugins.onRunStarted = { [weak self] run, scope in self?.observeMCPRun(run, scope: scope) }
        automation.screenDispatcher = { [weak self] work, authorize in
            guard let self else { throw RPCFailure.disconnected }
            return try await self.executeScreen(work, authorize: authorize)
        }
        maintenance.waitForSupervisionIdle = { [weak self] in
            guard let self else { throw RPCFailure.configuration }
            try await self.waitForMonitorSettlement()
        }
        channelRestoration.waitForSupervisionIdle = { [weak self] in
            guard let self else { throw RPCFailure.configuration }; try await self.waitForMonitorSettlement()
        }
        memoryRestoration.waitForSupervisionIdle = { [weak self] in
            guard let self else { throw RPCFailure.configuration }
            try await self.waitForMonitorSettlement()
        }
        memoryIntelligence.waitForSupervisionIdle = { [weak self] in
            guard let self else { throw RPCFailure.configuration }
            try await self.waitForMonitorSettlement()
        }
        memoryIntelligence.isContextCurrent = { [weak self] scope, key in
            guard let self else { return false }
            return runtime.isActive && !stopping && !starting && !recoveringCrash && !handoffPreparing
                && !access.isChangingWorkspace && selected?.scope == scope && memoryIntelligenceContextKey == key
        }
        recovery.waitForSupervisionIdle = { [weak self] in
            guard let self else { throw RPCFailure.configuration }
            try await self.waitForMonitorSettlement()
        }
        restored.waitForSupervisionIdle = { [weak self] in
            guard let self else { throw RPCFailure.configuration }
            try await self.waitForMonitorSettlement()
        }
    }

    func startDictation() {
        guard canUseVoice, let selected else { return }
        talk.stop(); dictationNotice = nil
        voice.startSelectedDictation(contextID: LocalVoiceDraftBridge.contextID(selected.scope, runtimeID: runtime.id))
    }

    func readMessage(_ message: ChatMessage) {
        guard canUseVoice, message.role == "assistant", messages.contains(where: { $0.id == message.id }), let selected else { return }
        talk.stop()
        voice.playSelected(text: message.text, contextID: LocalVoiceDraftBridge.contextID(selected.scope, runtimeID: runtime.id))
    }

    func stopVoice() { talk.stop(); talkLifecycle?.close(); talkLifecycle = nil; voice.cancel() }

    private func acceptDictation(_ transcript: LocalVoiceTranscript) {
        let mayAcceptDraft = !lifecycleBlocksInteraction && ready && connected && !handoffPreparing && selected?.archived == false && selected != nil
        guard let value = LocalVoiceDraftBridge.append(transcript, scope: selected?.scope, existing: draft, eligible: mayAcceptDraft, runtimeID: runtime.id) else {
            dictationNotice = "El dictado no se añadió: la conversación cambió o se alcanzó el límite del borrador."
            return
        }
        draft = value
        let mode: String
        switch transcript.captureMode {
        case .dictation: mode = "Dictado local"
        case .extendedDictation: mode = "Dictado prolongado local"
        case .wakePhrase: mode = transcript.wakeMatched ? "Frase de activación detectada" : "Frase de activación sin confirmar"
        }
        dictationNotice = mode + (transcript.completion == .partialAtStop
            ? " · Texto parcial añadido al borrador. Revísalo antes de enviarlo."
            : " · Texto añadido al borrador. Revísalo antes de enviarlo.")
    }

    private var voiceConversationContext: LocalVoiceConversationContext? {
        guard runtime.isActive, ready, connected, !stopping, !recoveringCrash,
              !handoffPreparing, !access.isChangingWorkspace, let session = selected,
              !session.archived else { return nil }
        return LocalVoiceConversationContext(
            contextID: LocalVoiceDraftBridge.contextID(session.scope, runtimeID: runtime.id),
            revision: mcpSelectionKey)
    }

    func startVoiceConversation() {
        guard canUseVoice, draft.isEmpty, productCoordination.messageReservation == nil,
              attachments.selectedIDs.isEmpty, let context = voiceConversationContext else { return }
        guard OwnerManagementReview.confirm(title: "Conversar por voz", action: "Iniciar hasta tres turnos",
            detail: "El micrófono se abrirá de forma visible, hasta tres turnos o cinco minutos. El reconocimiento y la lectura usan el Mac. Sólo el TEXTO final reconocido se enviará a Codex con ChatGPT. El micrófono se cierra mientras Codex responde y durante la lectura. El modo se detiene ante una aprobación, cambio de conversación o pérdida de foco. Las herramientas conservan sus permisos habituales.",
            isCurrent: { self.voiceConversationContext == context && self.canUseVoice
                && self.productCoordination.messageReservation == nil
                && self.draft.isEmpty
                && self.attachments.selectedIDs.isEmpty }) else { return }
        talkRunID = nil; talkSession = nil
        if talk.start(context: context) {
            talkLifecycle?.close()
            talkLifecycle = MacLocalVoiceConversationLifecycle(talk: talk, voice: voice)
        }
    }

    func preserveSpokenPartial() {
        guard let context = voiceConversationContext,
              let transcript = talk.takePartialForReview(context: context) else { return }
        acceptDictation(transcript)
    }

    private func submitSpokenTurn(_ text: String, context: LocalVoiceConversationContext) async throws -> LocalVoiceConversationReply {
        guard voiceConversationContext == context, submissionContextEligible, draft.isEmpty, attachments.selectedIDs.isEmpty else { throw RPCFailure.disconnected }
        // Clear the previous settled turn before latching a new request. A
        // blocked submission must never read or speak an earlier run's receipt.
        talkRunID = nil; talkSession = nil
        draft = text
        await performSend(spokenContext: context)
        guard let id = talkRunID, let session = talkSession else { throw RPCFailure.invalidResponse }
        var params = scope(session); params["run_id"] = .string(id)
        let deadline = ContinuousClock.now.advanced(by: .seconds(180))
        while ContinuousClock.now < deadline {
            try Task.checkCancellation()
            guard voiceConversationContext == context else { throw RPCFailure.disconnected }
            let receipt = try LocalVoiceRunReceipt(await rpc("runs.get", params)["run"], expectedRunID: id)
            if receipt.requiresApproval {
                talk.approvalBecamePending(); throw CancellationError()
            }
            if let reply = receipt.conversationReply {
                // The regular watcher must finish applying this same receipt
                // before another microphone turn can become a new submission.
                if let activeRunID {
                    guard activeRunID == id, runPhase != "disconnected" else { throw RPCFailure.disconnected }
                } else { return reply }
            }
            try await Task.sleep(for: .milliseconds(250))
        }
        throw RPCFailure.unavailable
    }

    private func settleSpokenRun(_ context: LocalVoiceConversationContext) async -> Bool {
        guard let id = talkRunID, let session = talkSession else { return true }
        guard LocalVoiceDraftBridge.contextID(session.scope, runtimeID: runtime.id) == context.contextID,
              let client, runtime.isActive else { return false }
        var params = scope(session); params["run_id"] = .string(id)
        do {
            // The cancellation ACK is not settlement. Poll the same durable run;
            // never cancel a later manual or Telegram run in this conversation.
            let before = try LocalVoiceRunReceipt(await client.call("runs.get", params: params)["run"], expectedRunID: id)
            if !before.isSettled {
                let cancellation = try await client.call("runs.cancel", params: params)
                guard cancellation["run_id"] == .string(id), cancellation["accepted"].bool != nil else { return false }
            }
            let deadline = ContinuousClock.now.advanced(by: .seconds(20))
            while ContinuousClock.now < deadline {
                let receipt = try LocalVoiceRunReceipt(await client.call("runs.get", params: params)["run"], expectedRunID: id)
                if receipt.isSettled {
                    if talkRunID == id { talkRunID = nil; talkSession = nil }
                    return true
                }
                try await Task.sleep(for: .milliseconds(250))
            }
        } catch { return false }
        return false
    }

    func start() async {
        guard !started, runtime.isActive else { return }
        started = true
        starting = true
        defer { starting = false }
        var startupRead = "la identidad y el estado local"
        do {
            let options: LaunchOptions
            if let suppliedOptions { options = suppliedOptions }
            else { options = try await LaunchOptions.resolveCurrentApplication(Array(CommandLine.arguments.dropFirst())) }
            guard runtime.isActive, !stopping, !Task.isCancelled else { throw CancellationError() }
            try await launchOwnedService(options)
            if !isRecoveryOnly { await automation.start() }
            if isRecoveryOnly {
                try await refreshRecoveryStatus()
                startMonitor()
                return
            }
            try await refreshStatus()
            startupRead = "los agentes y las tareas conservadas"
            try await management.refresh()
            startupRead = "las conversaciones conservadas"
            try await refreshSessions()
            if sessions.isEmpty, options.expectedRestore == nil { await createSession(temporary: false, duringStartup: true) }
            else if let first = sessions.first { await selectSession(first.id, duringStartup: true) }
            startupRead = "el catálogo de herramientas"
            try await access.refreshCatalog()
            synchronizeMemoryIntelligenceContext()
            startupRead = "las conexiones MCP"
            try await mcp.refresh()
            startMonitor()
        } catch {
            guard runtime.isActive, !stopping else { return }
            if openTarget != nil, error as? RPCFailure == .invalidResponse {
                _ = await shutdown()
                statusText = "No se pudo validar \(startupRead) del perfil restaurado"
                report(error)
                return
            }
            if recordStartupFailure(error) { startMonitor() }
            else { statusText = "Jarvis necesita configuración" }
        }
    }

    private func launchOwnedService(_ options: LaunchOptions) async throws {
        self.options = options
        configureConnections(options)
        try await service.startVerified(options)
        try await ServiceBootstrap.waitForHealth(stateDirectory: options.state) { service.isRunning }
        try service.confirmReadyProfile(options)
        try await service.confirmRestartIdentity(options)
    }

    private func configureConnections(_ options: LaunchOptions) {
        screen.resetForConnection()
        let connection = LocalRPCClient(stateDirectory: options.state, runtime: runtime)
        client = connection
        macDevices?.stop()
        macDevices = options.recoveryOnly ? nil : MacDeviceControls(
            statePath: options.state, runtime: runtime, notifications: notificationCenter)
        automation.configure(LocalRPCClient(stateDirectory: options.state, runtime: runtime),
            testOrigins: Set(options.automationTestOrigin.map { [$0] } ?? []),
            speechRenderer: options.recoveryOnly ? nil : MacLocalSpeechFileRenderer())
        conversationRefresh = ConversationRefresh(reader: ConversationReader(transport: connection))
        attachments.configure(LocalRPCClient(stateDirectory: options.state, runtime: runtime))
        automation.mediaTranscriber = { [weak self] data, name, mime, sha, locale in
            guard let self else { throw RPCFailure.disconnected }
            return try await self.fileTranscriber.transcribe(data: data, name: name, mimeType: mime, localeIdentifier: locale, expectedSHA256: sha)
        }
        access.configure(client: LocalRPCClient(stateDirectory: options.state, runtime: runtime))
        mcp.configure(client: LocalRPCClient(stateDirectory: options.state, runtime: runtime))
        plugins.configure(LocalRPCClient(stateDirectory: options.state, runtime: runtime))
        management.configure(client: LocalRPCClient(stateDirectory: options.state, runtime: runtime))
        sessionCore.configure(LocalRPCClient(stateDirectory: options.state, runtime: runtime))
        clientIdentities.configure(LocalRPCClient(stateDirectory: options.state, runtime: runtime))
        delegation.configure(LocalRPCClient(stateDirectory: options.state, runtime: runtime))
        productInteractions.configure(connection)
        productCoordination.configure(connection)
        productProjects.configure(connection)
        productNotifications.configure(namespace: { [weak self] in self?.productNotificationNamespace },
            isActive: { [weak self] in self?.runtime.isActive == true && self?.stopping == false },
            onNavigate: { [weak self] navigation in await self?.navigateProductNotification(navigation) })
        telegram.configure(client: LocalRPCClient(stateDirectory: options.state, runtime: runtime))
        maintenance.configure(client: LocalRPCClient(stateDirectory: options.state, runtime: runtime))
        restored.configure(LocalRPCClient(stateDirectory: options.state, runtime: runtime))
        channelRestoration.configure(LocalRPCClient(stateDirectory: options.state, runtime: runtime))
        memoryRestoration.configure(LocalRPCClient(stateDirectory: options.state, runtime: runtime))
        memoryIntelligence.configure(LocalRPCClient(stateDirectory: options.state, runtime: runtime))
        recovery.configure(LocalRPCClient(stateDirectory: options.state, runtime: runtime))
    }

    /// Hashes local context metadata only. Physical policy/workspace authority is revalidated by the service.
    private var memoryIntelligenceContextKey: String {
        let components = [runtime.id.uuidString, options?.state ?? "", localProfileStatus?.identity.device ?? "",
            localProfileStatus?.identity.inode ?? "", selected?.agentID ?? "", access.workspacePath ?? "",
            access.workspacePrivateDefault ? "private" : "selected", access.workspaceAvailable ? "available" : "unavailable",
            access.workspaceError ?? ""]
        return ManagementValidation.digest(components.map { "\($0.utf8.count):\($0)" }.joined())
    }
    var memoryIntelligenceSelectionKey: String { memoryIntelligenceContextKey + ":" + (selected?.id ?? "none") }
    func synchronizeMemoryIntelligenceContext() {
        memoryIntelligence.select(scope: isRecoveryOnly ? nil : selected?.scope, contextKey: memoryIntelligenceContextKey)
    }
    /// Only current-chat metadata. Run/provider polling never waits for this read.
    private func requestMemoryRecallStatus(for session: ChatSession) {
        guard !isRecoveryOnly, !stopping, !handoffPreparing, selected?.scope == session.scope else { return }
        synchronizeMemoryIntelligenceContext()
        let key = memoryIntelligenceContextKey
        let requestKey = key + ":" + session.id + ":" + (observedConversationRunID ?? "none")
        if memoryRecallRequestedContext == requestKey, memoryIntelligence.status?.scope == session.scope { return }
        memoryRecallRefresh?.cancel()
        memoryRecallRefresh = Task { [weak self] in
            guard let self else { return }
            let deadline = ContinuousClock.now.advanced(by: .seconds(10))
            while starting || recoveringCrash || memoryIntelligence.isBusy {
                guard !Task.isCancelled, !stopping, runtime.isActive, selected?.scope == session.scope,
                      memoryIntelligenceContextKey == key, ContinuousClock.now < deadline else { return }
                do { try await Task.sleep(for: .milliseconds(100)) } catch { return }
            }
            guard !Task.isCancelled, !stopping, runtime.isActive, selected?.scope == session.scope,
                  memoryIntelligenceContextKey == key else { return }
            memoryRecallRequestedContext = requestKey
            await memoryIntelligence.refresh()
            if memoryIntelligence.status?.scope != session.scope { memoryRecallRequestedContext = nil }
        }
    }

    private func startMonitor() {
        guard !stopping else { return }
        monitor?.cancel()
        monitor = Task { [weak self] in
            while !Task.isCancelled {
                do { try await Task.sleep(for: .seconds(2)) } catch { return }
                guard let self else { return }
                let supervision = ServiceSupervisionPolicy.decision(childRunning: self.service.isRunning,
                    lifecycleChanging: self.lifecycleBlocksInteraction || self.handoffPreparing || self.reservingRestart,
                    recoveryBlocked: self.crashRecoveryBlocked,
                    readersPaused: self.maintenance.monitorPaused || self.channelRestoration.monitorPaused
                        || self.memoryRestoration.monitorPaused || self.memoryIntelligence.monitorPaused || self.recovery.monitorPaused || self.restored.monitorPaused)
                if supervision == .recover { _ = await self.recoverCrashedService(); continue }
                if supervision != .read { continue }
                do {
                    try await self.refreshMonitoredState()
                } catch {
                    if Task.isCancelled || self.stopping { return }
                    if MaintenanceMonitorPolicy.isTemporaryBusy(error) { continue }
                    self.ready = false; self.connected = false
                    self.stopVoice()
                    if !self.service.isRunning, !self.crashRecoveryBlocked {
                        if await self.recoverCrashedService() { continue }
                        if self.recoveringCrash || ContinuousClock.now < self.nextCrashAttempt { continue }
                    }
                    if !self.service.isRunning, self.crashRecoveryBlocked { continue }
                    if self.awaitingStartupReadiness, self.service.isRunning,
                       let failure = error as? RPCFailure,
                       [.startupUnconfirmed, .unavailable, .disconnected].contains(failure) {
                        self.reportPendingStartup()
                    } else {
                        self.awaitingStartupReadiness = false
                        self.statusText = "Servicio desconectado"
                        self.report(error)
                    }
                    // Only read-side supervision retries. Mutations keep their identities.
                }
            }
        }
    }

    private func waitForMonitorSettlement() async throws {
        let deadline = ContinuousClock.now.advanced(by: .seconds(30))
        while monitorReadActive {
            try Task.checkCancellation()
            guard !stopping, ContinuousClock.now < deadline else { throw RPCFailure.unavailable }
            try await Task.sleep(for: .milliseconds(10))
        }
    }

    private func refreshMonitoredState() async throws {
        guard !maintenance.monitorPaused, !channelRestoration.monitorPaused, !memoryRestoration.monitorPaused, !memoryIntelligence.monitorPaused, !recovery.monitorPaused, !restored.monitorPaused, !handoffPreparing else { return }
        monitorReadActive = true
        defer { monitorReadActive = false }
        guard service.isRunning else { throw RPCFailure.disconnected }
        if awaitingStartupReadiness, let options = options {
            try await ServiceBootstrap.waitForHealth(stateDirectory: options.state, timeout: 1) { service.isRunning }
            try service.confirmReadyProfile(options)
            if !isRecoveryOnly { await automation.start() }
        guard !maintenance.monitorPaused, !channelRestoration.monitorPaused, !memoryRestoration.monitorPaused, !memoryIntelligence.monitorPaused, !recovery.monitorPaused, !restored.monitorPaused, !handoffPreparing else { return }
        }
        if isRecoveryOnly {
            try await refreshRecoveryStatus()
            finishStartupRecovery()
            return
        }
        if coldRecovery {
            try await refreshColdRecoveryState()
            return
        }
        try await refreshStatus()
        guard !maintenance.monitorPaused, !channelRestoration.monitorPaused, !memoryRestoration.monitorPaused, !memoryIntelligence.monitorPaused, !recovery.monitorPaused, !restored.monitorPaused, !handoffPreparing else { return }
        try await refreshSessionAccess()
        guard !maintenance.monitorPaused, !channelRestoration.monitorPaused, !memoryRestoration.monitorPaused, !memoryIntelligence.monitorPaused, !recovery.monitorPaused, !restored.monitorPaused, !handoffPreparing else { return }
        try await mcp.refresh()
        guard !maintenance.monitorPaused, !channelRestoration.monitorPaused, !memoryRestoration.monitorPaused, !memoryIntelligence.monitorPaused, !recovery.monitorPaused, !restored.monitorPaused, !handoffPreparing else { return }
        try await management.refresh()
        guard !maintenance.monitorPaused, !channelRestoration.monitorPaused, !memoryRestoration.monitorPaused, !memoryIntelligence.monitorPaused, !recovery.monitorPaused, !restored.monitorPaused, !handoffPreparing else { return }
        try await refreshSelectedConversation()
        await refreshProductState()
        guard !maintenance.monitorPaused, !channelRestoration.monitorPaused, !memoryRestoration.monitorPaused, !memoryIntelligence.monitorPaused, !recovery.monitorPaused, !restored.monitorPaused, !handoffPreparing else { return }
        if activeRunID == nil { try await access.refreshApprovals(runID: nil) }
        guard !maintenance.monitorPaused, !channelRestoration.monitorPaused, !memoryRestoration.monitorPaused, !memoryIntelligence.monitorPaused, !recovery.monitorPaused, !restored.monitorPaused, !handoffPreparing else { return }
        if runPhase == "disconnected", activeRunID != nil { resumeStatus() }
        await processPendingProductNavigation()
        // Recovery performs only reads. It never selects/creates a
        // conversation, relaunches a child, or resends an operation.
        finishStartupRecovery()
    }

    private func rpc(_ method: String, _ params: [String: RPCValue] = [:]) async throws -> RPCValue {
        guard !stopping, !handoffPreparing || method == "service.local_status" else { throw CancellationError() }
        return try await callOwnedService(method, params)
    }

    private func callOwnedService(_ method: String, _ params: [String: RPCValue]) async throws -> RPCValue {
        try runtime.check()
        ownedCalls += 1
        defer { ownedCalls -= 1 }
        let result: RPCValue
        if let request {
            result = try await request(method, params)
        } else {
            guard let client else { throw RPCFailure.configuration }
            result = try await client.call(method, params: params)
        }
        try runtime.check()
        return result
    }

    /// Restart only the exact owned child whose exit is kernel-confirmed and
    /// whose inherited profile lease is free. This never retries an RPC effect.
    private func recoverCrashedService() async -> Bool {
        guard !recoveringCrash, !crashRecoveryBlocked, !starting, !stopping, !handoffPreparing,
              runtime.isActive, let options, !service.isRunning, ContinuousClock.now >= nextCrashAttempt else { return false }
        recoveringCrash = true
        defer { recoveringCrash = false }
        ready = false; connected = false
        stopVoice(); dictationNotice = nil
        nextCrashAttempt = ContinuousClock.now.advanced(by: .seconds(3))
        do {
            access.setContext(nil); management.setContext(nil)
            let previous = try service.prepareCrashRecovery(options)
            nativeCleanupPending = true
            guard await automation.stop(handshake: false) else { throw ServiceProcessFailure.cleanupUnconfirmed }
            nativeCleanupPending = false
            polling?.cancel(); memoryRecallRefresh?.cancel(); conversationRefresh?.setScope(nil)
            closeProductSurface(retainingRuns: true)
            await client?.close(); await access.close(); await mcp.close(); await plugins.close(); await management.close()
            await sessionCore.close(); await clientIdentities.close(); await delegation.close(); await telegram.close()
            await maintenance.close(); await restored.close(); await channelRestoration.close()
            await memoryRestoration.close(); await memoryIntelligence.close(); await recovery.close()
            guard !stopping, runtime.isActive else { return false }
            configureConnections(options)
            try await service.startVerified(options)
            try await ServiceBootstrap.waitForHealth(stateDirectory: options.state) { service.isRunning }
            try service.confirmReadyProfile(options)
            if !isRecoveryOnly { await automation.start() }
            coldRecovery = true; ready = true; connected = false
            if pendingQueue != nil { runInputNotice = "El envío previo quedó en el registro local. No se reenviará tras recuperar el servicio." }
            pendingQueue = nil
            drafts.clearTemporary(); sessions.removeAll(where: \.temporary)
            if activeSession?.temporary == true {
                lostTemporaryRun = true; runPhase = "disconnected"
            } else {
                activeRunID = nil; activeSession = nil; pendingSubmission = nil; runPhase = "interrupted"
            }
            access.setContext(selected?.scope); management.setContext(selected?.scope)
            sessionCore.setScope(selected?.scope); delegation.setScope(selected?.scope)
            synchronizeMemoryIntelligenceContext()
            conversationRefresh?.setScope(selected?.scope)
            if isRecoveryOnly { try await refreshRecoveryStatus() }
            else { try await refreshColdRecoveryState() }
            errorMessage = previous.warning ?? "El servicio se recuperó. Los resultados anteriores se conservan sin repetir operaciones."
            return true
        } catch {
            ready = false; connected = false
            if let failure = error as? ServiceProcessFailure, failure == .recoveryResourcesBusy {
                statusText = failure.localizedDescription
            } else {
                crashRecoveryBlocked = true; statusText = "Recuperación automática detenida"; report(error)
            }
            return false
        }
    }

    private func refreshColdRecoveryState() async throws {
        localProfileStatus = try await readLocalStatus()
        try await refreshSessions()
        try await management.refresh(); try await access.refreshCatalog(); synchronizeMemoryIntelligenceContext(); try await mcp.refresh()
        try await refreshSelectedConversation()
        ready = true; connected = false
        statusText = "Servicio recuperado · chat en pausa · revisa la conexión en General"
    }

    func readLocalStatus() async throws -> LocalProfileStatus {
        let value = try await LocalProfileStatus(rpc("service.local_status"))
        if let target = openTarget, !value.matches(target) { throw RPCFailure.invalidResponse }
        return value
    }

    private func refreshRecoveryStatus() async throws {
        guard let client else { throw RPCFailure.configuration }
        localProfileStatus = try await RecoveryBootstrap.inspect { try await client.call($0, params: $1) }
        try runtime.check()
        guard !stopping else { throw CancellationError() }
        ready = true; connected = false
        statusText = "Recuperación local · cuentas y conversaciones sin cargar"
    }

    private func refreshStatus() async throws {
        let revision = providerAccountRevision
        let local = try await readLocalStatus()
        localProfileStatus = local
        // The host returns local capabilities without touching an SDK while
        // provider choice is absent; integration tests require zero calls.
        let result = try await rpc("service.status")
        guard !stopping else { throw CancellationError() }
        guard revision == providerAccountRevision else { return }
        guard let serverReady = result["ready"].bool,
              let accountConnected = result["provider"]["connected"].bool else {
            throw RPCFailure.invalidResponse
        }
        guard local.providerQueryAllowed || !accountConnected else { throw RPCFailure.invalidResponse }
        ready = serverReady
        connected = local.providerQueryAllowed && accountConnected
        if !serverReady || !accountConnected { stopVoice() }
        talk.validateContext()
        capabilities = result["capabilities"]
        access.refreshCapabilities(capabilities)
        statusText = !local.providerQueryAllowed ? "Perfil local abierto · elige conectar tu cuenta de ChatGPT" : accountConnected ? "Codex con ChatGPT conectado" : RunPresentation.providerDiagnostic(result["provider"]["error_code"].string) ?? "Inicia sesión con ChatGPT"
    }

    // Membership can disappear while this client still shows a run or a card.
    // A scoped read can then fail every time, so reconcile visibility first.
    func refreshSessionAccess() async throws {
        if !busy { try await refreshSessions() }
        guard !maintenance.monitorPaused, !channelRestoration.monitorPaused, !memoryRestoration.monitorPaused,
              !memoryIntelligence.monitorPaused, !recovery.monitorPaused, !restored.monitorPaused,
              !handoffPreparing else { return }
        try await access.refreshCatalog()
        synchronizeMemoryIntelligenceContext()
    }

    func refreshSessions() async throws {
        // A read spans multiple IPC calls. A newer read, selection or write
        // supersedes every page already collected by this one.
        let readID = UUID()
        catalogReadID = readID
        var catalog: [ChatSession] = []
        var ids = Set<String>()
        var offset = 0
        var complete = false
        for _ in 0..<50 {
            let result = try await rpc("sessions.list", ["offset": .number(Double(offset)),
                                                         "include_archived": .bool(true)])
            guard catalogReadID == readID else { return }
            try Task.checkCancellation()
            guard let list = result["sessions"].array, let more = result["has_more"].bool else {
                throw RPCFailure.invalidResponse
            }
            for row in list {
                guard let session = ChatSession(row), row["archived"].bool != nil,
                      ids.insert(session.id).inserted else { throw RPCFailure.invalidResponse }
                catalog.append(session)
            }
            if !more { complete = true; break }
            guard let next = result["next_offset"].integer, next > offset else { throw RPCFailure.invalidResponse }
            offset = next
        }
        guard complete else { throw RPCFailure.oversized }
        // Without a temporary filter the service lists both storage modes.
        // Never resurrect a missing or no-longer-readable temporary chat.
        let visible = Set(catalog.map(\.scope))
        let missing = Set(sessions.map(\.scope)).subtracting(visible)
        let lostSelection = selected.map { missing.contains($0.scope) } ?? false
        for scope in missing { retireSession(scope) }
        sessions = catalog
        if lostSelection {
            errorMessage = "Esta conversación ya no está disponible para este cliente. Se cerró su vista local."
        }
        synchronizeMemoryIntelligenceContext()
        if let scope = attachments.scope, missing.contains(scope) { await attachments.setScope(nil) }
        if let context = mcp.context, missing.contains(context) { await mcp.setContext(nil) }
    }

    func createSession(temporary: Bool) async {
        await createSession(temporary: temporary, duringStartup: false)
    }

    private func createSession(temporary: Bool, duringStartup: Bool, workspaceID: String? = nil) async {
        guard duringStartup ? canInitializeSession : canNavigateSession else { return }
        catalogReadID = UUID()
        stopVoice(); dictationNotice = nil
        guard management.agents.contains(where: { $0.id == newAgentID }) else {
            errorMessage = "Selecciona un agente disponible para la conversación nueva."; return
        }
        conversationRefresh?.setScope(nil)
        parkSelectedRun()
        busy = true
        defer { busy = false; restoreTrackedSelection(); synchronizeProductContext(); conversationRefresh?.setScope(selected?.scope) }
        do {
            var parameters: [String: RPCValue] = ["title": .string(temporary ? "Chat temporal" : "Nueva conversación"),
                                                "temporary": .bool(temporary), "agent_id": .string(newAgentID)]
            if let workspaceID { parameters["workspace_id"] = .string(workspaceID) }
            let result = try await rpc("sessions.create", parameters)
            guard let session = ChatSession(result["session"]) else { throw RPCFailure.invalidResponse }
            await mcp.setContext(session.scope)
            guard mcp.context == session.scope, !mcp.appCleanupUnconfirmed else { throw RPCFailure.unavailable }
            sessions.insert(session, at: 0)
            selectedID = session.id
            access.setContext(session.scope)
            management.setContext(session.scope)
            sessionCore.setScope(session.scope)
            delegation.setScope(session.scope)
            synchronizeMemoryIntelligenceContext()
            messages = []; activities = []; draft = ""; streamingText = ""; errorMessage = nil
            receipts = []
            observedConversationRunID = nil
            synchronizeProductContext()
            try await access.refreshCatalog()
        } catch { report(error) }
    }

    func selectSession(_ id: String) async {
        await selectSession(id, duringStartup: false)
    }

    private func selectSession(_ id: String, duringStartup: Bool) async {
        guard duringStartup ? canInitializeSession : canNavigateSession,
              let session = sessions.first(where: { $0.id == id }) else { return }
        beginSessionSelection()
        defer { finishSessionSelection() }
        do {
            let transcript = try decodeMessages(try await fetchMessages(session), scope: session.scope)
            await mcp.setContext(session.scope)
            guard mcp.context == session.scope, !mcp.appCleanupUnconfirmed else { throw RPCFailure.unavailable }
            publishSessionSelection(session, transcript: transcript)
            try await refreshSessionSelection(session)
        } catch { report(error) }
    }

    private func beginSessionSelection() {
        catalogReadID = UUID()
        conversationRefresh?.setScope(nil)
        stopVoice(); dictationNotice = nil
        parkSelectedRun()
        busy = true
    }

    private func finishSessionSelection() {
        busy = false; restoreTrackedSelection(); synchronizeProductContext()
        conversationRefresh?.setScope(selected?.scope)
    }

    private func publishSessionSelection(_ session: ChatSession, transcript: [ChatMessage]) {
        // Publish the selected chat and its visible state in the same actor turn.
        selectedID = session.id
        messages = transcript
        activities = []; streamingText = ""; errorMessage = nil
        receipts = []
        access.setContext(session.scope)
        management.setContext(session.scope)
        sessionCore.setScope(session.scope)
        delegation.setScope(session.scope)
        synchronizeProductContext()
        synchronizeMemoryIntelligenceContext()
    }

    private func refreshSessionSelection(_ session: ChatSession) async throws {
        await attachments.setScope(session.scope)
        try await access.refreshCatalog()
        synchronizeMemoryIntelligenceContext()
        try await access.refreshApprovals(runID: nil)
        try await recoverLatestRun(session)
        await delegation.reloadCatalogue()
        if let goal = delegation.goal, goal.scope == session.scope, goal.background, !goal.settled {
            delegation.resumePolling()
        }
    }

    private var screenAvailable: Bool {
        runtime.isActive && !lifecycleBlocksInteraction && !isRecoveryOnly && ready && !busy && !handoffPreparing
    }

    func portalClient() -> PortalClient {
        let context = mcpSelectionKey
        return PortalClient(request: { [weak self] method, params in
            guard let self else { throw CancellationError() }
            return try await self.portalRequest(method, params: params, context: context)
        })
    }

    private func portalRequest(_ method: String, params: [String: RPCValue], context: String) async throws -> RPCValue {
        try Task.checkCancellation()
        guard context == mcpSelectionKey, ready, !isRecoveryOnly, !handoffPreparing,
              let selected, !selected.archived, params["session_id"]?.string == selected.id,
              params["temporary"]?.bool == selected.temporary else { throw CancellationError() }
        let result = try await rpc(method, params)
        guard context == mcpSelectionKey, self.selected?.archived == false else { throw CancellationError() }
        return result
    }

    private func executeScreen(_ work: NativeAutomationWork,
                               authorize: @escaping @MainActor () async throws -> Void) async throws -> RPCValue {
        do {
            guard screenAvailable else { throw ScreenIssue.layoutBusy }
            guard screen.isCurrentWindow else { throw ScreenIssue.windowUnavailable }
            var arguments = work.arguments
            guard arguments.removeValue(forKey: "operation_id")?.string == work.id,
                  let sourceID = arguments.removeValue(forKey: "source_session_id")?.string,
                  ManagementValidation.identifier(sourceID),
                  let temporary = arguments.removeValue(forKey: "source_temporary")?.bool,
                  let request = try? ScreenLayoutRequest(.object(arguments)) else {
                throw ScreenIssue.invalidOperation
            }
            let source = SessionScope(sessionID: sourceID, temporary: temporary)
            let context = mcpSelectionKey
            guard selected?.scope == source, selected?.archived == false else { throw ScreenIssue.contextChanged }
            let result = try await screen.execute(request, source: source, authorize: {
                try await authorize()
                guard self.screenAvailable, self.screen.isCurrentWindow,
                      self.selected?.scope == source, self.selected?.archived == false,
                      self.mcpSelectionKey == context else { throw ScreenIssue.contextChanged }
                if request.displacesMCP && self.mcp.appSurfaceVisible &&
                    (self.mcp.app != nil || self.mcp.appRequestPending || self.mcp.appCleanupUnconfirmed) {
                    throw ScreenIssue.layoutBusy
                }
                if let target = request.target { _ = try self.screenSession(target) }
            }, read: { try await self.readScreenReference($0) }, listPortals: { scope in
                do { return try await self.portalClient().list(scope: scope) }
                catch is CancellationError {
                    try Task.checkCancellation()
                    throw ScreenIssue.contextChanged
                }
                catch { throw ScreenIssue.targetUnavailable }
            }, navigate: { target, check in
                try await self.navigateScreenPrimary(target, beforePublish: check)
            })
            // A primary navigation can suspend after publishing the new selection.
            // Never acknowledge its effect as verified from a different key window.
            guard screen.isCurrentWindow else { throw RPCFailure.invalidResponse }
            return result
        } catch let issue as ScreenIssue {
            return issue.receipt
        }
    }

    private func screenSession(_ scope: SessionScope) throws -> ChatSession {
        guard let session = sessions.first(where: { $0.scope == scope && !$0.archived }) else {
            throw ScreenIssue.targetUnavailable
        }
        return session
    }

    private func readScreenReference(_ target: SessionScope) async throws -> ScreenReference {
        let session = try screenSession(target)
        do {
            let response = try await rpc("sessions.messages", target.params)
            guard let rows = response["messages"].array, rows.count <= 50,
                  let truncated = response["has_more"].bool else { throw RPCFailure.invalidResponse }
            let messages = try decodeMessages(rows, scope: target)
            guard Set(messages.map(\.id)).count == messages.count else { throw RPCFailure.invalidResponse }
            return ScreenReference(scope: target, title: session.title, messages: messages, truncated: truncated)
        } catch is CancellationError { throw CancellationError() }
        catch { throw ScreenIssue.targetUnavailable }
    }

    func navigateScreenPrimary(_ target: SessionScope,
                               beforePublish: @MainActor () async throws -> Void) async throws {
        if !access.decidingIDs.isEmpty {
            // A signed worker claim can arrive while the decision UI is still
            // reconciling the accepted response. Let that exact wait settle.
            let deadline = ContinuousClock.now.advanced(by: .seconds(1))
            while !access.decidingIDs.isEmpty && ContinuousClock.now < deadline {
                try await Task.sleep(for: .milliseconds(25))
            }
            try await beforePublish()
        }
        guard canNavigateSession else { throw ScreenIssue.layoutBusy }
        let session = try screenSession(target)
        let transcript: [ChatMessage]
        do { transcript = try decodeMessages(try await fetchMessages(session), scope: target) }
        catch is CancellationError { throw CancellationError() }
        catch { throw ScreenIssue.targetUnavailable }
        try await beforePublish()
        guard canNavigateSession, mcp.setIdleContext(target) else { throw ScreenIssue.layoutBusy }
        // There is no suspension between the signed recheck and publishing the
        // new selection. Existing MCP apps require the ordinary user switch.
        beginSessionSelection()
        defer { finishSessionSelection() }
        publishSessionSelection(session, transcript: transcript)
        do { try await refreshSessionSelection(session) } catch { report(error) }
    }

    func splitScreen(_ split: ScreenSplit) async {
        guard let source = selected?.scope, let pane = screen.nextPane else { return }
        await updateScreenReference(source, split: split, pane: pane)
    }

    func navigateScreenReference(_ scope: SessionScope, pane: ScreenPane) async {
        guard let split = screen.references[pane]?.split else { return }
        await updateScreenReference(scope, split: split, pane: pane)
    }

    private func updateScreenReference(_ scope: SessionScope, split: ScreenSplit, pane: ScreenPane) async {
        guard screenAvailable, let view = screen.viewID else { return }
        let revision = screen.revision, context = mcpSelectionKey
        do {
            let reference = try await readScreenReference(scope)
            guard screenAvailable, screen.viewID == view, screen.revision == revision,
                  mcpSelectionKey == context, !Task.isCancelled else { return }
            _ = try screenSession(scope)
            screen.showReference(reference, split: split, pane: pane)
        } catch {
            guard screen.viewID == view, screen.revision == revision, !Task.isCancelled else { return }
            errorMessage = "No se pudo consultar el chat para el panel de referencia."
        }
    }

    private func scope(_ session: ChatSession) -> [String: RPCValue] {
        ["session_id": .string(session.id), "temporary": .bool(session.temporary)]
    }

    private func parkSelectedRun() {
        retainProductRequestCustody()
        if let session = activeSession ?? selected, let id = activeRunID {
            runTracker.record(scope: session.scope, runID: id,
                              phase: runPhase.isEmpty ? "disconnected" : runPhase, acceptanceConfirmed: false)
            if let pendingSubmission { parkedSubmissions[session.scope] = pendingSubmission }
        }
        runWatchID = UUID(); polling?.cancel(); runTracker.select(nil)
        activeRunID = nil; activeSession = nil; pendingSubmission = nil
        runPhase = ""; streamingText = ""; observedConversationRunID = nil
    }

    func retainProductRequestCustody() {
        for (scope, id) in productCoordination.unsettledRequests {
            runTracker.retainUnconfirmed(scope: scope, requestID: id)
        }
        for (scope, id) in productProjects.unsettledRequests {
            runTracker.retainUnconfirmed(scope: scope, requestID: id)
        }
    }

    private func restoreTrackedSelection() {
        guard let session = selected else { runTracker.select(nil); return }
        runTracker.select(session.scope)
        guard let observed = runTracker.observations[session.scope] else { return }
        observedConversationRunID = observed.runID
        guard observed.isActive else { runPhase = observed.phase; return }
        if activeRunID == observed.runID, activeSession?.scope == session.scope { return }
        activeRunID = observed.runID; activeSession = session; runPhase = observed.phase
        streamingText = observed.streamingText; pendingSubmission = parkedSubmissions[session.scope]
        watchRun(observed.runID, session: session)
    }

    private func synchronizeProductContext() {
        let scope = isRecoveryOnly ? nil : selected?.scope
        let run = activeRunID ?? observedConversationRunID
        productInteractions.setScope(scope, runID: run)
        productCoordination.setScope(scope, runID: run)
        productProjects.setScope(scope, runID: run)
    }

    func observeProductRun(_ id: String) {
        guard let selected, ManagementValidation.identifier(id), !stopping,
              activeRunID == nil || activeRunID == id else { return }
        activeRunID = id; activeSession = selected; observedConversationRunID = id
        runTracker.record(scope: selected.scope, runID: id, phase: "queued")
        runPhase = "queued"; watchRun(id, session: selected); synchronizeProductContext()
    }

    func createProductSession(workspaceID: String) async {
        guard canNavigateSession, let workspace = productCoordination.workspaces.first(where: { $0.id == workspaceID }) else { return }
        let previous = selected?.scope
        await createSession(temporary: workspace.temporary, duringStartup: false, workspaceID: workspaceID)
        guard let selected, selected.scope != previous else { return }
        await productCoordination.refresh()
        await refreshProductWorkspace()
    }

    func refreshProductWorkspace() async {
        guard selected?.scope == productCoordination.scope, !stopping else { return }
        cacheProductSidebar()
        do { try await access.refreshCatalog(); synchronizeMemoryIntelligenceContext() }
        catch { report(error) }
    }

    func appendProductDraft(_ text: String) {
        guard selected != nil, text.utf8.count <= 2048 else { return }
        draft = draft.isEmpty ? text : draft + "\n" + text
    }

    func navigateProductNotification(_ navigation: ProductNotificationNavigation) async {
        guard runtime.isActive, !stopping, let namespace = productNotificationNamespace else { return }
        productNavigationVersion += 1
        pendingProductNavigation = PendingProductNavigation(navigation: navigation,
            runtimeID: runtime.id, namespace: namespace, version: productNavigationVersion)
        await processPendingProductNavigation()
    }

    private var productNotificationNamespace: String? {
        guard let options, let status = localProfileStatus else { return nil }
        return ManagementValidation.digest(["jarvis-notifications/1", options.state,
            status.identity.device, status.identity.inode].joined(separator: "\0"))
    }

    private func processPendingProductNavigation() async {
        guard let pending = pendingProductNavigation, !productNavigationReading else { return }
        guard runtime.isActive, !stopping, pending.runtimeID == runtime.id,
              productNotificationNamespace == pending.namespace else { pendingProductNavigation = nil; return }
        guard canNavigateSession else { return }
        productNavigationReading = true
        defer { productNavigationReading = false }
        do {
            try await refreshSessions()
            guard pendingProductNavigation?.version == pending.version, runtime.isActive,
                  pending.runtimeID == runtime.id, productNotificationNamespace == pending.namespace else { return }
            guard sessions.contains(where: { $0.scope == pending.navigation.scope }) else {
                pendingProductNavigation = nil; return
            }
            guard canNavigateSession else { return }
            await selectSession(pending.navigation.scope.sessionID)
            guard pendingProductNavigation?.version == pending.version else { return }
            pendingProductNavigation = nil
            guard selected?.scope == pending.navigation.scope, runtime.isActive,
                  pending.runtimeID == runtime.id, productNotificationNamespace == pending.namespace else { return }
            productInteractions.setScope(pending.navigation.scope,
                runID: pending.navigation.runID == "host" ? nil : pending.navigation.runID)
            await productInteractions.refresh()
        } catch { report(error) }
    }

    private func observeMCPRun(_ id: String, scope: SessionScope) {
        guard runtime.isActive, !stopping, let session = selected, session.scope == scope,
              mcp.context == scope, ManagementValidation.identifier(id), activeRunID == nil || activeRunID == id else { return }
        activeRunID = id; activeSession = session; observedConversationRunID = id
        runPhase = "queued"; activities = []; streamingText = ""
        watchRun(id, session: session)
    }

    private func decodeMessages(_ rows: [RPCValue], scope: SessionScope) throws -> [ChatMessage] {
        try rows.map { row in
            let message = try ConversationMessage(row, scope: scope)
            return chatMessage(message, scope: scope)
        }
    }

    private func chatMessage(_ message: ConversationMessage, scope: SessionScope) -> ChatMessage {
        ChatMessage(id: "\(scope.temporary):\(scope.sessionID):\(message.id)", role: message.role,
                    text: SessionContextPresentation.systemRecord(message.text, role: message.role) ?? message.text,
                    sequence: message.sequence)
    }

    private func refreshMessages(_ session: ChatSession) async throws {
        let rows = try await fetchMessages(session)
        if selected?.scope == session.scope {
            let decoded = try decodeMessages(rows, scope: session.scope)
            if messages != decoded { messages = decoded }
        }
    }

    private func refreshSelectedConversation() async throws {
        guard !busy, !starting, activeRunID == nil, let session = selected,
              let snapshot = try await conversationRefresh?.refresh() else { return }
        guard !stopping, !Task.isCancelled, !busy, activeRunID == nil, selected?.scope == snapshot.scope else { return }
        let decoded = snapshot.messages.map { chatMessage($0, scope: snapshot.scope) }
        if messages != decoded { messages = decoded }
        guard let run = snapshot.latestRun else { return }
        let newRun = observedConversationRunID != run.id
        observedConversationRunID = run.id
        applyRunReceipts(run, scope: session.scope)
        if run.active {
            // An external channel owns the turn; this window only follows its
            // existing run and approval cards. Draft and voice stay untouched.
            activeRunID = run.id; activeSession = session; runPhase = run.status
            activities = []; streamingText = ""
            watchRun(run.id, session: session)
        } else if newRun {
            runPhase = run.status
            if let error = run.errorCode, !error.isEmpty { errorMessage = RunPresentation.errorMessage(error) }
            else if run.outcome == "unknown" { errorMessage = "El resultado de una ejecución anterior quedó sin confirmar. No se repetirá automáticamente." }
        }
        if !run.active { requestMemoryRecallStatus(for: session) }
    }

    private func fetchMessages(_ session: ChatSession) async throws -> [RPCValue] {
        var rows: [RPCValue] = []
        var after = 0
        for _ in 0..<50 {
            var params = scope(session)
            params["after"] = .number(Double(after))
            let result = try await rpc("sessions.messages", params)
            guard let page = result["messages"].array else { throw RPCFailure.invalidResponse }
            rows += page
            if result["has_more"].bool != true { return rows }
            guard let next = result["next_after"].integer, next > after else {
                throw RPCFailure.invalidResponse
            }
            after = next
        }
        throw RPCFailure.oversized
    }

    func send() async {
        guard canSend else { return }
        await performSend()
    }

    private func performSend(spokenContext: LocalVoiceConversationContext? = nil) async {
        guard submissionEligible, let session = selected else { return }
        let reservation = productCoordination.messageReservation
        var params = scope(session)
        if reservation != nil {
            guard spokenContext == nil,
                  let values = productCoordination.messageReservationParameters(for: session.scope) else {
                errorMessage = "Revisa o quita la reserva del mensaje en Conversaciones y colaboración antes de enviar."
                return
            }
            params.merge(values) { _, next in next }
        }
        voice.cancel(); dictationNotice = nil
        busy = true
        defer { busy = false }
        let submittedText = draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "Revisa estos adjuntos." : draft
        params["message"] = .string(submittedText)
        let attachmentIDs = attachments.selectedIDs
        if !attachmentIDs.isEmpty { params["attachment_ids"] = .array(attachmentIDs.map(RPCValue.string)) }
        let requestID = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        params["request_id"] = .string(requestID)
        let submission = PendingSubmission(id: requestID, session: session, text: submittedText, attachmentIDs: attachmentIDs)
        pendingSubmission = submission
        if spokenContext != nil { talkRunID = requestID; talkSession = session }
        activeSession = session
        errorMessage = nil
        streamingText = ""
        do {
            let result = try await rpc("runs.start", params)
            let start = try RunInputReply(started: result, requestID: requestID)
            let runID = start.runID
            if let reservation { productCoordination.removeMessageReservation(reservation) }
            activeRunID = runID
            if spokenContext != nil { talkRunID = runID }
            attachments.didSubmit(attachmentIDs, scope: session.scope)
            observedConversationRunID = runID
            runPhase = start.status
            if draft == submission.text || draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { draft = "" }
            activities = []
            receipts = []
            // A confirmed run identity starts polling even if refreshing history fails.
            watchRun(runID, session: session)
            do { try await refreshMessages(session) }
            catch { report(error) } // A read error does not reject the accepted start.
        } catch {
            report(error)
            if RunPresentation.startWasRejected(error) {
                pendingSubmission = nil; activeSession = nil
                if spokenContext != nil, talkRunID == requestID { talkRunID = nil; talkSession = nil }
                return
            }
            // A missing acknowledgement is not proof that the server did not start.
            if let reservation { productCoordination.removeMessageReservation(reservation) }
            activeRunID = requestID
            runPhase = "disconnected"
        }
    }

    private func watchRun(_ runID: String, session: ChatSession) {
        guard selected?.scope == session.scope else { return }
        polling?.cancel()
        let watchID = UUID(); runWatchID = watchID
        runTracker.select(session.scope)
        runTracker.record(scope: session.scope, runID: runID,
                          phase: runPhase.isEmpty ? "queued" : runPhase, acceptanceConfirmed: false)
        synchronizeProductContext()
        polling = Task { [weak self] in
            guard let self else { return }
            var after = self.runTracker.observations[session.scope]?.lastSequence ?? 0
            while !Task.isCancelled {
                do {
                    let receipt = try await RunEventReader.poll(
                        scope: session.scope, runID: runID, after: after,
                        request: { try await self.rpc($0, $1) },
                        isCurrent: { self.runViewIsCurrent(watchID, runID: runID, scope: session.scope) }
                    ) { event in
                        try self.runTracker.append(scope: session.scope, runID: runID,
                                                   sequence: event.sequence, delta: event.delta)
                        self.activities.append(RunActivity(id: event.sequence, kind: event.kind))
                        if self.activities.count > 500 { self.activities.removeFirst() }
                        self.streamingText = self.runTracker.observations[session.scope]?.streamingText ?? ""
                        after = event.sequence
                        let goalParentRunID: String? = switch event.kind {
                        case "coordination.created": runID
                        case "coordination.background_started": event.payload["parent_run_id"].string
                        default: nil
                        }
                        if let goalParentRunID, let goalID = event.payload["goal_id"].string {
                            await self.delegation.observe(scope: session.scope, parentRunID: goalParentRunID, goalID: goalID)
                        }
                    }
                    guard self.runViewIsCurrent(watchID, runID: runID, scope: session.scope) else { return }
                    try await self.access.refreshApprovals(runID: runID)
                    guard self.runViewIsCurrent(watchID, runID: runID, scope: session.scope) else { return }
                    self.runPhase = receipt.status
                    self.runTracker.record(scope: session.scope, runID: runID, phase: receipt.status)
                    self.productCoordination.observeRunReceipt(receipt, scope: session.scope)
                    self.productProjects.observeRunReceipt(receipt, scope: session.scope)
                    if receipt.status == "waiting_approval" || !self.access.approvals.isEmpty { self.talk.approvalBecamePending() }
                    self.applyRunReceipts(receipt, scope: session.scope)
                    if !receipt.active {
                        if receipt.receipts.contains(where: { $0.toolName == ProfileThemeReview.toolName }) {
                            await self.access.refreshProfileTheme(force: true)
                            guard self.runViewIsCurrent(watchID, runID: runID, scope: session.scope) else { return }
                        }
                        try await self.refreshMessages(session)
                        guard self.runViewIsCurrent(watchID, runID: runID, scope: session.scope) else { return }
                        if self.attachments.scope == session.scope,
                           receipt.receipts.contains(where: {
                               ($0.toolName == PDFDownloadReview.toolName && $0.succeeded)
                                   || ($0.toolName == LocalSpeechReview.toolName && ($0.succeeded || $0.unknown))
                           }) {
                            await self.attachments.refresh()
                            guard self.runViewIsCurrent(watchID, runID: runID, scope: session.scope) else { return }
                        }
                        if let error = receipt.errorCode, !error.isEmpty { self.errorMessage = RunPresentation.errorMessage(error) }
                        self.streamingText = ""; self.activeRunID = nil; self.pendingSubmission = nil; self.activeSession = nil
                        self.parkedSubmissions.removeValue(forKey: session.scope)
                        self.synchronizeProductContext()
                        try await self.recoverLatestRun(session)
                        if receipt.errorCode == "codex_login_required" { try? await self.refreshStatus() }
                        return
                    }
                    try await Task.sleep(for: .milliseconds(350))
                } catch is CancellationError { return }
                catch {
                    guard self.runViewIsCurrent(watchID, runID: runID, scope: session.scope) else { return }
                    self.report(error); self.runPhase = "disconnected"
                    self.runTracker.record(scope: session.scope, runID: runID, phase: "disconnected", acceptanceConfirmed: false)
                    return
                }
            }
        }
    }

    private func runViewIsCurrent(_ watchID: UUID, runID: String, scope: SessionScope) -> Bool {
        !Task.isCancelled && !stopping && runtime.isActive && runWatchID == watchID
            && selected?.scope == scope && activeRunID == runID
    }

    private func refreshProductState() async {
        guard !isRecoveryOnly, ready, !stopping, !handoffPreparing else { return }
        retainProductRequestCustody()
        synchronizeProductContext()
        await productNotifications.reconcileOwnNotifications()
        await productCoordination.refresh()
        cacheProductSidebar()
        await productInteractions.refresh()
        if let scope = selected?.scope { registerNotificationReader(scope, runID: activeRunID ?? observedConversationRunID ?? "host") }
        for observation in runTracker.active where observation.scope != selected?.scope {
            guard sessions.contains(where: { $0.scope == observation.scope }) else { continue }
            guard let receipt = await runTracker.refresh(scope: observation.scope, runID: observation.runID,
                request: { [weak self] method, params in
                    guard let self else { throw RPCFailure.disconnected }
                    return try await self.rpc(method, params)
                }) else { continue }
            guard !stopping, observation.scope != selected?.scope,
                  sessions.contains(where: { $0.scope == observation.scope }),
                  runTracker.observations[observation.scope]?.runID == observation.runID else { continue }
            productCoordination.observeRunReceipt(receipt, scope: observation.scope)
            productProjects.observeRunReceipt(receipt, scope: observation.scope)
            if !receipt.active { parkedSubmissions.removeValue(forKey: observation.scope) }
            registerNotificationReader(observation.scope, runID: observation.runID)
        }
        for key in Array(notificationStores.keys) {
            guard let store = notificationStores[key] else { continue }
            await store.refresh(); await productNotifications.process(store)
            if let snapshot = store.snapshot, !snapshot.notificationPreferences.enabled
                || snapshot.notificationPreferences.silenced
                || !store.notifications.contains(where: { $0.isCurrent && ["queued", "dispatching", "delivered", "unknown"].contains($0.status) }) {
                store.close(); notificationStores.removeValue(forKey: key)
            }
        }
    }

    private func cacheProductSidebar() {
        guard let scope = selected?.scope, productCoordination.scope == scope else { return }
        let snapshot = productCoordination.snapshot
        guard snapshot != nil || productCoordination.errorMessage != nil else { return }
        // A snapshot replaces one storage mode, including revoked memberships.
        // The same folder can have a different name or Git state in each mode.
        let visible = Set(sessions.map(\.scope))
        var bindings = sidebarBindings.filter { $0.key.temporary != scope.temporary && visible.contains($0.key) }
        for binding in snapshot?.sessions ?? [] where visible.contains(binding.scope) {
            bindings[binding.scope] = binding
        }
        sidebarBindings = bindings
        let names = Dictionary(uniqueKeysWithValues: (snapshot?.workspaces ?? []).map { ($0.id, $0.name) })
        if scope.temporary {
            temporarySidebarWorkspaces = names
            temporarySidebarGitWorkspaceIDs = snapshot?.gitWorkspaceIDs ?? []
        } else {
            sidebarWorkspaces = names
            sidebarGitWorkspaceIDs = snapshot?.gitWorkspaceIDs ?? []
        }
    }

    private func registerNotificationReader(_ scope: SessionScope, runID: String) {
        let key = "\(scope.temporary):\(scope.sessionID):\(runID)"
        guard notificationStores[key] == nil, notificationStores.count < 64, let client else { return }
        let reader = ProductInteractionStore(); reader.configure(client)
        reader.setScope(scope, runID: runID == "host" ? nil : runID)
        notificationStores[key] = reader
    }

    private func closeProductSurface(retainingRuns: Bool) {
        pendingProductNavigation = nil; productNavigationVersion += 1
        runWatchID = UUID()
        productInteractions.close(); productCoordination.close(); productProjects.close()
        productNotifications.close()
        for store in notificationStores.values { store.close() }
        notificationStores = [:]
        sidebarBindings = [:]; sidebarWorkspaces = [:]; sidebarGitWorkspaceIDs = []
        temporarySidebarWorkspaces = [:]; temporarySidebarGitWorkspaceIDs = []
        runTracker.reset(retainingDurable: retainingRuns)
        parkedSubmissions = retainingRuns ? parkedSubmissions.filter { !$0.key.temporary } : [:]
    }

    func cancel() async {
        guard let runID = activeRunID, let session = activeSession ?? selected else { return }
        var params = scope(session); params["run_id"] = .string(runID)
        do { _ = try await rpc("runs.cancel", params); runPhase = "cancelling" }
        catch { report(error) }
    }

    func resumeStatus() {
        guard runPhase != "checking" else { return }
        guard let runID = activeRunID, let session = activeSession ?? selected else { return }
        runPhase = "checking"
        watchRun(runID, session: session)
    }

    private func recoverLatestRun(_ session: ChatSession) async throws {
        var offset = 0
        var latest: RPCValue?
        var firstActive: RPCValue?
        var complete = false
        for _ in 0..<20 {
            var parameters = scope(session)
            parameters["offset"] = .number(Double(offset))
            parameters["foreground_only"] = .bool(true)
            let result = try await rpc("runs.list", parameters)
            guard let rows = result["runs"].array, let more = result["has_more"].bool,
                  let next = result["next_offset"].integer else { throw RPCFailure.invalidResponse }
            latest = rows.last ?? latest
            if firstActive == nil {
                firstActive = rows.first(where: { ["queued", "running", "waiting_approval", "cancelling", "cleaning"].contains($0["status"].string ?? "") })
            }
            if !more { complete = true; break }
            guard next > offset else { throw RPCFailure.invalidResponse }
            offset = next
        }
        guard complete else { throw RPCFailure.oversized }
        guard let latest = firstActive ?? latest, let runID = latest["run_id"].string,
              let phase = latest["status"].string else { return }
        var parameters = scope(session); parameters["run_id"] = .string(runID)
        let result = try await rpc("runs.get", parameters)
        guard selected?.scope == session.scope, !stopping, !Task.isCancelled else { return }
        let run = try ConversationRun(result["run"], expectedID: runID, expectedScope: session.scope)
        observedConversationRunID = runID
        applyRunReceipts(run, scope: session.scope)
        runPhase = phase
        runTracker.record(scope: session.scope, runID: runID, phase: phase)
        synchronizeProductContext()
        if ["queued", "running", "waiting_approval", "cancelling", "cleaning"].contains(phase) {
            activeRunID = runID
            activeSession = session
            watchRun(runID, session: session)
        } else if latest["outcome"].string == "unknown" {
            errorMessage = "El resultado de una ejecución anterior quedó sin confirmar. No se repetirá automáticamente."
        }
        if !["queued", "running", "waiting_approval", "cancelling", "cleaning"].contains(phase) {
            requestMemoryRecallStatus(for: session)
        }
    }

    private func applyRunReceipts(_ run: ConversationRun, scope: SessionScope) {
        if receipts != run.receipts { receipts = run.receipts }
        let origin = ReleaseProposalOrigin(run: run, scope: scope)
        if releaseReceipt != origin { releaseReceipt = origin }
        let handoff = run.turnHandoff.map { HandoffObservation(scope: scope, receipt: $0) }
        if handoffObservation != handoff { handoffObservation = handoff }
    }

    func reconnect() async {
        guard !awaitingRestartIdentity, !reservingRestart else { return }
        if runtime.isActive, !stopping, !starting, !automation.lifecycleBusy, !handoffPreparing, !service.isRunning, service.ownedIdentity != nil {
            crashRecoveryBlocked = false; nextCrashAttempt = .now
            _ = await recoverCrashedService(); startMonitor(); return
        }
        guard runtime.isActive, !stopping, !starting, !automation.lifecycleBusy, !handoffPreparing, !maintenance.blocksInteraction, !channelRestoration.blocksInteraction && !memoryRestoration.blocksInteraction && !memoryIntelligence.blocksInteraction && !recovery.blocksInteraction, !restored.blocksInteraction, !sessionCore.blocksInteraction, !clientIdentities.blocksInteraction, !delegation.blocksInteraction, !hasUnconfirmedQueue, let options else { return }
        starting = true
        ready = false; connected = false
        nativeCleanupPending = true
        statusText = "Reconectando y esperando la limpieza de las herramientas…"
        defer { starting = false; startMonitor() }
        conversationRefresh?.setScope(nil)
        stopVoice(); dictationNotice = nil
        guard await automation.stop(handshake: service.isRunning) else {
            statusText = "Reconexión pendiente: cierre nativo sin confirmar"
            errorMessage = "El cierre de las herramientas nativas no está confirmado. Reintenta la conexión para comprobarlo."
            return
        }
        nativeCleanupPending = false
        guard !stopping, runtime.isActive else { return }
        polling?.cancel(); memoryRecallRefresh?.cancel()
        closeProductSurface(retainingRuns: true)
        await client?.close()
        await attachments.close()
        await access.close()
        await mcp.close()
        await plugins.close()
        await management.close()
        await sessionCore.close()
        await clientIdentities.close()
        await delegation.close()
        await telegram.close()
        await maintenance.close()
        await restored.close()
        await channelRestoration.close()
        await memoryRestoration.close()
        await memoryIntelligence.close()
        await recovery.close()
        guard !stopping, runtime.isActive else { return }
        configureConnections(options)
        sessionCore.setScope(selected?.scope)
        delegation.setScope(selected?.scope)
        synchronizeMemoryIntelligenceContext()
        guard !stopping else { return }
        do {
            let restarted = !service.isRunning
            if restarted {
                let predecessor = service.ownedIdentity
                guard await service.stop() else { throw ServiceProcessFailure.cleanupUnconfirmed }
                if let predecessor {
                    guard let report = service.lastStopReport, predecessor.matches(report), report.graceful else { throw ServiceProcessFailure.cleanupUnconfirmed }
                } else if let report = service.lastStopReport, !report.graceful { throw ServiceProcessFailure.cleanupUnconfirmed }
                guard runtime.isActive, !stopping else { return }
                try await service.startVerified(options)
                drafts.clearTemporary()
                sessions.removeAll(where: \.temporary)
                access.setContext(nil)
                management.setContext(nil)
                sessionCore.setScope(nil)
                delegation.setScope(nil)
                synchronizeMemoryIntelligenceContext()
            }
            try await ServiceBootstrap.waitForHealth(stateDirectory: options.state) { service.isRunning }
            try service.confirmReadyProfile(options)
            if !isRecoveryOnly { await automation.start() }
            if isRecoveryOnly {
                try await refreshRecoveryStatus()
                finishStartupRecovery()
                startMonitor()
                return
            }
            if coldRecovery {
                try await refreshColdRecoveryState()
                finishStartupRecovery(); startMonitor(); return
            }
            try await refreshStatus()
            try await refreshSessions()
            try await access.refreshCatalog()
            synchronizeMemoryIntelligenceContext()
            try await mcp.refresh()
            try await management.refresh()
            finishStartupRecovery()
            if restarted, activeSession?.temporary == true {
                lostTemporaryRun = true
                runPhase = "disconnected"
                errorMessage = "El chat temporal se perdió al reiniciar el servicio. No se puede confirmar el resultado de su ejecución y no se repetirá."
            } else if activeRunID != nil {
                access.setContext((activeSession ?? selected)?.scope)
                management.setContext((activeSession ?? selected)?.scope)
                sessionCore.setScope((activeSession ?? selected)?.scope)
                delegation.setScope((activeSession ?? selected)?.scope)
                synchronizeMemoryIntelligenceContext()
                conversationRefresh?.setScope((activeSession ?? selected)?.scope)
                runPhase = "disconnected"
                resumeStatus()
            }
            else if let id = selectedID, sessions.contains(where: { $0.id == id }) { await selectSession(id, duringStartup: true) }
            else if let first = sessions.first { await selectSession(first.id, duringStartup: true) }
            else { await createSession(temporary: false, duringStartup: true) }
        } catch { _ = recordStartupFailure(error) }
    }

    func acknowledgeLostTemporaryRun() {
        guard lostTemporaryRun else { return }
        lostTemporaryRun = false; activeRunID = nil; pendingSubmission = nil; activeSession = nil
        selectedID = nil; messages = []; streamingText = ""; activities = []; receipts = []
        access.setContext(nil)
        management.setContext(nil)
        sessionCore.setScope(nil)
        delegation.setScope(nil)
        synchronizeMemoryIntelligenceContext()
        runPhase = "interrupted"
    }

    func renameSession(_ session: ChatSession, title: String) async -> Bool {
        guard canChangeSession, !isSessionRunning(session.scope) else { return false }
        var parameters = scope(session); parameters["title"] = .string(title)
        return await updateSession(parameters, operation: .rename(session.scope))
    }

    func forkSession(_ session: ChatSession) async {
        guard canChangeSession, !isSessionRunning(session.scope) else { return }
        stopVoice(); dictationNotice = nil
        if selectedID != session.id { await selectSession(session.id) }
        guard selected?.scope == session.scope else { return }
        await refreshSessionContext()
        guard canChangeSession, let context = sessionCore.snapshot,
              OwnerManagementReview.confirm(title: "Ramificar conversación", action: "Crear esta rama",
                detail: "Se copiará el contexto completado de «\(session.title)», revisión \(context.revision), junto con decisiones y referencias históricas a recibos. El original se conserva. No hereda autorizaciones, ejecuciones ni el hilo del proveedor; los efectos anteriores no se repiten.",
                isCurrent: { canChangeSession && selected?.scope == session.scope && sessionCore.snapshot?.revision == context.revision }) else { return }
        await sessionCore.fork(title: session.title)
        if let branch = sessionCore.result?.branch { await openSessionBranch(branch) }
    }

    func openScheduledSession(_ id: String) async {
        guard canChangeSession else { return }
        do { try await refreshSessions(); await selectSession(id) } catch { report(error) }
    }

    func prepareProcessStop(_ process: ProcessSnapshot) {
        guard canChangeSession, draft.isEmpty, process.running else {
            errorMessage = "Termina la ejecución o conserva primero el borrador actual antes de preparar otra solicitud."; return
        }
        draft = "Detén únicamente el proceso \(process.id) con process_stop. Espera mi aprobación de esa operación."
    }

    func setArchived(_ session: ChatSession, archived: Bool) async {
        guard canChangeSession, !isSessionRunning(session.scope) else { return }
        if selectedID == session.id { stopVoice(); dictationNotice = nil }
        var parameters = scope(session); parameters["archived"] = .bool(archived)
        _ = await updateSession(parameters, operation: .archive(session.scope))
    }

    private func updateSession(_ parameters: [String: RPCValue], operation: CatalogWrite) async -> Bool {
        catalogReadID = UUID()
        busy = true
        defer { busy = false }
        do {
            let result = try await rpc("sessions.update", parameters)
            guard let value = ChatSession(result["session"]),
                  result["session"]["archived"].bool != nil,
                  parameters["session_id"]?.string == value.id,
                  parameters["temporary"]?.bool == value.temporary,
                  parameters["title"] == nil || parameters["title"]?.string == value.title,
                  parameters["archived"] == nil || parameters["archived"]?.bool == value.archived,
                  let index = sessions.firstIndex(where: { $0.scope == value.scope }) else {
                throw RPCFailure.invalidResponse
            }
            sessions[index] = value
            if failedCatalogWrite == operation { errorMessage = nil }
            return true
        } catch {
            report(error)
            failedCatalogWrite = operation
            return false
        }
    }

    func deleteSession(_ session: ChatSession) async {
        guard canChangeSession, !isSessionRunning(session.scope) else { return }
        catalogReadID = UUID()
        if selectedID == session.id { conversationRefresh?.setScope(nil) }
        if selectedID == session.id { stopVoice(); dictationNotice = nil }
        busy = true
        do {
            let result = try await rpc("sessions.delete", scope(session))
            guard result["deleted"].bool == true else { throw RPCFailure.invalidResponse }
            retireSession(session.scope)
            sessions.removeAll(where: { $0.scope == session.scope })
            synchronizeMemoryIntelligenceContext()
            if attachments.scope == session.scope { await attachments.setScope(nil) }
            if mcp.context == session.scope { await mcp.setContext(nil) }
        } catch { report(error) }
        busy = false
        conversationRefresh?.setScope(selected?.scope)
        if selectedID == nil, let first = sessions.first { await selectSession(first.id) }
    }

    private func retireSession(_ scope: SessionScope) {
        drafts.remove(scope)
        if selected?.scope == scope {
            // Revoke this viewer without cancelling another client's turn.
            parkSelectedRun()
            talkRunID = nil; talkSession = nil
            stopVoice(); dictationNotice = nil; runInputNotice = nil
            memoryRecallRefresh?.cancel(); memoryRecallRequestedContext = nil
        }
        runTracker.retireViewer(scope)
        parkedSubmissions.removeValue(forKey: scope)
        if pendingQueue?.session.scope == scope { pendingQueue = nil }
        sidebarBindings.removeValue(forKey: scope)
        if pendingProductNavigation?.navigation.scope == scope { pendingProductNavigation = nil }
        for key in Array(notificationStores.keys) where notificationStores[key]?.scope == scope {
            notificationStores.removeValue(forKey: key)?.close()
        }
        productNotifications.remove(scope: scope)
        guard selected?.scope == scope else { return }
        conversationRefresh?.setScope(nil)
        selectedID = nil; messages = []; activities = []; streamingText = ""; receipts = []
        observedConversationRunID = nil
        access.setContext(nil)
        management.setContext(nil)
        sessionCore.setScope(nil)
        delegation.setScope(nil)
        synchronizeProductContext()
    }

    func login() async {
        guard !isRecoveryOnly, !coreBlocksHost, !handoffPreparing, !maintenance.blocksInteraction, !channelRestoration.blocksInteraction && !memoryRestoration.blocksInteraction && !memoryIntelligence.blocksInteraction && !recovery.blocksInteraction, runtime.isActive else { return }
        do {
            let result = try await rpc("provider.login")
            guard let raw = result["url"].string, let url = URL(string: raw), url.scheme == "https",
                  url.host == "auth.openai.com", url.user == nil, url.password == nil,
                  url.port == nil || url.port == 443 else {
                throw RPCFailure.invalidResponse
            }
            try runtime.check()
            guard !stopping, !handoffPreparing else { throw CancellationError() }
            guard NSWorkspace.shared.open(url) else { throw RPCFailure.unavailable }
            coldRecovery = false
        } catch { report(error) }
    }

    private func clearProviderAccountData() {
        providerAccountRevision = UUID()
        if sessionCore.isSummarizing || sessionCore.summaryPlan != nil || sessionCore.summaryResult != nil {
            sessionCore.setScope(nil)
        }
        providerModels = []
        providerLimits = []
        providerLimitsLoaded = false
    }

    func loadProviderModels() async {
        guard !isRecoveryOnly, connected, !providerModelsLoading, runtime.isActive else { return }
        let revision = providerAccountRevision
        providerModelsLoading = true
        defer { providerModelsLoading = false }
        do {
            let result = try await rpc("provider.models")
            try runtime.check()
            guard !stopping else { throw CancellationError() }
            guard connected, revision == providerAccountRevision else { return }
            guard let models = ProviderModel.catalog(result) else { throw RPCFailure.invalidResponse }
            if result["connected"].bool == false {
                clearProviderAccountData()
                try? await refreshStatus()
                return
            }
            providerModels = models
        } catch { if connected && revision == providerAccountRevision { report(error) } }
    }

    func loadProviderLimits() async {
        guard !isRecoveryOnly, connected, !providerLimitsLoading, runtime.isActive else { return }
        let revision = providerAccountRevision
        providerLimitsLoading = true
        defer { providerLimitsLoading = false }
        do {
            let result = try await rpc("provider.limits")
            try runtime.check()
            guard !stopping else { throw CancellationError() }
            guard connected, revision == providerAccountRevision else { return }
            guard let limits = ProviderLimit.snapshot(result) else { throw RPCFailure.invalidResponse }
            if result["connected"].bool == false {
                clearProviderAccountData()
                try? await refreshStatus()
                return
            }
            providerLimits = limits; providerLimitsLoaded = true
        } catch { if connected && revision == providerAccountRevision { report(error) } }
    }

    func logout() async {
        guard !isRecoveryOnly, activeRunID == nil, !runTracker.hasActiveRuns, !coreBlocksHost, !maintenance.blocksInteraction, !channelRestoration.blocksInteraction && !memoryRestoration.blocksInteraction && !memoryIntelligence.blocksInteraction && !recovery.blocksInteraction else { return }
        stopVoice(); dictationNotice = nil
        clearProviderAccountData()
        do { _ = try await rpc("provider.logout"); try await refreshStatus() }
        catch { report(error) }
    }

    func stopForHandoff() async -> ServiceStopReport? {
        guard await shutdown() else { return nil }
        return service.lastStopReport
    }

    func shutdown() async -> Bool {
        stopping = true
        macDevices?.stop()
        ready = false; connected = false
        nativeCleanupPending = true
        statusText = "Cerrando las herramientas y esperando su limpieza…"
        conversationRefresh?.setScope(nil)
        stopVoice(); dictationNotice = nil
        guard await automation.stop(handshake: service.isRunning) else {
            statusText = "Cierre nativo sin confirmar"
            errorMessage = "El cierre de las herramientas nativas no está confirmado."
            return false
        }
        nativeCleanupPending = false
        // Runtime ownership is retired only after native cleanup is confirmed.
        // A failed attempt leaves the same runtime alive for a shutdown retry.
        runtime.retire()
        statusText = "Cerrando el servicio y asentando las ejecuciones…"
        monitor?.cancel(); polling?.cancel(); memoryRecallRefresh?.cancel()
        closeProductSurface(retainingRuns: false)
        access.setContext(nil)
        management.setContext(nil)
        sessionCore.setScope(nil)
        delegation.setScope(nil)
        synchronizeMemoryIntelligenceContext()
        // Stopping the owned service wakes blocked RPC readers. Waiting for a
        // socket queue before sending SIGTERM could otherwise delay shutdown.
        let confirmed = await service.stop()
        guard confirmed else {
            statusText = "Cierre del servicio sin confirmar"
            errorMessage = ServiceProcessFailure.cleanupUnconfirmed.localizedDescription
            return false
        }
        await client?.close()
        await access.close()
        await mcp.close()
        await plugins.close()
        await management.close()
        await sessionCore.close()
        await clientIdentities.close()
        await delegation.close()
        await telegram.close()
        await maintenance.close()
        await restored.close()
        await channelRestoration.close()
        await memoryRestoration.close()
        await memoryIntelligence.close()
        await recovery.close()
        return true
    }

    func sendRunInput(_ message: String, queued: Bool) async {
        guard canSupplyRunInput, let runID = activeRunID, let session = activeSession,
              ManagementValidation.text(message, limit: queued ? 32000 : 8000) else { return }
        guard OwnerManagementReview.confirm(title: queued ? "Poner mensaje en cola" : "Corregir turno activo",
            action: queued ? "Poner este mensaje en cola" : "Enviar esta corrección",
            detail: "Conversación «\(session.title)», ejecución \(runID):\n\n\(message)\n\n" + (queued
                ? "El mensaje esperará el cierre y el recibo de la ejecución anterior. Si hay efectos sin confirmar, no continuará automáticamente."
                : "Sólo se enviará al turno activo. Una respuesta incierta no permite repetir la corrección automáticamente."),
            isCurrent: { canSupplyRunInput && activeRunID == runID && selected?.scope == session.scope }) else { return }
        let request = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        var params = scope(session); params["message"] = .string(message); params["request_id"] = .string(request)
        busy = true
        defer { busy = false }
        if queued { pendingQueue = PendingSubmission(id: request, session: session, text: message) }
        do {
            if queued {
                _ = try await RunInputReply(queued: rpc("runs.enqueue", params), requestID: request)
                pendingQueue = nil; runInputNotice = "Mensaje registrado en cola: \(request). Esperará el asentamiento anterior."
                try await refreshMessages(session)
            } else {
                params["run_id"] = .string(runID)
                let result = try await RunInputReply(steering: rpc("runs.steer", params), runID: runID, requestID: request)
                runInputNotice = result.status == "accepted" ? "Corrección \(request) aceptada por el turno."
                    : "Corrección \(request) sin confirmar. No se reenviará automáticamente."
            }
        } catch {
            if queued {
                if RunPresentation.startWasRejected(error) { pendingQueue = nil }
                runInputNotice = pendingQueue == nil ? "El envío en cola fue rechazado."
                    : "Envío \(request) sin confirmar. Consulta su registro; no se repetirá automáticamente."
            } else { runInputNotice = "Corrección \(request) sin confirmar. No se reenviará automáticamente." }
            report(error)
        }
    }

    func inspectQueuedInput() async {
        guard ready, !busy, !stopping, let pending = pendingQueue else { return }
        busy = true; defer { busy = false }
        var params = scope(pending.session); params["run_id"] = .string(pending.id)
        do {
            let result = try await rpc("runs.get", params)
            _ = try ConversationRun(result["run"], expectedID: pending.id)
            pendingQueue = nil
            runInputNotice = "Se encontró el registro de \(pending.id). Esta consulta no confirma la recepción original ni vuelve a ponerlo en cola."
        } catch { report(error) }
    }

    func refreshDelegation() async {
        guard ready, !stopping, !handoffPreparing else { return }
        delegation.setScope(selected?.scope)
        synchronizeMemoryIntelligenceContext()
        await delegation.reloadCatalogue()
        await delegation.refresh()
        if delegation.goal?.settled == false { delegation.resumePolling() }
    }

    func startDelegation(objective: String, children: [DelegatedTaskSpec], timeout: Int) async {
        guard canChangeSession, connected, let selected, delegation.scope == selected.scope else { return }
        let profilesCurrent = { children.allSatisfy { child in self.management.agents.contains(where: { $0.id == child.agentID && $0.revision == child.agentRevision }) } }
        guard profilesCurrent() else { errorMessage = "Un agente cambió o ya no está disponible. Revisa el catálogo antes de delegar."; return }
        let steps = children.reduce(0) { $0 + $1.maxSteps }
        let detail = "Objetivo: \(objective)\nPresupuesto total: \(steps) pasos, plazo \(timeout) s.\n\n" + children.enumerated().map { index, child in
            "Tarea \(index + 1): agente \(child.agentID), revisión \(child.agentRevision), máximo \(child.maxSteps) pasos.\n\(child.message)"
        }.joined(separator: "\n\n") + "\n\nCada tarea tendrá una sesión nueva y requerirá su propia autorización para herramientas. No hereda permisos ni historial."
        guard OwnerManagementReview.confirm(title: "Delegar este objetivo", action: "Iniciar estas tareas", detail: detail,
            isCurrent: { canChangeSession && connected && self.selected?.scope == selected.scope && profilesCurrent() }) else {
            if !profilesCurrent() { errorMessage = "La revisión del agente cambió durante la decisión. No se iniciaron tareas." }
            return
        }
        await delegation.start(objective: objective, children: children, maxSteps: steps, timeout: timeout)
        if let goal = delegation.goal {
            activeRunID = goal.parentRunID; activeSession = selected; observedConversationRunID = goal.parentRunID
            watchRun(goal.parentRunID, session: selected)
        }
    }

    func steerDelegatedChild(_ child: DelegatedChildSnapshot, message: String) async {
        guard ready, !stopping, !handoffPreparing, let goal = delegation.goal,
              goal.scope == selected?.scope, !goal.settled, goal.children.contains(child), !child.settled,
              OwnerManagementReview.confirm(title: "Corregir tarea delegada", action: "Enviar esta corrección",
                detail: "Tarea \(child.index + 1), agente \(child.agentID), ejecución \(child.runID):\n\n\(message)\n\nSe enviará únicamente al turno activo de esta tarea. Si no se confirma, no se repetirá automáticamente.",
                isCurrent: { ready && !stopping && !handoffPreparing && delegation.goal?.id == goal.id }) else { return }
        await delegation.steer(child: child, message: message)
    }

    func openDelegatedChild(_ child: DelegatedChildSnapshot) async {
        guard canChangeSession, let goal = delegation.goal, goal.settled,
              goal.scope == selected?.scope, goal.children.contains(child) else { return }
        do {
            if goal.scope.temporary, !sessions.contains(where: { $0.id == child.sessionID }) {
                let value: RPCValue = .object(["session_id": .string(child.sessionID), "temporary": .bool(true),
                    "title": .string("Tarea delegada \(child.index + 1)"), "archived": .bool(false),
                    "agent_id": .string(child.agentID), "parent_session_id": .string(goal.scope.sessionID)])
                guard let session = ChatSession(value) else { throw RPCFailure.invalidResponse }; sessions.insert(session, at: 0)
            } else { try await refreshSessions() }
            await selectSession(child.sessionID)
        } catch { report(error) }
    }

    func refreshSessionContext() async {
        guard ready, !busy, !stopping, !handoffPreparing else { return }
        sessionCore.setScope(selected?.scope)
        delegation.setScope(selected?.scope)
        synchronizeMemoryIntelligenceContext()
        await sessionCore.refresh()
    }

    private func contextDecisions(_ decisions: String) -> [String]? {
        let retained = decisions.split(whereSeparator: \.isNewline).map {
            $0.trimmingCharacters(in: .whitespacesAndNewlines)
        }.filter { !$0.isEmpty }
        guard retained.count <= 16, retained.allSatisfy({ $0.utf8.count <= 1024 }) else {
            errorMessage = "Conserva como máximo 16 decisiones, de hasta 1024 bytes cada una."; return nil
        }
        return retained
    }

    var contextNeedsRefresh: Bool {
        guard let revision = sessionCore.snapshot?.revision else { return false }
        return messages.contains { ($0.sequence ?? 0) > revision }
    }

    private func canReviewContext(_ scope: SessionScope, revision: Int) -> Bool {
        !Task.isCancelled && runtime.isActive && canChangeSession && selected?.scope == scope && sessionCore.scope == scope
            && revision > 0 && sessionCore.snapshot?.revision == revision && !contextNeedsRefresh
    }

    func compactSession(decisions: String, budget: Int, keepRecent: Int,
                        scope: SessionScope, revision: Int) async {
        guard let selected, canReviewContext(scope, revision: revision),
              let retained = contextDecisions(decisions),
              let preview = await sessionCore.previewCompact(decisions: retained, budget: budget,
                                                             keepRecent: keepRecent) else { return }
        defer { sessionCore.discardPreview() }
        func isCurrent() -> Bool { canReviewContext(scope, revision: revision) }
        guard isCurrent(), confirmContext("Compactar contexto", "Compactar este contexto",
                preview.reviewDetail(title: selected.title), isCurrent), isCurrent() else { return }
        await publishContext(preview, session: selected)
    }

    func requestContextSummary(decisions: String, budget: Int, keepRecent: Int,
                               scope: SessionScope, revision: Int) async {
        let account = providerAccountRevision
        guard connected, let selected, canReviewContext(scope, revision: revision),
              sessionCore.summaryResult == nil, sessionCore.summaryPlan == nil,
              let retained = contextDecisions(decisions),
              let plan = await sessionCore.planSummary(decisions: retained, budget: budget,
                                                       keepRecent: keepRecent) else { return }
        func isCurrent() -> Bool {
            connected && account == providerAccountRevision && canReviewContext(scope, revision: revision)
                && sessionCore.summaryPlan == plan && plan.scope == scope && plan.revision == revision
                && plan.budget == budget && plan.keepRecent == keepRecent
                && plan.decisions.elementsEqual(retained, by: { $0.utf8.elementsEqual($1.utf8) })
        }
        guard isCurrent(), confirmContext("Enviar mensajes a Codex con ChatGPT", "Enviar para sintetizar",
                plan.reviewDetail(title: selected.title), isCurrent), isCurrent() else {
            if sessionCore.summaryPlan == plan { await sessionCore.cancelSummary() }
            return
        }
        guard let result = await sessionCore.startSummary(plan), sessionCore.summaryResult == result else { return }
        if !connected || account != providerAccountRevision || !canReviewContext(scope, revision: revision) {
            await sessionCore.cancelSummary()
        }
    }

    func canApplyContextSummary(_ summary: SessionSummaryResult) -> Bool {
        connected && sessionCore.summaryResult == summary
            && canReviewContext(summary.plan.scope, revision: summary.plan.revision)
    }

    func applyContextSummary(_ summary: SessionSummaryResult) async {
        guard let selected, canApplyContextSummary(summary),
              confirmContext("Compactar con la síntesis revisada", "Aplicar al contexto",
                  summary.reviewDetail(title: selected.title), { self.canApplyContextSummary(summary) }),
              canApplyContextSummary(summary) else { return }
        await publishContext(summary.preview, session: selected, summary: summary)
    }

    private func publishContext(_ preview: SessionCompactPreview, session: ChatSession,
                                summary: SessionSummaryResult? = nil) async {
        conversationRefresh?.setScope(nil)
        defer { conversationRefresh?.setScope(self.selected?.scope) }
        if let summary {
            await sessionCore.compact(decisions: preview.decisions, summary: summary)
        } else {
            await sessionCore.compact(decisions: preview.decisions, preview: preview)
        }
        guard sessionCore.result?.id == preview.operationID, selected?.scope == session.scope else { return }
        do {
            let updated = try await decodeMessages(fetchMessages(session), scope: session.scope)
            if selected?.scope == session.scope { messages = updated }
        } catch { report(error) }
    }

    func rewindSession(until: Int, title: String) async {
        guard canChangeSession, let selected, sessionCore.scope == selected.scope,
              let snapshot = sessionCore.snapshot, until > 0, until <= snapshot.revision,
              messages.contains(where: { $0.sequence == until && $0.role != "system" }),
              OwnerManagementReview.confirm(title: "Continuar desde un punto anterior", action: "Crear esta rama",
                detail: "Se creará una conversación nueva desde el punto \(until) de «\(selected.title)». El original y los registros de sus acciones se conservan. No revierte efectos, no copia permisos ni reutiliza el hilo del proveedor.",
                isCurrent: { canChangeSession && self.selected?.scope == selected.scope && sessionCore.snapshot?.revision == snapshot.revision }) else { return }
        conversationRefresh?.setScope(nil)
        defer { conversationRefresh?.setScope(self.selected?.scope) }
        await sessionCore.rewind(until: until, title: title)
        if sessionCore.result != nil {
            do {
                messages = try await decodeMessages(fetchMessages(selected), scope: selected.scope)
                try await refreshSessions()
            } catch { report(error) }
        }
    }

    func openSessionBranch(_ branch: SessionBranchSnapshot) async {
        guard canChangeSession, selected?.id == branch.parentID, selected?.agentID == branch.agentID else { return }
        do {
            if branch.scope.temporary, !sessions.contains(where: { $0.id == branch.scope.sessionID }) {
                let value: RPCValue = .object(["session_id": .string(branch.scope.sessionID),
                    "temporary": .bool(true), "title": .string(branch.title), "archived": .bool(false),
                    "agent_id": .string(branch.agentID), "parent_session_id": .string(branch.parentID)])
                guard let session = ChatSession(value) else { throw RPCFailure.invalidResponse }
                sessions.insert(session, at: 0)
            } else { try await refreshSessions() }
            await selectSession(branch.scope.sessionID)
        } catch { report(error) }
    }

    private func report(_ error: Error) {
        startupErrorMessage = nil
        errorMessage = CapabilityPresentation.errorMessage(error)
    }

    private func reportPendingStartup() {
        awaitingStartupReadiness = true
        statusText = "Arranque no confirmado"
        if errorMessage == nil || (startupErrorMessage != nil && errorMessage == startupErrorMessage) {
            let message = RPCFailure.startupUnconfirmed.localizedDescription
            errorMessage = message; startupErrorMessage = message
        }
    }

    @discardableResult
    private func recordStartupFailure(_ error: Error) -> Bool {
        if error as? RPCFailure == .startupUnconfirmed { reportPendingStartup(); return true }
        awaitingStartupReadiness = false
        report(error)
        return false
    }

    private func finishStartupRecovery() {
        guard awaitingStartupReadiness else { return }
        awaitingStartupReadiness = false
        if startupErrorMessage != nil, errorMessage == startupErrorMessage { errorMessage = nil }
        startupErrorMessage = nil
    }
}

/// An in-memory binding for the native review. Switching A → B → A is a new selection.
struct ServiceRestartSource: Equatable {
    let runtime: UUID
    let selection: UUID
    let sessionID: String
    let runID: String?
    let context: String
    let profile: MaintenanceScope
    let root: MaintenanceFileIdentity
    let owner: ServiceOwnerIdentity

    func accepts(_ ticket: ServiceRestartRequest) -> Bool {
        ticket.scope == profile && ticket.root == root && ticket.predecessor == owner && ticket.sessionID == sessionID
            && (runID == nil || runID == ticket.runID)
    }

    func matches(_ local: LocalProfileStatus, consulting: Bool) -> Bool {
        local.identity == root && local.scope.profileID == profile.profileID
            && (local.scope == profile || (consulting && local.scope.generation > profile.generation))
    }
}

extension ChatStore {
    var restartService: ServiceProcess { service }
    var restartTarget: ProfileOpenTarget? { openTarget }
    var hasTemporaryRestartState: Bool {
        sessions.contains(where: \.temporary) || drafts.byteLength != durableDraftSnapshot.byteLength
    }
    var serviceRestartIdle: Bool {
        runtime.isActive && handoffIdle && !hasTemporaryRestartState && !awaitingRestartIdentity
            && !selectedProductBlocks && !productNavigationReading && pendingProductNavigation == nil
            && pendingSubmission == nil && parkedSubmissions.isEmpty && !lostTemporaryRun
            && !delegation.blocksInteraction && access.approvals.isEmpty && access.decidingIDs.isEmpty
            && !productInteractions.responseUnconfirmed && !productCoordination.responseUnconfirmed
            && !productProjects.responseUnconfirmed && !telegram.pairingActive
            && macDevices?.busy != true && macDevices?.pending == nil
            && !access.isLoadingMemory && !providerModelsLoading && !providerLimitsLoading
            && !automation.hasPendingWork
            && !restored.blocksInteraction && !crashRecoveryBlocked
    }

    var restartSource: ServiceRestartSource? {
        guard serviceRestartIdle, let selected, !selected.archived, !selected.temporary,
              let local = localProfileStatus, options != nil, service.isRunning,
              !service.requiresCleanupConfirmation, let owner = serviceOwner else { return nil }
        return ServiceRestartSource(runtime: runtime.id, selection: restartSelectionID, sessionID: selected.id, runID: observedConversationRunID,
            context: mcpSelectionKey, profile: local.scope, root: local.identity, owner: owner)
    }

    /// Drain the monitor's in-flight reads before reserving the profile for a single signed RPC.
    /// The coordinator releases handoffPreparing after each attempt, even on a read failure.
    func reserveRestart(_ source: ServiceRestartSource, consulting: Bool = false) async throws -> LocalProfileStatus {
        guard mayHandoff, !reservingRestart, restartSource == source else { throw RPCFailure.configuration }
        reservingRestart = true
        defer { reservingRestart = false }
        try await waitForMonitorSettlement()
        try Task.checkCancellation()
        guard mayHandoff, restartSource == source, ownedCalls == 0, !mcp.isLoading, !plugins.isLoading,
              !management.isLoading, !management.automationLoading, !telegram.isLoading else {
            throw RPCFailure.configuration
        }
        handoffPreparing = true
        let local = try await readLocalStatus()
        // Settlement can advance the generation after the monitor's last read.
        // Only an initial consultation may adopt that generation, never a decision.
        guard restartSource == source, source.matches(local, consulting: consulting) else { throw RPCFailure.invalidResponse }
        localProfileStatus = local
        return local
    }

    private func restartRPC(_ method: String, params: [String: RPCValue]) async throws -> RPCValue {
        guard handoffPreparing, ownedCalls == 0, let source = restartSource, params["session_id"] == .string(source.sessionID),
              ["gateway.service_restart.status", "gateway.service_restart.dismiss", "gateway.service_restart.claim"].contains(method)
        else { throw RPCFailure.configuration }
        return try await callOwnedService(method, params)
    }

    func preventAutomaticRestart() { crashRecoveryBlocked = true }

    /// Stop at authenticated local identity. The handoff gate must accept the successor
    /// before we load any conversations, start native automation or expose drafts.
    func startRestartSuccessor() async throws -> LocalProfileStatus {
        guard !started, runtime.isActive, let options = suppliedOptions else { throw RPCFailure.configuration }
        started = true; starting = true; awaitingRestartIdentity = true; crashRecoveryBlocked = true
        defer { starting = false }
        try await launchOwnedService(options)
        let local = try await readLocalStatus()
        guard runtime.isActive, !stopping else { throw CancellationError() }
        localProfileStatus = local
        return local
    }

    func finishServiceRestart(origin: ServiceRestartSource, snapshot: SessionDrafts) async throws {
        guard awaitingRestartIdentity, runtime.isActive, !stopping, let local = localProfileStatus,
              local.identity == origin.root, local.scope.profileID != origin.profile.profileID,
              service.isRunning, serviceOwner != origin.owner else { throw RPCFailure.configuration }
        starting = true
        defer { starting = false }
        drafts = snapshot.durableOnly
        coldRecovery = true
        connected = false
        try await management.refresh()
        try await refreshSessions()
        guard sessions.contains(where: { $0.id == origin.sessionID && !$0.temporary && !$0.archived }),
              runtime.isActive, !stopping, !Task.isCancelled else { throw RPCFailure.invalidResponse }
        await automation.start()
        guard !stopping, runtime.isActive, service.isRunning else { throw RPCFailure.disconnected }
        ready = true
        await selectSession(origin.sessionID, duringStartup: true)
        guard ready, selected?.id == origin.sessionID, runtime.isActive, !stopping, service.isRunning,
              !Task.isCancelled else { throw RPCFailure.disconnected }
        awaitingRestartIdentity = false
        crashRecoveryBlocked = false
        statusText = "Servicio reiniciado · conexiones externas cerradas"
        startMonitor()
    }

    func markRestartUnconfirmed() {
        ready = false
        connected = false
        awaitingRestartIdentity = true
        crashRecoveryBlocked = true
        statusText = "Reinicio sin confirmar. Jarvis conserva la supervisión y no repetirá el arranque."
    }
}
