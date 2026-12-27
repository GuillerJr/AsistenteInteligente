"""A-50. One authenticated operation per connection, local to the current user.

This socket carries no RPC identity, profile bearer or generic method dispatch.
Each service starts with a new signing key. The caller admits the public keys
out of band and controls what each session may send or receive. Signatures bind
the peers, path, fresh challenges, directions and exact bytes. Privacy relies
on the local private profile, not on encryption against the same Mac account.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import hashlib
import json
import os
import re
import secrets
import socket
import stat
import sys
from collections.abc import Awaitable, Callable
from contextvars import Context
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from jarvis_core.protocol import _decode
from jarvis_core.recovery_fs import Directory, FileIdentity

_SOCKET = "agents.sock"
_MAGIC = b"jarvis.agent/1\x00"
_LIMIT = 64 * 1024
_CONNECTIONS = 8
_TIMEOUT = 10
_Stamp = tuple[FileIdentity, FileIdentity, int]


class AgentLinkError(ValueError):
    """Safe transport status. A lost acknowledgement never implies non-delivery."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def validate_endpoint(endpoint: dict) -> dict:
    """Check a public invitation without probing any path or requiring a listener."""
    if type(endpoint) is not dict or endpoint.keys() != {"path", "public_key"}:
        raise AgentLinkError("agent_link_invalid")
    path, key = endpoint["path"], endpoint["public_key"]
    if type(key) is not str or not re.fullmatch(r"[0-9a-f]{64}", key):
        raise AgentLinkError("agent_link_invalid")
    _validate_path(path)
    return {"path": path, "public_key": key}


def _validate_path(path: str) -> None:
    if (
        type(path) is not str
        or not path.isprintable()
        or len(path.encode()) > 103
        or Path(path).anchor != "/"
        or str(Path(path)) != path
        or ".." in Path(path).parts
        or Path(path).name != _SOCKET
    ):
        raise AgentLinkError("agent_link_invalid")


def _check_deadline(deadline: float) -> None:
    if asyncio.get_running_loop().time() >= deadline:
        raise AgentLinkError("agent_link_timeout")


def _stamp(folder: Directory) -> _Stamp:
    info = os.stat(_SOCKET, dir_fd=folder.fd, follow_symlinks=False)
    if (
        not stat.S_ISSOCK(info.st_mode)
        or stat.S_IMODE(info.st_mode) != 0o600
        or info.st_uid != os.getuid()
        or info.st_nlink != 1
    ):
        raise AgentLinkError("agent_link_unsafe")
    folder.check()
    return folder.identity, FileIdentity.of(info), info.st_ctime_ns


def _inspect(path: Path) -> _Stamp:
    with Directory(path.parent) as folder:
        return _stamp(folder)


