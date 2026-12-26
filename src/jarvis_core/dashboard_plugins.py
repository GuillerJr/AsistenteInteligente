"""Pinned, inert plugin widget proposals for one local owner's dashboard."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import unicodedata

from jsonschema import Draft202012Validator, ValidationError

from jarvis_core.plugin_packages import PluginError, canonical
from jarvis_core.private_json import PrivateJsonError
from jarvis_core.product_interactions import _COLORS, _SYMBOLS, ProductInteractionError
from jarvis_core.scoped_tools import scoped_tools_allowed

_PATH = r"^widgets/[a-z0-9][a-z0-9_-]{0,31}\.json(?![\s\S])"
_HASH = {"type": "string", "pattern": r"^[a-f0-9]{64}(?![\s\S])"}
_KINDS = {"text": "text", "notice": "text", "stat": "value", "progress": "value", "list": "items"}
_WIDGET = {
    "type": "object", "additionalProperties": False, "required": ["type", "title"],
    "properties": {
        "type": {"enum": list(_KINDS)},
        "title": {"type": "string", "minLength": 1, "maxLength": 256},
        "symbol": {"enum": sorted(_SYMBOLS)}, "color": {"enum": sorted(_COLORS)},
        "text": {"type": "string", "minLength": 1, "maxLength": 1024},
        "value": {"type": ["string", "number"], "maxLength": 256, "minimum": 0, "maximum": 100},
        "items": {"type": "array", "minItems": 1, "maxItems": 12,
                  "items": {"type": "string", "minLength": 1, "maxLength": 256}},
    },
}
_VALIDATOR = Draft202012Validator(_WIDGET)
WIDGET_PROPOSAL = {
    "type": "object", "additionalProperties": False,
    "required": ["plugin_id", "revision", "plugin_sha256", "path", "sha256", "widget"],
    "properties": {
        "plugin_id": {"type": "string", "pattern": r"^plugin_[a-f0-9]{32}(?![\s\S])"},
        "revision": {"type": "integer", "minimum": 1, "maximum": 2**52 - 1},
        "plugin_sha256": _HASH, "sha256": _HASH,
        "path": {"type": "string", "pattern": _PATH}, "widget": _WIDGET,
    },
}


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def validate_proposal(proposal):
    widget = proposal["widget"]
    member = _KINDS[widget["type"]]
    if (type(proposal["revision"]) is not int or member not in widget
            or set(widget) - {"type", "title", "symbol", "color", member}
            or len(canonical(widget)) > 2048):
        raise ValueError
    data = widget[member]
    if widget["type"] == "progress":
        if type(data) not in (int, float):
            raise ValueError
        values = []
    else:
        values = data if member == "items" else [data]
    for value in [widget["title"], *values]:
        if (type(value) is not str or not value.strip()
                or any(unicodedata.category(c).startswith("C") or c in "\u2028\u2029"
                       for c in value)):
            raise ValueError
    if len(widget["title"].encode()) > 256 or any(
            len(value.encode()) > (1024 if member == "text" else 256) for value in values):
        raise ValueError


def _proposal(plugin_id, revision, package_sha, resource):
    raw = base64.b64decode(resource["content_base64"], validate=True)
    if (len(raw) != resource["bytes"] or len(raw) > 16_384
            or resource["media_type"] != "application/json"
            or not re.fullmatch(_PATH, resource["path"])
            or hashlib.sha256(raw).hexdigest() != resource["sha256"]):
        raise ValueError
    widget = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    _VALIDATOR.validate(widget)
    result = {"plugin_id": plugin_id, "revision": revision, "plugin_sha256": package_sha,
              "path": resource["path"], "sha256": resource["sha256"], "widget": widget}
    validate_proposal(result)
    return result


def _owner(service, run_id, actor):
    if (actor.role != "owner" or not scoped_tools_allowed(service, run_id)
            or service.host_tools.get(run_id) is not None
            or service._run_clients.get(run_id) != actor.client_id):
        raise ProductInteractionError("product_dashboard_owner_required")


def dashboard_receipt_summary(result):
    """Retain provenance of a reviewed import without storing proposed widget content."""
    summary = {k: result[k] for k in (
        "id", "panel_run_id", "revision", "widget_id", "snapshot", "external_unverified",
        "omitted_plugin_widgets",
    ) if k in result}
    layout = result["dashboard"]
    if layout is not None:
        summary.update(focused_tab_id=layout["focused_tab_id"], tab_count=len(layout["tabs"]),
                       widget_count=sum(len(tab["widgets"]) for tab in layout["tabs"]))
    if "plugin_widgets" in result:
        summary["proposal_count"] = len(result["plugin_widgets"])
    if "plugin_origin" in result:
        summary["plugin_origin"] = {key: result["plugin_origin"][key] for key in (
            "plugin_id", "revision", "plugin_sha256", "path", "sha256",
        )}
    return summary


def proposals(service, run_id, scope, actor):
    """Return only valid, bounded contributions from this chat's enabled plugins."""
    _owner(service, run_id, actor)
    try:
        plugins = service.plugins.contributions(scope.agent_id)["plugins"]
    except (PluginError, PrivateJsonError):
        raise ProductInteractionError("product_dashboard_plugins_unavailable") from None
    rows, omitted, remaining = [], 0, 10_000
    for plugin in plugins:
        for resource in plugin["resources"]:
            if not re.fullmatch(_PATH, resource["path"]):
                continue
            try:
                item = _proposal(plugin["plugin_id"], plugin["revision"],
                                 plugin["sha256"], resource)
                size = len(json.dumps(item, ensure_ascii=False).encode())
            except (ValueError, ValidationError, RecursionError):
                continue
            if len(rows) == 8 or size > remaining:
                omitted += 1
                continue
            rows.append(item)
            remaining -= size
    return {"plugin_widgets": rows, "omitted_plugin_widgets": omitted, "external_unverified": True}


def resolve_widget(service, run_id, scope, actor, proposal):
    _owner(service, run_id, actor)
    source = {key: value for key, value in proposal.items() if key != "widget"}
    try:
        resource = service.plugins.declarative_resource(
            scope.agent_id, source["plugin_id"], source["path"], kind="widgets",
            expected_revision=source["revision"], expected_sha256=source["plugin_sha256"],
        )
        current = _proposal(source["plugin_id"], source["revision"], source["plugin_sha256"],
                            resource)
        if canonical(current) != canonical(proposal):
            raise ValueError
    except (ValueError, ValidationError, RecursionError):
        raise ProductInteractionError("product_dashboard_widget_changed") from None
    key = (source["plugin_id"] + ":" + source["path"]).encode("ascii")
    return {"id": "widget_" + hashlib.sha256(key).hexdigest(), **current["widget"]}, source
