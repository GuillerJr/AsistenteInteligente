"""Opt-in, pinned TLS transport for the device protocol only.

Discovery is an unauthenticated hint. The separately supplied certificate
fingerprint is verified before the client sends any application bytes.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import ipaddress
import re
import socket
import ssl
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from jarvis_core.private_json import PrivateJsonDocument
from jarvis_core.protocol import RpcError, _decode, _encode, _error

SERVICE_TYPE = "_jarvis-node._tcp.local."
PROTOCOL = "jarvis-node/1"
METHODS = frozenset({"node.challenge", "node.request"})
LIMIT = 384 * 1024
HEX = re.compile(r"[0-9a-f]{64}\Z")
PRIVATE_NETWORKS = tuple(map(ipaddress.IPv4Network, (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
    "169.254.0.0/16", "100.64.0.0/10",
)))


class NodeGatewayError(ValueError):
    def __init__(self, code, *, effect_status="known"):
        super().__init__(code)
        self.code = code
        self.effect_status = effect_status


def _ipv4(value):
    try:
        if type(value) is str and len(value) <= 15:
            addr = ipaddress.IPv4Address(value)
            if any(addr in network for network in PRIVATE_NETWORKS):
                return addr
    except ipaddress.AddressValueError:
        pass
    raise NodeGatewayError("gateway_address_invalid")


def _port(value, *, allow_ephemeral=False):
    if type(value) is not int or not (0 if allow_ephemeral else 1) <= value <= 65535:
        raise NodeGatewayError("gateway_port_invalid")
    return value


def listener_spec(value):
    if type(value) is not dict or set(value) != {"address", "port", "peers", "advertise"}:
        raise NodeGatewayError("gateway_listener_invalid")
    address = _ipv4(value["address"])
    port = _port(value["port"], allow_ephemeral=True)
    try:
        text = value["peers"]
        if type(text) is not str or len(text) > 18:
            raise ValueError
        peers = ipaddress.IPv4Network(text, strict=True)
        if str(peers) != text or not any(peers.subnet_of(network) for network in PRIVATE_NETWORKS):
            raise ValueError
        if peers.network_address.is_loopback != address.is_loopback:
            raise ValueError
    except ValueError:
        raise NodeGatewayError("gateway_peers_invalid") from None
    if type(value["advertise"]) is not bool:
        raise NodeGatewayError("gateway_discovery_invalid")
    return str(address), port, peers, value["advertise"]


def _identity_row(row):
    if not row:
        return
    if (type(row) is not dict or set(row) != {"certificate", "private_key"}
            or any(type(value) is not str or len(value) > 4096 for value in row.values())):
        raise NodeGatewayError("gateway_identity_invalid")


def _create_certificate():
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Jarvis Node Gateway")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return {
        "certificate": cert.public_bytes(serialization.Encoding.PEM).decode("ascii"),
        "private_key": key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode("ascii"),
    }


def _server_identity(directory):
    document = PrivateJsonDocument(
        directory, "tls_identity.json", initial=dict, validate=_identity_row, max_bytes=8192)
    row = document.update(lambda current: current or _create_certificate())
    try:
        certificate = x509.load_pem_x509_certificate(row["certificate"].encode("ascii"))
        now = datetime.now(UTC)
        if not certificate.not_valid_before_utc <= now < certificate.not_valid_after_utc:
            raise NodeGatewayError("gateway_certificate_expired")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.set_alpn_protocols([PROTOCOL])
        with tempfile.TemporaryDirectory(prefix=".jarvis-tls-", dir=directory) as private:
            path = Path(private) / "chain.pem"
            path.touch(mode=0o600, exist_ok=False)
            with path.open("w", encoding="ascii") as stream:
                stream.write(row["certificate"] + row["private_key"])
            context.load_cert_chain(path)
        return (context, certificate.fingerprint(hashes.SHA256()).hex(),
                certificate.not_valid_before_utc, certificate.not_valid_after_utc)
    except (OSError, UnicodeError, ValueError) as error:
        if isinstance(error, NodeGatewayError):
            raise
        raise NodeGatewayError("gateway_identity_invalid") from None


class _Advertisement:
    def __init__(self, address, port, pin):
        from zeroconf import IPVersion, ServiceInfo
        from zeroconf.asyncio import AsyncZeroconf

        # The label identifies this installation without publishing its hostname.
        name = f"jarvis-{pin[:24]}"
        self.info = ServiceInfo(
            SERVICE_TYPE, f"{name}.{SERVICE_TYPE}", server=f"{name}.local.",
            addresses=[ipaddress.IPv4Address(address).packed], port=port,
            properties={b"v": b"1", b"sha256": pin.encode("ascii")}, host_ttl=30, other_ttl=30,
        )
        self.zc = AsyncZeroconf(interfaces=[address], ip_version=IPVersion.V4Only)

    async def start(self):
        announcement = await self.zc.async_register_service(self.info)
        await announcement

    async def aclose(self):
        await self.zc.async_close()


class NodeGateway:
    def __init__(self, directory: Path, dispatch: Callable, *,
                 max_connections=16, advertise_with=_Advertisement):
        if type(max_connections) is not int or not 1 <= max_connections <= 64:
            raise NodeGatewayError("gateway_connection_limit_invalid")
        self.directory, self.dispatch = directory, dispatch
        self._limit, self._advertise_with = max_connections, advertise_with
        self._lock = asyncio.Lock()
        self._socket = self._acceptor = self._advertiser = self._endpoint = self._identity = None
        self._children: dict[asyncio.Task, socket.socket] = {}

    def status(self):
        return {"running": self._endpoint is not None,
                "endpoint": None if self._endpoint is None else dict(self._endpoint)}

    @property
    def blocks_maintenance(self):
        return (self._socket is not None or self._advertiser is not None
                or self._acceptor is not None or bool(self._children))

    async def start(self, spec, *, assert_current=lambda: None):
        listener = listener_spec(spec)
        async with self._lock:
            if self.blocks_maintenance:
                raise NodeGatewayError("gateway_already_running_or_closing")
            assert_current()
            identity = _server_identity(self.directory)
            return await self._open(listener, identity, assert_current)

    async def restart(self, endpoint, *, before_close, before_open, assert_current):
        async with self._lock:
            if self._endpoint is None or self._endpoint != endpoint or self._identity is None:
                raise NodeGatewayError("gateway_review_stale")
            spec = listener_spec({
                "address": endpoint["address"], "port": endpoint["port"],
                "peers": endpoint["peers"], "advertise": endpoint["advertised"],
            })
            # Preserve the actual bound port and the admitted in-memory TLS identity.
            # Restart cannot regenerate credentials or reread a replacement key file.
            identity = self._identity
            self._assert_identity_current(identity)
            before_close()
            await self._stop()
            before_open()
            return await self._open(spec, identity, assert_current)

    @staticmethod
    def _assert_identity_current(identity):
        _context, _fingerprint, not_before, not_after = identity
        if not not_before <= datetime.now(UTC) < not_after:
            raise NodeGatewayError("gateway_certificate_expired")

    async def _open(self, spec, identity, assert_current):
        address, port, peers, advertise = spec
        context, fingerprint, *_ = identity
        assert_current()
        self._assert_identity_current(identity)
        try:
            listener = self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            # Closing an accepted TCP connection can leave the bound address in TIME_WAIT.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.setblocking(False)
            listener.bind((address, port))
            listener.listen(self._limit)
            port = listener.getsockname()[1]
            if advertise:
                self._advertiser = self._advertise_with(address, port, fingerprint)
                async with asyncio.timeout(5):
                    await self._advertiser.start()
            assert_current()
            self._identity = identity
            self._endpoint = {
                "address": address, "port": port, "peers": str(peers), "advertised": advertise,
                "certificate_sha256": fingerprint, "protocol": PROTOCOL,
            }
            self._acceptor = asyncio.create_task(self._accept(context, peers, listener))
        except BaseException as error:
            await self._stop()
            if isinstance(error, (OSError, TimeoutError)):
                raise NodeGatewayError("gateway_listener_unavailable") from None
            raise
        return self.status()

    async def _accept(self, context, peers, listener):
        loop = asyncio.get_running_loop()
        try:
            while True:
                client, (address, _port_number) = await loop.sock_accept(listener)
                if (len(self._children) >= self._limit
                        or ipaddress.IPv4Address(address) not in peers):
                    client.close()
                    continue
                task = asyncio.create_task(self._serve(context, client))
                self._children[task] = client
                task.add_done_callback(self._client_closed)
        except OSError:
            # The user can inspect the stopped listener and explicitly close it.
            self._endpoint = None

    def _client_closed(self, task):
        self._children.pop(task).close()
        if not task.cancelled():
            task.exception()

    async def _serve(self, context, client):
        transport = None
        try:
            reader = asyncio.StreamReader(limit=LIMIT)
            protocol = asyncio.StreamReaderProtocol(reader)
            transport, _ = await asyncio.get_running_loop().connect_accepted_socket(
                lambda: protocol, client, ssl=context, ssl_handshake_timeout=3,
                ssl_shutdown_timeout=1)
            tls = transport.get_extra_info("ssl_object")
            if tls is None or tls.selected_alpn_protocol() != PROTOCOL:
                return
            async with asyncio.timeout(5):
                frame = await reader.readuntil(b"\n")
                value = _decode(frame) if len(frame) <= LIMIT else None
                if (type(value) is not dict or set(value) != {"jsonrpc", "id", "method", "params"}
                        or value["jsonrpc"] != "2.0" or type(value["id"]) is not int
                        or not 1 <= value["id"] <= 2**53 - 1 or type(value["method"]) is not str
                        or type(value["params"]) is not dict):
                    return
                try:
                    if value["method"] not in METHODS:
                        raise RpcError(-32601, "Método de nodo no disponible.")
                    result = self.dispatch(value["method"], value["params"])
                    response = {"jsonrpc": "2.0", "id": value["id"], "result": result}
                except RpcError as error:
                    response = _error(value["id"], error.code, error.message)
                try:
                    data = _encode(response, LIMIT)
                except (ValueError, TypeError, RpcError):
                    data = _encode(_error(value["id"], -32004, "Respuesta de nodo no disponible."),
                                   LIMIT)
                transport.write(data)
                transport.close()
        except (OSError, ValueError, RecursionError, TimeoutError, asyncio.LimitOverrunError,
                asyncio.IncompleteReadError):
            pass
        finally:
            if transport is not None:
                if not transport.is_closing():
                    transport.abort()
                else:
                    with contextlib.suppress(OSError, TimeoutError):
                        async with asyncio.timeout(1):
                            await protocol._get_close_waiter(None)
                    transport.abort()
            if transport is None:
                client.close()

    async def _stop(self):
        self._endpoint = None
        self._identity = None
        if self._acceptor is not None:
            self._acceptor.cancel()
            await asyncio.gather(self._acceptor, return_exceptions=True)
            self._acceptor = None
        if self._socket is not None:
            self._socket.close()
            self._socket = None
        children = tuple(self._children)
        for child in children:
            child.cancel()
        await asyncio.gather(*children, return_exceptions=True)
        if self._advertiser is not None:
            try:
                async with asyncio.timeout(5):
                    await self._advertiser.aclose()
            except (TimeoutError, OSError):
                raise NodeGatewayError(
                    "gateway_cleanup_incomplete", effect_status="unknown",
                ) from None
            self._advertiser = None

    async def aclose(self):
        async with self._lock:
            await self._stop()


class NodeGatewayClient:
    def __init__(self, address, port, pin):
        self.address = str(_ipv4(address))
        self.port = _port(port)
        if type(pin) is not str or not HEX.fullmatch(pin):
            raise NodeGatewayError("gateway_pin_invalid")
        self.pin = pin

    async def call(self, method, params):
        if method not in METHODS or type(params) is not dict:
            raise NodeGatewayError("gateway_method_invalid")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        # The exact out-of-band pin is the trust anchor, not ambient system CAs.
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.set_alpn_protocols([PROTOCOL])
        writer = None
        try:
            async with asyncio.timeout(6):
                reader, writer = await asyncio.open_connection(
                    self.address, self.port, ssl=context, server_hostname="",
                    ssl_handshake_timeout=3, ssl_shutdown_timeout=1, limit=LIMIT)
                tls = writer.get_extra_info("ssl_object")
                raw = tls.getpeercert(binary_form=True)
                if (not raw or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), self.pin)
                        or tls.selected_alpn_protocol() != PROTOCOL):
                    raise NodeGatewayError("gateway_identity_mismatch")
                writer.write(_encode(
                    {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, LIMIT))
                await writer.drain()
                frame = await reader.readuntil(b"\n")
                value = _decode(frame) if len(frame) <= LIMIT else None
                valid_fields = ({"jsonrpc", "id", "result"}, {"jsonrpc", "id", "error"})
                if (type(value) is not dict or value.get("jsonrpc") != "2.0"
                        or type(value.get("id")) is not int or value["id"] != 1
                        or set(value) not in valid_fields):
                    raise NodeGatewayError("gateway_response_invalid")
                if "error" in value:
                    error = value["error"]
                    if (type(error) is not dict or type(error.get("code")) is not int
                            or type(error.get("message")) is not str):
                        raise NodeGatewayError("gateway_response_invalid")
                    raise RpcError(error["code"], error["message"])
                return value["result"]
        except (OSError, TimeoutError, asyncio.LimitOverrunError, asyncio.IncompleteReadError):
            raise NodeGatewayError("gateway_exchange_unconfirmed") from None
        except (ValueError, RecursionError) as error:
            if isinstance(error, NodeGatewayError):
                raise
            raise NodeGatewayError("gateway_response_invalid") from None
        finally:
            if writer is not None:
                writer.close()
                with contextlib.suppress(OSError, TimeoutError):
                    async with asyncio.timeout(1):
                        await writer.wait_closed()
                writer.transport.abort()


def _candidate(info):
    if (info is None or info.properties.get(b"v") != b"1"
            or type(info.properties.get(b"sha256")) is not bytes
            or not re.fullmatch(rb"[a-f0-9]{64}", info.properties[b"sha256"])):
        return []
    try:
        port = _port(info.port)
    except NodeGatewayError:
        return []
    results = []
    for address in info.parsed_addresses()[:8]:
        try:
            address = str(_ipv4(address))
        except NodeGatewayError:
            continue
        results.append({"address": address, "port": port,
                        "unverified_sha256": info.properties[b"sha256"].decode("ascii")})
    return results


async def discover(interface: str, *, seconds=2):
    """Browse one selected interface and return a bounded set of untrusted hints."""
    from zeroconf import IPVersion, ServiceStateChange
    from zeroconf.asyncio import AsyncServiceBrowser, AsyncZeroconf

    address = str(_ipv4(interface))
    if type(seconds) is not int or not 1 <= seconds <= 5:
        raise NodeGatewayError("gateway_discovery_deadline_invalid")
    names = set()

    def collect(zeroconf, service_type, name, state_change):
        if service_type != SERVICE_TYPE or not name.endswith("." + SERVICE_TYPE):
            return
        if state_change == ServiceStateChange.Removed:
            names.discard(name)
        elif len(names) < 16:
            names.add(name)

    azc = AsyncZeroconf(interfaces=[address], ip_version=IPVersion.V4Only)
    try:
        browser = AsyncServiceBrowser(azc.zeroconf, SERVICE_TYPE, handlers=[collect])
        try:
            await asyncio.sleep(seconds)
            resolved = await asyncio.gather(*(
                azc.async_get_service_info(SERVICE_TYPE, name, timeout=800)
                for name in sorted(names)
            ))
            return [row for info in resolved if info is not None and info.name in names
                    for row in _candidate(info)][:32]
        finally:
            await browser.async_cancel()
    finally:
        await azc.async_close()
