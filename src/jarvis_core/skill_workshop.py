"""Owner-reviewed changes to a skill snapshot of the current agent."""

from __future__ import annotations

import hashlib
import re

from jarvis_core.client_identity import ClientIdentityError
from jarvis_core.profiles import agent_identity
from jarvis_core.protocol import RpcError
from jarvis_core.session_coordination_types import CoordinationError
from jarvis_core.skills import (
    WORKSHOP_BASE64_LIMIT,
    WORKSHOP_BINARY_SUFFIXES,
    WORKSHOP_SUPPORT_ROOTS,
    _resource,
    _text,
    skill_metadata,
    workshop_binary,
    workshop_binary_path,
    workshop_new_path,
)
from jarvis_core.state import StateError
from jarvis_core.tools import ToolError

SKILL_WORKSHOP_TOOL = "skill_workshop"
# A declared path is at most 512 UTF-8 bytes. Older manifests can include
# characters that require six bytes each when escaped in the JSON receipt.
WORKSHOP_RECEIPT_BYTES = 4096
_COMMON = {"action", "agent_id", "expected_agent_revision"}
_SELECTOR = {"skill_id", "expected_name", "expected_revision", "expected_sha256"}
_LEGACY = (_SELECTOR - {"expected_name"}) | {"text"}
_ACTIONS = {
    "list": set(), "create": {"text"}, "view": _SELECTOR,
    "versions": _SELECTOR, "patch": _SELECTOR | {"old_text", "new_text"},
    "edit_manifest": _SELECTOR | {"text"}, "archive": _SELECTOR, "restore": _SELECTOR,
    "add_file": _SELECTOR | {"path", "text"},
    "add_binary": _SELECTOR | {"path", "content_base64"},
    "write_file": _SELECTOR | {"path", "text", "expected_resource_sha256"},
    "write_binary": _SELECTOR | {"path", "content_base64", "expected_resource_sha256"},
    "remove_file": _SELECTOR | {"path", "expected_resource_sha256"},
}
WORKSHOP_READS = frozenset({"list", "view", "versions"})
_REVISION = {"type": "integer", "minimum": 1, "maximum": 2**53 - 1}
_HASH = {"type": "string", "pattern": r"^[a-f0-9]{64}(?![\s\S])"}
_SKILL = {"type": "string", "pattern": r"^skill_[a-f0-9]{32}(?![\s\S])"}
WORKSHOP_SCHEMA = {"type": "object", "additionalProperties": False, "properties": {
    "action": {"type": "string", "enum": list(_ACTIONS)},
    "agent_id": {"type": "string", "maxLength": 64},
    "expected_agent_revision": _REVISION,
    "skill_id": _SKILL,
    "expected_name": {"type": "string", "minLength": 1, "maxLength": 256},
    "expected_revision": _REVISION,
    "version": _REVISION,
    "old_text": {"type": "string", "minLength": 1, "maxLength": 4000},
    "new_text": {"type": "string", "maxLength": 4000},
    "expected_sha256": _HASH,
    "text": {"type": "string", "maxLength": 8000},
    "path": {"type": "string", "minLength": 1, "maxLength": 512},
    "expected_resource_sha256": {**_HASH, "type": ["string", "null"]},
    "content_base64": {"type": "string", "minLength": 4, "maxLength": WORKSHOP_BASE64_LIMIT},
    "content_sha256": _HASH,
    "query": {"type": "string", "maxLength": 256},
    "offset": {"type": "integer", "minimum": 0, "maximum": 32},
    "limit": {"type": "integer", "minimum": 1, "maximum": 16},
}}
WORKSHOP_DESCRIPTION = (
    "Revisa con el dueño la biblioteca local del agente de este chat. Todas las acciones "
    "requieren aprobación. Usa agent_id y expected_agent_revision de session_status. list "
    "incluye habilidades deshabilitadas y archivadas. create recibe el SKILL.md completo y "
    "crea la habilidad deshabilitada. Para las demás acciones copia skill_id, expected_name, "
    "expected_revision y expected_sha256 de list. view lee el manifiesto o un path declarado. "
    "versions lista revisiones. En view, pasa el número revision anterior como version para "
    "leer sin restaurar. Conserva los datos actuales del selector. patch sustituye una única "
    "coincidencia literal de old_text por new_text (hasta 4000 bytes cada uno). Para "
    "un recurso de texto añade path y expected_resource_sha256 vigentes. Omite ambos para "
    "el manifiesto. El resultado admite 8000 bytes. "
    "edit_manifest reemplaza el texto sin cambiar los recursos declarados. "
    "Para declarar y guardar una ruta nueva usa add_file con text o add_binary con "
    f"content_base64. Indica path bajo {', '.join(WORKSHOP_SUPPORT_ROOTS)} y omite "
    "expected_resource_sha256. El alta deshabilita la habilidad hasta que el dueño la active. "
    "En rutas ya declaradas, write_file guarda "
    "texto UTF-8. write_binary guarda de 1 a 8192 bytes inertes en content_base64 canónico "
    f"para recursos declarados ({', '.join(WORKSHOP_BINARY_SUFFIXES)}). Si conoces la huella "
    "nueva aporta content_sha256. view omite los bytes binarios. remove_file retira un recurso. "
    "Cambiar un binario deshabilita la habilidad. Para write_file, write_binary y remove_file "
    "usa expected_resource_sha256 de view y path. "
    "Usa null sólo para escribir un recurso declarado que aún no tiene contenido. archive "
    "conserva versiones y recursos, y restore deja la habilidad deshabilitada. Los recursos "
    "son datos y no se ejecutan. Los cambios de contexto se aplican a partir del próximo turno."
)


