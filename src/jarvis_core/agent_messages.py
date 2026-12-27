"""Public contact cards and bounded, data-only envelopes for two local services."""

import base64
import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from uuid import uuid4

from .agent_link import validate_endpoint
from .profiles import agent_identity
from .protocol import RpcError
from .tools import canonical_arguments

SECOND = 1_000_000_000
_PREFIX = "jarvis1."


def require(condition):
    if not condition:
        raise RpcError(-32602, "El contacto, el mensaje o su plazo no son válidos.")


def identity(value):
    require(type(value) is str and re.fullmatch("[0-9a-f]{32}", value))
    return value


def content(value):
    require(type(value) is str and value.strip() and not value.lstrip().startswith("/")
            and len(value) <= 4000
            and all(c in "\t\n" or unicodedata.category(c) not in {"Cc", "Cs"} for c in value)
            and len(value.encode()) <= 4000)
    return value


def timeout(seconds):
    require(type(seconds) is int and 1 <= seconds <= 300)
    return seconds


def digest(message):
    return hashlib.sha256(canonical_arguments(message).encode()).hexdigest()


@dataclass(frozen=True)
class Contact:
    endpoint: dict
    card: dict

    @property
    def fingerprint(self):
        return self.card["fingerprint"]

    @classmethod
    def create(cls, endpoint, session_id, agent_id, nonce=None):
        data = {"endpoint": validate_endpoint(endpoint), "session_id": identity(session_id),
                "agent_id": agent_identity(agent_id),
                "nonce": uuid4().hex if nonce is None else identity(nonce)}
        encoded = base64.urlsafe_b64encode(canonical_arguments(data).encode()).decode()
        code = _PREFIX + encoded.rstrip("=")
        return cls(data["endpoint"], {
            "code": code, "session_id": session_id, "agent_id": agent_id,
            "fingerprint": hashlib.sha256(code.encode()).hexdigest(),
        })

    @classmethod
    def parse(cls, code, local):
        require(type(code) is str and len(code) <= 2048
                and re.fullmatch(r"jarvis1\.[A-Za-z0-9_-]+", code))
        try:
            data = json.loads(base64.urlsafe_b64decode(code[len(_PREFIX):] + "==="))
            require(type(data) is dict and set(data) == {
                "endpoint", "session_id", "agent_id", "nonce"})
            peer = cls.create(**data)
        except (ValueError, RecursionError):
            raise RpcError(-32602, "El código de contacto no es válido.") from None
        require(peer.card["code"] == code and all(
            peer.endpoint[k] != local.endpoint[k] for k in ("path", "public_key")))
        return peer


@dataclass
class Exchange:
    question: dict
    incoming: bool
    status: str
    reply: str | None = None
    reply_id: str | None = None

    @property
    def deadline(self):
        return self.question["sent_ns"] + self.question["timeout_seconds"] * SECOND

    def view(self, now):
        left = max(0, self.deadline - now)
        status = self.status
        if status == "pending" and not left:
            status = "expired"
        return {"id": self.question["id"], "run_id": self.question["run_id"],
                "text": self.question["text"], "reply": self.reply, "status": status,
                "direction": "incoming" if self.incoming else "outgoing",
                "remaining_seconds": (left + SECOND - 1) // SECOND if status == "pending" else 0}


def validate_message(message, now):
    """The monotonic clock is shared across processes on this Mac, including QA peers."""
    common = {"kind", "source", "target", "id", "run_id", "text", "sent_ns"}
    require(message.get("kind") in ("ask", "reply"))
    fields = {"timeout_seconds"} if message["kind"] == "ask" else {"parent_id", "parent_digest"}
    require(set(message) == common | fields)
    identity(message["id"])
    identity(message["run_id"])
    content(message["text"])
    sent = message["sent_ns"]
    require(type(sent) is int and 0 < sent <= now)
    if message["kind"] == "ask":
        require(now < sent + timeout(message["timeout_seconds"]) * SECOND)
    else:
        require(identity(message["parent_id"]) != message["id"])
