"""Native owner import of declarative themes, independent of any inference run."""

import asyncio
import base64
import hashlib
import json
import time
from uuid import uuid4

from jarvis_core.plugin_catalog import fetch_declarative_json
from jarvis_core.plugin_packages import PluginError, parse_plugin_url
from jarvis_core.profile_themes import (
    ThemeError,
    theme_definition,
    theme_id,
    theme_mode,
    theme_revision,
    update_themes,
)
from jarvis_core.protocol import RpcError, _decode, authenticated_client

MAX_THEME_BYTES = 16 * 1024


def _invalid():
    return RpcError(-32602, "Revisa el formato del tema, sus colores y el identificador.")


def _retired():
    return RpcError(-32011, "Esta revisión ya no está vigente. Vuelve a elegir el tema.")


def _entry(raw):
    try:
        if not 1 <= len(raw) <= MAX_THEME_BYTES:
            raise _invalid()
        value = _decode(raw)
        if not isinstance(value, dict) or set(value) != {"id", "definition"}:
            raise _invalid()
        return {"id": theme_id(value["id"]), "definition": theme_definition(value["definition"])}
    except (ValueError, RecursionError):
        raise _invalid() from None


class ThemeImports:
    def __init__(self, tools):
        self.tools = tools
        self.service = tools.service
        self._ticket = None
        self._generation = 0

    def _guard(self, owner, scope):
        self.tools._assert_owner(owner)
        self.service.profile_lease.assert_current(scope)
        if self.service._maintenance:
            raise _retired()

    def _plugin_data(self, selection):
        fields = {"agent_id", "plugin_id", "path", "expected_revision", "expected_sha256"}
        if not isinstance(selection, dict) or selection.keys() != fields | {"resource_sha256"}:
            raise _invalid()
        try:
            guard = self.service._extension_guard(selection["agent_id"])
            resource = self.service.plugins.declarative_resource(
                **{key: selection[key] for key in fields}, kind="themes")
            if resource["sha256"] != selection["resource_sha256"]:
                raise _retired()
            raw = base64.b64decode(resource["content_base64"], validate=True)
            guard()
            return raw
        except PluginError:
            raise _retired() from None

    def _offer(self, owner, scope, revision, mode, url, raw=None, plugin=None):
        self._guard(owner, scope)
        state = self.service.config.theme_state()
        if state["revision"] != revision:
            raise _retired()
        public = {"review_id": uuid4().hex, "expected_revision": revision, "mode": mode,
                  "url": url, "stage": "download" if raw is None else "install",
                  "expires_at": time.time() + 120}
        change = None
        if plugin is not None:
            public["plugin"] = plugin
        if raw is not None:
            entry = _entry(raw)
            public.update(entry, bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
            change = {"action": "import", "expected_revision": revision, **entry}
            if mode is not None:
                change.update(apply=True, mode=mode)
            try:
                update_themes(state, change)
            except ThemeError:
                raise RpcError(-32011, "Ese tema ya existe o el catálogo está lleno.") from None
        encoded = json.dumps(public, sort_keys=True, separators=(",", ":")).encode()
        public["digest"] = hashlib.sha256(encoded).hexdigest()
        self._ticket = (owner, scope, public, change, time.monotonic() + 120)
        return {"review": public}

    async def review(self, params):
        owner = authenticated_client.get()
        scope = self.service.profile_lease.scope
        self._guard(owner, scope)
        self._generation += 1
        self._ticket = None
        sources = set(params) - {"mode", "expected_revision"}
        if sources not in ({"url"}, {"file_base64"}, {"plugin"}):
            raise _invalid()
        try:
            revision = theme_revision(params["expected_revision"])
            mode = None if params["mode"] is None else theme_mode(params["mode"])
            if "url" in params:
                url = parse_plugin_url(params["url"])
                return self._offer(owner, scope, revision, mode, url.canonical)
            if "plugin" in params:
                data = self._plugin_data(params["plugin"])
                return self._offer(owner, scope, revision, mode, None, data, params["plugin"])
            data = params["file_base64"]
            if not isinstance(data, str) or len(data) > 4 * ((MAX_THEME_BYTES + 2) // 3):
                raise _invalid()
            raw = base64.b64decode(data, validate=True)
        except (KeyError, ValueError):
            raise _invalid() from None
        return self._offer(owner, scope, revision, mode, None, raw)

    async def decide(self, params):
        owner = authenticated_client.get()
        self.tools._assert_owner(owner)
        if (set(params) != {"review_id", "digest", "allow"} or type(params["allow"]) is not bool
                or self._ticket is None):
            raise _retired()
        client, scope, review, change, deadline = self._ticket
        if (owner != client or params["review_id"] != review["review_id"]
                or params["digest"] != review["digest"]):
            raise _retired()
        self._ticket = None
        if not params["allow"]:
            return {"denied": True}
        generation = self._generation

        def guard():
            self._guard(owner, scope)
            if time.monotonic() >= deadline or self._generation != generation:
                raise _retired()
            if asyncio.current_task().cancelling():
                raise asyncio.CancelledError
            if "plugin" in review:
                raw = self._plugin_data(review["plugin"])
                if hashlib.sha256(raw).hexdigest() != review["sha256"]:
                    raise _retired()

        guard()
        if self.service.config.theme_state()["revision"] != review["expected_revision"]:
            raise _retired()
        if change is None:
            try:
                raw = await fetch_declarative_json(
                    review["url"], limit=MAX_THEME_BYTES, guard=guard, timeout=12)
            except PluginError:
                raise RpcError(-32011, "No se pudo descargar el JSON público del tema.") from None
            guard()
            return self._offer(owner, scope, review["expected_revision"], review["mode"],
                               review["url"], raw)
        try:
            with self.service.profile_gate.admit("themes.import.publish", mutating=True):
                state = self.service._write_configuration(lambda: self.service.config.change_theme(
                    change, before_publish=guard))
        except ThemeError:
            raise _retired() from None
        return {"saved": True, "revision": state["revision"], "sha256": review["sha256"],
                "id": review["id"], "selection": state["selection"]}
