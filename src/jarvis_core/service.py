"""Local Jarvis coordinator and explicit development service entry point.

This connects actual IPC, SQLite, execution lifecycle and the official Codex
client. It is the first vertical baseline slice, not the complete OpenClaw parity
target. No legacy owner state, tools, credentials or installed app are imported.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import signal
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import asdict, replace
from pathlib import Path
from uuid import uuid4

from jarvis_core.agent_exchange import AgentExchanges
from jarvis_core.automation_continuations import (
    AUTOMATION_RECEIPT_BYTES,
    AUTOMATIONS_TOOL,
    AutomationContinuationTools,
    automation_receipt_summary,
)
from jarvis_core.automation_events import AutomationEventsAPI
from jarvis_core.automation_flows import AutomationFlowError
from jarvis_core.automation_management import AutomationAPI
from jarvis_core.automation_permissions import AutomationPermissions
from jarvis_core.bridge import CodexBridge
from jarvis_core.bundled_runtime import BundledRuntimeError, verify_runtime_tree
from jarvis_core.client_identity import ClientAuthority, ClientIdentityError
from jarvis_core.codex import CodexClient, CodexError, LocalContextRejected
from jarvis_core.config import ConfigError, ProfileConfig
from jarvis_core.conversation_export import ConversationExports
from jarvis_core.dashboard_plugins import dashboard_receipt_summary
from jarvis_core.delegation import DelegationAPI
from jarvis_core.device_management import OWNER_READS, DeviceManagement
from jarvis_core.device_model_tools import (
    DEVICE_FRESH_APPROVAL_TOOLS,
    DEVICE_MODEL_TOOL_NAMES,
    DeviceModelTools,
    device_model_tools_allowed,
    node_effects_allowed,
)
from jarvis_core.device_node_effects import NODES_TOOL
from jarvis_core.extension_hooks import ExtensionHooks
from jarvis_core.extension_management import ExtensionManagementAPI
from jarvis_core.host_profile import (
    READ_RPCS,
    BoundProfileResource,
    ExpectedRestore,
    HostProfileError,
    ProfileLease,
    ServiceProfileGate,
    profile_background,
    profile_callback,
    service_blockers,
    service_fingerprint,
)
from jarvis_core.host_tool_runs import HostToolRuns
from jarvis_core.local_embeddings import EngineError
from jarvis_core.maintenance import MaintenanceCoordinator
from jarvis_core.maintenance_journal import wire
from jarvis_core.management import ManagementAPI
from jarvis_core.mcp_network_management import MCPNetworkManagementAPI
from jarvis_core.mcp_registry import McpRegistry, McpRegistryError, ServerSpec
from jarvis_core.media_attachments import AttachmentScope
from jarvis_core.media_documents import MediaError
from jarvis_core.media_management import MediaManagementAPI
from jarvis_core.memory import Citation, MemoryError, MemoryLimits, MemoryScope, MemoryStore
from jarvis_core.memory_intelligence import MemoryIntelligence, MemoryIntelligenceError
from jarvis_core.memory_policy import MemoryPolicyError
from jarvis_core.memory_tools import MemoryTools
from jarvis_core.model_artifacts import ArtifactError
from jarvis_core.native_automation import NativeAutomationBroker
from jarvis_core.native_tools import (
    BROWSER_FRESH_APPROVALS,
    DESKTOP_SEQUENCE_TOOLS,
    NativeAutomationTools,
)
from jarvis_core.parent_lifetime import ParentLifetime, ParentLifetimeError
from jarvis_core.pdf_tools import PDF_TOOL, PdfTools, pdf_download_allowed
from jarvis_core.plugin_packages import PluginError
from jarvis_core.plugins import PluginsStore
from jarvis_core.portal_tools import (
    PORTAL_LIST_TOOL,
    PORTAL_MODEL_TOOLS,
    PORTAL_RECEIPT_BYTES,
    PORTAL_TOOL,
    PortalTools,
    portal_tools_allowed,
)
from jarvis_core.private_json import PrivateJsonError
from jarvis_core.processes import (
    TERMINAL_FRESH_APPROVALS,
    TERMINAL_MODEL_TOOLS,
    ProcessTools,
    terminal_model_tools_allowed,
)
from jarvis_core.product_interactions import ProductInteractionError
from jarvis_core.product_management import ProductManagementAPI
from jarvis_core.product_projects import ProjectError
from jarvis_core.product_runtime import SessionWorkspaceMixin
from jarvis_core.product_tools import (
    DASHBOARD_READ_TOOL,
    DASHBOARD_TOOL,
    GITHUB_PUBLISH_TOOL,
    ProductTools,
)
from jarvis_core.profiles import ProfileError, ProfilesStore
from jarvis_core.protocol import (
    LocalRpcServer,
    RpcError,
    TransportSecurityError,
    authenticated_client,
)
from jarvis_core.provider_choice import ProviderChoice, ProviderChoiceError
from jarvis_core.recovery_fs import FileIdentity
from jarvis_core.runtime import (
    AgentRuntime,
    FinalAnswer,
    RunContext,
    RunHandle,
    ToolResult,
    current_dispatch_operation,
)
from jarvis_core.scheduler import Scheduler, SchedulerError, SchedulerLimits, ScheduleStore
from jarvis_core.scoped_tools import (
    SCOPED_FRESH_APPROVALS,
    SCOPED_TOOL_NAMES,
    ScopedTools,
    scoped_tools_allowed,
)
from jarvis_core.screen_tools import SCREEN_TOOL, ScreenTools, screen_tools_allowed
from jarvis_core.secret_management import (
    SECRET_READ_RPCS,
    SECRETS_TOOL,
    SecretManagement,
    secrets_tool_allowed,
)
from jarvis_core.secure_credentials import (
    GITHUB_CREDENTIAL_TOOL,
    SecureCredentialTools,
    github_credential_tool_allowed,
)
from jarvis_core.service_restart import ServiceRestart
from jarvis_core.session_admin_tools import SESSIONS_TOOL, SessionAdminTools, sessions_tool_allowed
from jarvis_core.session_coordination_types import CoordinationError
from jarvis_core.session_goal_tools import (
    SESSION_GOAL_FRESH_APPROVALS,
    SESSION_GOAL_TOOL_NAMES,
    SessionGoalTools,
    session_goal_tools_allowed,
)
from jarvis_core.session_portals import PORTAL_READ_RPCS, PortalError, SessionPortals
from jarvis_core.session_send import SESSIONS_SEND_TOOL, SessionSendTools
from jarvis_core.session_summary import SessionSummaries
from jarvis_core.session_yield import SESSIONS_YIELD_TOOL, SessionYieldTools
from jarvis_core.setup_assistant import SETUP_RPCS, SetupAssistant, setup_tool_allowed
from jarvis_core.setup_assistant import TOOL as SETUP_TOOL
from jarvis_core.skill_workshop import (
    SKILL_WORKSHOP_TOOL,
    WORKSHOP_RECEIPT_BYTES,
    workshop_allowed,
    workshop_receipt_summary,
)
from jarvis_core.skills import SkillError, SkillsStore
from jarvis_core.state import (
    SessionRecord,
    SessionRef,
    StateError,
    StateLimits,
    StateStore,
    ensure_private_directory,
)
from jarvis_core.subagent_controls import SUBAGENTS_TOOL, SubagentControls
from jarvis_core.telegram import TelegramError
from jarvis_core.telegram_conversation_tools import (
    TELEGRAM_CONVERSATION_TOOLS,
    TELEGRAM_DELIVERY_TOOLS,
    TURN_NAME,
    TelegramConversationTools,
    telegram_conversations_allowed,
)
from jarvis_core.telegram_management import TelegramManagementAPI
from jarvis_core.telegram_message_tools import MESSAGE, TELEGRAM_MESSAGE_TOOLS, TelegramMessageTools
from jarvis_core.telegram_tools import TelegramReplyTools
from jarvis_core.theme_tools import THEME_STATUS, THEME_TOOL, ThemeTools, theme_receipt_summary
from jarvis_core.tool_discovery import ToolDiscovery, fit_model_tool_specs
from jarvis_core.tools import ApprovalAuthority, ToolCatalog, ToolError, current_tool_operation
from jarvis_core.tts_tools import TTS_TOOL, TTSTools
from jarvis_core.web import WebError, WebFetchTools, configure_bundled_tls
from jarvis_core.web_search_tools import WEB_SEARCH_RECEIPT_BYTES, WEB_SEARCH_TOOL, WebSearchTools
from jarvis_core.workspace import WorkspaceError, WorkspaceTools

_BASE = {"session_id", "temporary"}
_TELEGRAM_APPROVAL_TOOLS = TELEGRAM_DELIVERY_TOOLS | {MESSAGE}
_TERMINAL = {"completed", "failed", "cancelled", "interrupted"}


def _params(params: dict, allowed: set[str], required: set[str] | None = None) -> None:
    if not isinstance(params, dict) or set(params) - allowed or (required or set()) - set(params):
        raise RpcError(-32602, "Los parámetros de la solicitud no son válidos.")


def _session(record: SessionRecord) -> dict:
    return {
        "session_id": record.ref.session_id,
        "temporary": record.ref.temporary,
        "title": record.title,
        "archived": record.archived,
        "agent_id": record.agent_id,
        "parent_session_id": record.parent_session_id,
    }


class _ProviderAdapter:
    def __init__(self, service: JarvisService) -> None:
        self.service = service
        self.bridge = CodexBridge(
            service.provider,
            prepare=service._prepare_turn,
            on_event=service._event,
            on_thread=service._bind_thread,
            on_turn_closed=service._provider_turn_closed,
            take_tool_image=service._take_tool_image,
            take_tool_text=service.product.take_ephemeral,
        )

    async def next_step(self, context: RunContext):
        service = self.service
        service._active_ref.set(service._refs[context.run_id])
        service.activate_product_run(context.run_id)
        if service.host_tools.get(context.run_id) is not None:
            service._memory_run_id.set(context.run_id)
            return service.host_tools.next_step(context)
        epoch = service._provider_epochs[context.run_id]
        token = service._provider_context.set(epoch)
        try:
            service.provider_choice.assert_current(epoch)
            if context.run_id in service.session_sends.linked_runs:
                result = await self.bridge.next_step(context)
                service._assert_run_client(context.run_id)
                service.provider_choice.assert_current(epoch)
                return result
            hook = service.extension_hooks.before(context)
            if hook is not None:
                return hook
            result = await self.bridge.next_step(service.extension_hooks.model_context(context))
            if isinstance(result, FinalAnswer):
                result = service.extension_hooks.after(context, result)
            service.provider_choice.assert_current(epoch)
            return result
        except (
            CodexError,
            ConfigError,
            WorkspaceError,
            ProfileError,
            SkillError,
            PluginError,
            PrivateJsonError,
            ProviderChoiceError,
            MemoryError,
            MemoryIntelligenceError,
            MemoryPolicyError,
            EngineError,
            ArtifactError,
            AutomationFlowError,
            MediaError,
        ) as error:
            service._errors[context.run_id] = str(error)
            if isinstance(error, LocalContextRejected):
                service._undispatched.add(context.run_id)
            raise
        finally:
            service._provider_context.reset(token)

    async def cleanup(self, context: RunContext) -> None:
        try:
            if self.service.host_tools.get(context.run_id) is None:
                await self.bridge.cleanup(context)
        finally:
            self.service.native_tools.clear_run(context.run_id)
            self.service.media_tools.clear_run(context.run_id)
            self.service._active_ref.set(None)
            self.service._memory_run_id.set(None)


class _ApprovalGate:
    def __init__(self, service: JarvisService) -> None:
        self.service = service

    def discard(self, operation, grant):
        self.service.authority.discard(operation, grant)

    async def request(self, operation, cancellation):
        with self.service.profile_gate.admit("run.approval_wait", mutating=True, closing=True):
            return await self._request(operation, cancellation)

    async def _request(self, operation, cancellation):
        ref = self.service._refs[operation.run_id]
        self.service.store.set_run_status(ref, operation.run_id, "waiting_approval")
        try:
            if operation.tool_name == SESSIONS_YIELD_TOOL:
                self.service.session_yields.begin_review(operation)
            return await self.service.authority.request(operation, cancellation,
                on_pending=lambda view: self.service._decide_remembered(operation, view))
        finally:
            record = self.service.store.get_run(ref, operation.run_id)
            if record.status == "waiting_approval" and not cancellation.is_set():
                self.service.store.set_run_status(ref, operation.run_id, "running")


class JarvisService(SessionWorkspaceMixin, ProductManagementAPI,
                    TelegramManagementAPI, ManagementAPI, DelegationAPI, AutomationAPI,
                    AutomationEventsAPI, MediaManagementAPI,
                    ExtensionManagementAPI, MCPNetworkManagementAPI):
    def __init__(self, directory: Path, provider: CodexClient, *,
                 profile_lease: ProfileLease | None = None,
                 bootstrap_public_key: str | None = None,
                 bundled_model_source: Path | None = None) -> None:
        self.profile_lease = profile_lease or ProfileLease.acquire(directory)
        self.profile_lease.assert_current()
        if self.profile_lease.root != directory:
            raise HostProfileError("profile_directory_mismatch")
        try:
            self.profile_lease.check_bootstrap_ready()
            self.client_authority = ClientAuthority(directory, bootstrap_public_key=(
                bootstrap_public_key or os.environ.get("JARVIS_RPC_BOOTSTRAP_PUBLIC_KEY")))
            self._bundled_model_source = bundled_model_source
            self._initialize(directory, provider)
        except BaseException:
            for name in ("schedule_store", "memory", "store"):
                resource = getattr(self, name, None)
                if resource is not None:
                    resource.close()
            self.profile_lease.close()
            raise

    def _initialize(self, directory, provider):
        self.directory = directory
        if (self.profile_lease.admission is not None and isinstance(provider, CodexClient)
                and provider.directory != directory / "provider"):
            raise HostProfileError("profile_provider_override_forbidden")
        self.provider_choice = ProviderChoice(directory, self.profile_lease,
                                              self.profile_lease.admission)
        self._provider_context = ContextVar("jarvis_provider_epoch", default=None)
        self._provider_steer_guard = ContextVar("jarvis_provider_steer_guard", default=None)
        self._provider_epochs = {}
        self._provider_account_generation = 0
        self._provider_transition = None
        self._memory_run_id = ContextVar("jarvis_memory_run", default=None)
        self._memory_leases = {}
        self._memory_epochs = {}
        if isinstance(provider, CodexClient):
            provider.before_io = self._provider_io
            provider.child_custody = self.profile_lease.child_custody_fds
            provider.on_account_revoked = self._provider_account_revoked
        self.maintenance_coordinator = None
        self._run_writers = {}
        self._run_clients = {}
        self.service_restart = ServiceRestart(self)
        self.profile_gate = ServiceProfileGate(
            self.profile_lease, blockers=lambda: service_blockers(self),
            fingerprint=lambda: service_fingerprint(self),
        )
        self.profile_gate.service = self
        self.store = StateStore(
            directory / "jarvis.sqlite3", limits=StateLimits(max_json_bytes=512000)
        )
        self.provider = provider
        self._handles: dict[str, RunHandle] = {}
        self._refs: dict[str, SessionRef] = {}
        self._errors: dict[str, str] = {}
        self._undispatched: set[str] = set()
        self._observers: set[asyncio.Task] = set()
        self._settlers: dict[str, asyncio.Task] = {}
        self.initialize_delegation()
        self._closing = False
        self._workspace_recovery_required = False
        self._maintenance = False
        self._close_task: asyncio.Task | None = None
        self._retiring_sessions: set[SessionRef] = set()
        self._run_fingerprints: dict[str, str] = {}
        self.process_tools = None
        self._active_ref: ContextVar[SessionRef | None] = ContextVar(
            "jarvis_run_scope", default=None
        )
        self.config = ProfileConfig(directory)
        self.agent_profiles = ProfilesStore(directory / "profiles")
        self.skills = SkillsStore(directory / "profiles")
        self.plugins = PluginsStore(directory / "profiles")
        self.schedule_store = ScheduleStore(
            directory / "schedules.sqlite3",
            limits=SchedulerLimits(max_schedules=32, max_prompt_bytes=8000),
        )
        self.scheduler = Scheduler(self.schedule_store, self._dispatch_schedule, close_timeout=10)
        self._continuation_runs = {}
        self.continuation_tools = AutomationContinuationTools(self)
        self.session_sends = SessionSendTools(self)
        self.session_yields = SessionYieldTools(self)
        self.summaries = SessionSummaries(self)
        self.exports = ConversationExports(self)
        self.agent_exchanges = AgentExchanges(self)
        self.authority = ApprovalAuthority()
        self.native_broker = NativeAutomationBroker(
            assert_owner=lambda owner: self.client_authority.lookup(owner, scope="owner"))
        self.automation_permissions = AutomationPermissions(directory)
        self.client_authority.on_revoke = self._client_revoked
        self.mcp = McpRegistry(directory / "mcp")
        self.mcp.child_custody = self.profile_lease.child_custody_fds
        self.mcp.credentials = self._mcp_credentials
        self.memory = MemoryStore(
            directory / "memory.sqlite3", limits=MemoryLimits(max_document_bytes=16000)
        )
        for name in ("store", "config", "agent_profiles", "skills", "plugins",
                     "schedule_store", "memory"):
            setattr(self, name, BoundProfileResource(
                getattr(self, name), self.profile_lease, self.profile_gate,
            ))
        self.scheduler.store = self.schedule_store
        self.web_tools = WebFetchTools()
        self._volatile_bindings: dict[str, str] = {}
        self._temporary_memory_scopes: dict[str, set[MemoryScope]] = {}
        self._configured_workspace = self.config.workspace
        self._workspace_path = (
            Path(self._configured_workspace)
            if self._configured_workspace
            else (ensure_private_directory(directory / "workspace"))
        )
        self.host_tools = HostToolRuns(self)
        self.initialize_product()
        self.extension_hooks = ExtensionHooks(self)
        self.initialize_automation_events(directory)
        self.initialize_media()
        self.pdf_tools = PdfTools(self)
        self.portals = SessionPortals(self)
        self.portal_tools = PortalTools(self)
        self.screen_tools = ScreenTools(self)
        from jarvis_core.mcp_product import McpProduct
        self.mcp_product = McpProduct(self)
        self.mcp.app_result_handler = self.mcp_product.capture_tool_result
        self.mcp.before_effect = self._mcp_effect_guard
        self.device_management = DeviceManagement(self)
        self.device_model_tools = DeviceModelTools(self)
        self.setup_assistant = SetupAssistant(self)
        self.secure_credentials = SecureCredentialTools(self)
        self.secrets = SecretManagement(self)
        self.subagent_controls = SubagentControls(self)
        self.theme_tools = ThemeTools(self)
        self.tts_tools = TTSTools(self)
        self.web_search_tools = WebSearchTools(self)
        self.telegram_conversations = TelegramConversationTools(self)
        self.telegram_messages = TelegramMessageTools(self)
        self._configure_tools()
        self.initialize_telegram()
        self.memory_intelligence = MemoryIntelligence(
            self, bundled_model_source=self._bundled_model_source
        )
        self.maintenance_coordinator = MaintenanceCoordinator(self, self.profile_gate)
        self.server = LocalRpcServer(
            directory, self.handlers(), max_frame_bytes=1024 * 1024,
            client_authority=self.client_authority,
            # Owner-only: these reach the provider SDK even though they mutate nothing.
            read_methods=(READ_RPCS - OWNER_READS - SETUP_RPCS - PORTAL_READ_RPCS
                          - SECRET_READ_RPCS) - {
                "service.status", "provider.models", "provider.limits", "clients.status",
                "sessions.compact_preview", "sessions.summary_plan", "sessions.summary_status",
                "sessions.export.review", "sessions.export.decide",
                "a2a.status", "a2a.review",
                "channels.status", THEME_STATUS, "themes.import.review", "themes.import.decide",
            },
            recover_stale=self.profile_lease.assert_current,
            client_control_guard=self._client_control_guard)

    @contextmanager
    def _client_control_guard(self, name):
        try:
            with self.profile_gate.admit(name, mutating=name != "clients.status"):
                yield
        except HostProfileError as error:
            raise RpcError(-32037, error.code) from None

    def _configure_tools(self) -> None:
        token = self._product_workspace_context.set(None)
        try:
            self._configure_default_tools()
        finally:
            self._product_workspace_context.reset(token)

    @staticmethod
    def _fresh_approval_required(name):
        return (name in {"workspace_patch", "telegram_send_attachment", AUTOMATIONS_TOOL,
                         DASHBOARD_TOOL, PDF_TOOL,
                         GITHUB_PUBLISH_TOOL, PORTAL_TOOL, SCREEN_TOOL, SESSIONS_TOOL,
                         SESSIONS_SEND_TOOL, SESSIONS_YIELD_TOOL, THEME_TOOL, TTS_TOOL,
                         WEB_SEARCH_TOOL}
                or name in _TELEGRAM_APPROVAL_TOOLS
                or name in SCOPED_FRESH_APPROVALS
                or name in DEVICE_FRESH_APPROVAL_TOOLS or name in TERMINAL_FRESH_APPROVALS
                or name in SESSION_GOAL_FRESH_APPROVALS or name in BROWSER_FRESH_APPROVALS
                or name in DESKTOP_SEQUENCE_TOOLS)

    def _operation_requires_fresh_approval(self, operation):
        return (self._fresh_approval_required(operation.tool_name)
                or operation.run_id in self._chat_flow_runs
                or operation.run_id in self._continuation_runs
                or operation.run_id in self.session_sends.steered_runs
                or self._is_delegation_review(operation)
                or (operation.tool_name == "media_inspect"
                    and self.media_tools.inspection_requires_fresh_approval(operation)))

    def _review_requires_fresh_approval(self, operation):
        # A second owner may approve this operation where allowed, but cannot
        # create a future grant that only the requesting client could revoke.
        requester = self._run_clients.get(operation.run_id)
        return (requester is None or requester != authenticated_client.get()
                or self._operation_requires_fresh_approval(operation))

    def _is_delegation_review(self, operation):
        return (operation.tool_name == SUBAGENTS_TOOL
                or self._delegation_depth(operation.run_id) == 2
                or (operation.tool_name == "agents_delegate"
                    and (operation.run_id in self._delegated_child_runs
                         or json.loads(operation.arguments_json).get("background") is True)))

    def _desktop_sequence_ref(self, run_id):
        if (not scoped_tools_allowed(self, run_id) or self.host_tools.get(run_id) is not None
                or self._run_clients[run_id] != self.native_broker.host_client
                or "desktop" not in self.native_broker.capabilities):
            return None
        return self._refs.get(run_id)

    def _configure_default_tools(self) -> None:
        self.workspace_tools = None
        self._workspace_error = None
        try:
            candidate = WorkspaceTools(self._workspace_path)
            identity = candidate.identity
            if (
                self._configured_workspace
                and self.config.workspace_identity is not None
                and self.config.workspace_identity != identity
            ):
                raise WorkspaceError("workspace_identity_changed")
            self.workspace_tools = candidate
        except (WorkspaceError, OSError) as error:
            self._workspace_error = (
                str(error) if isinstance(error, WorkspaceError) else ("workspace_unavailable")
            )
            identity = self.config.workspace_identity or (0, 0)
        self._workspace_id = hashlib.sha256(
            json.dumps(
                [
                    str(self._workspace_path),
                    *identity,
                ]
            ).encode()
        ).hexdigest()
        memory_tools = MemoryTools(self.memory, self._active_memory_scope,
                                   search=self._recall_tool_search)
        definitions = list(memory_tools.definitions())
        specs = list(memory_tools.specs())
        definitions.extend(self.web_tools.definitions())
        specs.extend(self.web_tools.specs())
        definitions.extend(self.pdf_tools.definitions())
        specs.extend(self.pdf_tools.specs())
        definitions.extend(self.portal_tools.definitions())
        specs.extend(self.portal_tools.specs())
        definitions.extend(self.screen_tools.definitions())
        specs.extend(self.screen_tools.specs())
        definitions.extend(self.delegation_tools.definitions())
        specs.extend(self.delegation_tools.specs())
        definitions.append(self.subagent_controls.definition())
        specs.append(self.subagent_controls.spec())
        definitions.append(self.theme_tools.definition())
        specs.append(self.theme_tools.spec())
        definitions.append(self.tts_tools.definition())
        specs.append(self.tts_tools.spec())
        definitions.append(self.web_search_tools.definition())
        specs.append(self.web_search_tools.spec())
        self.product_tools = ProductTools(self)
        definitions.extend(self.product_tools.definitions())
        specs.extend(self.product_tools.specs())
        for toolset in (ScopedTools(self), ToolDiscovery(self), self.device_model_tools,
                        self.setup_assistant,
                        SessionGoalTools(self), SessionAdminTools(self), self.session_sends,
                        self.session_yields,
                        self.continuation_tools,
                        self.secure_credentials,
                        self.secrets,
                        self.telegram_conversations, self.telegram_messages):
            definitions.extend(toolset.definitions())
            specs.extend(toolset.specs())
        self.native_tools = NativeAutomationTools(self.native_broker,
            scope=self._native_scope, guard=self._native_guard,
            permissions=self.automation_permissions, workspace=lambda: self.workspace_tools,
            recording_ref=self._desktop_sequence_ref)
        definitions.extend(self.native_tools.definitions())
        specs.extend(self.native_tools.specs())
        definitions.extend(self.media_tools.definitions())
        specs.extend(self.media_tools.specs())
        self.telegram_tools = TelegramReplyTools(self)
        definitions.extend(self.telegram_tools.definitions())
        specs.extend(self.telegram_tools.specs())
        if self.workspace_tools:
            definitions.extend(self.workspace_definitions(self.workspace_tools.definitions()))
            specs.extend(self.workspace_tools.specs())
            if self.process_tools is None:
                self.process_tools = ProcessTools(
                    self.workspace_tools, lambda: self._active_process_scope()
                )
                self.process_tools.child_custody = self.profile_lease.child_custody_fds
            definitions.extend(self.workspace_definitions(self.process_tools.definitions(),
                                                          process=True))
            specs.extend(self.process_tools.specs())
        definitions.extend(self.mcp.definitions())
        specs.extend(self.mcp.specs())
        definitions.extend(self.mcp_product.definitions())
        specs.extend(self.mcp_product.specs())
        self._mcp_signature = tuple(spec.name for spec in self.mcp.specs())
        self.catalog = ToolCatalog(definitions, specs, authority=self.authority)
        self._catalog_fingerprint = hashlib.sha256(
            json.dumps(
                [self._workspace_id, self.catalog.specs()],
                sort_keys=True,
            ).encode()
        ).hexdigest()
        adapter = _ProviderAdapter(self)
        self._adapter = adapter
        self.runtime = AgentRuntime(
            adapter,
            self.catalog.definitions(),
            approval_gate=_ApprovalGate(self),
            max_steps=32,
            cleanup=adapter.cleanup,
            execution_scope=self._execution_scope,
            on_tool_result=self._tool_result,
            before_start=self.before_run_start,
        )
        self.mcp_network_catalog_changed()

    def _memory_scope(self, ref: SessionRef) -> MemoryScope:
        scope = MemoryScope(
            self.store.get_session(ref).agent_id,
            self._workspace_id,
            ref.session_id if ref.temporary else None,
            ref.temporary,
        )
        if ref.temporary:
            self._temporary_memory_scopes.setdefault(ref.session_id, set()).add(scope)
        return scope

    def _provider_turn_closed(self, context: RunContext) -> None:
        handle = self._handles.get(context.run_id)
        if handle is not None:
            self._errors.setdefault(context.run_id, "provider_turn_closed")
            handle.cancel()

    def _provider_account_revoked(self) -> None:
        # A reviewed successor may be between settlement and dispatch, when
        # neither the old handles nor the successor's handle exists yet.
        self._provider_account_generation += 1
        self.summaries.revoke()
        # Cancel at the authority boundary while an approval or a tool can
        # still be pending. Runtime owns settlement and any uncertain receipt.
        for run_id, handle in tuple(self._handles.items()):
            if self.host_tools.get(run_id) is None and handle.cancel().accepted:
                self._errors[run_id] = "codex_login_required"

    def _client_revoked(self, client_id):
        self.service_restart.revoke(client_id)
        self.summaries.revoke(client_id)
        self.exports.revoke(client_id)
        self.agent_exchanges.revoke(client_id)
        self.product.revoked(client_id)
        self._media_client_revoked(client_id)
        self._telegram_client_revoked(client_id)
        self.mcp_product.client_revoked(client_id)
        self.mcp_network_client_revoked(client_id)
        self.device_management.client_revoked(client_id)
        self.portals.client_revoked(client_id)
        self.secrets.client_revoked(client_id)
        if getattr(self, "_scheduler_owner", None) == client_id:
            self.scheduler._stop.set()
            self.scheduler._wake.set()
        if getattr(self, "_automation_runner_owner", None) == client_id:
            self.automation_runner._stop.set()
            self.automation_runner.wake()
        if getattr(self, "_automation_webhook_owner", None) == client_id:
            self.automation_webhook.revoke()
        for run_id, owner in tuple(self._run_clients.items()):
            if owner != client_id:
                continue
            handle = self._handles.get(run_id)
            ref = self._refs.get(run_id)
            if ref is not None:
                self.authority.revoke(ref.session_id)
            if handle is not None:
                self._errors[run_id] = "client_revoked"
                handle.cancel()

    def _assert_run_client(self, run_id):
        self.product.guard_run(run_id)
        if self._delegation_depth(run_id) == 2:
            self._assert_nested_lineage(run_id)
        guard = self._automation_run_guards.get(run_id)
        if guard is not None:
            guard()
        owner = self._run_clients.get(run_id)
        if owner is not None:
            self.client_authority.lookup(owner, scope="owner")

    def _mcp_effect_guard(self):
        operation = current_tool_operation()
        self._assert_run_client(operation.run_id)
        plan = self.host_tools.get(operation.run_id)
        if plan is not None:
            plan.guard()
        else:
            self.extension_hooks.is_hook(operation)

    def _mcp_credentials(self, server_id, resource):
        spec = ServerSpec(**next(s for s in self.config.server_specs
                                if s["server_id"] == server_id))
        return self.mcp_network_credentials(spec) if spec.oauth is not None else None

    async def _mcp_authorization_changed(self, server_id):
        # A new account/grant must never inherit a view of the previous peer.
        # Disconnect withdraws bindings before its first await and preserves
        # uncertainty of any in-flight remote effect; it never repeats it.
        self.mcp_product.server_revoked(server_id)
        entry = self.mcp._entries.get(server_id)
        names = {binding.public_name for binding in entry.bindings} if entry else set()
        for run_id, handle in tuple(self._handles.items()):
            plan = self.host_tools.get(run_id)
            if plan is not None and (plan.proposal.tool_name in names
                    or plan.proposal.arguments.get("server_id") == server_id):
                handle.cancel()
        await self.mcp.disconnect(server_id)
        if not self._handles:
            self._refresh_mcp_catalog()
        self.mcp_network_catalog_changed()

    @contextmanager
    def _execution_scope(self, operation, grant):
        with self.profile_gate.admit("run.effect", mutating=True, closing=True):
            self._assert_run_client(operation.run_id)
            self.provider_choice.assert_current(self._provider_epochs[operation.run_id])
            plan = self.host_tools.get(operation.run_id)
            if plan is not None:
                plan.guard()
            elif not self.extension_hooks.is_hook(operation):
                self._adapter.bridge.assert_can_execute(operation.run_id)
            with self.authority.execution_scope(operation, grant):
                yield

    def _active_memory_scope(self) -> MemoryScope:
        ref = self._active_ref.get()
        if ref is None:
            raise ValueError("memory_run_scope_required")
        return self._memory_scope(ref)

    def _active_process_scope(self) -> str:
        ref = self._active_ref.get()
        if ref is None:
            raise ValueError("process_run_scope_required")
        self.store.get_session(ref)
        return ref.session_id

    async def _recall_tool_search(self, scope, query, *, mode, limit):
        ref = self._active_ref.get()
        if ref is None or scope != self._memory_scope(ref):
            raise MemoryError("memory_run_scope_required")
        if mode == "lexical":
            return self.memory.search(scope, query, limit=limit)
        client = self._run_clients.get(self._memory_run_id.get())
        return await self.memory_intelligence.search(ref, client, query, mode=mode, limit=limit)

    @profile_callback("run.event")
    def _event(self, context: RunContext, kind: str, payload: dict) -> None:
        # Only the signed decision handler can emit attribution evidence.
        if kind in {"approval.decision_requested", "approval.decision_recorded"}:
            raise StateError("reserved_event_kind")
        if kind in {"usage.final", "usage.update"}:
            tokens = payload.get("run_total_tokens")
            if type(tokens) is int and 0 <= tokens <= 2**53 - 1:
                self.product.observe_usage(context.run_id, tokens, final=kind == "usage.final")
        if kind in {"answer.delta", "tool.requested"}:
            self.provider_choice.assert_current(self._provider_epochs[context.run_id])
        self.store.append_event(self._refs[context.run_id], context.run_id, kind, payload)

    @staticmethod
    def _receipt(result: ToolResult) -> dict:
        raw = result.output.encode()
        preview = raw
        if result.tool_name in {DASHBOARD_READ_TOOL, DASHBOARD_TOOL, THEME_TOOL} and raw:
            project = (theme_receipt_summary if result.tool_name == THEME_TOOL
                       else dashboard_receipt_summary)
            preview = json.dumps(project(json.loads(raw)), separators=(",", ":")).encode()
        if result.tool_name == AUTOMATIONS_TOOL and raw:
            details = json.loads(raw)
            summary = automation_receipt_summary(details)
            if summary != details or len(raw) > AUTOMATION_RECEIPT_BYTES:
                preview = json.dumps(summary, ensure_ascii=False, separators=(",", ":")).encode()
        if result.tool_name == SESSIONS_TOOL and raw:
            details = json.loads(raw)
            preview = json.dumps({"action": details["action"],
                                  "session_count": len(details.get("sessions", []))},
                                 separators=(",", ":")).encode()
        if result.tool_name in {SESSIONS_SEND_TOOL, SESSIONS_YIELD_TOOL} and raw:
            details = json.loads(raw)
            preview = json.dumps({key: value for key, value in details.items()
                                  if key not in {"reply", "target"}},
                                 separators=(",", ":")).encode()
        if result.tool_name == SKILL_WORKSHOP_TOOL and raw:
            summary = workshop_receipt_summary(json.loads(raw))
            preview = json.dumps(summary, ensure_ascii=False, separators=(",", ":")).encode()
        if result.tool_name == PORTAL_LIST_TOOL and len(raw) > PORTAL_RECEIPT_BYTES:
            # A list of up to four full manifests can exceed the preview budget.
            # Preserve every ID in order, without producing a partial descriptor.
            ids = [row["portal_id"] for row in json.loads(raw)["portals"]]
            preview = json.dumps({"portal_ids": ids}, separators=(",", ":")).encode()
        private_field = {"desktop_sequence": "plan", TURN_NAME: "reply_text",
                         SCREEN_TOOL: "screen", SECRETS_TOOL: "references"}.get(result.tool_name)
        if private_field is not None and raw:
            try:
                metadata = json.loads(raw)
            except ValueError:
                metadata = None
            if not isinstance(metadata, dict):
                preview = b""
            elif private_field in metadata:
                metadata.pop(private_field)
                preview = json.dumps(metadata, ensure_ascii=False, separators=(",", ":")).encode()
        # Retain the exact work and attachment identities in the durable log.
        limit = {
            AUTOMATIONS_TOOL: AUTOMATION_RECEIPT_BYTES,
            DASHBOARD_READ_TOOL: 1024,
            DASHBOARD_TOOL: 1024,
            THEME_TOOL: 1024,
            NODES_TOOL: 768,
            PDF_TOOL: 3072,
            PORTAL_TOOL: PORTAL_RECEIPT_BYTES,
            PORTAL_LIST_TOOL: PORTAL_RECEIPT_BYTES,
            SKILL_WORKSHOP_TOOL: WORKSHOP_RECEIPT_BYTES,
            WEB_SEARCH_TOOL: WEB_SEARCH_RECEIPT_BYTES,
        }.get(result.tool_name, 1536 if result.tool_name in BROWSER_FRESH_APPROVALS else 512)
        return {
            **asdict(result),
            "output": preview[:limit].decode("utf-8", errors="ignore"),
            "output_sha256": hashlib.sha256(raw).hexdigest(),
            "output_bytes": len(raw),
            "output_truncated": preview != raw or len(preview) > limit,
        }

    def _tool_result(self, context: RunContext, result: ToolResult) -> None:
        self.host_tools.capture(context, result)
        self._event(context, "tool.completed", {"receipt": self._receipt(result)})

    @profile_callback("run.model_control")
    def _model_control_scope(self, name):
        operation = current_dispatch_operation()
        if operation is None or operation.tool_name != name:
            raise ValueError("model_control_scope_unavailable")
        handle = self._handles.get(operation.run_id)
        if (handle is None or handle.session_id != operation.session_id
                or name not in handle.offered_tools
                or self.host_tools.get(operation.run_id) is not None):
            raise ValueError("model_control_scope_unavailable")
        self._assert_run_client(operation.run_id)
        self.provider_choice.assert_current(self._provider_epochs[operation.run_id])
        self._adapter.bridge.assert_can_execute(operation.run_id)
        return operation, handle

    def _model_tool_specs(self, run_id, offered=None):
        specs = []
        current_mcp = {spec.name for spec in self.mcp.specs()}
        collector = self.delegation_tools.structured
        wait_allowed = self._delegation_wait_allowed(run_id)
        for spec in self.catalog.specs():
            name = spec["name"]
            if ((offered is not None and name not in offered)
                    or name in {"mcp_app_resource", "terminal_open"}
                    or (name == "telegram_send_attachment"
                        and run_id not in self._telegram_run_context)
                    or (name in self._mcp_signature and name not in current_mcp)
                    or not self.mcp.model_visible(name)):
                continue
            if name in SCOPED_TOOL_NAMES and not scoped_tools_allowed(self, run_id):
                continue
            if name == SKILL_WORKSHOP_TOOL and not workshop_allowed(self, run_id):
                continue
            if name == THEME_TOOL and not self.theme_tools.allowed(run_id):
                continue
            if name == TTS_TOOL and not self.tts_tools.allowed(run_id):
                continue
            if name == WEB_SEARCH_TOOL and not self.web_search_tools.allowed(run_id):
                continue
            if name in {"agents_wait", SUBAGENTS_TOOL} and not wait_allowed:
                continue
            if (name == "agents_delegate" and run_id in self._delegated_child_runs
                    and not self._nested_delegation_allowed(run_id)):
                continue
            if name == "agents_delegate":
                self.delegation_tools.scope_background(run_id, spec, wait_allowed)
            if name == AUTOMATIONS_TOOL:
                spec = self.continuation_tools.for_run(run_id, spec)
                if spec is None:
                    continue
            if name in DEVICE_MODEL_TOOL_NAMES and not device_model_tools_allowed(self, run_id):
                continue
            if name == NODES_TOOL and not node_effects_allowed(self, run_id):
                continue
            if name == SETUP_TOOL and not setup_tool_allowed(self, run_id):
                continue
            if name == PDF_TOOL and not pdf_download_allowed(self, run_id):
                continue
            if name in PORTAL_MODEL_TOOLS and not portal_tools_allowed(self, run_id):
                continue
            if name == SCREEN_TOOL and not screen_tools_allowed(self, run_id):
                continue
            if (name in {SESSIONS_TOOL, SESSIONS_SEND_TOOL}
                    and not sessions_tool_allowed(self, run_id)):
                continue
            if name == SESSIONS_SEND_TOOL and run_id in self.session_sends.steered_runs:
                continue
            if name == SESSIONS_YIELD_TOOL and not self.session_yields.allowed(run_id):
                continue
            if name == SECRETS_TOOL and not secrets_tool_allowed(self, run_id):
                continue
            if name in DESKTOP_SEQUENCE_TOOLS and self._desktop_sequence_ref(run_id) is None:
                continue
            if name in TERMINAL_MODEL_TOOLS and not terminal_model_tools_allowed(self, run_id):
                continue
            if name == GITHUB_CREDENTIAL_TOOL and not github_credential_tool_allowed(
                    self, run_id):
                continue
            if name in SESSION_GOAL_TOOL_NAMES and not session_goal_tools_allowed(self, run_id):
                continue
            if (name in (TELEGRAM_CONVERSATION_TOOLS | TELEGRAM_MESSAGE_TOOLS)
                    and not telegram_conversations_allowed(self, run_id)):
                continue
            if name == "structured_output":
                if run_id not in collector.collectors:
                    continue
                spec["description"] = collector.describe(run_id)
            specs.append(spec)
        return specs

    @profile_callback("run.prepare")
    def _prepare_turn(self, context: RunContext) -> Awaitable[dict]:
        # The synchronous outer admission also rejects a callback captured
        # before an exclusive host cut. The inner admission owns every await.
        return self._prepare_memory_turn(context)

    @profile_background("run.prepare.memory")
    async def _prepare_memory_turn(self, context: RunContext) -> dict:
        from jarvis_core.context_budget import prepare_history

        self._assert_run_client(context.run_id)
        self.provider_choice.assert_current(self._provider_epochs[context.run_id])
        ref = self._refs[context.run_id]
        if self.config.workspace != self._configured_workspace:
            raise ConfigError("workspace_configuration_changed_restart")
        self._assert_workspace_current()
        if self.store.get_run(ref, context.run_id).status == "queued":
            self.store.set_run_status(ref, context.run_id, "running")
        session = self.store.get_session(ref)
        profile = self.agent_profiles.get(session.agent_id)
        skills = self.skills.context(session.agent_id)
        extensions = self.plugins.context(session.agent_id, max_bytes=8000)
        memory_scope = self._memory_scope(ref)
        client = self._run_clients.get(context.run_id)
        lease = None
        if client is not None and context.run_id not in self.session_sends.linked_runs:
            lease = await self.memory_intelligence.prepare_recall(context, ref, client)
            self._assert_run_client(context.run_id)
            self.provider_choice.assert_current(self._provider_epochs[context.run_id])
            self._assert_workspace_current()
            self._memory_leases[context.run_id] = lease
        memory_epoch = self.memory.binding_epoch(memory_scope)
        self._memory_epochs[context.run_id] = memory_epoch
        self._memory_run_id.set(context.run_id)
        tool_specs = self._model_tool_specs(context.run_id, context.offered_tools)
        frozen = self.session_yields.successor_history.get(context.run_id)
        handoff_fingerprint = ([] if frozen is None else ["jarvis.session_yield.v1", frozen])
        fingerprint = hashlib.sha256(
            json.dumps(
                [
                    self._catalog_fingerprint,
                    self._workspace_id,
                    profile.fingerprint,
                    skills.fingerprint,
                    extensions["fingerprint"],
                    tool_specs,
                    memory_epoch,
                    lease.fingerprint if lease is not None else None,
                    self._media_session_fingerprint(ref),
                    *handoff_fingerprint,
                ]
            ).encode()
        ).hexdigest()
        self._run_fingerprints[context.run_id] = fingerprint
        matches = (
            self._volatile_bindings.get(ref.session_id) == fingerprint
            if ref.temporary
            else self.config.binding_matches(
                ref.session_id,
                fingerprint,
            )
        )
        thread_id = session.provider_thread_id if matches and frozen is None else None
        context_text = "" if frozen is not None else "\n".join(piece for piece in (
            self._media_context(context.run_id, ref), skills.text, extensions["text"]) if piece)
        if len(context_text.encode()) > 16000:
            context_text = (context_text.encode()[:15900].decode("utf-8", errors="ignore")
                            + "\n[Contexto externo truncado por el presupuesto del turno.]")
        history = []
        if thread_id is None:
            history, budget = prepare_history(
                self.store, ref, run_id=context.run_id, frozen=frozen,
                message=context.message, tool_specs=tool_specs, instructions=profile.instructions,
                memory_context=lease.text if lease is not None else "", context_data=context_text,
            )
            if history and frozen is None:
                self._event(
                    context, "context.restored", {"messages": len(history), "budget_bytes": budget}
                )
        result = {
            "thread_id": thread_id,
            "temporary": ref.temporary,
            "tool_specs": tool_specs,
            "history": history,
            "instructions": profile.instructions,
            "context_data": context_text,
        }
        if lease is not None and lease.text:
            result["memory_context"] = lease.text
        return result

    def _assert_workspace_current(self) -> None:
        current = WorkspaceTools(self._workspace_path)
        if self.workspace_tools is None or current.identity != self.workspace_tools.identity:
            raise WorkspaceError("workspace_identity_changed")

    @profile_callback("run.bind")
    def _bind_thread(self, context: RunContext, thread_id: str) -> None:
        self.provider_choice.assert_current(self._provider_epochs[context.run_id])
        ref = self._refs[context.run_id]
        self.store.set_provider_thread(ref, thread_id)
        if ref.temporary:
            self._volatile_bindings[ref.session_id] = self._run_fingerprints[context.run_id]
        else:
            self.config.bind(ref.session_id, self._run_fingerprints[context.run_id])

    def handlers(self) -> dict[str, Callable[[dict], Awaitable[dict]]]:
        methods = {
            "service.status": self.status,
            "service.local_status": self.local_status,
            "provider.login": self.login,
            "provider.logout": self.logout,
            "provider.models": self.list_models,
            "provider.limits": self.read_limits,
            "sessions.create": self.create_session,
            "sessions.list": self.list_sessions,
            "sessions.update": self.update_session,
            "sessions.delete": self.delete_session,
            "sessions.messages": self.messages,
            "runs.start": self.start_run,
            "runs.get": self.get_run,
            "runs.cancel": self.cancel_run,
            "events.poll": self.events,
            "runs.list": self.list_runs,
            "tools.list": self.list_tools,
            "workspace.get": self.get_workspace,
            "workspace.set": self.set_workspace,
            "approvals.list": self.list_approvals,
            "approvals.decide": self.decide_approval,
            "approvals.revoke": self.revoke_approvals,
            "memory.list": self.list_memory,
            "memory.search": self.search_memory,
            "memory.resolve": self.resolve_memory,
            "mcp.list": self.list_mcp,
            "mcp.add": self.add_mcp,
            "mcp.connect": self.connect_mcp,
            "mcp.disconnect": self.disconnect_mcp,
            "mcp.remove": self.remove_mcp,
        }
        methods.update(self.management_handlers())
        methods.update(self.summaries.handlers())
        methods.update(self.exports.handlers())
        methods.update(self.agent_exchanges.handlers())
        methods.update(self.product_handlers())
        methods.update(self.telegram_handlers())
        methods.update(self.delegation_handlers())
        methods.update(self.automation_handlers())
        methods.update(self.automation_event_handlers())
        methods.update(self.media_handlers())
        methods.update(self.memory_intelligence.handlers())
        methods.update(self.extension_handlers())
        methods.update(self.mcp_product.handlers())
        methods.update(self.mcp_network_handlers())
        methods.update(self.device_management.handlers())
        methods.update(self.setup_assistant.handlers())
        methods.update(self.portals.handlers())
        methods.update(self.secrets.handlers())
        methods[THEME_STATUS] = self.theme_tools.status
        methods["themes.import.review"] = self.theme_tools.imports.review
        methods["themes.import.decide"] = self.theme_tools.imports.decide

        recovery_methods = {"service.status", "setup.workspace.result", "setup.workspace.decide"}

        def safe(name, callback, *, closing=False):
            async def invoke(params):
                workspace_token = self._product_workspace_context.set(None)
                try:
                    # Keep the original receipt readable without binding a chat
                    # or opening the profile for new work during recovery.
                    recovery = (self._workspace_recovery_required and name in recovery_methods
                                and "session_id" not in params and self._close_task is None)
                    with self.profile_gate.admit(name, mutating=name not in READ_RPCS,
                                                 closing=closing or recovery):
                        identity = authenticated_client.get()
                        if identity is not None and name.startswith("telegram."):
                            self.secrets.telegram_owner(identity)
                        if (identity is not None and not self.product.enabled
                                and ("session_id" in params
                                     or name in {"sessions.list", "sessions.create"})):
                            self.product.resume_memberships(identity)
                        # Previews and exports validate ownership. Generic workspace
                        # binding would claim an unbound chat even on a read.
                        if (name != "sessions.compact_preview"
                                and not name.startswith("sessions.summary_")
                                and not name.startswith("sessions.export.")
                                and not name.startswith("a2a.")
                                and self.product.enabled and identity is not None
                                and "session_id" in params and not name.startswith("product.")):
                            ref = self._ref(params)
                            self.product.check_access(identity, ref,
                                                       write=name not in READ_RPCS)
                            workspace = self.bind_product_workspace(identity, ref)
                            if workspace:
                                self._product_workspace_context.set(workspace)
                        response = await callback(params)
                        # A membership/key can be revoked while a bounded read
                        # awaits Git/network I/O. Never release its result under
                        # the authority that was valid only before that await.
                        if identity is not None:
                            self.client_authority.lookup(identity)
                            if (self.product.enabled and "session_id" in params
                                    and not name.startswith("sessions.summary_")
                                    and name not in {
                                        "sessions.delete", "sessions.compact_preview",
                                    }):
                                self.product.check_access(identity, self._ref(params),
                                                           write=name not in READ_RPCS)
                        return response
                except (HostProfileError, ProviderChoiceError) as error:
                    raise RpcError(-32037, error.code) from None
                except ClientIdentityError:
                    raise RpcError(-32003, "Este cliente no posee el permiso requerido.") from None
                except (MemoryIntelligenceError, MemoryPolicyError, EngineError,
                        ArtifactError) as error:
                    code = getattr(error, "code", "memory_intelligence_unavailable")
                    if "changed" in code or "conflict" in code:
                        message = "La memoria cambió. Actualiza y revisa de nuevo."
                    elif "cleanup" in code or "unknown" in code:
                        message = "El cierre de memoria sigue pendiente. Consulta su estado."
                    elif code in {"missing_model", "unavailable_runtime"}:
                        message = "Prepara el modelo local desde Uso automático de la memoria."
                    elif "capacity" in code:
                        message = "La consulta o el índice excede el límite de memoria local."
                    else:
                        message = "No se pudo completar la operación de memoria local."
                    raise RpcError(-32038, message) from None
                except StateError as error:
                    raise RpcError(-32010, error.code) from None
                except (ProductInteractionError, CoordinationError, ProjectError) as error:
                    raise RpcError(-32041, error.code) from None
                except PortalError:
                    raise RpcError(-32011, "El cierre del portal sigue pendiente.") from None
                except CodexError as error:
                    raise RpcError(-32020, str(error)) from None
                except TelegramError as error:
                    raise RpcError(-32036, error.code) from None
                except MediaError as error:
                    raise RpcError(-32039, error.code) from None
                except (ProfileError, SkillError, PluginError,
                        PrivateJsonError, SchedulerError, AutomationFlowError) as error:
                    raise RpcError(-32035, str(error)) from None
                except (ConfigError, WorkspaceError, ToolError, McpRegistryError) as error:
                    message = (
                        "La configuración pudo cambiar, pero no se confirmó su guardado. "
                        "Reinicia Jarvis antes de ejecutar herramientas."
                        if "uncertain" in str(error)
                        else "No se pudo aplicar la configuración o decisión de herramienta."
                    )
                    raise RpcError(-32030, message) from None
                except MemoryError as error:
                    message = (
                        "La cita ya no coincide con la memoria actual. Actualiza la búsqueda."
                        if "citation" in error.code or "generation" in error.code
                        else "No se pudo consultar la memoria local de esta carpeta."
                    )
                    raise RpcError(-32031, message) from None
                finally:
                    self._product_workspace_context.reset(workspace_token)

            return invoke

        cleanup_methods = {"automation.poll", "automation.complete", "automation.detach",
                           "automation.status"}
        handlers = {name: safe(name, callback, closing=name in cleanup_methods)
                    for name, callback in methods.items()}
        # These fixed native controls own their admission and background jobs.
        # Status/decision/cancel must remain available while a cut excludes every
        # pre-existing handler. They cannot expose a model tool or touch stores.
        if self.maintenance_coordinator is not None:
            handlers.update(self.maintenance_coordinator.handlers())
        handlers.update(self.service_restart.handlers())
        return handlers

    def _ref(self, params: dict) -> SessionRef:
        # Mode is validated against a real session. No client metadata is trusted
        # as a replacement for that lookup or for a durable provider binding.
        ref = SessionRef(params.get("session_id"), params.get("temporary", False))
        self.store.get_session(ref)
        return ref

    def _busy(self, ref: SessionRef) -> bool:
        return self._run_busy(ref) or self.summaries.busy(ref)

    def _run_busy(self, ref: SessionRef) -> bool:
        return ref in self._retiring_sessions or any(value == ref for value in self._refs.values())

    async def status(self, params: dict) -> dict:
        _params(params, set())
        provider = {"connected": False, "mode": None}
        if not self._closing and self._provider_transition is None and self.provider_choice.allowed:
            epoch = self.provider_choice.epoch()
            token = self._provider_context.set(epoch)
            try:
                value = await self.provider.account_status()
                self.provider_choice.assert_current(epoch)
                provider = value
            except ProviderChoiceError:
                # A late account/read may not revive a locally revoked choice.
                provider = {"connected": False, "mode": None}
            except CodexError as error:
                # A disconnected selected SDK must not disable local memory.
                # Recheck authority after its await; never choose another SDK.
                self.profile_lease.assert_current()
                owner = authenticated_client.get()
                if owner is not None:
                    self.client_authority.lookup(owner, scope="owner")
                provider = {"connected": False, "mode": None}
                try:
                    self.provider_choice.assert_current(epoch)
                except ProviderChoiceError:
                    pass
                else:
                    code = str(error)
                    provider["error_code"] = (code if re.fullmatch(r"codex_[a-z0-9_]{1,80}", code)
                                              else "codex_unavailable")
            finally:
                self._provider_context.reset(token)
        return {
            "ready": not self._closing,
            "provider": provider,
            "capabilities": {
                "chat": True,
                "sessions": True,
                "temporary_sessions": True,
                "streaming": True,
                "cancellation": True,
                "tools": True,
                "memory": True,
                "memory_mode": "local_lexical",
                "memory_search_modes": ["lexical", "semantic_local", "hybrid_local"],
                "memory_intelligence": True,
                "mcp": True,
                "agents": True,
                "skills": True,
                "schedules": True,
                "telegram": True,
                "web_fetch": True,
                "processes": self.process_tools.status()
                if self.process_tools
                else {"available": False},
                "baseline_complete": False,
            },
        }

    async def list_tools(self, params: dict) -> dict:
        _params(params, set())
        if not self._handles and not self._maintenance:
            self._refresh_mcp_catalog()
        definitions = {tool.name: tool for tool in self.catalog.definitions()}
        return {
            "tools": [
                {
                    "name": spec["name"],
                    "description": spec["description"],
                    "input_schema": spec["inputSchema"],
                    "requires_confirmation": definitions[spec["name"]].requires_confirmation,
                }
                for spec in self.catalog.specs()
            ]
        }

    def _workspace_value(self) -> dict:
        selected = self._current_product_workspace()
        return {
            "path": str(self._workspace_path),
            "available": self.workspace_tools is not None,
            "private_default": (selected.path == self.directory / "workspace" if selected
                                else self._configured_workspace is None),
            "error": (
                "La carpeta no está disponible o cambió de identidad. Selecciónala de nuevo."
                if self._workspace_error and selected is None
                else None
            ),
        }

    async def get_workspace(self, params: dict) -> dict:
        _params(params, _BASE)
        return {"workspace": self._workspace_value()}

    async def set_workspace(self, params: dict) -> dict:
        _params(params, _BASE | {"path"}, {"path"})
        if self.product.enabled and "session_id" in params:
            ref, _, actor = self.product.context(params)
            self.product._idle(ref)
            tools = self.product_admit_workspace(params["path"])
            from jarvis_core.product_management import workspace_key
            workspace_id = workspace_key(tools)
            rows = self.product.coordination.list_workspaces(actor.client_id,
                                                             temporary=ref.temporary)
            if not any(row["workspace_id"] == workspace_id for row in rows):
                self.product.coordination.register_workspace(actor.client_id,
                    workspace_id=workspace_id, name=tools.root.name, path=tools.root,
                    temporary=ref.temporary)
            binding = self.product.binding(actor.client_id, ref)
            self.authority.revoke(ref.session_id)
            self.agent_exchanges.revoke(ref=ref)
            self.automation_permissions.clear_session(ref.session_id)
            self.product.coordination.bind_session(actor.client_id, ref,
                workspace_id=workspace_id, expected_revision=binding["revision"],
                group=binding["group"], pinned=binding["pinned"])
            self._product_workspace_context.set(self.bind_product_workspace(actor.client_id, ref))
            return {"workspace": self._workspace_value()}
        self._assert_profile_workspace_idle()
        await self._change_profile_workspace(self._profile_workspace_candidate(params["path"]))
        return {"workspace": self._workspace_value()}

    def _assert_profile_workspace_idle(self):
        if (
            self._handles
            or self._maintenance
            or self._closing
            or self._retiring_sessions
            or (self.process_tools and self.process_tools.has_running)
            or self.telegram_blocks_workspace_change()
            or self.memory_intelligence.blockers
        ):
            raise RpcError(
                -32011, "Espera a que terminen las ejecuciones antes de cambiar de carpeta."
            )

    def _profile_workspace_candidate(self, value):
        if not isinstance(value, str) or len(value.encode()) > 4096:
            raise RpcError(-32602, "La ruta de la carpeta no es válida.")
        path = Path(value)
        try:
            private_part = path.relative_to(self.directory.parent).parts[0]
        except (ValueError, IndexError):
            private_part = ""
        if (
            path == self.directory
            or self.directory.is_relative_to(path)
            or (path.is_relative_to(self.directory) and path != self.directory / "workspace")
            or private_part.startswith(self.directory.name + ".memory-")
        ):
            raise RpcError(
                -32602, "El perfil privado de Jarvis no puede usarse como carpeta de trabajo."
            )
        return WorkspaceTools(path)

    def _require_workspace_restart(self):
        self._workspace_recovery_required = True
        self._closing = True
        self.profile_gate.begin_close()

    async def _change_profile_workspace(self, candidate, *, expected_revision=None,
                                        before_publish=None):
        self._assert_profile_workspace_idle()
        path = candidate.root
        try:
            self.config.set_workspace(path, candidate.identity, expected_revision=expected_revision,
                                      before_publish=before_publish)
        except ConfigError as error:
            if "uncertain" in str(error):
                self._require_workspace_restart()
            raise
        self._maintenance = True
        try:
            if self.process_tools:
                await self.process_tools.aclose()
                self.process_tools = None
            self._telegram_restored_pairings.clear()
            self._workspace_path = path
            self._configured_workspace = str(path)
            self._volatile_bindings.clear()
            self._configure_tools()
        except BaseException:
            self._require_workspace_restart()
            raise
        finally:
            self._maintenance = False

    def _refresh_mcp_catalog(self) -> None:
        # list_changed and process exit invalidate bindings synchronously. Never
        # replace the executor beneath an active run; its dispatch guard fails
        # closed until the next idle run can acquire the current catalog.
        if tuple(spec.name for spec in self.mcp.specs()) != self._mcp_signature:
            self._configure_tools()

    @asynccontextmanager
    async def _mcp_maintenance(self):
        # No await before setting the flag: no run or second mutation can slip
        # between the active-run check and the start of process maintenance.
        if self._closing or self._maintenance or self._handles:
            raise RpcError(-32011, "Espera a que termine la ejecución o conexión actual.")
        self._maintenance = True
        try:
            yield
        finally:
            self._configure_tools()
            self._maintenance = False

    async def list_mcp(self, params: dict) -> dict:
        _params(params, set())
        statuses = {item.server_id: asdict(item) for item in await self.mcp.list_status()}
        return {
            "servers": [
                {
                    "connected": False,
                    "tool_count": 0,
                    "catalog_hash": None,
                    "error": None,
                    **statuses.get(spec["server_id"], {}),
                    **spec,
                    "configured": True,
                }
                for spec in self.config.server_specs
            ],
            "supported_protocols": ["2024-11-05", "2025-06-18", "2025-11-25", "2026-07-28"],
        }

    @staticmethod
    def _server_spec(params: dict) -> ServerSpec:
        command = params.get("command") or []
        if not isinstance(command, list):
            raise RpcError(-32602, "El comando MCP debe ser una lista de programa y argumentos.")
        return ServerSpec(params["server_id"], tuple(command), params["protocol_version"],
            params.get("transport", "stdio"), params.get("endpoint"), params.get("oauth"),
            params.get("allow_loopback", False))

    def _write_configuration(self, callback):
        try:
            return callback()
        except ConfigError as error:
            if "uncertain" in str(error):
                self._closing = True
            raise

    async def add_mcp(self, params: dict) -> dict:
        _params(
            params,
            {"server_id", "command", "protocol_version", "transport", "endpoint", "oauth",
             "allow_loopback"}, {"server_id", "protocol_version"},
        )
        spec = self._server_spec(params)
        async with self._mcp_maintenance():
            if any(item["server_id"] == spec.server_id for item in self.config.server_specs):
                raise RpcError(-32602, "Ese identificador MCP ya está configurado.")
            self._write_configuration(
                lambda: self.config.set_server(spec.server_id, spec.command, spec.protocol_version,
                    transport=spec.transport, endpoint=spec.endpoint, oauth=spec.oauth,
                    allow_loopback=spec.allow_loopback)
            )
        return {"configured": True}

    async def connect_mcp(self, params: dict) -> dict:
        _params(
            params,
            {"server_id", "command", "protocol_version", "transport", "endpoint", "oauth",
             "allow_loopback"}, {"server_id", "protocol_version"},
        )
        expected = self._server_spec(params)
        async with self._mcp_maintenance():
            configured = next(
                (
                    item
                    for item in self.config.server_specs
                    if item["server_id"] == expected.server_id
                ),
                None,
            )
            if configured is None or ServerSpec(**configured) != expected:
                raise RpcError(-32030, "La configuración MCP cambió. Revísala antes de conectar.")
            # The native owner confirmation reviewed this exact argv and version.
            # One deadline includes initialize and every tools/list page, below
            # the native 30 s budget; cancellation tears down the owned process.
            async with asyncio.timeout(24):
                status = await self.mcp.connect(expected)
        return {"server": {**asdict(status), **configured, "configured": True}}

    async def disconnect_mcp(self, params: dict) -> dict:
        _params(params, {"server_id"}, {"server_id"})
        async with self._mcp_maintenance():
            disconnected = await self.mcp.disconnect(params["server_id"])
        return {"disconnected": disconnected}

    async def remove_mcp(self, params: dict) -> dict:
        _params(params, {"server_id"}, {"server_id"})
        async with self._mcp_maintenance():
            configured = any(
                item["server_id"] == params["server_id"] for item in self.config.server_specs
            )
            await self.mcp.forget(params["server_id"])
            await self.close_mcp_network_server(params["server_id"])
            self._write_configuration(lambda: self.config.remove_server(params["server_id"]))
        return {"removed": configured}

    @staticmethod
    def _github_upload_review(item):
        return (item.tool_name == GITHUB_PUBLISH_TOOL
                and json.loads(item.arguments_json).get("action") == "upload_evidence")

    async def list_approvals(self, params: dict) -> dict:
        _params(params, _BASE | {"run_id"}, {"session_id"})
        ref = self._ref(params)
        entries = self.authority.list_pending(ref.session_id)
        return {
            "approvals": [
                {
                    "approval_id": item.approval_id,
                    "operation_id": item.operation_id,
                    "session_id": item.session_id,
                    "run_id": item.run_id,
                    "tool_name": item.tool_name,
                    "requester_client_id": self._run_clients.get(item.run_id),
                    "requires_fresh_approval": self._review_requires_fresh_approval(item),
                    "arguments": json.loads(item.arguments_json),
                    "arguments_json": item.arguments_json,
                    "digest": item.digest,
                    "expires_at": item.expires_at_ns / 1_000_000_000,
                    **self._approval_destination(item),
                }
                for item in entries
                if self._refs.get(item.run_id) == ref
                and ("run_id" not in params or params["run_id"] == item.run_id)
                and ((item.tool_name not in {SCREEN_TOOL, SESSIONS_TOOL, SESSIONS_SEND_TOOL,
                                             SESSIONS_YIELD_TOOL, SKILL_WORKSHOP_TOOL,
                                             THEME_TOOL, TTS_TOOL, WEB_SEARCH_TOOL}
                      and not self._is_delegation_review(item)
                      and not self._github_upload_review(item))
                     or authenticated_client.get() == self._run_clients.get(item.run_id))
            ]
        }

    def _approval_destination(self, item):
        client = authenticated_client.get()
        if item.tool_name == NODES_TOOL:
            destination = self.device_model_tools.approval_destination(item, client)
            return {"node_destination": destination} if destination is not None else {}
        if item.tool_name not in _TELEGRAM_APPROVAL_TOOLS:
            return {}
        tools = self.telegram_messages if item.tool_name == MESSAGE else self.telegram_conversations
        destination = tools.approval_destination(item, client)
        return {"telegram_destination": destination} if destination is not None else {}

    async def decide_approval(self, params: dict) -> dict:
        _params(
            params,
            _BASE | {"approval_id", "digest", "allow", "remember", "destination_digest",
                     "operation_id", "run_id"},
            {"session_id", "approval_id", "digest", "allow"},
        )
        ref = self._ref(params)
        if type(params["allow"]) is not bool:
            raise RpcError(-32602, "La decisión debe ser permitir o rechazar.")
        # Older clients bind both IDs through the digest alone. A client that
        # echoes the reviewed identity must supply it in full.
        if ("operation_id" in params) != ("run_id" in params):
            raise RpcError(-32602, "Falta la identidad completa de la operación.")
        item = next(
            (
                item
                for item in self.authority.list_pending(ref.session_id)
                if item.approval_id == params["approval_id"]
                and item.digest == params["digest"]
                and ("operation_id" not in params or (
                    item.operation_id == params["operation_id"] and item.run_id == params["run_id"]
                ))
                and self._refs.get(item.run_id) == ref
            ),
            None,
        )
        mode = params.get("remember", "operation")
        if (not isinstance(mode, str) or mode not in {"operation", "session", "always"}
                or (not params["allow"] and mode != "operation")):
            raise RpcError(-32602, "El alcance del permiso no es válido.")
        context = self._permission_context(item) if item is not None else None
        if item is not None and mode != "operation" and self._review_requires_fresh_approval(
                item):
            message = ("Enviar un adjunto a Telegram exige una aprobación nueva."
                       if item.tool_name == "telegram_send_attachment"
                       else "Esta herramienta exige una aprobación nueva.")
            raise RpcError(-32602, message)
        if mode != "operation" and (context is None or (ref.temporary and mode == "always")):
            raise RpcError(-32602, "Este permiso requiere una conversación local durable.")
        if (item is not None and item.tool_name == PDF_TOOL and params["allow"]
                and authenticated_client.get() != self._run_clients.get(item.run_id)):
            raise RpcError(-32003, "La descarga requiere el dueño que inició este turno.")
        if (item is not None and item.tool_name == SCREEN_TOOL
                and authenticated_client.get() != self._run_clients.get(item.run_id)):
            raise RpcError(-32003, "La revisión de pantalla pertenece a quien inició este turno.")
        if (item is not None and item.tool_name == "workspace_patch" and params["allow"]
                and authenticated_client.get() != self._run_clients.get(item.run_id)):
            raise RpcError(-32003, "El parche requiere la aprobación de quien inició este turno.")
        if (item is not None and item.tool_name in {SESSIONS_TOOL, SESSIONS_SEND_TOOL,
                                                    SESSIONS_YIELD_TOOL}
                and authenticated_client.get() != self._run_clients.get(item.run_id)):
            raise RpcError(-32003, "La revisión de sesiones pertenece a quien inició este turno.")
        if (item is not None and item.tool_name == SKILL_WORKSHOP_TOOL
                and authenticated_client.get() != self._run_clients.get(item.run_id)):
            raise RpcError(-32003, "La revisión de la habilidad pertenece al dueño de este turno.")
        if (item is not None and item.tool_name == THEME_TOOL
                and authenticated_client.get() != self._run_clients.get(item.run_id)):
            raise RpcError(-32003, "La revisión de apariencia pertenece al dueño de este turno.")
        if (item is not None and item.tool_name == TTS_TOOL
                and authenticated_client.get() != self._run_clients.get(item.run_id)):
            raise RpcError(-32003, "La revisión de voz pertenece al dueño de este turno.")
        if (item is not None and item.tool_name == WEB_SEARCH_TOOL
                and authenticated_client.get() != self._run_clients.get(item.run_id)):
            raise RpcError(-32003, "La revisión de búsqueda pertenece al dueño de este turno.")
        if (item is not None and self._github_upload_review(item)
                and authenticated_client.get() != self._run_clients.get(item.run_id)):
            raise RpcError(-32003, "La subida a GitHub requiere al dueño que inició este turno.")
        if (item is not None and self._is_delegation_review(item)
                and authenticated_client.get() != self._run_clients.get(item.run_id)):
            raise RpcError(-32003, "La revisión de la delegación pertenece al dueño de este turno.")
        reviewed = params.get("destination_digest")
        review_field = None
        if item is not None:
            if item.tool_name in _TELEGRAM_APPROVAL_TOOLS:
                review_field = "telegram_destination"
            elif item.tool_name == NODES_TOOL:
                review_field = "node_destination"
        if review_field is not None and params["allow"]:
            destination = self._approval_destination(item).get(review_field)
            if destination is None or reviewed != destination["digest"]:
                message = ("El destino de Telegram cambió. Revisa la solicitud."
                           if review_field == "telegram_destination"
                           else "El destino del nodo cambió. Revisa la solicitud.")
                raise RpcError(-32012, message)
        elif "destination_digest" in params and not (item is None and params["allow"]):
            raise RpcError(-32602, "Esta decisión no admite una revisión de destino.")
        if item is not None:
            self.store.append_event(ref, item.run_id, "approval.decision_requested", {
                "approval_id": item.approval_id, "digest": item.digest,
                "operation_id": item.operation_id,
                "requester_client_id": self._run_clients.get(item.run_id),
                "approver_client_id": authenticated_client.get(),
                "allow": params["allow"], "remember": mode,
                "grants_model_identity": False,
            })
        accepted = self.authority.decide(
            item.approval_id, params["allow"],
            review_digest=reviewed if review_field is not None and params["allow"] else None,
        ) if item else False
        if item is not None:
            try:
                self.store.append_event(ref, item.run_id, "approval.decision_recorded", {
                    "approval_id": item.approval_id, "accepted": accepted,
                    "approver_client_id": authenticated_client.get(),
                })
            except BaseException:
                self.authority.revoke(ref.session_id)
                raise
        if accepted and mode != "operation":
            try:
                self.automation_permissions.remember(**context, mode=mode)
            except BaseException:
                self.authority.revoke(ref.session_id)
                raise
        return {"accepted": accepted}

    async def revoke_approvals(self, params: dict) -> dict:
        _params(params, _BASE, {"session_id"})
        ref = self._ref(params)
        count = self.authority.revoke(ref.session_id)
        count += self.exports.revoke(ref=ref)
        count += self.agent_exchanges.revoke(ref=ref)
        return {"revoked": True, "count": count}

    async def list_memory(self, params: dict) -> dict:
        _params(params, _BASE | {"offset"}, {"session_id"})
        records = self.memory.list_documents(
            self._memory_scope(self._ref(params)), limit=50, offset=params.get("offset", 0)
        )
        return {
            "documents": [asdict(record) for record in records],
            "next_offset": params.get("offset", 0) + len(records),
            "has_more": len(records) == 50,
        }

    async def search_memory(self, params: dict) -> dict:
        _params(params, _BASE | {"query", "offset", "generation", "mode", "index_fingerprint"},
                {"session_id", "query"})
        ref = self._ref(params)
        mode = params.get("mode", "lexical")
        if not isinstance(mode, str) or mode not in {"lexical", "semantic_local", "hybrid_local"}:
            raise RpcError(-32602, "El modo de búsqueda no es válido.")
        if mode == "lexical":
            result = self.memory.search(self._memory_scope(ref), params["query"], limit=10,
                                        offset=params.get("offset", 0),
                                        expected_generation=params.get("generation"))
        else:
            result = await self.memory_intelligence.search(
                ref, authenticated_client.get(), params["query"], mode=mode, limit=10,
                offset=params.get("offset", 0), expected_generation=params.get("generation"),
                expected_index_fingerprint=params.get("index_fingerprint"))
        response = {
            "matches": [asdict(hit) for hit in result.hits],
            "mode": result.mode,
            "generation": result.generation,
            "next_offset": result.next_offset,
            "has_more": result.has_more,
        }
        if hasattr(result, "index_fingerprint"):
            response["index_fingerprint"] = result.index_fingerprint
        return response

    async def resolve_memory(self, params: dict) -> dict:
        _params(params, _BASE | {"citation"}, {"session_id", "citation"})
        if not isinstance(params["citation"], dict):
            raise RpcError(-32602, "La cita no es válida.")
        try:
            citation = Citation(**params["citation"])
        except TypeError:
            raise RpcError(-32602, "La cita no es válida.") from None
        text = self.memory.resolve_citation(self._memory_scope(self._ref(params)), citation)
        return {"excerpt": text, "verified": True, "external_source_verified": False}

    async def list_runs(self, params: dict) -> dict:
        _params(params, _BASE | {"offset", "foreground_only"}, {"session_id"})
        foreground_only = params.get("foreground_only", False)
        if type(foreground_only) is not bool:
            raise RpcError(-32602, "El filtro de ejecuciones no es válido.")
        records = self.store.list_runs(self._ref(params), limit=100, offset=params.get("offset", 0),
                                      foreground_only=foreground_only)
        return {
            "runs": [
                {"run_id": run.run_id, "status": run.status, "outcome": run.outcome}
                for run in records
            ],
            "next_offset": params.get("offset", 0) + len(records),
            "has_more": len(records) == 100,
        }

    def _provider_io(self, method: str) -> None:
        # Replies and interrupt/logout settle an already owned client. They may
        # never start a process; start has its own selected-choice guard.
        if method in {"cleanup.reply", "turn/interrupt", "account/logout"}:
            self.profile_lease.assert_current()
            return
        owner = authenticated_client.get()
        if owner is not None:
            self.client_authority.lookup(owner, scope="owner")
        self.provider_choice.assert_current(self._provider_context.get())
        self.summaries.before_io(method)
        if method == "turn/steer" and (guard := self._provider_steer_guard.get()) is not None:
            guard()
        run_id = self._memory_run_id.get()
        if run_id in self.session_sends.linked_runs or self._delegation_depth(run_id) == 2:
            self._assert_run_client(run_id)
        if method == "turn/start":
            lease = self._memory_leases.get(run_id)
            if lease is not None:
                lease.assert_current()
            ref = self._refs.get(run_id)
            if ref is not None and self.memory.binding_epoch(self._memory_scope(ref)) != (
                    self._memory_epochs.get(run_id)):
                raise MemoryError("memory_context_changed")

    async def local_status(self, params: dict) -> dict:
        _params(params, set())
        self.profile_lease.check_bootstrap_ready()
        return {"profile_id": self.profile_lease.scope.profile_id,
                "generation": self.profile_lease.scope.generation,
                "root_identity": wire(self.profile_lease.identity),
                "restore_admission": wire(self.profile_lease.admission),
                "provider_choice": self.provider_choice.local_status()}

    async def list_models(self, params: dict) -> dict:
        """The selected official provider's catalog. Listing never selects a model."""
        _params(params, set())
        if self._provider_transition is not None or not self.provider_choice.allowed:
            return {"connected": False, "models": []}
        lister = getattr(self.provider, "list_models", None)
        if lister is None:
            raise CodexError("codex_models_unavailable")
        epoch = self.provider_choice.epoch()
        token = self._provider_context.set(epoch)
        try:
            models = await lister()
            # A catalog read before a revocation is never released after it.
            self.provider_choice.assert_current(epoch)
        finally:
            self._provider_context.reset(token)
        return {"connected": True, "models": models}

    async def read_limits(self, params: dict) -> dict:
        """The selected official account's usage limits (A-23 G1). Absent data stays null."""
        _params(params, set())
        if self._provider_transition is not None or not self.provider_choice.allowed:
            return {"connected": False, "limits": [], "updated_at": None}
        reader = getattr(self.provider, "read_limits", None)
        if reader is None:
            raise CodexError("codex_limits_unavailable")
        epoch = self.provider_choice.epoch()
        token = self._provider_context.set(epoch)
        try:
            value = await reader()
            # Limits read before a revocation are never released after it.
            self.provider_choice.assert_current(epoch)
        finally:
            self._provider_context.reset(token)
        return value

    async def login(self, params: dict) -> dict:
        _params(params, set())
        if self._handles or self._provider_transition is not None or self.summaries.busy():
            raise RpcError(-32011, "Espera a que termine la conexión o ejecución actual.")
        # Reserve the transition before persistence/await; scheduled/channel runs
        # cannot start under an account while its connection is being changed.
        self._provider_transition = "login"
        try:
            self.summaries.revoke()
            self.provider_choice.select()
            epoch = self.provider_choice.epoch()
            token = self._provider_context.set(epoch)
            try:
                result = await self.provider.login()
                self.provider_choice.assert_current(epoch)
                return result
            finally:
                self._provider_context.reset(token)
        finally:
            self._provider_transition = None

    async def logout(self, params: dict) -> dict:
        _params(params, set())
        if self._handles:
            raise RpcError(-32011, "Cancela las ejecuciones antes de cerrar la conexión.")
        if self._provider_transition == "logout":
            return {"connected": False, "mode": None, "logout_confirmed": False,
                    "error_code": "profile_logout_unconfirmed"}
        self.summaries.revoke()
        self.provider_choice.disable()
        if self._provider_transition == "login":
            # Revoke immediately, but do not race account/logout against a login
            # handshake or launch a second client. Its stale await cannot deliver.
            return {"connected": False, "mode": None, "logout_confirmed": False,
                    "error_code": "profile_logout_unconfirmed"}
        if isinstance(self.provider, CodexClient) and self.provider._process is None:
            return {"connected": False, "mode": None, "logout_confirmed": False,
                    "error_code": "profile_logout_not_started"}
        epoch = self.provider_choice.epoch()
        self._provider_transition = "logout"
        try:
            await self.summaries.stop()
            await self.provider.logout()
            self.provider_choice.assert_current(epoch, require_selected=False)
        except Exception:
            return {"connected": False, "mode": None, "logout_confirmed": False,
                    "error_code": "profile_logout_unconfirmed"}
        finally:
            self._provider_transition = None
        return {"connected": False, "mode": None, "logout_confirmed": True,
                "error_code": None}

    async def create_session(self, params: dict, *, parent_ref: SessionRef | None = None) -> dict:
        _params(params, {"title", "temporary", "agent_id", "workspace_id"})
        self._title(params.get("title", "Nueva conversación"))
        profile = self.agent_profiles.get(params.get("agent_id", "jarvis"))
        temporary = params.get("temporary", False)
        if type(temporary) is not bool:
            raise RpcError(-32602, "El tipo de conversación no es válido.")
        identity = authenticated_client.get()
        selected_workspace = None
        if parent_ref is not None and (
                not self.product.enabled or identity is None
                or temporary != parent_ref.temporary
                or "workspace_id" not in params):
            raise RpcError(-32003, "Esta conversación requiere un origen admitido.")
        if self.product.enabled and identity is not None:
            selected_workspace = params.get("workspace_id") or self.product._default_workspace(
                identity, temporary=temporary)
            rows = self.product.coordination.list_workspaces(identity, temporary=temporary)
            if selected_workspace not in {row["workspace_id"] for row in rows}:
                raise RpcError(-32003, "Esta carpeta no está admitida para el cliente.")
        elif "workspace_id" in params:
            raise RpcError(-32602, "Inicializa el producto antes de elegir una carpeta.")
        record = self.store.create_session(
            params.get("title", "Nueva conversación"),
            temporary=temporary,
            agent_id=profile.agent_id,
            parent_session_id=parent_ref.session_id if parent_ref else None,
        )
        if selected_workspace is not None:
            ref = record.ref
            try:
                self.product.coordination.bind_session(
                    identity, ref, workspace_id=selected_workspace, parent_ref=parent_ref)
            except BaseException:
                # No run or external effect exists yet; do not leave a hidden session.
                self.store.delete_session(ref)
                raise
        return {"session": _session(record)}

    async def list_sessions(self, params: dict) -> dict:
        _params(params, {"include_archived", "temporary", "offset"})
        archived = params.get("include_archived", False)
        temporary = params.get("temporary")
        if type(archived) is not bool or (temporary is not None and type(temporary) is not bool):
            raise RpcError(-32602, "La selección de sesiones no es válida.")
        offset = params.get("offset", 0)
        modes = (False, True) if temporary is None else (temporary,)
        records = [
            _session(record)
            for mode in modes
            for record in self.store.list_sessions(
                temporary=mode,
                include_archived=archived,
                limit=100,
                offset=offset,
            )
        ]
        return {
            "sessions": [row for row in records if self.product.can_read(
                authenticated_client.get(), SessionRef(row["session_id"], row["temporary"]))],
            "next_offset": offset + 100,
            "has_more": any(
                len([r for r in records if r["temporary"] == mode]) == 100 for mode in (False, True)
            ),
        }

    @staticmethod
    def _title(title: str) -> None:
        if not isinstance(title, str) or not title.strip() or len(title.encode()) > 512:
            raise RpcError(-32602, "El título debe tener entre 1 y 512 bytes.")

    async def update_session(self, params: dict) -> dict:
        _params(params, _BASE | {"title", "archived"}, {"session_id"})
        ref = self._ref(params)
        if "title" in params:
            self._title(params["title"])
        if self._busy(ref):
            raise RpcError(-32011, "Espera a que termine la ejecución de esta conversación.")
        record = self.store.update_session(
            ref, title=params.get("title"), archived=params.get("archived")
        )
        if record.archived:
            self.agent_exchanges.revoke(ref=ref)
            await self.portals.close_session(ref)
        return {"session": _session(record)}

    async def delete_session(self, params: dict) -> dict:
        _params(params, _BASE, {"session_id"})
        ref = self._ref(params)
        if ref in self._retiring_sessions:
            raise RpcError(-32038, "session_cleanup_pending")
        if self._busy(ref):
            raise RpcError(-32011, "Cancela y espera al cierre de la ejecución antes de borrar.")
        if self.telegram_uses_session(ref):
            raise RpcError(-32036, "Quita la ruta de Telegram antes de borrar esta conversación.")
        if self.product.enabled and authenticated_client.get() is not None:
            owner = authenticated_client.get()
            binding = self.product.binding(owner, ref, claim=True)
            self.product.coordination.delete_session(owner, ref,
                expected_revision=binding["revision"], check_only=True)
        self.authority.revoke(ref.session_id)
        self.agent_exchanges.revoke(ref=ref)
        self.native_broker.assert_settled(ref.session_id)
        self.automation_permissions.clear_session(ref.session_id)
        self._retiring_sessions.add(ref)
        cleanup_uncertain = False
        try:
            await self.portals.close_session(ref)
            managers = {id(item.processes): item.processes
                        for item in self._product_workspaces.values()}
            if self._default_process_tools:
                managers[id(self._default_process_tools)] = self._default_process_tools
            for manager in managers.values():
                await manager.close_scope(ref.session_id)
            if ref.temporary:
                for media in self._media_stores.values():
                    media.clear_temporary(AttachmentScope(ref.session_id, media.workspace_id, True))
                await self.memory_intelligence.forget_temporary(ref)
                self._memory_scope(ref)
                for scope in self._temporary_memory_scopes.get(ref.session_id, ()):
                    self.memory.clear_scope(scope)
                self._temporary_memory_scopes.pop(ref.session_id, None)
                self._volatile_bindings.pop(ref.session_id, None)
            else:
                self.config.forget(ref.session_id)
            if self.product.enabled and authenticated_client.get() is not None:
                owner = authenticated_client.get()
                binding = self.product.binding(owner, ref, claim=True)
                # Delete the authoritative session first. If this commit fails,
                # its workspace and ACL remain intact in coordination. A failure
                # of the later metadata cut retains an inert orphan, never an
                # existing session silently rebound to the default workspace.
                self.store.delete_session(ref)
                # Metadata cleanup is synchronous. Its idle check must not
                # mistake this already-custodied deletion for a competing writer.
                self._retiring_sessions.discard(ref)
                try:
                    self.product.coordination.delete_session(owner, ref,
                        expected_revision=binding["revision"], state_deleted=True)
                finally:
                    self._retiring_sessions.add(ref)
            else:
                self.store.delete_session(ref)
        except BaseException as error:
            code = getattr(error, "code", "")
            cleanup_uncertain = (
                isinstance(error, (asyncio.CancelledError, StateError, CoordinationError))
                or (isinstance(code, str) and ("cleanup" in code or "unknown" in code))
                or getattr(error, "owner", None) is not None
            )
            if cleanup_uncertain and not isinstance(error, asyncio.CancelledError):
                raise RpcError(-32038, "session_cleanup_pending") from None
            raise
        finally:
            # A cancelled wait is not proof that an owned cleanup completed.
            # Retain admission for this exact session until service shutdown;
            # a fresh service never replays the interrupted deletion.
            if not cleanup_uncertain:
                self._retiring_sessions.discard(ref)
        return {"deleted": True}

    async def messages(self, params: dict) -> dict:
        _params(params, _BASE | {"after", "runs_offset"}, {"session_id"})
        ref = self._ref(params)
        selected = self.store.list_messages(ref, after=params.get("after", 0), limit=50)
        records = []
        size = 0
        for record in selected:
            size += len(json.dumps(asdict(record)).encode())
            if size > 256000:
                break
            records.append(record)
        runs = self.store.list_runs(ref, limit=100, offset=params.get("runs_offset", 0))
        return {
            "messages": [asdict(record) for record in records],
            "next_after": records[-1].sequence if records else params.get("after", 0),
            "has_more": len(records) == 50 or len(records) < len(selected),
            "runs": [
                {"run_id": run.run_id, "status": run.status, "outcome": run.outcome} for run in runs
            ],
            "runs_next_offset": params.get("runs_offset", 0) + len(runs),
            "runs_has_more": len(runs) == 100,
        }

    async def start_run(self, params: dict) -> dict:
        _params(params, _BASE | {"message", "request_id", "attachment_ids",
                               "reservation_tokens", "reservation_cost", "expected_workspace_id",
                               "expected_security_generation", "expected_budget_revision"},
                {"session_id", "message"})
        request_id = params.get("request_id")
        if "request_id" in params and (
            type(request_id) is not str or not re.fullmatch(r"[a-f0-9]{32}", request_id)
        ):
            raise RpcError(-32602, "El identificador de la solicitud no es válido.")
        if "expected_budget_revision" in params and (
                not self.product.enabled or authenticated_client.get() is None
                or self.host_tools.pending.get() is not None):
            raise RpcError(-32012, "La reserva necesita una conversación del dueño.")
        if self._closing:
            raise RpcError(-32011, "Jarvis está cerrando el servicio.")
        if self._provider_transition is not None:
            raise RpcError(-32011, "Espera a que termine la conexión del proveedor.")
        if self._maintenance:
            raise RpcError(-32011, "Espera a que termine la conexión MCP actual.")
        if tuple(spec.name for spec in self.mcp.specs()) != self._mcp_signature:
            if self._handles:
                raise RpcError(
                    -32011, "El catálogo cambió. Espera a que termine la ejecución actual."
                )
            self._refresh_mcp_catalog()
        ref = self._ref(params)
        if self.summaries.busy(ref):
            raise RpcError(-32011, "Espera a que termine la síntesis de este chat.")
        if {"expected_workspace_id", "expected_security_generation"} & set(params):
            expected = params.get("expected_workspace_id")
            generation = params.get("expected_security_generation")
            if (not self.product.enabled or authenticated_client.get() is None
                    or not isinstance(expected, str) or re.fullmatch(r"[a-f0-9]{32}", expected)
                    is None or type(generation) is not int or not 0 <= generation < 2**52):
                raise RpcError(-32602, "La precondición de carpeta no es válida.")
            binding = self.product.binding(authenticated_client.get(), ref)
            if (binding["workspace_id"] != expected
                    or binding["security_generation"] != generation):
                raise RpcError(-32012,
                               "La carpeta o sus permisos cambiaron. Carga la sesión de nuevo.")
        if ref in self._retiring_sessions:
            raise RpcError(-32011, "session_cleanup_pending")
        message = params["message"]
        if not isinstance(message, str) or not message.strip() or len(message.encode()) > 32000:
            raise RpcError(-32602, "El mensaje debe tener entre 1 y 32000 bytes.")
        media_selection = self._media_selection(ref, params.get("attachment_ids", []))
        if request_id is not None:
            if request_id in self._refs and self._refs[request_id] != ref:
                raise RpcError(-32012, "La identidad de solicitud ya está en uso.")
            try:
                previous = self.store.get_run(ref, request_id)
            except StateError as error:
                if error.code != "run_not_found":
                    raise
            else:
                original = next(
                    (
                        m
                        for m in self.store.get_run_messages(ref, request_id)
                        if m.run_id == request_id and m.role == "user"
                    ),
                    None,
                )
                if original is None or original.text != message:
                    raise RpcError(-32012, "La solicitud ya corresponde a otro mensaje.")
                if self._media_recorded_selection(ref, request_id) != media_selection:
                    raise RpcError(-32012, "La solicitud ya corresponde a otros adjuntos.")
                return {"run_id": previous.run_id, "status": previous.status}
        caller = authenticated_client.get()
        if not self._allow_enqueue.get() and any(
                current == ref and not self._parallel_background(run_id, caller)
                for run_id, current in self._refs.items()):
            raise RpcError(-32011, "Espera a que termine la ejecución de esta conversación.")
        self.provider_choice.assert_current()
        provider_epoch = self.provider_choice.epoch()
        if self.product.enabled and authenticated_client.get() is not None:
            identity = authenticated_client.get()
            self.product.binding(identity, ref, claim=True)
            self.product.check_access(identity, ref, write=True)
            selected_workspace = self.bind_product_workspace(identity, ref)
            self._product_workspace_context.set(selected_workspace)
            request_id = request_id or uuid4().hex
            try:
                self.product.reserve_run(identity, ref, request_id, params)
            except CoordinationError as error:
                if "expected_budget_revision" not in params:
                    raise
                if error.code in {"coordination_cost_invalid", "coordination_integer_invalid"}:
                    raise RpcError(-32602, "Revisa el formato de la reserva.") from None
                raise RpcError(-32012, "Revisa el saldo y las reservas pendientes.") from None
        writer = self.profile_gate.hold("run.owner", mutating=True, closing=True)
        try:
            record = self.store.create_run(
                ref, run_id=request_id, user_text=message,
                attachment_context={"attachments": media_selection} if media_selection else None,
            )
        except BaseException:
            writer.close()
            raise
        self._run_writers[record.run_id] = writer
        self._run_clients[record.run_id] = authenticated_client.get()
        workspace = self._current_product_workspace()
        if workspace is not None:
            self._run_workspaces[record.run_id] = workspace
        self._refs[record.run_id] = ref
        self._provider_epochs[record.run_id] = provider_epoch
        self.host_tools.attach(record.run_id)
        self.screen_tools.run_started(record.run_id)
        offered = self._run_offered_tools.get()
        if self.host_tools.get(record.run_id) is None:
            specs = fit_model_tool_specs(self._model_tool_specs(record.run_id, offered),
                                         self._mcp_signature)
            offered = tuple(spec["name"] for spec in specs)
        handle = self.runtime.start(ref.session_id, message, run_id=record.run_id,
                                    budget=self._run_budget.get(),
                                    offered_tools=offered,
                                    delegation_depth=self._delegation_depth(record.run_id),
                                    force_confirmation=(
                                        self.host_tools.get(record.run_id) is not None))
        self._handles[handle.run_id] = handle
        self.service_restart.run_started(ref)
        observer = asyncio.create_task(self._settle(ref, handle))
        self._observers.add(observer)
        self._settlers[handle.run_id] = observer
        observer.add_done_callback(self._observers.discard)
        observer.add_done_callback(lambda _task: self._settlers.pop(handle.run_id, None))
        observer.add_done_callback(
            lambda task: self.service_restart.settled(handle.run_id, task)
        )
        return {"run_id": handle.run_id, "status": record.status}

    async def _await_run_receipt(self, ref: SessionRef, handle: RunHandle) -> dict | None:
        """Wait for this run's durable settlement, not only the model result.

        Channel and schedule delivery cannot claim success from a volatile
        RuntimeResult if writing its authoritative receipt failed. Shield the
        observer so cancelling a delivery never cancels state persistence.
        """
        await handle.await_settled()
        observer = self._settlers.get(handle.run_id)
        try:
            if observer is not None:
                await asyncio.shield(observer)
            record = self.store.get_run(ref, handle.run_id)
            if record.status not in _TERMINAL or record.receipt_json is None:
                return None
            return self._run_value(ref, handle.run_id)
        except (StateError, ValueError):
            return None

    @profile_background("run.settlement")
    async def _settle(self, ref: SessionRef, handle: RunHandle) -> None:
        result = await handle.await_settled()
        error = result.error
        try:
            error_overridden = handle.run_id in self._errors
            result, structured_output = self.delegation_tools.structured.settle(
                result, unconfirmed=error_overridden)
            error = self._errors.pop(handle.run_id, result.error)
            handoff = None
            if result.handoff_id is not None:
                if not error_overridden:
                    handoff = self.session_yields.completed(ref, result.run_id, result.handoff_id)
                if handoff is None:
                    error = error or "session_yield_unconfirmed"
                    result = replace(result, status="failed", error=error, handoff_id=None)
            receipt = {
                "answer": result.answer,
                "answer_source": result.answer_source,
                "error": error,
                "error_type": result.error_type,
                "action_receipts": [self._receipt(item) for item in result.action_receipts],
                "cleanup_confirmed": result.cleanup_confirmed,
                "usage": self._run_usage(ref, result.run_id),
            }
            if structured_output is not None:
                receipt["structured_output"] = structured_output
            if handoff is not None:
                receipt["turn_handoff"] = handoff
            known_denial = (
                not error_overridden and result.known_approval_denial
                and error == result.error
            )
            # Only the local exception, never a matching remote error string,
            # proves the conversation and its reservation were not consumed.
            undispatched = (
                handle.run_id in self._undispatched and result.status == "failed"
                and not result.action_receipts and result.cleanup_confirmed
                and handle.run_id not in self.product.usage and handoff is None
            )
            self.store.finish_run(
                ref,
                result.run_id,
                status=result.status,
                receipt=receipt,
                assistant_text=result.answer,
                clear_provider_thread=((result.status != "completed" or handoff is not None)
                                       and not undispatched
                                       and handle.run_id not in self._background_delegations),
                outcome="known" if result.status == "completed" or known_denial or undispatched
                else "unknown",
            )
            try:
                self.product.settle_run(ref, result, undispatched=undispatched)
            except (CoordinationError, ProductInteractionError, ClientIdentityError) as failure:
                # A revoked accounting owner cannot settle a reservation. Keep
                # its conservative durable custody rather than inventing usage.
                self.store.append_event(ref, result.run_id, "product.accounting.unconfirmed",
                                        {"code": getattr(failure, "code", "owner_revoked")})
            if (handle.run_id not in self._automation_origins and not ref.temporary
                    and handle.run_id not in self.session_yields.pending
                    and handle.run_id not in self._background_delegations):
                try:
                    self._emit_automation_event(
                        "run.completed" if result.status == "completed" else "run.failed",
                        handle.run_id, {"run_id": handle.run_id,
                                        "session_id": ref.session_id,
                                        "status": result.status})
                    self.automation_runner.wake()
                except (AutomationFlowError, PrivateJsonError, HostProfileError):
                    # A hook capacity/revocation error cannot rewrite a settled
                    # conversation or replay its effects. Surface it on the runner.
                    self.automation_runner.error_code = "automation_event_not_enqueued"
        except StateError:
            # Do not forge a successful receipt if persistence failed. The active
            # record remains recoverable as interrupted on the next process start.
            self._closing = True
        finally:
            self.host_tools.settle(handle.run_id, error=error)
            self.extension_hooks.clear(handle.run_id)
            self._automation_origins.discard(handle.run_id)
            self._automation_run_guards.pop(handle.run_id, None)
            self.session_sends.finish_run(handle.run_id)
            self.session_yields.finish_run(handle.run_id)
            self._handles.pop(handle.run_id, None)
            self._background_delegations.discard(handle.run_id)
            self._refs.pop(handle.run_id, None)
            self._run_fingerprints.pop(handle.run_id, None)
            self._provider_epochs.pop(handle.run_id, None)
            self._undispatched.discard(handle.run_id)
            self._run_clients.pop(handle.run_id, None)
            self.screen_tools.run_finished(handle.run_id)
            self._run_workspaces.pop(handle.run_id, None)
            self.product.usage.pop(handle.run_id, None)
            self.product.final_usage.discard(handle.run_id)
            self.product.ephemeral = {key: row for key, row in self.product.ephemeral.items()
                                      if row[0] != handle.run_id}
            self._memory_leases.pop(handle.run_id, None)
            self._memory_epochs.pop(handle.run_id, None)
            writer = self._run_writers.pop(handle.run_id, None)
            if writer is not None:
                writer.close()
        # Both settlements must release their profile writers and run slots
        # before a reviewed child result can start one linked successor.
        await self.session_yields.after_settlement(ref, handle.run_id)

    def _run_value(self, ref: SessionRef, run_id: str) -> dict:
        record = self.store.get_run(ref, run_id)
        receipt = json.loads(record.receipt_json) if record.receipt_json else {}
        value = {
            "run_id": record.run_id,
            "status": record.status,
            "outcome": record.outcome,
            "answer": receipt.get("answer"),
            "error": receipt.get("error"),
            "error_type": receipt.get("error_type"),
            "answer_source": receipt.get("answer_source"),
            "action_receipts": receipt.get("action_receipts", []),
            "cleanup_confirmed": receipt.get("cleanup_confirmed") is True,
            "usage": receipt.get("usage"),
        }
        if "structured_output" in receipt:
            value["structured_output"] = receipt["structured_output"]
        if "turn_handoff" in receipt:
            value["turn_handoff"] = receipt["turn_handoff"]
        return value

    def _run_usage(self, ref: SessionRef, run_id: str) -> dict:
        """Provider-measured tokens attributed to this run's provider and session (A-23 G5).

        Tokens come only from the provider's own counters; without a final count
        they stay null and are never estimated or reported as zero.
        """
        tokens = self.product.usage.get(run_id)
        final = run_id in self.product.final_usage
        return {"provider": getattr(self.provider, "provider_id", None),
                "session_id": ref.session_id,
                "total_tokens": tokens if final and type(tokens) is int else None,
                "partial_tokens": tokens if not final and type(tokens) is int else None}

    async def get_run(self, params: dict) -> dict:
        _params(params, _BASE | {"run_id"}, {"session_id", "run_id"})
        ref = self._ref(params)
        run = self._run_value(ref, params["run_id"])
        # Project attribution only for signed UI/API reads. Keep client IDs out
        # of tool outputs, model context and reports sent to other agents.
        if run["action_receipts"] and authenticated_client.get() is not None:
            decisions = self.store.approval_attributions(ref, run["run_id"])
            # Keep action receipts identical to their tool completion events.
            matched = [decisions[row["operation_id"]] for row in run["action_receipts"]
                       if row.get("operation_id") in decisions]
            if matched:
                run["approval_attributions"] = matched
        return {"run": run}

    async def cancel_run(self, params: dict) -> dict:
        _params(params, _BASE | {"run_id"}, {"session_id", "run_id"})
        ref = self._ref(params)
        record = self.store.get_run(ref, params["run_id"])
        handle = self._handles.get(record.run_id)
        accepted = handle.cancel().accepted if handle else False
        if accepted:
            self.store.set_run_status(ref, record.run_id, "cancelling")
        return {"run_id": record.run_id, "accepted": accepted}

    async def events(self, params: dict) -> dict:
        _params(params, _BASE | {"run_id", "after"}, {"session_id", "run_id"})
        ref = self._ref(params)
        run_id, after = params["run_id"], params.get("after", 0)
        if (type(run_id) is not str or not re.fullmatch(r"[a-f0-9]{32}", run_id)
                or type(after) is not int or not 0 <= after <= 1_000_000):
            raise RpcError(-32602, "El turno o el cursor de eventos no es válido.")
        records = self.store.list_events(ref, run_id, after=after, limit=51)
        # Bound pages by encoded bytes as well as row count. Never split a
        # record or skip it to make room for a later, smaller event.
        remaining = 256 * 1024 - 2048  # reserve the envelope and JSON-RPC ID
        rows = []
        for record in records[:50]:
            row = {"sequence": record.sequence, "kind": record.kind,
                   "payload": self._event_payload(record)}
            size = len(json.dumps(row, ensure_ascii=True, separators=(",", ":"))) + 1
            if size > remaining:
                if not rows:
                    raise RpcError(-32004, "El evento excede el límite de lectura.")
                break
            rows.append(row)
            remaining -= size
        return {
            "session_id": ref.session_id, "temporary": ref.temporary, "run_id": run_id,
            "events": rows, "has_more": len(rows) < len(records),
        }

    @staticmethod
    def _event_payload(record):
        payload = json.loads(record.payload_json)
        if record.kind.startswith("session_send."):
            return {key: payload[key] for key in ("send_id", "mode", "status", "steering_status")
                    if key in payload}
        if record.kind.startswith("session_yield."):
            return {"yield_id": payload["yield_id"]} if "yield_id" in payload else {}
        if record.kind == "steering.intent" and "session_send" in payload:
            payload.pop("session_send")
        return payload

    async def start(self) -> None:
        self.authority.bind_host_scope(self.profile_lease.scope)
        self.profile_gate.on_generation = self.authority.bind_host_scope
        with self.profile_gate.admit("service.start"):
            await self.server.start()

    async def aclose(self) -> None:
        if (
            self._close_task is not None
            and self._close_task.done()
            and not self._close_task.cancelled()
            and isinstance(
                self._close_task.exception(),
                (McpRegistryError, CodexError, TelegramError, SchedulerError, PortalError,
                 AutomationFlowError, TimeoutError),
            )
            and str(self._close_task.exception()) in {
                "mcp_cleanup_incomplete", "codex_cleanup_incomplete",
                "telegram_cleanup_incomplete", "service_cleanup_incomplete",
                "scheduler_cleanup_incomplete", "maintenance_cleanup_incomplete",
                "memory_cleanup_incomplete",
                "automation_cleanup_pending",
                "portal_cleanup_incomplete",
            }
        ):
            # An explicit new close may finish resources retained after a
            # incomplete child/channel shutdown. It never reopens IPC or inference.
            self._close_task = None
        if self._close_task is None:
            self._close_task = asyncio.create_task(self._close())
        await asyncio.shield(self._close_task)

    async def _close(self) -> None:
        self._closing = True
        self.portals.revoke_all()
        self.secrets.withdraw()
        self._media_cancel_uploads()
        self.profile_gate.begin_close()
        await self.summaries.stop()
        await self.setup_assistant.aclose()
        if self.maintenance_coordinator is not None:
            await self.maintenance_coordinator.aclose()
        await self.profile_gate.wait_for_cut()
        # Do not bind a new host scope after the authority has closed.
        self.profile_gate.on_generation = None
        with self.profile_gate.admit("service.shutdown", mutating=True, closing=True):
            await self._close_resources()
        self.profile_lease.close()

    async def _close_resources(self) -> None:
        resource_errors = []
        try:
            await self.agent_exchanges.aclose()
        except Exception:
            resource_errors.append(TimeoutError("service_cleanup_incomplete"))
        for handle in tuple(self._handles.values()):
            handle.cancel()
        try:
            await self.close_automation_events()
        except Exception as error:
            resource_errors.append(error)
        try:
            await self.device_management.aclose()
        except Exception:
            resource_errors.append(TimeoutError("service_cleanup_incomplete"))
        # Keep signed worker cleanup acknowledgements reachable until native
        # actions have actually settled. A cancel ACK is not that receipt.
        await self.native_broker.aclose(drain=True)
        try:
            await self.server.aclose()
        except Exception:
            # A pending authenticated handler may still own the stores. Keep
            # them live until an explicit close can confirm transport cleanup.
            resource_errors.append(TimeoutError("service_cleanup_incomplete"))
        try:
            await self.secrets.aclose()
        except Exception as error:
            resource_errors.append(error)
        try:
            await self.close_telegram()
        except Exception as error:
            resource_errors.append(error)
        scheduler_error = None
        try:
            await self.scheduler.aclose()
        except SchedulerError as error:
            scheduler_error = error
        for handle in tuple(self._handles.values()):
            handle.cancel()
        await self.authority.close()
        provider_close_attempted = False
        observers = tuple(self._observers)
        if observers:
            _, pending = await asyncio.wait(observers, timeout=25)
            if pending:
                # Stop the owned provider to release its pending turn, but never
                # close SQLite under a callback that has not actually settled.
                try:
                    provider_close_attempted = True
                    await self.provider.aclose()
                except Exception as error:
                    resource_errors.append(error)
                _, pending = await asyncio.wait(pending, timeout=3)
                if pending:
                    resource_errors.append(TimeoutError("service_cleanup_incomplete"))
        if scheduler_error:
            try:
                await self.scheduler.aclose()
            except Exception as error:
                resource_errors.append(error)
        # Close every independent owner even when one provider cannot settle.
        # Retain the stores while any child, channel or callback is unconfirmed.
        for closer in (
            self._close_memory_resources,
            self.native_broker.aclose,
            self.process_tools.aclose if self.process_tools else None,
            self.web_tools.aclose,
            self.pdf_tools.aclose,
            self.portals.aclose,
            self.provider.aclose if not provider_close_attempted else None,
            self.mcp.aclose,
            self.mcp_product.aclose,
            self.close_mcp_network,
            self._close_extensions,
            self.close_automation_events,
            self.close_product_workspaces,
        ):
            if closer is not None:
                try:
                    await closer()
                except Exception as error:
                    resource_errors.append(error)
        if resource_errors:
            raise resource_errors[0]
        await self.product.close()
        self.close_media()
        self.schedule_store.close()
        self.memory.close()
        self.store.close()

    async def _close_extensions(self):
        self.plugins.settle_cleanup()
        self.skills.settle_cleanup()
        if self.plugins.pending_cleanup or self.skills.pending_cleanup:
            raise TimeoutError("service_cleanup_incomplete")

    async def _close_memory_resources(self):
        task = getattr(self, "_memory_close_task", None)
        if task is None or (task.done() and (task.cancelled() or task.exception() is not None)):
            task = self._memory_close_task = asyncio.create_task(self.memory_intelligence.close())
        try:
            result = await asyncio.wait_for(asyncio.shield(task), 15)
            if result.get("closed") is not True:
                raise TimeoutError("memory_cleanup_incomplete")
        except Exception as error:
            raise TimeoutError("memory_cleanup_incomplete") from error


