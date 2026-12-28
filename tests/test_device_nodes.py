import base64
import hashlib
import json

import pytest

from jarvis_core.client_identity import ClientIdentity, ClientIdentityError
from jarvis_core.device_node_contract import (
    CANVAS_COMMANDS,
    COMMANDS,
    MAX_ATTACHMENT_BYTES,
    canvas_url,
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


def test_existing_pair_retains_live_work_until_explicit_canvas_upgrade(app):
    old = {"notification.show"}
    node_id = app.node.client_id
    app.admit(commands=old)
    app.online(commands=old)
    assert app.proposal(commands=COMMANDS) == {
        "node_id": node_id, "status": "paired", "expires_at": None,
        "capabilities": sorted(old), "upgrade_pending": True,
    }
    pending = app.control("pairings")["pairings"]
    assert len(pending) == 1
    assert pending[0]["capabilities"] == sorted(old | CANVAS_COMMANDS)
    assert app.store.model_targets(app.owner, node_id, CANVAS_COMMANDS) == []
    with pytest.raises(DeviceNodeError, match="node_capability_not_approved"):
        app.online()
    notice = app.commit("invoke", app.work_args())
    assert app.poll()[0]["work_id"] == notice["work_id"]

    app.commit("reject", {"node_id": node_id})
    assert app.control("pairings") == {"pairings": []}
    assert app.control("describe", {"node_id": node_id})["capabilities"] == sorted(old)
    assert app.proposal(commands=COMMANDS)["upgrade_pending"] is True
    review = app.review("pair", {"node_id": node_id})
    assert review["details"]["previous_capabilities"] == sorted(old)
    assert app.decide(review)["status"] == "paired"
    assert app.proposal(commands=COMMANDS)["upgrade_pending"] is False
    assert app.store.model_targets(app.owner, node_id, CANVAS_COMMANDS) == []
    app.online(commands=old | CANVAS_COMMANDS)
    [target] = app.store.model_targets(app.owner, node_id, CANVAS_COMMANDS)
    assert target["node_session_id"] == "desktop"


@pytest.mark.parametrize("value", [
    "http://example.com/", "HTTPS://example.com/", "https://user@example.com/",
    "https://example.com:444/", "https://1.1.1.1/", "https://[2606:4700:4700::1111]/",
    "https://example.com:/", "https://example.com/#", "https://example.com/\n",
    "https://example.com/\\", "https://127.0.0.1/", "https://localhost/",
    "https://router.local/", "https://169.254.169.254/", "https://[::1]/",
    "https://[2606:4700:4700::1111]suffix/", "https://example.com/%ZZ",
    "https://example.com/" + "é" * 1024,
])
def test_canvas_url_disallows_ambiguous_and_nonpublic_targets(value):
    with pytest.raises(DeviceNodeError, match="node_canvas_url_invalid"):
        canvas_url(value)


def test_canvas_signed_checks_and_exact_receipts_for_all_actions(app):
    app.admit()
    app.admit(app.other)
    app.online()
    app.online(app.other)
    canvas_id = "a" * 32
    first_url = "https://example.com:443/start?x=%20"
    assert canvas_url(first_url) == first_url
    second_url = "https://example.com/other"
    present = app.work_args(command="canvas.present", args={"canvas_id": canvas_id,
                                                           "url": first_url})
    with pytest.raises(DeviceNodeError, match="node_canvas_requires_online_invoke"):
        app.review("queue", present)
    with pytest.raises(DeviceNodeError, match="node_params_invalid"):
        app.review("invoke", present | {"arguments": present["arguments"] | {"script": "a"}})
    with pytest.raises(DeviceNodeError, match="node_number_invalid"):
        app.review("invoke", app.work_args(command="canvas.hide", args={
            "canvas_id": canvas_id, "expected_revision": True,
        }))

    for revision, command, url in ((1, "canvas.present", first_url),
                                   (2, "canvas.navigate", second_url),
                                   (3, "canvas.hide", None)):
        args = {"canvas_id": canvas_id}
        if revision > 1:
            args["expected_revision"] = revision - 1
        if url is not None:
            args["url"] = url
        queued = app.commit("invoke", app.work_args(f"canvas-{revision}", command=command,
                                                    args=args))
        assert app.poll(app.other) == []
        [claimed] = app.poll()
        assert claimed["work_id"] == queued["work_id"]
        assert claimed["arguments"] == args
        with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
            app.claim_request("check", claimed)
        assert app.claim_request("authorize", claimed)["authorized"] is True
        with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
            app.claim_request("check", claimed, identity=app.other)
        assert app.claim_request("check", claimed) == {
            "checked": True, "expires_at": queued["expires_at"],
        }
        result = {"canvas_id": canvas_id, "revision": revision,
                  "visible": url is not None, "url": url}
        if url is not None:
            with pytest.raises(DeviceNodeError, match="node_result_invalid"):
                app.claim_request("finish", claimed, status="reported",
                                  result=result | {"url": url + "different"})
        with pytest.raises(DeviceNodeError, match="node_result_invalid"):
            app.claim_request("finish", claimed, status="reported",
                              result=result | {"revision": revision + 1})
        assert app.claim_request("finish", claimed, status="reported", result=result) == {
            "accepted": True, "duplicate": False, "status": "reported",
        }
        assert app.claim_request("finish", claimed, status="reported", result=result)["duplicate"]
        assert app.status(queued)["effect"] == "reported_unverified"
        assert app.status(queued)["result"] == result
        with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
            app.claim_request("check", claimed)
        assert app.poll() == []


@pytest.mark.parametrize("change", ["authority", "operation", "capabilities", "deadline"])
def test_canvas_signed_effect_check_revalidates_model_guard_and_deadline(app, change):
    app.admit()
    app.online()
    node_id = app.node.client_id
    [target] = app.store.model_targets(app.owner, node_id, CANVAS_COMMANDS)
    [notification] = app.store.model_notification_targets(app.owner, node_id, "chat")
    live = True

    def assert_current():
        if not live:
            raise DeviceNodeError("qa_approval_revoked")

    submission = dict(
        node_id=node_id, operation_id="b" * 32, command="canvas.present",
        arguments={"canvas_id": "c" * 32, "url": "https://example.com/"},
        assert_current=assert_current,
    )
    with pytest.raises(DeviceNodeError, match="node_model_target_changed"):
        app.store.submit_model_work(app.owner, **notification, **submission)
    queued = app.store.submit_model_work(app.owner, **target, **submission)
    [claimed] = app.poll()
    assert app.claim_request("authorize", claimed)["authorized"] is True
    assert app.claim_request("check", claimed)["checked"] is True
    if change == "authority":
        live = False
        error = "qa_approval_revoked"
    elif change == "operation":
        def change_operation(state):
            state["work"][queued["work_id"]]["request_id"] = "d" * 32
            return state

        app.store.document.update(change_operation)
        error = "node_model_authority_stale"
    elif change == "capabilities":
        app.online(commands=COMMANDS - {"canvas.hide"})
        assert app.store.model_targets(app.owner, node_id, CANVAS_COMMANDS) == []
        error = "node_capability_unavailable"
    else:
        app.now += 35
        app.online()
        app.now = queued["expires_at"] - 1
        app.online()
        assert app.claim_request("check", claimed)["checked"] is True
        app.now = queued["expires_at"]
        error = "node_claim_invalid"
    with pytest.raises(DeviceNodeError, match=error):
        app.claim_request("check", claimed)
    assert app.store.close_model_work(queued["work_id"])["status"] == "unknown"
    assert app.poll() == []


@pytest.mark.parametrize("change", ["session", "capability"])
def test_reintroduced_notification_destination_invalidates_live_review_and_claim(app, change):
    app.admit()
    app.online()

    def replace_destination():
        if change == "session":
            app.peer("sessions", {"sessions": []})
        else:
            app.online(commands=COMMANDS - {"notification.show"})
        app.online()

    review = app.review("invoke", app.work_args())
    replace_destination()
    with pytest.raises(DeviceNodeError, match="node_review_expired_or_changed"):
        app.decide(review)
    assert app.poll() == []

    queued = app.commit("invoke", app.work_args("before-claim"))
    replace_destination()
    assert app.poll() == []
    assert app.status(queued)["status"] == "expired"
    for authorized in (False, True):
        app.commit("queue", app.work_args(f"claimed-{authorized}"))
        [claim] = app.poll()
        if authorized:
            assert app.claim_request("authorize", claim)["authorized"]
            assert app.claim_request("check", claim)["checked"]
        replace_destination()
        with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
            app.claim_request("check" if authorized else "authorize", claim)
        with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
            app.claim_request("finish", claim, status="reported", result={"delivered": True})
        assert app.status(claim)["status"] == ("unknown" if authorized else "expired")
        assert app.poll() == []


@pytest.mark.parametrize("change", ["cancel", "deadline", "offline", "revoke"])
def test_signed_notification_check_and_final_receipt_need_live_dispatch(app, change):
    app.admit()
    app.online()
    job = app.commit("invoke", app.work_args(ttl=20))
    [claim] = app.poll()
    with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
        app.claim_request("check", claim)
    assert app.claim_request("authorize", claim)["authorized"]
    app.now = job["expires_at"] - 1
    app.online()
    assert app.claim_request("check", claim) == {"checked": True, "expires_at": job["expires_at"]}
    if change == "deadline":
        app.now += 1
    elif change == "cancel":
        app.commit("cancel", {"work_id": job["work_id"]})
    elif change == "offline":
        app.peer("presence", {"status": "offline", "capabilities": []})
        app.online()
    else:
        app.commit("revoke", {"node_id": app.node.client_id})
    reason = "node_not_paired" if change == "revoke" else "node_claim_invalid"
    with pytest.raises(DeviceNodeError, match=reason):
        app.claim_request("check", claim)
    with pytest.raises(DeviceNodeError, match=reason):
        app.claim_request("finish", claim, status="reported", result={"delivered": True})
    receipt = app.status(job)
    assert receipt["status"] == "unknown" and receipt["result"] is None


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
    with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
        app.claim_request("check", claimed, identity=app.other)
    assert app.claim_request("check", claimed)["checked"]
    for invalid in ({"delivered": False}, {"delivered": 1}, {"accepted": True},
                    {"delivered": True, "body": "not part of the receipt"}):
        with pytest.raises(DeviceNodeError, match=r"node_(params|result)_invalid"):
            app.claim_request("finish", claimed, status="reported", result=invalid)
    assert app.claim_request("progress", claimed, percent=50)["percent"] == 50
    with pytest.raises(DeviceNodeError, match="node_progress_invalid"):
        app.claim_request("progress", claimed, percent=49)
    result = {"delivered": True}
    first = app.claim_request("finish", claimed, status="reported", result=result)
    again = app.claim_request("finish", claimed, status="reported", result=result)
    assert first == {"accepted": True, "duplicate": False, "status": "reported"}
    assert again == first | {"duplicate": True}
    with pytest.raises(DeviceNodeError, match="node_claim_invalid"):
        app.claim_request("check", claimed)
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


@pytest.mark.parametrize("action", ["invoke", "queue"])
def test_node_rejects_changed_arguments_between_approval_and_claim(app, action):
    app.admit()
    app.online()
    job = app.commit(action, app.work_args())
    if action == "queue":
        app.restart()
        app.online()

    def change_body(state):
        state["work"][job["work_id"]]["arguments"]["body"] = "Texto distinto del autorizado"
        return state

    app.store.document.update(change_body)
    assert app.poll() == []
    receipt = app.status(job)
    assert receipt["status"] == "cancelled" and receipt["effect"] == "none"
    assert app.poll() == []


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
