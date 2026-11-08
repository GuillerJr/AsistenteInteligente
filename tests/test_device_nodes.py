import base64
import hashlib
import json

import pytest

from jarvis_core.client_identity import ClientIdentity, ClientIdentityError
from jarvis_core.device_node_contract import (
    COMMANDS,
    MAX_ATTACHMENT_BYTES,
    signing_bytes,
)
from jarvis_core.device_nodes import DeviceNodeError, DeviceNodeStore


class Scenario:
    def __init__(self, directory):
        self.directory = directory
        self.now = 1000
        self.owner = "1" * 64
        self.second_owner = "2" * 64
        self.allowed = {self.owner, self.second_owner}
        self.store = self.restart()
        self.node = ClientIdentity.generate()
        self.other = ClientIdentity.generate()

    def restart(self):
        self.store = DeviceNodeStore(
            self.directory, assert_owner=self.assert_owner,
            clock=lambda: self.now, monotonic_clock=lambda: self.now,
        )
        return self.store

    def assert_owner(self, owner):
        if owner not in self.allowed:
            raise ClientIdentityError("client_not_admitted")

    def control(self, method, params=None, *, owner=None):
        return self.store.owner_rpc(owner or self.owner, "nodes." + method, params or {})

    def review(self, action, arguments, *, owner=None):
        return self.control("review", {"action": action, "arguments": arguments}, owner=owner)

    def decide(self, review, *, approve=True, owner=None):
        return self.control("decide", {
            "review_id": review["review_id"], "review_digest": review["review_digest"],
            "approve": approve,
        }, owner=owner)

    def commit(self, action, arguments):
        return self.decide(self.review(action, arguments))

    @staticmethod
    def envelope(challenge, identity, raw):
        return {"public_key": identity.public_key, "nonce": challenge["nonce"],
                "body": base64.b64encode(raw).decode(),
                "signature": identity.private_key.sign(signing_bytes(challenge, raw)).hex()}

    def challenge(self, identity=None, *, ingress="local"):
        identity = identity or self.node
        return self.store.node_rpc("node.challenge", {
            "public_key": identity.public_key,
        }, ingress=ingress)

    def peer(self, method, params, *, identity=None, ingress="local"):
        identity = identity or self.node
        challenge = self.challenge(identity, ingress=ingress)
        raw = json.dumps({"method": method, "params": params}).encode()
        return self.store.node_rpc("node.request", self.envelope(challenge, identity, raw),
                                   ingress=ingress)

    def proposal(self, identity=None, *, commands=COMMANDS, name="Nodo sintético"):
        return self.peer("pair", {"label": name, "platform": "macos",
                                  "capabilities": sorted(commands)}, identity=identity)

    def admit(self, identity=None, *, commands=COMMANDS):
        identity = identity or self.node
        assert self.proposal(identity, commands=commands)["status"] == "pending"
        assert self.commit("pair", {"node_id": identity.client_id})["status"] == "paired"

    def online(self, identity=None, *, commands=COMMANDS, session_label="Sesión sintética",
               ingress="local"):
        self.peer("presence", {"status": "ready", "capabilities": sorted(commands)},
                  identity=identity, ingress=ingress)
        self.peer("sessions", {"sessions": [{"id": "desktop", "label": session_label}]},
                  identity=identity, ingress=ingress)

    def work_args(self, request="request-1", *, identity=None, command="notification.show",
                  args=None, ttl=120):
        return {"node_id": (identity or self.node).client_id, "session_id": "desktop",
                "command": command, "arguments": ({"title": "QA", "body": "Marca sintética"}
                                                   if args is None else args),
                "request_id": request, "ttl_seconds": ttl}

    def poll(self, identity=None, *, ingress="local"):
        return self.peer("poll", {"limit": 1}, identity=identity, ingress=ingress)["work"]

    def status(self, job, *, owner=None):
        return self.control("work.get", {"work_id": job["work_id"]}, owner=owner)

    def claim_request(self, method, job, *, identity=None, ingress="local", **extra):
        return self.peer(method, {"work_id": job["work_id"], "claim": job["claim"], **extra},
                         identity=identity, ingress=ingress)


@pytest.fixture
def app(tmp_path):
    return Scenario(tmp_path / "nodes")


