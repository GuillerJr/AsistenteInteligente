"""Explicit owner controls, discovery, and a signed device-protocol client."""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import os
import stat
import sys
from pathlib import Path

from jarvis_core.client_identity import ClientIdentity, ClientIdentityError
from jarvis_core.node_gateway import HEX, NodeGatewayClient, NodeGatewayError, discover
from jarvis_core.product_client import ProductClientError, decode_json
from jarvis_core.protocol import LocalRpcClient, RpcError, TransportSecurityError, _encode
from jarvis_core.recovery_fs import Directory

_PEER_METHODS = ("pair", "presence", "sessions", "poll", "authorize", "check", "progress", "finish")
_OWNER_GETTERS = ("nodes.list", "nodes.describe", "nodes.pairings", "nodes.work.get",
                  "nodes.sessions", "gateway.status")


class DeviceClient:
    def __init__(self, transport, identity: ClientIdentity):
        self.transport, self.identity = transport, identity

    async def request(self, method, params):
        if method not in _PEER_METHODS or type(params) is not dict:
            raise NodeGatewayError("device_request_invalid")
        body = _encode({"method": method, "params": params}, 192 * 1024).rstrip(b"\n")
        challenge = await self.transport.call("node.challenge", {
            "public_key": self.identity.public_key,
        })
        names = ("binding", "server_id", "node_id", "nonce")
        if (type(challenge) is not dict or set(challenge) != {*names, "expires_in_seconds"}
                or any(type(challenge[k]) is not str or not HEX.fullmatch(challenge[k])
                       for k in names)
                or challenge["node_id"] != self.identity.client_id
                or type(challenge["expires_in_seconds"]) is not int
                or not 1 <= challenge["expires_in_seconds"] <= 120):
            raise NodeGatewayError("device_challenge_invalid")
        signed = "\n".join(["jarvis-device-node/1", *(challenge[k] for k in names),
                            hashlib.sha256(body).hexdigest()]).encode("ascii")
        return await self.transport.call("node.request", {
            "public_key": self.identity.public_key,
            "nonce": challenge["nonce"],
            "body": base64.b64encode(body).decode("ascii"),
            "signature": self.identity.private_key.sign(signed).hex(),
        })


def _identity_create(path):
    key = ClientIdentity.generate()
    with Directory(path.parent) as parent:
        fd = os.open(path.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=parent.fd)
        with os.fdopen(fd, "wb") as stream:
            stream.write(key.private_key.private_bytes_raw())
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(parent.fd)
        parent.check()
    return {"node_id": key.client_id, "public_key": key.public_key}


def _argument_file(path):
    if path is None:
        return {}
    maximum = 192 * 1024
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > maximum:
            raise NodeGatewayError("device_parameters_invalid")
        value = decode_json(source.read(maximum + 1), maximum=maximum)
    if type(value) is not dict:
        raise NodeGatewayError("device_parameters_invalid")
    return value


def parser():
    result = argparse.ArgumentParser(prog="jarvis-nodes", description="Nodos y gateway de Jarvis")
    modes = result.add_subparsers(dest="mode", required=True)
    browse = modes.add_parser("discover", help="Buscar candidatos Bonjour sin conectarse")
    browse.add_argument("--interface", required=True, help="Dirección IPv4 de la interfaz local")
    browse.add_argument("--seconds", type=int, default=2)
    new = modes.add_parser("key-create", help="Crear una identidad propia para un nodo")
    new.add_argument("--key", type=Path, required=True)
    peer = modes.add_parser("peer", help="Enviar una solicitud firmada al gateway elegido")
    peer.add_argument("--key", type=Path, required=True)
    peer.add_argument("--address", required=True)
    peer.add_argument("--port", type=int, required=True)
    peer.add_argument("--pin", required=True, help="Huella TLS obtenida por un canal de confianza")
    peer.add_argument("method", choices=_PEER_METHODS)
    peer.add_argument("--arguments-file", type=Path)
    manage = modes.add_parser("owner", help="Operaciones del dueño por IPC local firmado")
    manage.add_argument("--state", type=Path, required=True)
    manage.add_argument("--identity-file", type=Path, required=True)
    manage.add_argument("method", choices=(*_OWNER_GETTERS, "gateway.review", "nodes.review"))
    manage.add_argument("--arguments-file", type=Path)
    return result


def _print(value, *, file=None):
    print(json.dumps(value, ensure_ascii=True, allow_nan=False, indent=2), file=file, flush=True)


async def run(args, *, confirm=None):
    if args.mode == "discover":
        return {"candidates": await discover(args.interface, seconds=args.seconds),
                "verified": False}
    if args.mode == "key-create":
        return _identity_create(args.key)
    params = _argument_file(args.arguments_file)
    if args.mode == "peer":
        transport = NodeGatewayClient(args.address, args.port, args.pin)
        return await DeviceClient(transport, ClientIdentity.load(args.key)).request(
            args.method, params)
    async with LocalRpcClient(args.state, identity=ClientIdentity.load(args.identity_file),
                              max_frame_bytes=1024 * 1024) as local:
        response = await local.call(args.method, params)
        if not args.method.endswith(".review"):
            return response
        if confirm is None:
            return {"review": response, "approved": False}
        _print(response, file=sys.stderr)
        answer = await asyncio.to_thread(confirm)
        decision = {
            "review_id": response["review_id"], "review_digest": response["review_digest"],
            "approve": answer == "AUTORIZAR",
        }
        return await local.call(args.method.replace(".review", ".decide"), decision)


def main(argv=None):
    args = parser().parse_args(argv)

    def confirm():
        print("Escribe AUTORIZAR para confirmar esta operación exacta: ",
              file=sys.stderr, end="", flush=True)
        return input()

    try:
        _print(asyncio.run(run(args, confirm=confirm if sys.stdin.isatty() else None)))
    except (NodeGatewayError, ProductClientError) as error:
        _print({"error": error.code, "reintento_automatico": False}, file=sys.stderr)
        raise SystemExit(1) from None
    except (OSError, ValueError, TransportSecurityError, ClientIdentityError, RpcError, EOFError):
        _print({"error": "No se confirmó la solicitud de nodo.",
                "reintento_automatico": False}, file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