def _encode(payload: dict) -> bytes:
    if type(payload) is not dict:
        raise AgentLinkError("agent_link_frame")
    try:
        body = json.dumps(
            payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode()
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise AgentLinkError("agent_link_frame") from None
    if len(body) > _LIMIT:
        raise AgentLinkError("agent_link_frame")
    return body


def _frame(key: Ed25519PrivateKey, context: bytes, body: bytes) -> bytes:
    return len(body).to_bytes(4) + key.sign(context + body) + body


async def _read(
    reader: asyncio.StreamReader, peer: Ed25519PublicKey, context: bytes
) -> tuple[dict, bytes]:
    size = int.from_bytes(await reader.readexactly(4))
    if not 0 < size <= _LIMIT:
        raise AgentLinkError("agent_link_frame")
    signature = await reader.readexactly(64)
    body = await reader.readexactly(size)
    peer.verify(signature, context + body)
    try:
        payload = _decode(body)
    except (ValueError, RecursionError):
        raise AgentLinkError("agent_link_frame") from None
    if type(payload) is not dict:
        raise AgentLinkError("agent_link_frame")
    return payload, hashlib.sha256(body).digest()


def _session(hello: bytes, recipient: bytes, path: Path, challenge: bytes) -> bytes:
    return hello + recipient + hashlib.sha256(os.fsencode(path)).digest() + challenge


class AgentLink:
    """A profile-owned listener with an ephemeral identity and a single callback."""

    def __init__(
        self,
        directory: Path,
        receive: Callable[[str, dict], Awaitable[dict]],
        allowed: Callable[[str], bool],
        *,
        recover_stale: Callable[[], None] | None = None,
    ):
        self._path = directory / _SOCKET
        self._key = Ed25519PrivateKey.generate()
        self._public = self._key.public_key().public_bytes_raw()
        self._receive = receive
        self._allowed = allowed
        self._recover_stale = recover_stale
        self._lock = asyncio.Lock()
        self._closed = False
        self._identity: _Stamp | None = None
        self._server: asyncio.Server | None = None
        self._incoming: dict[asyncio.Task, asyncio.StreamWriter] = {}
        self._outgoing: set[asyncio.StreamWriter] = set()
        self._sending = 0

    @property
    def endpoint(self) -> dict:
        return validate_endpoint({"path": str(self._path), "public_key": self._public.hex()})

    def _recover(self, folder: Directory) -> None:
        # A lease and a refused connection are both required to remove a stale name.
        if self._recover_stale is None:
            raise AgentLinkError("agent_link_busy")
        self._recover_stale()
        before = _stamp(folder)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.1)
            if probe.connect_ex(str(self._path)) != errno.ECONNREFUSED:
                raise AgentLinkError("agent_link_busy")
        self._recover_stale()
        if before != _stamp(folder):
            raise AgentLinkError("agent_link_unsafe")
        os.unlink(_SOCKET, dir_fd=folder.fd)

    def _remove(self) -> None:
        if self._identity is None:
            return
        with contextlib.suppress(OSError, AgentLinkError), Directory(self._path.parent) as folder:
            if self._identity == _stamp(folder):
                os.unlink(_SOCKET, dir_fd=folder.fd)
        self._identity = None

    async def start(self) -> None:
        async with self._lock:
            if self._closed:
                raise AgentLinkError("agent_link_closed")
            if self._server is not None:
                self._check_current()
                return
            _validate_path(str(self._path))
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                with Directory(self._path.parent) as folder:
                    if os.path.lexists(self._path):
                        self._recover(folder)
                    # Never pass path= to asyncio, which could unlink an existing socket.
                    listener.bind(str(self._path))
                    os.chmod(self._path, 0o600, follow_symlinks=False)
                    self._identity = _stamp(folder)
                options = {"cleanup_socket": False} if sys.version_info >= (3, 13) else {}
                self._server = await asyncio.start_unix_server(
                    self._accept, sock=listener, limit=_LIMIT, backlog=_CONNECTIONS,
                    start_serving=False, **options,
                )
                await asyncio.create_task(self._server.start_serving(), context=Context())
                self._check_current()
            except BaseException as exc:
                if self._server is not None:
                    self._server.close()
                    self._server = None
                listener.close()
                self._remove()
                if isinstance(exc, OSError):
                    raise AgentLinkError("agent_link_unavailable") from None
                raise

    def _check_current(self) -> None:
        if self._closed or self._server is None or not self._server.is_serving():
            raise AgentLinkError("agent_link_closed")
        try:
            if self._identity != _inspect(self._path):
                raise AgentLinkError("agent_link_unsafe")
        except OSError:
            raise AgentLinkError("agent_link_unavailable") from None

    def _admit(self, peer: str, deadline: float) -> None:
        self._check_current()
        if peer == self._public.hex() or self._allowed(peer) is not True:
            raise AgentLinkError("agent_link_denied")
        _check_deadline(deadline)

    def _accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._closed or len(self._incoming) >= _CONNECTIONS:
            writer.close()
            return
        # Never inherit the authenticated RPC client that first opened this listener.
        task = asyncio.create_task(self._serve(reader, writer), context=Context())
        self._incoming[task] = writer
        task.add_done_callback(self._incoming.pop, context=Context())

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        deadline = asyncio.get_running_loop().time() + _TIMEOUT
        try:
            async with asyncio.timeout_at(deadline):
                hello = await reader.readexactly(len(_MAGIC) + 64)
                if not hello.startswith(_MAGIC):
                    return
                public = hello[-64:-32]
                peer = Ed25519PublicKey.from_public_bytes(public)
                self._admit(public.hex(), deadline)
                challenge = secrets.token_bytes(32)
                session = _session(hello, self._public, self._path, challenge)
                writer.write(challenge + self._key.sign(session + b"server"))
                await writer.drain()
                peer.verify(await reader.readexactly(64), session + b"client")
                self._admit(public.hex(), deadline)
                writer.write(self._key.sign(session + b"ready"))
                await writer.drain()
                self._admit(public.hex(), deadline)
                payload, digest = await _read(reader, peer, session + b"request")
                self._admit(public.hex(), deadline)
                result = await self._receive(public.hex(), payload)
                frame = _frame(self._key, session + b"response" + digest, _encode(result))
                self._admit(public.hex(), deadline)
                writer.write(frame)
                await writer.drain()
        except Exception:
            # Fail closed. Never echo malformed input, authorization state or local errors.
            pass
        finally:
            writer.close()

    async def exchange(
        self,
        endpoint: dict,
        payload: dict,
        *,
        guard: Callable[[], None],
        timeout: float = 5,
    ) -> dict:
        if type(timeout) not in (float, int) or not 0 < timeout <= _TIMEOUT:
            raise AgentLinkError("agent_link_timeout")
        if self._sending >= _CONNECTIONS:
            raise AgentLinkError("agent_link_busy")
        deadline = asyncio.get_running_loop().time() + timeout
        endpoint = validate_endpoint(endpoint)
        path, public = Path(endpoint["path"]), endpoint["public_key"]
        self._admit(public, deadline)
        body = _encode(payload)
        self._sending += 1
        try:
            async with asyncio.timeout_at(deadline):
                expected = _inspect(path)
                reader, writer = await asyncio.open_unix_connection(str(path), limit=_LIMIT)
                self._outgoing.add(writer)
                try:
                    raw = bytes.fromhex(public)
                    peer = Ed25519PublicKey.from_public_bytes(raw)
                    hello = _MAGIC + self._public + secrets.token_bytes(32)
                    writer.write(hello)
                    await writer.drain()
                    session = _session(hello, raw, path, await reader.readexactly(32))
                    peer.verify(await reader.readexactly(64), session + b"server")
                    writer.write(self._key.sign(session + b"client"))
                    await writer.drain()
                    peer.verify(await reader.readexactly(64), session + b"ready")
                    request = _frame(self._key, session + b"request", body)
                    if expected != _inspect(path):
                        raise AgentLinkError("agent_link_unsafe")
                    self._admit(public, deadline)
                    guard()
                    _check_deadline(deadline)
                    writer.write(request)
                    await writer.drain()
                    result, _ = await _read(
                        reader, peer, session + b"response" + hashlib.sha256(body).digest()
                    )
                    if expected != _inspect(path):
                        raise AgentLinkError("agent_link_unsafe")
                    self._admit(public, deadline)
                    guard()
                    _check_deadline(deadline)
                    return result
                finally:
                    self._outgoing.discard(writer)
                    writer.close()
        except TimeoutError:
            raise AgentLinkError("agent_link_timeout") from None
        except InvalidSignature:
            raise AgentLinkError("agent_link_authentication") from None
        except (OSError, asyncio.IncompleteReadError):
            raise AgentLinkError("agent_link_unavailable") from None
        finally:
            self._sending -= 1

    async def aclose(self) -> None:
        async with self._lock:
            self._closed = True
            if self._server is not None:
                self._server.close()
            for writer in self._outgoing:
                writer.close()
            tasks = []
            for task, writer in self._incoming.items():
                writer.close()
                if task is not asyncio.current_task():
                    task.cancel()
                    tasks.append(task)
            self._remove()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            if self._server is not None:
                await self._server.wait_closed()
                self._server = None