def test_node_challenge_is_exact_once_and_bound_to_ingress_key_and_restart(app):
    challenge = app.challenge(ingress="remote")
    raw = b'{"method":"pair","params":{"label":"QA","platform":"macos","capabilities":[]}}'
    frame = app.envelope(challenge, app.node, raw)
    with pytest.raises(DeviceNodeError, match="node_challenge_expired_or_changed"):
        app.store.node_rpc("node.request", frame)
    modified = dict(frame, body=base64.b64encode(raw.replace(b"QA", b"no")).decode())
    with pytest.raises(DeviceNodeError, match="node_signature_invalid"):
        app.store.node_rpc("node.request", modified, ingress="remote")
    forged = app.envelope(challenge, app.other, raw)
    with pytest.raises(DeviceNodeError, match="node_challenge_expired_or_changed"):
        app.store.node_rpc("node.request", forged, ingress="remote")
    assert app.store.node_rpc("node.request", frame, ingress="remote")["status"] == "pending"
    with pytest.raises(DeviceNodeError, match="node_challenge_expired_or_changed"):
        app.store.node_rpc("node.request", frame, ingress="remote")

    challenge = app.challenge()
    app.now += challenge["expires_in_seconds"]
    with pytest.raises(DeviceNodeError, match="node_challenge_expired_or_changed"):
        app.store.node_rpc("node.request", app.envelope(challenge, app.node, raw))
    challenge = app.challenge()
    app.restart()
    with pytest.raises(DeviceNodeError, match="node_challenge_expired_or_changed"):
        app.store.node_rpc("node.request", app.envelope(challenge, app.node, raw))


def test_signed_duplicate_keys_and_unknown_methods_fail_without_effect(app):
    challenge = app.challenge()
    raw = b'{"method":"pair","method":"presence","params":{}}'
    with pytest.raises(DeviceNodeError, match="node_duplicate_key"):
        app.store.node_rpc("node.request", app.envelope(challenge, app.node, raw))
    assert app.control("pairings") == {"pairings": []}
    with pytest.raises(DeviceNodeError, match="node_not_paired"):
        app.peer("presence", {"status": "ready", "capabilities": []})
    app.admit()
    with pytest.raises(DeviceNodeError, match="node_method_unsupported"):
        app.peer("nodes.list", {})
    with pytest.raises(DeviceNodeError, match="node_method_unsupported"):
        app.store.node_rpc("nodes.list", {})


def test_pair_review_requires_exact_current_owner_decision(app):
    proposal = app.proposal(commands=["notification.show"])
    review = app.review("pair", {"node_id": proposal["node_id"]})
    review["details"]["capabilities"].append("camera.snapshot")
    with pytest.raises(DeviceNodeError, match="node_review_expired_or_changed"):
        app.decide(review, owner=app.second_owner)
    with pytest.raises(DeviceNodeError, match="node_pairing_changed"):
        app.proposal(commands=["camera.snapshot"])
    assert app.decide(review, approve=False) == {"approved": False}
    assert app.control("list") == {"nodes": []}
    with pytest.raises(DeviceNodeError, match="node_review_expired_or_changed"):
        app.decide(review)

    previous = app.review("pair", {"node_id": proposal["node_id"]})
    app.commit("reject", {"node_id": proposal["node_id"]})
    app.proposal(commands=["notification.show"])
    with pytest.raises(DeviceNodeError, match="node_review_expired_or_changed"):
        app.decide(previous)
    app.commit("pair", {"node_id": proposal["node_id"]})
    assert app.control("describe", {"node_id": proposal["node_id"]})["capabilities"] == [
        "notification.show",
    ]
    with pytest.raises(DeviceNodeError, match="node_capability_not_approved"):
        app.online()


