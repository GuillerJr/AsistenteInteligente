"""Exercise versioned workshop snapshots without opening authored paths."""

import hashlib
import json
from uuid import uuid4

import pytest

from jarvis_core.recovery import _json as recovery_json
from jarvis_core.skills import SkillError, SkillsStore

AGENT = "jarvis"
NOTE = "references/notas.md"
OTHER = "templates/salida.txt"


def _manifest(*resources, body="Instrucción sintética.\n"):
    return ("---\nname: Taller sintético\ndescription: Prueba local\nresources: "
            + json.dumps(resources) + "\n---\n" + body)


def _create(store, *resources, skill_id=None, agent=AGENT):
    return store.create_workshop(agent, skill_id=skill_id or "skill_" + uuid4().hex,
                                 text=_manifest(*resources), assert_current=lambda: None)


def _revision(skill):
    return {"expected_revision": skill.revision, "expected_sha256": skill.sha256}


def _view(store, skill, path=None):
    return store.workshop_view(skill.agent_id, skill.skill_id, path=path, **_revision(skill))


def _write(store, skill, path, text, *, expected=None, assert_current=lambda: None):
    return store.write_workshop_resource(skill.agent_id, skill.skill_id, path=path, text=text,
        expected_resource_sha256=expected, **_revision(skill), assert_current=assert_current)


def _remove(store, skill, path, expected):
    return store.remove_workshop_resource(skill.agent_id, skill.skill_id, path=path,
        expected_resource_sha256=expected, **_revision(skill), assert_current=lambda: None)


@pytest.fixture
def store(tmp_path):
    return SkillsStore(tmp_path.resolve() / "profile")


def test_workshop_creation_is_disabled_and_restorable_without_a_source_directory(store):
    skill = _create(store, NOTE)
    assert skill.revision == 1 and not skill.archived and not skill.enabled
    assert skill.source_path == "jarvis://skills/" + skill.skill_id
    assert _view(store, skill)["text"] == _manifest(NOTE)
    assert store.context(AGENT).records == ()
    persisted = recovery_json("skills", store.document.path.read_bytes())
    assert persisted["skills"][skill.skill_id]["source_file_identity"] == [0, 0]
    reopened = SkillsStore(store.document.directory)
    assert reopened.get(AGENT, skill.skill_id).record == skill
    assert _view(reopened, skill, NOTE)["resource"] == {
        "path": NOTE, "bytes": 0, "sha256": None, "text": None,
    }
    with pytest.raises(SkillError, match="skill_id_conflict"):
        _create(reopened, OTHER, skill_id=skill.skill_id, agent="other")
    with pytest.raises(SkillError, match="skill_already_imported"):
        _create(reopened, NOTE)
    assert _create(reopened, NOTE, agent="other").agent_id == "other"


def test_archive_retains_exact_snapshot_and_restore_requires_separate_enable(store):
    skill = _write(store, _create(store, NOTE), NOTE, "Contenido conservado.\n")
    skill = store.set_enabled(AGENT, skill.skill_id, True, **_revision(skill))
    assert store.context(AGENT).records == (skill,)
    resource = _view(store, skill, NOTE)["resource"]
    versions = store.versions(AGENT, skill.skill_id)
    archived = store.archive_workshop(AGENT, skill.skill_id, **_revision(skill),
                                      assert_current=lambda: None)
    assert archived.archived and not archived.enabled and archived.revision == skill.revision + 1
    assert store.context(AGENT).records == ()
    assert store.versions(AGENT, archived.skill_id)[1:] == versions[1:]
    for call in (
        lambda: store.set_enabled(AGENT, archived.skill_id, True, **_revision(archived)),
        lambda: store.update(AGENT, archived.skill_id, text=_manifest(NOTE), **_revision(archived)),
        lambda: store.invoke(AGENT, archived.skill_id, {}, **_revision(archived)),
        lambda: store.rollback(AGENT, archived.skill_id, target_revision=1, **_revision(archived)),
        lambda: store.retire_version(AGENT, archived.skill_id, target_revision=1,
                                     **_revision(archived)),
        lambda: _write(store, archived, NOTE, "Cambio", expected=resource["sha256"]),
        lambda: _remove(store, archived, NOTE, resource["sha256"]),
    ):
        with pytest.raises(SkillError, match="skill_archived"):
            call()
    store = SkillsStore(store.document.directory)
    assert store.list(AGENT) == (archived,)
    assert _view(store, archived, NOTE)["resource"] == resource
    assert recovery_json("skills", store.document.path.read_bytes())["skills"][archived.skill_id][
        "archived"] is True
    with pytest.raises(SkillError, match="skill_revision_conflict"):
        store.restore_workshop(AGENT, skill.skill_id, **_revision(skill),
                               assert_current=lambda: None)
    restored = store.restore_workshop(AGENT, archived.skill_id, **_revision(archived),
                                      assert_current=lambda: None)
    assert not restored.archived and not restored.enabled
    assert restored.sha256 == skill.sha256 and restored.revision == archived.revision + 1
    assert store.context(AGENT).records == ()
    assert _view(store, restored, NOTE)["resource"] == resource
    with pytest.raises(SkillError, match="skill_archive_state_conflict"):
        store.restore_workshop(AGENT, restored.skill_id, **_revision(restored),
                               assert_current=lambda: None)


