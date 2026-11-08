"""Read-only reference catalog and the host-owned connector registrations."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from types import MappingProxyType

from jarvis_core.protocol import RpcError

# IDs belong to Jarvis. The pinned source of the display names is the channel
# census in OPENCLAW_BASELINE_PARITY.json, not a plugin or an install source.
_REFERENCE = MappingProxyType({
    "a2a": "A2A", "buzz": "Buzz", "clickclack": "ClickClack", "discord": "Discord",
    "feishu": "Feishu", "google-chat": "Google Chat", "imessage": "iMessage", "irc": "IRC",
    "line": "LINE", "matrix": "Matrix", "mattermost": "Mattermost",
    "microsoft-teams": "Microsoft Teams", "nextcloud-talk": "Nextcloud Talk", "nostr": "Nostr",
    "qq-bot": "QQ bot", "raft": "Raft", "reef": "Reef", "signal": "Signal", "slack": "Slack",
    "sms": "SMS", "synology-chat": "Synology Chat", "telegram": "Telegram", "tlon": "Tlon",
    "twitch": "Twitch", "voice-call": "Voice Call", "webchat": "WebChat", "wechat": "WeChat",
    "wecom": "WeCom", "whatsapp": "WhatsApp", "x-twitter": "X / Twitter", "yuanbao": "Yuanbao",
    "zalo": "Zalo", "zalo-clawbot": "Zalo ClawBot", "zalo-personal": "Zalo personal",
})
_ADOPTED = frozenset({"telegram"})
_IDENTIFIER = re.compile(r"[a-z][a-z0-9_-]{0,47}\Z")


def valid_connector_id(value):
    return type(value) is str and _IDENTIFIER.fullmatch(value) is not None


@dataclass(frozen=True, slots=True)
class ConnectorRuntime:
    connected: bool
    polling: str
    routes: int
    enabled_routes: int

    def __post_init__(self):
        if (
            type(self.connected) is not bool or type(self.polling) is not str
            or self.polling not in {"inactive", "running", "recovering", "stopping", "failed"}
            or type(self.routes) is not int or type(self.enabled_routes) is not int
            or not 0 <= self.enabled_routes <= self.routes
        ):
            raise ValueError("connector_runtime_invalid")


@dataclass(frozen=True, slots=True)
class ConnectorRegistration:
    connector_id: str
    adapter_revision: int
    transport: str
    capabilities: tuple[str, ...]
    status: Callable[[], ConnectorRuntime]

    def __post_init__(self):
        if (
            not valid_connector_id(self.connector_id) or self.connector_id not in _ADOPTED
            or type(self.adapter_revision) is not int or not 1 <= self.adapter_revision <= 65535
            or not valid_connector_id(self.transport) or not callable(self.status)
            or type(self.capabilities) is not tuple or not 1 <= len(self.capabilities) <= 32
            or not all(valid_connector_id(item) for item in self.capabilities)
            or len(set(self.capabilities)) != len(self.capabilities)
        ):
            raise ValueError("connector_registration_invalid")


class ConnectorCatalog:
    def __init__(self, *registrations: ConnectorRegistration):
        by_id = {}
        for registration in registrations:
            if (type(registration) is not ConnectorRegistration
                    or registration.connector_id in by_id):
                raise ValueError("connector_registration_invalid")
            by_id[registration.connector_id] = registration
        self._registrations = MappingProxyType(by_id)

    def _entry(self, connector_id):
        if not valid_connector_id(connector_id) or connector_id not in _REFERENCE:
            raise RpcError(-32602, "El identificador de conector no está en el catálogo.")
        registration = self._registrations.get(connector_id)
        return {
            "id": connector_id,
            "name": _REFERENCE[connector_id],
            "selected": connector_id in _ADOPTED,
            "registered": registration is not None,
            "adapter_revision": registration.adapter_revision if registration else None,
            "transport": registration.transport if registration else None,
            "capabilities": list(registration.capabilities) if registration else [],
        }

    def catalog(self, connector_id=None):
        ids = _REFERENCE if connector_id is None else (connector_id,)
        return {"connectors": [self._entry(item) for item in ids]}

    def status(self, connector_id):
        entry = self._entry(connector_id)
        registration = self._registrations.get(connector_id)
        if registration is None:
            return {"connector": entry, "runtime": None}
        runtime = registration.status()
        if type(runtime) is not ConnectorRuntime:
            raise RpcError(-32603, "El estado del conector no está disponible.")
        return {"connector": entry, "runtime": asdict(runtime)}