def test_offline_queue_reconnects_to_exact_host_and_keeps_one_receipt(app):
    app.admit()
    app.admit(app.other)
    app.online()
    app.online(app.other)
    app.peer("presence", {"status": "offline", "capabilities": []})
    with pytest.raises(DeviceNodeError, match="node_offline"):
        app.review("invoke", app.work_args())
    queued = app.commit("queue", app.work_args())
    with pytest.raises(DeviceNodeError, match="node_work_not_found"):
        app.status(queued, owner=app.second_owner)
    assert app.poll(app.other) == []

    app.restart()
    app.online(app.other)
    assert app.poll(app.other) == []
    app.peer("presence", {"status": "ready", "capabilities": sorted(COMMANDS)})
    assert app.poll() == []
    app.peer("sessions", {"sessions": [{"id": "desktop", "label": "Otra sesión"}]})
    assert app.poll() == []
    app.online()

    [claimed] = app.poll()
    assert claimed["work_id"] == queued["work_id"]
    assert claimed["arguments"] == app.work_args()["arguments"]
    assert app.poll() == []
    assert app.store.blocks_maintenance
    with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
        app.claim_request("authorize", claimed, identity=app.other)
    with pytest.raises(DeviceNodeError, match="node_progress_invalid"):
        app.claim_request("progress", claimed, percent=5)
    assert app.claim_request("authorize", claimed)["authorized"]
    with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
        app.claim_request("authorize", claimed)
    assert app.claim_request("progress", claimed, percent=50)["percent"] == 50
    with pytest.raises(DeviceNodeError, match="node_progress_invalid"):
        app.claim_request("progress", claimed, percent=49)
    result = {"delivered": True}
    first = app.claim_request("finish", claimed, status="reported", result=result)
    again = app.claim_request("finish", claimed, status="reported", result=result)
    assert first == {"accepted": True, "duplicate": False, "status": "reported"}
    assert again == first | {"duplicate": True}
    assert app.poll() == []
    receipt = app.status(queued)
    assert receipt["effect"] == "reported_unverified"
    assert receipt["result"] == result
    assert receipt["percent"] == 100
    assert "claim" not in receipt
    assert not app.store.blocks_maintenance
    assert app.commit("queue", app.work_args())["work_id"] == queued["work_id"]
    with pytest.raises(DeviceNodeError, match="node_request_conflict"):
        app.commit("queue", app.work_args(ttl=121))


def test_live_invocation_does_not_fall_back_to_queue_after_disconnect(app):
    app.admit()
    app.online()
    job = app.commit("invoke", app.work_args())
    app.peer("presence", {"status": "offline", "capabilities": []})
    app.online()
    assert app.poll() == []
    assert app.status(job)["status"] == "expired"
    assert app.status(job)["effect"] == "none"


def test_switching_ingress_invalidates_claim_and_requires_new_session_announcement(app):
    app.admit()
    app.online(ingress="remote")
    first = app.commit("invoke", app.work_args())
    app.now += 1
    second = app.commit("queue", app.work_args("other"))
    [claim] = app.poll(ingress="remote")
    assert claim["work_id"] == first["work_id"]
    with pytest.raises(DeviceNodeError, match="node_ingress_changed"):
        app.poll()
    with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
        app.claim_request("authorize", claim)
    app.store.invalidate_challenges(ingress="remote")
    assert app.status(claim)["status"] == "expired"
    app.peer("presence", {"status": "ready", "capabilities": sorted(COMMANDS)})
    assert app.poll() == []
    app.online()
    [work] = app.poll()
    assert work["work_id"] == second["work_id"]
    assert app.status(first)["status"] == "expired"


def test_revoke_between_claim_and_effect_blocks_dispatch(app):
    app.admit()
    app.online()
    job = app.commit("invoke", app.work_args())
    [claimed] = app.poll()
    app.commit("revoke", {"node_id": app.node.client_id})
    with pytest.raises(DeviceNodeError, match="node_not_paired"):
        app.claim_request("authorize", claimed)
    with pytest.raises(DeviceNodeError, match="node_not_paired"):
        app.online()
    assert app.status(job)["status"] == "revoked"
    assert app.status(job)["effect"] == "none"
    assert app.control("sessions", {"node_id": app.node.client_id}) == {"sessions": []}
    assert app.control("describe", {"node_id": app.node.client_id})["presence"] == "revoked"
    assert not app.store.blocks_maintenance


def test_lost_dispatch_after_restart_stays_uncertain_and_cannot_repeat(app):
    app.admit()
    app.online()
    job = app.commit("queue", app.work_args())
    [claim] = app.poll()
    app.claim_request("authorize", claim)
    app.restart()
    app.online()
    assert app.status(job)["status"] == "unknown"
    assert app.store.blocks_maintenance
    assert app.poll() == []
    with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
        app.claim_request("finish", claim, status="reported", result={"delivered": True})
    assert app.commit("queue", app.work_args())["status"] == "unknown"
    app.now += 120
    assert not app.store.blocks_maintenance


