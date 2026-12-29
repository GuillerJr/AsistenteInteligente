"""Signed owner reviews and exact adapter resolution for the local vault."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from contextvars import Context
from uuid import uuid4

from jarvis_core.client_identity import ClientIdentityError, profile_binding
from jarvis_core.host_profile import HostProfileError
from jarvis_core.management import params
from jarvis_core.product_projects import ProjectError
from jarvis_core.product_projects_github import (
    GitHubCredentialService,
    GitHubProjects,
    GitHubPublicationsStore,
    _repository,
)
from jarvis_core.profiles import ProfileError
from jarvis_core.protocol import RpcError, authenticated_client
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.scoped_tools import scoped_tools_allowed
from jarvis_core.secret_vault import SecretVault, SecretVaultError, validate_secret_label
from jarvis_core.state import ensure_private_directory
from jarvis_core.telegram import _TOKEN, TelegramChannel, TelegramError
from jarvis_core.tools import ToolSpec

SECRETS_TOOL = "secrets"
SECRET_READ_RPCS = frozenset({"secrets.status", "secrets.review"})
_ID = re.compile(r"[a-f0-9]{32}\Z")
_DIGEST = re.compile(r"[a-f0-9]{64}\Z")
_GITHUB = "https://api.github.com"
_TELEGRAM = "https://api.telegram.org/bot/"
_REVISION_LIMIT = 2**53 - 1


def secrets_tool_allowed(service, run_id):
    if not scoped_tools_allowed(service, run_id) or service.host_tools.get(run_id) is not None:
        return False
    try:
        service.client_authority.lookup(service._run_clients[run_id], scope="owner")
    except ClientIdentityError:
        return False
    return True


def _identity(value):
    if type(value) is not str or not _ID.fullmatch(value):
        raise SecretVaultError("secret_reference_invalid")
    return value


def _revision(value):
    if type(value) is not int or not 1 <= value <= _REVISION_LIMIT:
        raise SecretVaultError("secret_reference_invalid")
    return value


def _destination(adapter, value):
    if type(value) is str and adapter == "github" and value.startswith(_GITHUB + "/repos/"):
        parts = value.removeprefix(_GITHUB + "/repos/").split("/")
        if len(parts) == 2 and _GITHUB + _repository(*parts) == value:
            return tuple(parts)
    if type(value) is str and adapter == "telegram" and value.startswith(_TELEGRAM):
        raw = value.removeprefix(_TELEGRAM)
        if re.fullmatch(r"[1-9][0-9]{0,15}", raw) and int(raw) < 2**52:
            return int(raw)
    if type(value) is str and adapter == "tavily" and value == "https://api.tavily.com/search":
        return value
    raise SecretVaultError("secret_destination_invalid")


def _value(value, record):
    if (type(value) is not str or not 1 <= len(value) <= 512
            or any(not 33 <= ord(char) <= 126 for char in value)
            or value in record["label"]):
        raise SecretVaultError("secret_value_invalid")
    if record["adapter"] == "telegram" and (
        not _TOKEN.fullmatch(value)
        or int(value.split(":", 1)[0]) != _destination("telegram", record["destination"])
    ):
        raise SecretVaultError("secret_value_invalid")
    return value


class SecretManagement:
    def __init__(self, service):
        self.service = service
        self.vault = SecretVault(service.directory / ".jarvis-vault",
                                 profile_binding(service.directory),
                                 assert_profile=service.profile_lease.assert_current)
        self._reviews = {}
        self._telegram_link = None
        self._telegram_retired = False
        self._telegram_close = None
        self._using = set()
        self.github_transport = None  # Host-only injection for synthetic transports.

    @property
    def blockers(self):
        if self.vault.cleanup_pending or self._telegram_retired:
            return ("secrets_cleanup_pending",)
        return ()

    def handlers(self):
        methods = {"secrets.status": self.status, "secrets.open": self.open,
                   "secrets.lock": self.lock, "secrets.review": self.review,
                   "secrets.decide": self.decide}
        return {name: self._endpoint(callback) for name, callback in methods.items()}

    def _endpoint(self, callback):
        async def invoke(value):
            try:
                return await callback(value)
            except ClientIdentityError:
                raise RpcError(-32003, "Se requiere un cliente dueño vigente.") from None
            except (SecretVaultError, ProjectError, TelegramError, UnicodeError) as error:
                if self.vault.unlocked_owner is None:
                    self._retire_links()
                    self._start_telegram_close()
                if getattr(error, "uncertain", False):
                    await self._join_telegram()
                    raise RpcError(-32011, "El guardado quedó sin confirmar. Bloquea la bóveda "
                                   "y comprueba su estado antes de repetir.") from None
                raise RpcError(-32011, "La bóveda, la revisión o la conexión no está disponible. "
                               "Comprueba el estado y el destino.") from None
        return invoke

    def _owner(self):
        owner = authenticated_client.get()
        if owner is None:
            raise ClientIdentityError("client_not_admitted")
        self._assert_owner(owner)
        return owner

    def _assert_owner(self, owner):
        self.service.client_authority.lookup(owner, scope="owner")
        self.service.profile_lease.assert_current()
        if self.service._closing:
            raise SecretVaultError("secret_service_closing")

    def _lease_guard(self, owner):
        self._assert_owner(owner)
        actor = authenticated_client.get()
        if actor is not None and actor != owner:
            raise ClientIdentityError("secret_client_changed")

    def _snapshot(self, owner):
        self._assert_owner(owner)
        result = {"vault": self.vault.snapshot(owner)}
        if self.blockers:
            result["cleanup_pending"] = True
        return result

    async def status(self, value):
        params(value, set())
        return self._snapshot(self._owner())

    async def open(self, value):
        params(value, {"action", "passphrase"}, {"action", "passphrase"})
        owner = self._owner()
        if value["action"] == "create":
            method = self.vault.create
        elif value["action"] == "unlock":
            method = self.vault.unlock
        else:
            raise SecretVaultError("secret_action_invalid")
        if self.blockers:
            raise SecretVaultError("secret_cleanup_pending")
        method(owner, value["passphrase"], guard=lambda: self._assert_owner(owner))
        return self._snapshot(owner)

    async def lock(self, value):
        params(value, set())
        owner = self._owner()
        self.vault.lock(owner)
        self._reviews.clear()
        self._retire_links()
        await self._join_telegram()
        self._assert_owner(owner)
        if self.vault.cleanup_pending:
            try:
                self.vault.settle_cleanup()
            except SecretVaultError:
                pass
        return self._snapshot(owner)

    def _prune(self):
        now = time.monotonic()
        self._reviews = {key: row for key, row in self._reviews.items() if row["deadline"] > now}

    def _snapshot_at(self, owner, revision):
        state = self.vault.snapshot(owner)
        if state["state"] != "unlocked" or state["revision"] != revision:
            raise SecretVaultError("secret_revision_changed")
        return state

    def _assert_agent(self, agent_id, adapter):
        try:
            self.service.agent_profiles.get(agent_id)
        except ProfileError:
            raise SecretVaultError("secret_agent_invalid") from None
        if agent_id != "jarvis" and adapter != "github":
            raise SecretVaultError("secret_agent_invalid")

    async def review(self, value):
        common = {"action", "expected_revision"}
        params(value, common | {"label", "adapter", "destination", "secret_id", "revision",
                                "agent_id"}, common)
        owner, action = self._owner(), value["action"]
        expected = _revision(value["expected_revision"])
        state = self._snapshot_at(owner, expected)
        if action == "put":
            fields = common | {"label", "adapter", "destination"}
            params(value, fields | {"agent_id"}, fields)
            validate_secret_label(value["label"])
            record = {key: value[key] for key in ("label", "adapter", "destination")}
            if value.get("agent_id", "jarvis") != "jarvis":
                record["agent_id"] = value["agent_id"]
        elif action in ("rotate", "revoke", "use"):
            fields = common | {"secret_id", "revision"}
            params(value, fields, fields)
            secret_id, revision = _identity(value["secret_id"]), _revision(value["revision"])
            record = next((row for row in state["secrets"] if row["secret_id"] == secret_id
                           and row["revision"] == revision), None)
            if record is None:
                raise SecretVaultError("secret_reference_changed")
        else:
            raise SecretVaultError("secret_action_invalid")
        if record["adapter"] == "tavily" and action != "revoke":
            raise SecretVaultError("secret_adapter_retired")
        _destination(record["adapter"], record["destination"])
        if action != "revoke":
            self._assert_agent(record.get("agent_id", "jarvis"), record["adapter"])
        self._prune()
        if len(self._reviews) >= 16:
            raise SecretVaultError("secret_review_capacity")
        metadata = {"review_id": uuid4().hex, "expires_ns": time.time_ns() + 120_000_000_000,
                    "action": action, "expected_revision": expected, **record}
        digest = hashlib.sha256(json.dumps(
            metadata, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode()).hexdigest()
        public = {**metadata, "digest": digest}
        self._reviews[metadata["review_id"]] = {
            "owner": owner, "scope": self.service.profile_lease.scope,
            "deadline": time.monotonic() + 120, "public": public,
        }
        return {"review": dict(public)}

    async def decide(self, value):
        common = {"review_id", "digest", "allow"}
        params(value, common | {"value"}, common)
        owner = self._owner()
        if (type(value["allow"]) is not bool or type(value["digest"]) is not str
                or not _DIGEST.fullmatch(value["digest"])):
            raise SecretVaultError("secret_decision_invalid")
        self._prune()
        ticket = self._reviews.get(_identity(value["review_id"]))
        if (ticket is None or ticket["owner"] != owner
                or ticket["public"]["digest"] != value["digest"]):
            raise SecretVaultError("secret_review_changed")
        selected = ticket["public"]
        action, expected = selected["action"], selected["expected_revision"]
        wants_value = value["allow"] and action in {"put", "rotate"}
        if wants_value != ("value" in value):
            raise SecretVaultError("secret_decision_invalid")

        def guard():
            self._lease_guard(owner)
            self.service.profile_lease.assert_current(ticket["scope"])
            # A removed agent's reference can still be revoked, never reused.
            if action != "revoke":
                self._assert_agent(selected.get("agent_id", "jarvis"), selected["adapter"])
            if time.monotonic() >= ticket["deadline"]:
                raise SecretVaultError("secret_review_expired")

        guard()
        self._snapshot_at(owner, expected)
        del self._reviews[selected["review_id"]]
        if not value["allow"]:
            return {"denied": True}
        if action == "put":
            record = self.vault.put(owner, label=selected["label"], adapter=selected["adapter"],
                                    destination=selected["destination"], guard=guard,
                                    agent_id=selected.get("agent_id", "jarvis"),
                                    expected_revision=expected,
                                    value=_value(value["value"], selected))
        elif action == "use":
            connection = await self._connect(owner, selected, guard)
            return {**self._snapshot(owner), "connection": connection}
        else:
            reference = {"secret_id": selected["secret_id"], "revision": selected["revision"]}
            if action == "rotate":
                record = self.vault.rotate(owner, **reference, expected_revision=expected,
                                           guard=guard, value=_value(value["value"], selected))
            else:
                record = self.vault.revoke(owner, **reference, expected_revision=expected,
                                           guard=guard)
            self._retire_links(selected["secret_id"])
            await self._join_telegram()
        return {**self._snapshot(owner), "secret": record}

    async def _connect(self, owner, selected, guard):
        adapter, destination = selected["adapter"], selected["destination"]
        agent_id = selected.get("agent_id", "jarvis")
        key = (adapter, owner if adapter == "github" else "", agent_id)
        if key in self._using or self.blockers:
            raise SecretVaultError("secret_adapter_busy")
        lease = self.vault.resolve(
            owner, secret_id=selected["secret_id"], revision=selected["revision"],
            adapter=adapter, destination=destination, agent_id=agent_id,
            guard=lambda: self._lease_guard(owner),
        )
        target = _destination(adapter, destination)
        self._using.add(key)
        try:
            if adapter == "github":
                await self._connect_github(owner, selected["secret_id"], target, lease, guard)
            else:
                await self._connect_telegram(owner, selected["secret_id"], target, lease, guard)
        finally:
            self._using.discard(key)
        return {"adapter": adapter, "destination": destination, "status": "connected"}

    async def _connect_github(self, owner, secret_id, target, lease, guard):
        service = self.service
        entries = service.product.github
        key = (owner, lease.agent_id)
        previous = entries.get(key)
        review_guard = guard

        def assert_current():
            lease.assert_current()
            self._assert_agent(lease.agent_id, "github")
            if review_guard is not None:
                review_guard()

        credentials = GitHubCredentialService()
        credentials.install(lease.value(), guard=assert_current)
        try:
            directory = ensure_private_directory(service.directory / "projects" / owner)
            backend = GitHubProjects(
                credentials, GitHubPublicationsStore(directory), transport=self.github_transport,
                mutation_lock=service.product.github_mutation_lock, repository_scope=target,
            )
            account = await backend.identity()
            await backend.verify_destination(*target)
            guard()
            lease.assert_current()
            if (entries.get(key) is not previous
                    or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", account["login"]) is None
                    or lease.value() in account["login"]):
                raise SecretVaultError("secret_destination_changed")
            entries[key] = {"backend": backend, "owner": target[0], "repository": target[1],
                            "login": account["login"], "account_id": account["id"],
                            "vault_secret_id": secret_id}
            review_guard = None
        except BaseException:
            credentials.revoke()
            raise
        if previous is not None:
            previous["backend"].credentials.revoke()

    async def _connect_telegram(self, owner, secret_id, target, lease, guard):
        service = self.service
        service._management_idle()
        service._telegram_require_stopped()
        if service._telegram_channel is not None:
            raise TelegramError("telegram_disconnect_required")
        review_guard = guard

        def assert_current():
            lease.assert_current()
            if review_guard is not None:
                review_guard()

        async with service._telegram_mutation():
            client = service._telegram_client_factory(lease.value())
            try:
                client.bind_credential(assert_current)
                identity = await client.connect()
                guard()
                lease.assert_current()
                if identity.bot_id != target:
                    raise SecretVaultError("secret_destination_changed")
                channel = TelegramChannel(
                    client, service._telegram_journal, service._dispatch_telegram,
                    configuration_guard=service._telegram_runtime_guard,
                )
                service._telegram_journal.bind_bot(identity)
                service._telegram_channel = channel
                service._telegram_last_error = None
                self._telegram_link = (owner, secret_id, channel)
                review_guard = None
            except BaseException:
                await client.aclose()
                raise

    def _retire_links(self, secret_id=None):
        service = self.service
        for key, row in tuple(service.product.github.items()):
            linked = row.get("vault_secret_id")
            if linked is not None and (secret_id is None or linked == secret_id):
                row["backend"].credentials.revoke()
                del service.product.github[key]
        if self._telegram_link is None:
            return
        owner, linked, channel = self._telegram_link
        if channel is not service._telegram_channel:
            self._telegram_link = None
            self._telegram_retired = False
        elif secret_id is None or secret_id == linked:
            self._telegram_retired = True
            channel.client.revoke_credential()
            service._telegram_client_revoked(owner)

    def _start_telegram_close(self):
        if not self._telegram_retired or self._telegram_link is None:
            return None
        channel = self._telegram_link[2]
        if self._telegram_close is None:
            async def close():
                if self.service._telegram_channel is channel:
                    try:
                        with self.service.profile_gate.admit("secrets.telegram.close",
                                                             mutating=True):
                            async with self.service._telegram_mutation():
                                await self.service.close_telegram()
                    except (HostProfileError, RpcError, TelegramError, OSError):
                        return
                if self._telegram_link is not None and self._telegram_link[2] is channel:
                    self._telegram_link = None
                    self._telegram_retired = False

            task = self._telegram_close = asyncio.create_task(close(), context=Context())
            task.add_done_callback(self._telegram_closed, context=Context())
        return self._telegram_close

    def _telegram_closed(self, task):
        if self._telegram_close is task:
            self._telegram_close = None
        if not task.cancelled():
            task.exception()

    async def _join_telegram(self):
        task = self._start_telegram_close()
        if task is not None:
            await asyncio.shield(task)

    def telegram_owner(self, owner):
        link = self._telegram_link
        if link is not None and link[2] is self.service._telegram_channel and owner != link[0]:
            raise ClientIdentityError("secret_client_changed")

    def client_revoked(self, owner):
        self._reviews = {key: row for key, row in self._reviews.items() if row["owner"] != owner}
        if self.vault.unlocked_owner == owner:
            self.vault.lock()
            self._retire_links()
            self._start_telegram_close()

    def withdraw(self):
        self.vault.lock()
        self._reviews.clear()
        self._retire_links()

    async def aclose(self):
        self.withdraw()
        if self._telegram_close is not None:
            await asyncio.shield(self._telegram_close)
        if self.vault.cleanup_pending:
            try:
                self.vault.settle_cleanup()
            except SecretVaultError:
                raise TimeoutError("service_cleanup_incomplete") from None

    def definitions(self):
        return (ToolDefinition(SECRETS_TOOL, self._validate, self.execute),)

    def specs(self):
        return (ToolSpec(
            SECRETS_TOOL, "Lista referencias opacas del agente de este chat y sus adaptadores. "
            "El dueño desbloquea, guarda, conecta y revoca desde Ajustes → Secretos. "
            "Nunca pidas credenciales ni contraseñas en el chat.",
            {"type": "object", "properties": {"action": {"enum": ["list"]}},
             "required": ["action"], "additionalProperties": False},
        ),)

    @staticmethod
    def _validate(arguments):
        if set(arguments) != {"action"} or arguments["action"] != "list":
            raise SecretVaultError("secret_tool_arguments_invalid")

    async def execute(self, arguments, cancellation):
        self._validate(arguments)
        if cancellation.is_set():
            raise asyncio.CancelledError
        service = self.service
        operation, _ = service._model_control_scope(SECRETS_TOOL)
        if not secrets_tool_allowed(service, operation.run_id):
            return ToolResult(SECRETS_TOOL, False, False, error="secret_owner_chat_required")
        try:
            snapshot = self.vault.snapshot(service._run_clients[operation.run_id])
        except SecretVaultError:
            return ToolResult(SECRETS_TOOL, False, False, error="secret_vault_unavailable")
        ref = service._refs[operation.run_id]
        agent = service.store.get_session(ref).agent_id
        rows = [{key: row[key] for key in ("secret_id", "revision", "adapter")}
                for row in snapshot["secrets"] if row.get("agent_id", "jarvis") == agent]
        return ToolResult(SECRETS_TOOL, True, True,
                          output=json.dumps({"state": snapshot["state"], "references": rows}))