def _integer(value, minimum=1, maximum=2**53 - 1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ToolError("skill_workshop_arguments_invalid")


def _match(value, pattern):
    if type(value) is not str or re.fullmatch(pattern, value) is None:
        raise ToolError("skill_workshop_arguments_invalid")


def validate_workshop(values):
    if type(values) is not dict:
        raise ToolError("skill_workshop_arguments_invalid")
    action = values.get("action", "legacy")
    if action == "legacy" and values.keys() == _LEGACY:
        _text(values["text"], 8000)
        skill_metadata(values["text"])
    elif type(action) is str and action in _ACTIONS:
        required = _COMMON | _ACTIONS[action]
        if action == "patch" and "path" in values:
            required |= {"path", "expected_resource_sha256"}
        optional = {"list": {"query", "offset", "limit"}, "view": {"path", "version"},
                    "write_binary": {"content_sha256"}, "add_binary": {"content_sha256"}
                    }.get(action, set())
        if not required <= values.keys() <= required | optional:
            raise ToolError("skill_workshop_arguments_invalid")
        agent_identity(values["agent_id"])
        _integer(values["expected_agent_revision"])
        if action == "patch":
            before = _text(values["old_text"], 4000, empty=True)
            after = _text(values["new_text"], 4000, empty=True)
            if not before or before == after:
                raise ToolError("skill_patch_invalid")
        if "text" in values:
            is_resource = action in {"write_file", "add_file"}
            _text(values["text"], 8000, empty=is_resource)
            if not is_resource:
                skill_metadata(values["text"])
        if "path" in values:
            if action in {"add_file", "add_binary"}:
                workshop_new_path(values["path"])
            else:
                _resource(values["path"])
            if values["path"].casefold() == "skill.md":
                raise ToolError("skill_workshop_resource_required")
            if (action in {"add_file", "write_file", "patch"}
                    and workshop_binary_path(values["path"])):
                raise ToolError("skill_workshop_resource_binary")
        if "expected_resource_sha256" in values:
            digest = values["expected_resource_sha256"]
            if digest is not None or action not in {"write_file", "write_binary"}:
                _match(digest, r"[a-f0-9]{64}")
        if action in {"write_binary", "add_binary"}:
            if "content_sha256" in values:
                _match(values["content_sha256"], r"[a-f0-9]{64}")
            workshop_binary(values["path"], values["content_base64"], values.get("content_sha256"))
        if action == "list":
            _text(values.get("query", ""), 256, empty=True)
            _integer(values.get("offset", 0), 0, 32)
            _integer(values.get("limit", 8), 1, 16)
        if "expected_name" in values:
            _text(values["expected_name"], 256)
    else:
        raise ToolError("skill_workshop_arguments_invalid")
    if "skill_id" in values:
        _match(values["skill_id"], r"skill_[a-f0-9]{32}")
        _match(values["expected_sha256"], r"[a-f0-9]{64}")
        _integer(values["expected_revision"])
        if "version" in values:
            _integer(values["version"], maximum=values["expected_revision"] - 1)


def workshop_receipt_summary(details: dict) -> dict:
    """Keep reviewable identities without persisting manifest or resource bodies."""
    action = details["action"]
    if action == "list":
        return {"action": action, "skill_count": len(details["skills"])}
    skill = details["skill"]
    if action in {"versions", "patch"} or "version" in details:
        summary = {"action": action, "skill_id": skill["skill_id"],
                   "revision": skill["revision"], "sha256": skill["sha256"]}
        if "versions" in details:
            summary["revisions"] = [item["revision"] for item in details["versions"]]
        if "version" in details:
            summary["read_revision"] = details["version"]["revision"]
            summary["read_sha256"] = details["version"]["sha256"]
        if "resource" in details:
            summary["resource_sha256"] = details["resource"]["sha256"]
        elif "resource_sha256" in details:
            summary["resource_sha256"] = details["resource_sha256"]
        return summary

    summary = {key: details[key] for key in (
        "action", "path", "resource_bytes", "resource_sha256", "applies", "executed_code"
    ) if key in details}
    summary["skill"] = {key: skill[key] for key in (
        "skill_id", "agent_id", "revision", "sha256", "enabled", "archived"
    )}
    if "resource" in details:
        resource = details["resource"]
        summary["resource"] = {key: resource[key] for key in (
            "path", "bytes", "sha256", "binary"
        ) if key in resource}
    return summary


def _summary(record):
    description = record.description.encode()[:384].decode("utf-8", "ignore")
    return {"skill_id": record.skill_id, "agent_id": record.agent_id,
            "name": record.name, "description": description,
            "revision": record.revision, "sha256": record.sha256,
            "enabled": record.enabled, "archived": record.archived}


def workshop_allowed(service, run_id):
    ref = service._refs.get(run_id)
    owner = service._run_clients.get(run_id)
    if (owner is None or ref is None or ref.temporary or service.host_tools.get(run_id) is not None
            or run_id in service._continuation_runs
            or run_id in service.session_sends.steered_runs):
        return False
    try:
        if service.store.get_session(ref).archived or service.telegram_uses_session(ref):
            return False
        service.client_authority.lookup(owner, scope="owner")
        if not service.product.enabled:
            return True  # A standalone signed profile has no shared chat bindings.
        binding = service.product.binding(owner, ref)
        return binding["owner_id"] == owner and not binding["members"]
    except (ClientIdentityError, CoordinationError, RpcError, StateError):
        return False


class SkillWorkshop:
    def __init__(self, service):
        self.service = service

    def execute(self, values, ref, run_id, agent_id, operation_id, guard, assert_idle):
        service = self.service
        store = service.skills
        action = values.get("action", "legacy")
        if action != "legacy" and values["agent_id"] != agent_id:
            raise ToolError("skill_workshop_agent_unavailable")

        def current():
            guard()
            if not workshop_allowed(service, run_id):
                raise ToolError("skill_workshop_scope_changed")
            if (action != "legacy" and service.agent_profiles.get(agent_id).revision
                    != values["expected_agent_revision"]):
                raise ToolError("skill_workshop_agent_changed")
            if action not in WORKSHOP_READS:
                assert_idle(ref, run_id, agent_id)

        current()
        if action == "list":
            query = values.get("query", "").strip().casefold()
            rows = [row for row in store.list(agent_id) if query in row.name.casefold()]
            offset, limit = values.get("offset", 0), values.get("limit", 8)
            page = [_summary(row) for row in rows[offset:offset + limit]]
            current()
            return {"action": action, "skills": page, "has_more": offset + limit < len(rows),
                    "next_offset": min(32, offset + limit)}
        if action == "create":
            record = store.create_workshop(agent_id, skill_id="skill_" + operation_id,
                                           text=values["text"], assert_current=current)
        else:
            selector = {key: values[key] for key in ("skill_id", "expected_revision",
                                                     "expected_sha256")}
            selected = store.get(agent_id, selector["skill_id"]).record
            if (selected.revision != selector["expected_revision"]
                    or selected.sha256 != selector["expected_sha256"]
                    or (action != "legacy" and selected.name != values["expected_name"])):
                raise ToolError("scoped_tool_skill_changed")
            if action == "versions":
                versions = store.versions(agent_id, selected.skill_id)
                if (versions[0]["revision"] != selected.revision
                        or versions[0]["sha256"] != selected.sha256):
                    raise ToolError("scoped_tool_skill_changed")
                current()
                return {"action": action, "skill": _summary(selected), "versions": versions}
            if action == "view":
                result = store.workshop_view(agent_id, **selector, path=values.get("path"),
                                             version=values.get("version"))
                current()
                return {"action": action, **result, "skill": _summary(result["skill"])}
            if action == "patch":
                record, digest = store.patch_workshop(
                    agent_id, **selector, path=values.get("path"), old_text=values["old_text"],
                    new_text=values["new_text"], assert_current=current,
                    expected_resource_sha256=values.get("expected_resource_sha256"),
                )
            elif action in {"legacy", "edit_manifest"}:
                if action == "legacy" and not selected.enabled:
                    raise ToolError("scoped_tool_skill_unavailable")
                if selected.content_bytes > 8000:
                    raise ToolError("scoped_tool_skill_edit_too_large")
                record = store.update(agent_id, **selector, text=values["text"],
                                      assert_current=current, preserve_resources=True)
            elif action == "archive":
                record = store.archive_workshop(agent_id, **selector, assert_current=current)
            elif action == "restore":
                record = store.restore_workshop(agent_id, **selector, assert_current=current)
            elif action in {"add_file", "add_binary"}:
                payload = ({"text": values["text"]} if action == "add_file" else
                           {"content_base64": values["content_base64"],
                            "content_sha256": values.get("content_sha256")})
                record, digest, size = store.add_workshop_file(
                    agent_id, **selector, path=values["path"], **payload, assert_current=current,
                )
                return {"action": action, "resource_sha256": digest, "resource_bytes": size,
                        "executed_code": False, "skill": _summary(record),
                        "path": values["path"], "applies": "next_run"}
            else:
                resource = {key: values[key] for key in ("path", "expected_resource_sha256")}
                if action == "write_file":
                    record = store.write_workshop_resource(
                        agent_id, **selector, **resource, text=values["text"],
                        assert_current=current,
                    )
                elif action == "write_binary":
                    content = values["content_base64"]
                    raw = workshop_binary(resource["path"], content, values.get("content_sha256"))
                    digest = hashlib.sha256(raw).hexdigest()
                    record = store.write_workshop_binary(
                        agent_id, **selector, **resource, content_base64=content,
                        content_sha256=digest, assert_current=current,
                    )
                    return {"action": action, "resource_sha256": digest,
                            "resource_bytes": len(raw), "executed_code": False,
                            "skill": _summary(record), "path": resource["path"],
                            "applies": "next_run"}
                else:
                    record = store.remove_workshop_resource(agent_id, **selector, **resource,
                                                            assert_current=current)
        result = {"action": action, "skill": _summary(record), "applies": "next_run",
                  "executed_code": False}
        if action == "patch" and "path" in values:
            result.update(path=values["path"], resource_sha256=digest)
        elif action in {"write_file", "remove_file"}:
            digest = (hashlib.sha256(values["text"].encode()).hexdigest()
                      if action == "write_file" else None)
            result.update(path=values["path"], resource_sha256=digest)
        return result