def test_queued_expiry_read_does_not_publish_and_cannot_reanimate(app):
    app.admit()
    app.online()
    job = app.commit("queue", app.work_args(ttl=1))
    app.now += 1
    path = app.store.document.path
    raw = path.read_bytes()
    assert app.status(job)["status"] == "expired"
    assert path.read_bytes() == raw
    assert app.poll() == []
    assert path.read_bytes() != raw


def test_owner_revocation_rechecks_authority_and_preserves_uncertain_work(app):
    app.admit()
    app.online()
    job = app.commit("invoke", app.work_args())
    [claim] = app.poll()
    app.allowed.remove(app.owner)
    with pytest.raises(ClientIdentityError, match="client_not_admitted"):
        app.claim_request("authorize", claim)
    app.store.revoke_owner(app.owner)
    app.allowed.add(app.owner)
    assert app.status(job)["status"] == "revoked"

    job = app.commit("queue", app.work_args("another"))
    [claim] = app.poll()
    app.claim_request("authorize", claim)
    app.allowed.remove(app.owner)
    app.store.revoke_owner(app.owner)
    with pytest.raises(ClientIdentityError, match="client_not_admitted"):
        app.claim_request("finish", claim, status="reported", result={"delivered": True})
    app.allowed.add(app.owner)
    assert app.status(job)["status"] == "unknown"
    assert app.poll() == []


def test_local_denial_does_not_authorize_effect(app):
    app.admit()
    app.online()
    job = app.commit("invoke", app.work_args())
    [claim] = app.poll()
    app.claim_request("finish", claim, status="denied", result={})
    with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
        app.claim_request("authorize", claim)
    receipt = app.status(job)
    assert receipt["effect"] == "none"
    assert receipt["status"] == "denied"


def _bytes(data):
    return {"data_base64": base64.b64encode(data).decode(),
            "sha256": hashlib.sha256(data).hexdigest()}


def test_file_transfer_checks_exact_selected_asset_digest_and_size(app):
    app.admit()
    app.online()
    payload = _bytes(b"archivo de prueba")
    args = {"selection_id": "selection-123", **payload}
    with pytest.raises(DeviceNodeError, match="node_identifier_invalid"):
        app.review("queue", app.work_args(command="file.write",
                                          args=args | {"selection_id": "../unsafe"}))
    with pytest.raises(DeviceNodeError, match="node_payload_too_large"):
        app.review("queue", app.work_args(command="file.write", args={
            "selection_id": "selection-123", **_bytes(b"a" * (MAX_ATTACHMENT_BYTES + 1)),
        }))
    with pytest.raises(DeviceNodeError, match="node_attachment_digest_mismatch"):
        app.review("queue", app.work_args(command="file.write", args=args | {"sha256": "0" * 64}))
    job = app.commit("invoke", app.work_args(command="file.write", args=args))
    [claim] = app.poll()
    assert claim["arguments"] == args
    assert payload["data_base64"] not in app.store.document.path.read_text()
    app.claim_request("authorize", claim)
    with pytest.raises(DeviceNodeError, match="node_attachment_digest_mismatch"):
        app.claim_request("finish", claim, status="reported",
                          result={"sha256": payload["sha256"], "bytes": 1})
    result = {"sha256": payload["sha256"], "bytes": len(b"archivo de prueba")}
    app.claim_request("finish", claim, status="reported", result=result)
    assert app.status(job)["result"] == result


def test_capture_result_requires_media_type_and_result_retention_is_bounded(app):
    app.admit()
    app.online()
    job = app.commit("invoke", app.work_args(command="screen.snapshot",
                                           args={"surface_id": "display-qa"}))
    [claim] = app.poll()
    app.claim_request("authorize", claim)
    with pytest.raises(DeviceNodeError, match="node_result_invalid"):
        app.claim_request("finish", claim, status="reported",
                          result=_bytes(b"plain text") | {"mime_type": "image/jpeg"})
    # The kernel checks the signature and SHA. The native image decoder is a
    # separate boundary from this fixture.
    result = _bytes(b"\xff\xd8\xff\xd9") | {"mime_type": "image/jpeg"}
    app.claim_request("finish", claim, status="reported", result=result)
    assert app.status(job)["result"] == result
    app.now += 3600
    assert app.status(job)["status"] == "reported"
    assert app.status(job)["result"] is None
    assert app.claim_request("finish", claim, status="reported", result=result)["duplicate"]
