"""One-run native credential prompt for an exact GitHub identity check."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from uuid import uuid4

from jarvis_core.client_identity import ClientIdentityError
from jarvis_core.product_projects_github import GitHubCredentialService, GitHubHTTPS, GitHubProjects
from jarvis_core.protocol import RpcError
from jarvis_core.runtime import ToolDefinition, ToolResult
from jarvis_core.scoped_tools import scoped_tools_allowed
from jarvis_core.state import SessionRef
from jarvis_core.tools import ToolSpec

GITHUB_CREDENTIAL_TOOL = "request_github_credential"
_DESTINATION = "https://api.github.com/user"


def github_credential_tool_allowed(service, run_id):
    if not scoped_tools_allowed(service, run_id) or service.host_tools.get(run_id) is not None:
        return False
    try:
        service.client_authority.lookup(service._run_clients[run_id], scope="owner")
    except ClientIdentityError:
        return False
    return True


@dataclass
class _Prompt:
    id: str
    run_id: str
    ref: SessionRef
    client_id: str
    expires: float
    cancellation: asyncio.Event = field(repr=False)
    result: asyncio.Future[str] = field(repr=False)
    verification: asyncio.Task[str] | None = field(default=None, repr=False)


class SecureCredentialTools:
    def __init__(self, service, *, transport=None, clock=time.monotonic, ttl=180):
        self.service = service
        self._prompts: dict[str, _Prompt] = {}
        self._transport = transport
        self._clock, self._ttl = clock, ttl

    @staticmethod
    def _validate(arguments):
        if arguments:
            raise ValueError("credential_tool_arguments_invalid")

    def definitions(self):
        return (ToolDefinition(GITHUB_CREDENTIAL_TOOL, self._validate, self._execute,
                               requires_confirmation=False),)

    def specs(self):
        return (ToolSpec(
            GITHUB_CREDENTIAL_TOOL,
            "Pide al dueño un token en un campo seguro para comprobar una cuenta de GitHub. "
            "Úsala sólo si la persona solicita esa comprobación. El token se usa una vez "
            "para api.github.com/user y se retira. No pidas credenciales en el chat.",
            {"type": "object", "properties": {}, "additionalProperties": False},
        ),)

    @staticmethod
    def _unavailable():
        return RpcError(-32003, "Esta solicitud de credencial ya no está disponible.")

    def _assert_live(self, prompt):
        service = self.service
        if (self._prompts.get(prompt.run_id) is not prompt or prompt.cancellation.is_set()
                or prompt.result.done() or self._clock() >= prompt.expires
                or service._refs.get(prompt.run_id) != prompt.ref
                or service._run_clients.get(prompt.run_id) != prompt.client_id):
            raise self._unavailable()
        try:
            if not github_credential_tool_allowed(service, prompt.run_id):
                raise self._unavailable()
            service.product._authorize(prompt.client_id, "credential.decide", prompt.ref, {})
            service._assert_run_client(prompt.run_id)
            service.provider_choice.assert_current(service._provider_epochs[prompt.run_id])
            service._adapter.bridge.assert_can_execute(prompt.run_id)
        except Exception:
            raise self._unavailable() from None

    def _matching(self, ref, run_id, client_id):
        prompt = self._prompts.get(run_id)
        if (prompt is None or prompt.ref != ref or prompt.client_id != client_id
                or prompt.verification is not None):
            raise self._unavailable()
        self._assert_live(prompt)
        return prompt

    def snapshot(self, ref, run_id, client_id):
        try:
            prompt = self._matching(ref, run_id, client_id)
        except RpcError:
            return None
        return {"id": prompt.id, "run_id": prompt.run_id, "adapter": "github",
                "destination": _DESTINATION, "status": "pending"}

    async def decide(self, ref, run_id, client_id, arguments):
        prompt = self._matching(ref, run_id, client_id)
        if type(arguments) is not dict or arguments.get("id") != prompt.id:
            raise self._unavailable()
        if set(arguments) == {"id", "allow"} and arguments["allow"] is False:
            status = "declined"
            prompt.result.set_result(status)
        elif (set(arguments) == {"id", "allow", "token"} and arguments["allow"] is True
              and type(arguments["token"]) is str and arguments["token"].isascii()
              and 0 < len(arguments["token"]) <= 512):
            prompt.verification = asyncio.create_task(self._verify(prompt, arguments["token"]))
            try:
                status = await asyncio.shield(prompt.verification)
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
                raise self._unavailable() from None
        else:
            raise RpcError(-32602, "La respuesta segura no es válida.")
        return {"id": prompt.id, "status": status}

    async def _verify(self, prompt, token):
        credentials = GitHubCredentialService()
        try:
            self._assert_live(prompt)
            credentials.install(token)
            transport = self._transport
            if transport is None:
                transport = GitHubHTTPS(before_dispatch=lambda: self._assert_live(prompt))
            backend = GitHubProjects(credentials, transport=transport)
            self._assert_live(prompt)
            await backend.identity()
            self._assert_live(prompt)
            status = "verified"
        except RpcError:
            if not prompt.result.done():
                prompt.result.set_result("unavailable")
            raise self._unavailable() from None
        except Exception:
            status = "rejected"
        finally:
            credentials.revoke()
        if not prompt.result.done():
            prompt.result.set_result(status)
        return status

    async def _execute(self, arguments, cancellation):
        self._validate(arguments)
        operation, _ = self.service._model_control_scope(GITHUB_CREDENTIAL_TOOL)
        run_id = operation.run_id
        ref = self.service._refs[run_id]
        if run_id in self._prompts or len(self._prompts) >= 16:
            return ToolResult(GITHUB_CREDENTIAL_TOOL, False, False, error="credential_prompt_busy")
        result = asyncio.get_running_loop().create_future()
        prompt = _Prompt(uuid4().hex, run_id, ref, self.service._run_clients[run_id],
                         self._clock() + self._ttl, cancellation, result)
        self._prompts[run_id] = prompt
        cancelled = asyncio.create_task(cancellation.wait())
        try:
            self._assert_live(prompt)
            await asyncio.wait((result, cancelled), timeout=self._ttl,
                               return_when=asyncio.FIRST_COMPLETED)
            if cancellation.is_set():
                raise asyncio.CancelledError
            if not result.done():
                return ToolResult(GITHUB_CREDENTIAL_TOOL, False, False,
                                  error="credential_prompt_expired")
            status = result.result()
            if status != "verified":
                return ToolResult(GITHUB_CREDENTIAL_TOOL, False, False,
                                  error="credential_" + status)
            return ToolResult(GITHUB_CREDENTIAL_TOOL, True, True,
                              output=json.dumps({"adapter": "github", "status": status}))
        finally:
            self._prompts.pop(run_id, None)
            tasks = [cancelled]
            if prompt.verification is not None:
                tasks.append(prompt.verification)
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