async def _serve(args: argparse.Namespace) -> None:
    # Admission precedes the lease and any store. EOF is custody loss, never a
    # reason to kill a PID, adopt another process, reconnect, or replay a run.
    watch = ParentLifetime() if getattr(args, "parent_watch_stdin", False) else None
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    try:
        if watch is not None:
            if watch.ended:
                return
            watch.attach(loop, stopped.set)
        await _serve_owned(args, stopped, loop, watch)
    finally:
        if watch is not None:
            watch.close()


async def _serve_owned(args: argparse.Namespace, stopped: asyncio.Event, loop,
                       watch: ParentLifetime | None = None) -> None:
    bundled_root = getattr(args, "bundled_runtime_root", None)
    bundled_pin = getattr(args, "bundled_runtime_sha256", None)
    if (bundled_root is None) != (bundled_pin is None):
        raise BundledRuntimeError("runtime_manifest_hash")
    model_source = None
    certificate_bundle = None
    if bundled_root is not None:
        runtime = await asyncio.to_thread(
            verify_runtime_tree, bundled_root, expected_manifest_sha256=bundled_pin
        )
        import sys
        if (Path(sys.executable).resolve(strict=True) != runtime.path("python")
                or Path(__file__).resolve(strict=True).parent
                != runtime.path("source") / "jarvis_core"
                or args.codex != runtime.path("codex")):
            raise BundledRuntimeError("runtime_entrypoint_mismatch")
        # No network preparation fallback in a product bundle. The included
        # model is copied privately only by the existing approved operation.
        model_source = runtime.path("model")
        configure_bundled_tls(runtime.read_file("certs/cacert.pem", limit=512 * 1024))
        certificate_bundle = runtime.root / "certs/cacert.pem"
    await asyncio.sleep(0)
    if stopped.is_set() or (watch is not None and not watch.check()):
        return
    values = [getattr(args, "expected_restore_" + key, None) for key in
              ("device", "inode", "marker_sha256", "admission_sha256", "operation_id")]
    if any(value is not None for value in values) and any(value is None for value in values):
        raise HostProfileError("profile_expected_restore_incomplete")
    expected = None
    if values[0] is not None:
        if any(not value.isascii() or not value.isdecimal() or len(value) > 20
               for value in values[:2]):
            raise HostProfileError("profile_expected_restore_invalid")
        expected = ExpectedRestore(FileIdentity(int(values[0]), int(values[1])), *values[2:])
    root = [getattr(args, "expected_profile_" + key, None) for key in ("device", "inode")]
    if any(value is not None for value in root):
        if any(type(v) is not str or not v.isascii() or not v.isdecimal() or len(v) > 20
               or int(v) >= 2**64 for v in root):
            raise HostProfileError("profile_expected_identity_invalid")
        identity = FileIdentity(int(root[0]), int(root[1]))
        lease = ProfileLease.acquire(args.state, expected_restore=expected,
                                     expected_identity=identity)
    else:
        lease = ProfileLease.acquire(args.state, expected_restore=expected)
    try:
        if watch is not None and not watch.check():
            lease.close()
            return
        if lease.admission is not None and args.provider_state is not None:
            raise HostProfileError("profile_provider_override_forbidden")
        provider = CodexClient(args.codex, args.provider_state or args.state / "provider",
                               certificate_bundle=certificate_bundle)
        service = JarvisService(args.state, provider, profile_lease=lease,
                                bundled_model_source=model_source)
    except BaseException:
        lease.close()
        raise
    installed_signals = []
    try:
        for signum in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(signum, stopped.set)
            installed_signals.append(signum)
        await asyncio.sleep(0)
        if not stopped.is_set() and (watch is None or watch.check()):
            await service.start()
            await stopped.wait()
    finally:
        try:
            await service.aclose()
        finally:
            for signum in installed_signals:
                loop.remove_signal_handler(signum)