def test_workshop_resource_revision_and_exact_bytes_survive_rollback(store):
    skill = _create(store, NOTE, OTHER)
    first = _write(store, skill, NOTE, "Original con ñ\r\n")
    original = _view(store, first, NOTE)["resource"]
    assert original["sha256"] == hashlib.sha256("Original con ñ\r\n".encode()).hexdigest()
    assert first.sha256 == skill.sha256 and first.revision == skill.revision + 1
    assert _write(store, first, NOTE, original["text"], expected=original["sha256"]) == first
    with pytest.raises(SkillError, match="skill_revision_conflict"):
        _write(store, skill, NOTE, "CAS antiguo")
    with pytest.raises(SkillError, match="skill_resource_revision_conflict"):
        _write(store, first, NOTE, "Huella antigua", expected="1" * 64)
    second = _write(store, first, OTHER, "")
    other = _view(store, second, OTHER)["resource"]
    assert other["text"] == "" and other["sha256"] == hashlib.sha256(b"").hexdigest()
    third = _write(store, second, NOTE, "Sustitución\n", expected=original["sha256"])
    assert _view(store, third, OTHER)["resource"] == other
    changed = _view(store, third, NOTE)["resource"]
    assert changed["text"] == "Sustitución\n" and changed["sha256"] != original["sha256"]
    with pytest.raises(SkillError, match="skill_history_limit"):
        _remove(store, third, NOTE, changed["sha256"])
    retired = store.retire_version(AGENT, third.skill_id, target_revision=skill.revision,
                                    **_revision(third))
    restored = store.rollback(AGENT, retired.skill_id, target_revision=second.revision,
                                **_revision(retired))
    assert _view(store, restored, NOTE)["resource"] == original
    assert _view(store, restored, OTHER)["resource"] == other


def test_workshop_resource_removal_retains_declaration_and_prior_bytes(store):
    skill = _write(store, _create(store, NOTE), NOTE, "Texto guardado")
    original = _view(store, skill, NOTE)["resource"]
    before = store.document.path.read_bytes()
    with pytest.raises(SkillError, match="skill_resource_revision_conflict"):
        _remove(store, skill, NOTE, "1" * 64)
    assert store.document.path.read_bytes() == before
    removed = _remove(store, skill, NOTE, original["sha256"])
    assert removed.resources == (NOTE,)
    assert _view(store, removed, NOTE)["resource"]["sha256"] is None
    restored = store.rollback(AGENT, removed.skill_id, target_revision=skill.revision,
                               **_revision(removed))
    assert _view(store, restored, NOTE)["resource"] == original


@pytest.mark.parametrize("path", ["../fuera", "/absoluto", "references/auth.json", "SKILL.md",
                                  "references/sin-declarar.md"])
def test_workshop_denies_unbound_resource_paths(store, path):
    skill = _create(store, NOTE, "SKILL.md")
    before = store.document.path.read_bytes()
    with pytest.raises(SkillError):
        _write(store, skill, path, "Texto")
    assert store.document.path.read_bytes() == before


@pytest.mark.parametrize(("raw", "error"), [
    (b"\xff\xfe", "skill_workshop_resource_binary"),
    (b"contenido\x00", "skill_workshop_resource_binary"),
    (b"a" * 8193, "skill_workshop_resource_too_large"),
])
def test_workshop_cannot_view_or_modify_binary_or_oversized_resources(store, tmp_path, raw, error):
    source = tmp_path.resolve() / "source"
    resource = source / NOTE
    resource.parent.mkdir(mode=0o700, parents=True)
    (source / "SKILL.md").write_text(_manifest(NOTE))
    resource.write_bytes(raw)
    preview = store.inspect_library(source)
    skill = store.import_library(AGENT, source, expected_sha256=preview.manifest.sha256,
                                 expected_library_sha256=preview.sha256)
    before = store.document.path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    for call in (
        lambda: _view(store, skill, NOTE),
        lambda: _write(store, skill, NOTE, "Texto", expected=digest),
        lambda: _remove(store, skill, NOTE, digest),
    ):
        with pytest.raises(SkillError, match=error):
            call()
    assert store.document.path.read_bytes() == before
    assert resource.read_bytes() == raw


def test_workshop_scope_and_final_revocation_keep_reviewed_resource_unchanged(store):
    skill = _create(store, NOTE)
    before = store.document.path.read_bytes()
    with pytest.raises(SkillError, match="skill_not_found"):
        store.workshop_view("other", skill.skill_id, path=NOTE, **_revision(skill))
    with pytest.raises(SkillError, match="skill_text_invalid"):
        _write(store, skill, NOTE, "ñ" * 4097)
    calls = 0

    def revoke():
        nonlocal calls
        calls += 1
        if calls == 3:
            raise SkillError("revocada")

    with pytest.raises(SkillError, match="revocada"):
        _write(store, skill, NOTE, "Publicación pendiente", assert_current=revoke)
    assert calls == 3 and store.document.path.read_bytes() == before
    assert _view(store, skill, NOTE)["resource"]["text"] is None