def main() -> None:
    parser = argparse.ArgumentParser(description="Servicio local de la base Jarvis")
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--codex", type=Path, required=True)
    parser.add_argument("--parent-watch-stdin", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--bundled-runtime-root", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--bundled-runtime-sha256", help=argparse.SUPPRESS)
    parser.add_argument("--expected-profile-device", help=argparse.SUPPRESS)
    parser.add_argument("--expected-profile-inode", help=argparse.SUPPRESS)
    parser.add_argument(
        "--provider-state",
        type=Path,
        help="Conexión oficial explícita de este Jarvis; no busca ni importa cuentas.",
    )
    for name in ("device", "inode", "marker-sha256", "admission-sha256", "operation-id"):
        parser.add_argument("--expected-restore-" + name,
                            help="Restricción exacta del perfil seleccionado; no concede permisos.")
    args = parser.parse_args()
    try:
        asyncio.run(_serve(args))
    except (
        StateError,
        CodexError,
        OSError,
        TransportSecurityError,
        ClientIdentityError,
        HostProfileError,
        ProviderChoiceError,
        ProfileError,
        SkillError,
        PrivateJsonError,
        SchedulerError,
        McpRegistryError,
        TelegramError,
        BundledRuntimeError,
        ParentLifetimeError,
        WebError,
    ):
        parser.exit(1, "No se pudo iniciar o cerrar el servicio local de Jarvis.\n")


if __name__ == "__main__":
    main()
