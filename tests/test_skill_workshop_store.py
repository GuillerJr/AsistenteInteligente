"""Exercise versioned workshop snapshots without opening authored paths."""

import base64
import hashlib
import json
from uuid import uuid4

import pytest

from jarvis_core.recovery import _json as recovery_json
from jarvis_core.skills import SkillError, SkillsStore

AGENT = "jarvis"
NOTE = "references/notas.md"
OTHER = "templates/salida.txt"
BINARY = "assets/muestra.bin"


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


def _write_binary(store, skill, payload, *, expected=None, digest=None, path=BINARY,
                  guard=lambda: None):
    return store.write_workshop_binary(AGENT, skill.skill_id, path=path,
        content_base64=base64.b64encode(payload).decode(), content_sha256=digest,
        expected_resource_sha256=expected, assert_current=guard, **_revision(skill))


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


@pytest.mark.parametrize("enable_before_edit", [False, True])
def test_binary_revisions_round_trip_without_rendering_text_or_enabling_code(
        store, enable_before_edit):
    created = _create(store, BINARY)
    raw = bytes(range(256)) * 32
    digest = hashlib.sha256(raw).hexdigest()
    first = _write_binary(store, created, raw, digest=digest)
    assert not first.enabled and first.revision == 2
    assert _write_binary(store, first, raw, expected=digest) == first
    viewed = {"path": BINARY, "sha256": digest, "bytes": 8192, "text": None, "binary": True}
    assert _view(store, first, BINARY)["resource"] == viewed
    with pytest.raises(SkillError, match="skill_workshop_resource_binary"):
        _write(store, first, BINARY, "sustituir como texto", expected=digest)
    previous = first
    if enable_before_edit:
        # Enabling advances the CAS revision without making a second copy of the bytes.
        previous = store.set_enabled(AGENT, first.skill_id, True, **_revision(first))
        assert previous.revision == 3 and previous.enabled
        assert _view(store, previous, BINARY)["resource"] == viewed
        assert base64.b64encode(raw).decode() not in store.context(AGENT).text
        with pytest.raises(SkillError, match="skill_revision_conflict"):
            _write_binary(store, first, b"stale", expected=digest)
    visible_text = b"MARCADOR_DE_BYTES_OPACOS"
    second = _write_binary(store, previous, visible_text, expected=digest)
    assert second.revision == previous.revision + 1 and not second.enabled
    assert _view(store, second, BINARY)["resource"]["text"] is None
    assert visible_text.decode() not in store.context(AGENT).text
    persisted = recovery_json("skills", store.document.path.read_bytes())
    assert persisted["skills"][first.skill_id]["files"][BINARY]["sha256"] == (
        hashlib.sha256(visible_text).hexdigest())
    reopened = SkillsStore(store.document.directory)
    versions = reopened.versions(AGENT, second.skill_id)
    assert [(row["revision"], row["resources_count"]) for row in versions] == [
        (second.revision, 1), (previous.revision, 1), (created.revision, 0)]
    if enable_before_edit:
        original = reopened.document.path.read_bytes()
        with pytest.raises(SkillError, match="skill_version_not_found"):
            reopened.rollback(AGENT, second.skill_id, target_revision=first.revision,
                              **_revision(second))
        assert reopened.document.path.read_bytes() == original
    restored = reopened.rollback(AGENT, second.skill_id, target_revision=previous.revision,
                                 **_revision(second))
    assert restored.revision == second.revision + 1 and not restored.enabled
    assert _view(reopened, restored, BINARY)["resource"] == viewed
    exact = reopened.resource(AGENT, restored.skill_id, BINARY, **_revision(restored))
    assert exact["binary"] is True and exact["sha256"] == digest
    assert base64.b64decode(exact["content_base64"], validate=True) == raw
    assert not (store.document.directory / BINARY).exists()


@pytest.mark.parametrize("raw", [b"\xff\0\x01\x00", b"MARCADOR_BINARIO_ASCII"])
def test_imported_binary_removal_and_rollback_preserve_the_snapshot_not_the_source(
        store, tmp_path, raw):
    source = tmp_path.resolve() / "source"
    resource = source / BINARY
    resource.parent.mkdir(mode=0o700, parents=True)
    (source / "SKILL.md").write_text(_manifest(BINARY))
    resource.write_bytes(raw)
    preview = store.inspect_library(source)
    skill = store.import_library(AGENT, source, expected_sha256=preview.manifest.sha256,
                                 expected_library_sha256=preview.sha256, enabled=True)
    observed = _view(store, skill, BINARY)["resource"]
    assert observed["binary"] and observed["text"] is None
    assert observed["sha256"] == hashlib.sha256(raw).hexdigest()
    snapshot = store.document.path.read_bytes()
    assert _write_binary(store, skill, raw, expected=observed["sha256"]) == skill
    assert store.document.path.read_bytes() == snapshot
    resource.write_bytes(b"cambio en origen")
    removed = _remove(store, skill, BINARY, observed["sha256"])
    assert not removed.enabled and _view(store, removed, BINARY)["resource"]["sha256"] is None
    restored = store.rollback(AGENT, skill.skill_id, target_revision=skill.revision,
                              **_revision(removed))
    assert not restored.enabled and _view(store, restored, BINARY)["resource"] == observed
    assert resource.read_bytes() == b"cambio en origen"


def test_identical_imported_bytes_keep_type_and_enablement_even_with_full_history(
        store, tmp_path):
    source = tmp_path.resolve() / "source"
    text = "Prueba de revisión\r\n"
    data = text.encode()
    digest = hashlib.sha256(data).hexdigest()
    for path in (BINARY, NOTE, OTHER):
        resource = source / path
        resource.parent.mkdir(mode=0o700, parents=True)
        resource.write_bytes(data)
    (source / "SKILL.md").write_text(_manifest(BINARY, NOTE, OTHER))
    preview = store.inspect_library(source)
    skill = store.import_library(AGENT, source, expected_sha256=preview.manifest.sha256,
                                 expected_library_sha256=preview.sha256, enabled=True)
    for replacement in ("uno", "dos", "tres"):
        old = _view(store, skill, OTHER)["resource"]["sha256"]
        skill = _write(store, skill, OTHER, replacement, expected=old)
    versions = store.versions(AGENT, skill.skill_id)
    assert len(versions) == 4 and skill.enabled
    before = store.document.path.read_bytes()
    assert _write_binary(store, skill, data, expected=digest, digest=digest) == skill
    assert _write(store, skill, NOTE, text, expected=digest) == skill
    assert _view(store, skill, BINARY)["resource"]["text"] is None
    assert _view(store, skill, NOTE)["resource"]["text"] == text
    with pytest.raises(SkillError, match="skill_workshop_resource_binary"):
        _write(store, skill, BINARY, text, expected=digest)
    with pytest.raises(SkillError, match="skill_binary_resource_invalid"):
        _write_binary(store, skill, data, path=NOTE, expected=digest)
    with pytest.raises(SkillError, match="skill_resource_revision_conflict"):
        _write_binary(store, skill, data, expected="0" * 64)
    with pytest.raises(SkillError, match="skill_history_limit"):
        _write_binary(store, skill, data + b"!", expected=digest)
    assert store.document.path.read_bytes() == before
    assert store.versions(AGENT, skill.skill_id) == versions


@pytest.mark.parametrize("historical", [False, True])
def test_changed_binary_bytes_cannot_be_read_or_restored(store, historical):
    first = _write_binary(store, _create(store, BINARY), b"\xff\x00\x11")
    current = _write_binary(store, first, b"\xfe\xff", expected=hashlib.sha256(
        b"\xff\x00\x11").hexdigest())
    data = store.document.read()
    skill = data["skills"][first.skill_id]
    selected = skill["history"][-1] if historical else skill
    selected["files"][BINARY]["content_base64"] = "YWJj"
    store.document.path.write_text(json.dumps(data))
    with pytest.raises(SkillError, match="skill_binary_digest_mismatch"):
        store.rollback(AGENT, first.skill_id, target_revision=first.revision, **_revision(current))
    with pytest.raises(SkillError, match="skill_binary_digest_mismatch"):
        _view(store, current, BINARY)


def test_binary_write_checks_scope_limits_expected_bytes_and_final_revocation(store):
    skill = _create(store, BINARY, "assets/runner.py")
    before = store.document.path.read_bytes()
    for kwargs, reason in [
        ({"payload": b""}, "skill_binary_resource_invalid"),
        ({"payload": b"a" * 8193}, "skill_workshop_resource_too_large"),
        ({"path": "assets/other.bin"}, "skill_resource_not_declared"),
        ({"path": "assets/runner.py"}, "skill_binary_resource_invalid"),
        ({"path": "../other.bin"}, "skill_resource_path_invalid"),
        ({"digest": "f" * 64}, "skill_binary_digest_mismatch"),
        ({"expected": "f" * 64}, "skill_resource_revision_conflict"),
    ]:
        with pytest.raises(SkillError, match=reason):
            _write_binary(store, skill, **{"payload": b"\x00", **kwargs})
    calls = 0

    def revoke():
        nonlocal calls
        calls += 1
        if calls == 3:
            raise SkillError("revocada")

    with pytest.raises(SkillError, match="revocada"):
        _write_binary(store, skill, b"\xff", guard=revoke)
    assert calls == 3 and store.document.path.read_bytes() == before


def test_binary_publication_stays_within_library_budget(store, tmp_path):
    source = tmp_path.resolve() / "source"
    for path, size in ((NOTE, 65536), (OTHER, 65535), (BINARY, 1)):
        (source / path).parent.mkdir(mode=0o700, parents=True)
        (source / path).write_bytes(b"\x00" * size)
    (source / "SKILL.md").write_text(_manifest(NOTE, OTHER, BINARY))
    preview = store.inspect_library(source)
    skill = store.import_library(AGENT, source, expected_sha256=preview.manifest.sha256,
                                 expected_library_sha256=preview.sha256)
    before = store.document.path.read_bytes()
    with pytest.raises(SkillError, match="skill_library_limit"):
        _write_binary(store, skill, b"\x00\x01", expected=hashlib.sha256(b"\x00").hexdigest())
    with pytest.raises(SkillError, match="skill_library_limit"):
        _add(store, skill, "assets/uno.bin", content_base64="AA==")
    assert store.document.path.read_bytes() == before


def _snapshot(store, skill, revision, path=None):
    return store.workshop_view(skill.agent_id, skill.skill_id, version=revision,
                               path=path, **_revision(skill))


def _patch(store, skill, old, new, *, path=None, digest=None, guard=lambda: None):
    return store.patch_workshop(skill.agent_id, skill.skill_id, old_text=old, new_text=new,
                                path=path, expected_resource_sha256=digest,
                                assert_current=guard, **_revision(skill))


def test_manifest_patch_keeps_files_and_returns_the_exact_previous_view(store):
    first = _write(store, _create(store, NOTE), NOTE, "Conservar.\n")
    original = _view(store, first, NOTE)["resource"]
    edited, digest = _patch(store, first, "description: Prueba local",
                            "description: Prueba nueva\nversion: 1.2.3")
    assert digest is None and not edited.enabled and edited.revision == first.revision + 1
    assert edited.name == first.name and edited.description == "Prueba nueva"
    assert _view(store, edited, NOTE)["resource"] == original
    assert store.metadata(AGENT, edited.skill_id)["version"] == "1.2.3"
    store = SkillsStore(store.document.directory)
    versions = store.versions(AGENT, edited.skill_id)
    assert _snapshot(store, edited, first.revision) == {
        "skill": edited, "text": _manifest(NOTE), "version": versions[1],
    }
    assert versions[1] == {"revision": first.revision, "sha256": first.sha256,
                           "version": "0.0.0", "current": False, "resources_count": 1}
    assert _snapshot(store, edited, first.revision, NOTE)["resource"] == original
    assert _snapshot(store, edited, 1, NOTE)["resource"]["text"] is None
    restored = store.rollback(AGENT, edited.skill_id, target_revision=first.revision,
                              **_revision(edited))
    assert restored.sha256 == first.sha256 and not restored.enabled
    assert _view(store, restored, NOTE)["resource"] == original
    assert _snapshot(store, restored, edited.revision)["version"]["version"] == "1.2.3"


def test_nested_literal_patch_does_not_interpret_regex_or_replacement_syntax(store):
    path = "references/info/estado.md"
    skill = _write(store, _create(store, path), path, "Inicio\r\n.*\r\nFin\n")
    original = _view(store, skill, path)["resource"]
    edited, digest = _patch(store, skill, ".*", r"\1$&ñ", path=path, digest=original["sha256"])
    expected = "Inicio\r\n\\1$&ñ\r\nFin\n"
    assert digest == hashlib.sha256(expected.encode()).hexdigest()
    assert not edited.enabled and edited.sha256 == skill.sha256 and edited.revision == 3
    assert _view(store, edited, path)["resource"]["text"] == expected
    assert _snapshot(store, edited, skill.revision, path)["resource"] == original
    assert not (store.document.directory / path).exists()
    with pytest.raises(SkillError, match="skill_revision_conflict"):
        _patch(store, skill, ".*", "obsoleto", path=path, digest=original["sha256"])
    restored = store.rollback(AGENT, edited.skill_id, target_revision=skill.revision,
                              **_revision(edited))
    assert _view(store, restored, path)["resource"] == original


def test_workshop_history_is_bound_to_the_current_skill_and_its_historical_declarations(store):
    first = _write_binary(store, _create(store, BINARY), b"OPACO")
    current = store.update(AGENT, first.skill_id, text=_manifest(NOTE), **_revision(first))
    current = store.set_enabled(AGENT, first.skill_id, True, **_revision(current))
    before = store.document.path.read_bytes()
    old = _snapshot(store, current, first.revision, BINARY)
    assert old["skill"] == current and old["version"]["resources_count"] == 1
    assert old["resource"] == {"path": BINARY, "bytes": 5, "binary": True, "text": None,
                                "sha256": hashlib.sha256(b"OPACO").hexdigest()}
    with pytest.raises(SkillError, match="skill_resource_not_declared"):
        _snapshot(store, current, first.revision, NOTE)
    with pytest.raises(SkillError, match="skill_not_found"):
        store.workshop_view("other", current.skill_id, version=1, **_revision(current))
    with pytest.raises(SkillError, match="skill_revision_conflict"):
        _snapshot(store, first, 1)
    with pytest.raises(SkillError, match="skill_revision_conflict"):
        store.workshop_view(AGENT, current.skill_id, version=1,
                            expected_revision=current.revision, expected_sha256=first.sha256)
    for invalid in (True, 0, -1, "1", 1.0):
        with pytest.raises(SkillError, match="skill_revision_invalid"):
            _snapshot(store, current, invalid)
    for missing in (3, current.revision, current.revision + 1):
        with pytest.raises(SkillError, match="skill_version_not_found"):
            _snapshot(store, current, missing)
    assert store.document.path.read_bytes() == before
    retired = store.retire_version(AGENT, current.skill_id, target_revision=first.revision,
                                   **_revision(current))
    with pytest.raises(SkillError, match="skill_version_not_found"):
        _snapshot(store, retired, first.revision)


def test_historical_view_measures_the_selected_manifest(store):
    first = _create(store, NOTE)
    large = store.update(AGENT, first.skill_id, text=_manifest(NOTE, body="ñ" * 4096),
                         **_revision(first))
    assert _snapshot(store, large, first.revision)["text"] == _manifest(NOTE)
    small = store.update(AGENT, large.skill_id, text=_manifest(NOTE), **_revision(large))
    with pytest.raises(SkillError, match="skill_workshop_manifest_too_large"):
        _snapshot(store, small, large.revision)


def test_patch_rejects_missing_ambiguous_and_unbound_edits_without_effects(store):
    skill = _write(store, _create(store, NOTE, OTHER, BINARY), NOTE, "aaa")
    skill = _write_binary(store, skill, b"aaa")
    digest = hashlib.sha256(b"aaa").hexdigest()
    before = store.document.path.read_bytes()
    for old, new, path, expected, error in (
        ("", "x", NOTE, digest, "skill_patch_invalid"),
        ("aaa", "aaa", NOTE, digest, "skill_patch_invalid"),
        ("aa", "x", NOTE, digest, "skill_patch_ambiguous"),
        ("z", "x", NOTE, digest, "skill_patch_not_found"),
        ("aaa", "x", NOTE, "f" * 64, "skill_resource_revision_conflict"),
        ("aaa", "x", NOTE, None, "skill_digest_invalid"),
        ("aaa", "x", OTHER, digest, "skill_resource_not_imported"),
        ("aaa", "x", BINARY, digest, "skill_workshop_resource_binary"),
        ("aaa", "x", "other.txt", digest, "skill_resource_not_declared"),
        ("aaa", "x", "../escape", digest, "skill_resource_path_invalid"),
        ("aaa", "x", None, digest, "skill_patch_invalid"),
        ("Taller sintético", "Cambio", None, None, "skill_name_change_requires_owner_editor"),
        (NOTE, "nueva.md", None, None, "skill_resource_change_requires_owner_editor"),
    ):
        with pytest.raises(SkillError, match=error):
            _patch(store, skill, old, new, path=path, digest=expected)
    with pytest.raises(SkillError, match="skill_not_found"):
        store.patch_workshop("other", skill.skill_id, old_text="local", new_text="nuevo",
                             assert_current=lambda: None, **_revision(skill))
    assert store.document.path.read_bytes() == before


def test_patch_limits_are_utf8_bytes_and_whitespace_can_be_removed(store):
    skill = _write(store, _create(store, NOTE), NOTE, " " * 4000 + "ñ" * 2000)
    digest = _view(store, skill, NOTE)["resource"]["sha256"]
    before = store.document.path.read_bytes()
    for old, new in [
        (True, "b"), ("a", False), ("a\0", "b"), ("a", "\0"), ("\ud800", "x"),
        ("ñ" * 2001, "x"), (" " * 4000, "ñ" * 2001), (" ñ", "1234"),
    ]:
        with pytest.raises(SkillError, match="skill_text_invalid"):
            _patch(store, skill, old, new, path=NOTE, digest=digest)
    assert store.document.path.read_bytes() == before
    edited, digest = _patch(store, skill, " " * 4000, "á" * 2000, path=NOTE, digest=digest)
    assert _view(store, edited, NOTE)["resource"]["bytes"] == 8000
    result, _ = _patch(store, edited, "á" * 2000, "", path=NOTE, digest=digest)
    assert _view(store, result, NOTE)["resource"]["text"] == "ñ" * 2000


@pytest.mark.parametrize("path", [None, NOTE])
def test_patch_requires_live_authority_at_publication_and_rejects_archived(store, path):
    skill = _write(store, _create(store, NOTE), NOTE, "local")
    digest = _view(store, skill, path)["resource"]["sha256"] if path else None
    before = store.document.path.read_bytes()
    calls = 0

    def revoke():
        nonlocal calls
        calls += 1
        if calls == 3:
            raise SkillError("revocada")

    with pytest.raises(SkillError, match="revocada"):
        _patch(store, skill, "local", "editado", path=path, digest=digest, guard=revoke)
    assert calls == 3 and store.document.path.read_bytes() == before
    archived = store.archive_workshop(AGENT, skill.skill_id, assert_current=lambda: None,
                                      **_revision(skill))
    with pytest.raises(SkillError, match="skill_archived"):
        _patch(store, archived, "local", "editado", path=path, digest=digest)


def _add(store, skill, path, *, guard=lambda: None, **content):
    return store.add_workshop_file(AGENT, skill.skill_id, path=path, assert_current=guard,
                                    **content, **_revision(skill))


def test_add_preserves_exact_manifest_history_and_file_bytes_across_restart(store):
    original = ('---\r\n# Cabecera\r\nname: Taller\r\nversion: 2.0.1\r\n'
                'description: "Datos locales"\r\nmetadata: {"tags":["ejemplo"]}\r\n---\r\n'
                'resources: []\r\n---\r\nInstrucción idéntica.\r\n')
    created = store.create_workshop(AGENT, skill_id="skill_" + uuid4().hex,
                                    text=original, assert_current=lambda: None)
    path = 'examples/niño/"uno".md'
    first, digest, size = _add(store, created, path, text="")
    expected = original.replace('---\r\nresources: []',
                                f'resources: [{json.dumps(path)}]\r\n---\r\nresources: []')
    assert digest == hashlib.sha256(b"").hexdigest() and size == 0
    assert first.resources == (path,) and not first.enabled
    assert first.sha256 == hashlib.sha256(expected.encode()).hexdigest()
    assert store.get(AGENT, first.skill_id).text == expected
    assert _view(store, first, path)["resource"]["text"] == ""
    raw = b"\xff\x00" * 4096
    payload = base64.b64encode(raw).decode()
    second, digest, size = _add(store, first, BINARY, content_base64=payload)
    assert digest == hashlib.sha256(raw).hexdigest() and size == 8192
    assert second.revision == created.revision + 2 and second.resources == (path, BINARY)
    assert len(store.versions(AGENT, first.skill_id)) == 3
    reopened = SkillsStore(store.document.directory)
    assert reopened.resource(AGENT, second.skill_id, BINARY,
                             **_revision(second))["content_base64"] == payload
    assert _view(reopened, second, BINARY)["resource"]["text"] is None
    assert _view(reopened, second, path)["resource"]["text"] == ""
    restored = reopened.rollback(AGENT, second.skill_id, target_revision=first.revision,
                                 **_revision(second))
    assert not restored.enabled and restored.resources == (path,)
    assert restored.sha256 == first.sha256 and _view(reopened, restored)["text"] == expected
    assert _view(reopened, restored, path)["resource"]["sha256"] == hashlib.sha256(b"").hexdigest()
    with pytest.raises(SkillError, match="skill_resource_not_imported"):
        reopened.resource(AGENT, restored.skill_id, BINARY, **_revision(restored))


def test_add_preserves_original_import_and_pins_opaque_bytes(store, tmp_path):
    source = tmp_path.resolve() / "source"
    source.mkdir(mode=0o700)
    manifest = _manifest(NOTE).replace('"]', '"  ]  ')
    (source / "SKILL.md").write_text(manifest)
    preview = store.inspect_directory(source)
    skill = store.import_directory(AGENT, source, expected_sha256=preview.sha256, enabled=True)
    updated, *_ = _add(store, skill, BINARY, content_base64="AA==")
    assert not updated.enabled and updated.resources == (NOTE, BINARY)
    assert not (source / "assets").exists()
    assert (source / "SKILL.md").read_text() == manifest
    persisted = recovery_json("skills", store.document.path.read_bytes())
    row = persisted["skills"][skill.skill_id]
    assert row["files"][BINARY]["sha256"] == hashlib.sha256(b"\x00").hexdigest()
    assert row["history"][0]["text"] == manifest and row["history"][0]["files"] == {}


def test_add_rejects_ambiguous_or_unsafe_paths_and_never_overwrites(store):
    skill = _create(store, NOTE, "assets/Café.md", "examples/logo/a", "templates/banner")
    original = store.document.path.read_bytes()
    for path in (NOTE, "references/NOTAS.md", "assets/cafe\u0301.md", "examples/logo",
                 "templates/banner/otro.txt", "references/notas.md/otro"):
        with pytest.raises(SkillError, match="skill_resource_path_conflict"):
            _add(store, skill, path, text="dato")
    for path in ("other/nota.md", "assets", "Examples/data", "/assets/data", "examples//data",
                 "assets/../a", "references/.dato", "examples/credEntials.json", "assets/SKILL.md",
                 "templates/ file", "assets/a /b", "scripts/x\u202ey", "scripts/x\u2028y",
                 "assets/x\ty", "assets/" + "á" * 253, "assets/" + "a/" * 15 + "z"):
        with pytest.raises(SkillError, match=r"skill_resource_path_invalid|skill_text_invalid"):
            _add(store, skill, path, text="dato")
    for data in ({"text": "dato"}, {"content_base64": "YQ==", "text": "dato"},
                 {"content_base64": "YQ==", "content_sha256": "a" * 64}):
        with pytest.raises(SkillError):
            _add(store, skill, BINARY, **data)
    with pytest.raises(SkillError, match="skill_resource_not_declared"):
        _write(store, skill, OTHER, "sin declarar")
    assert store.document.path.read_bytes() == original


def test_add_revalidates_approval_limits_and_expected_manifest_under_lock(store):
    skill = _create(store)
    before = store.document.path.read_bytes()
    checks = 0

    def revoke():
        nonlocal checks
        checks += 1
        if checks == 3:
            raise SkillError("revocada")

    with pytest.raises(SkillError, match="revocada"):
        _add(store, skill, NOTE, guard=revoke, text="dato")
    assert checks == 3 and before == store.document.path.read_bytes()
    full = _create(store, *(f"assets/{n}.txt" for n in range(32)))
    duplicate = _create(store, NOTE)
    with pytest.raises(SkillError, match="skill_resource_list_invalid"):
        _add(store, full, NOTE, text="dato")
    with pytest.raises(SkillError, match="skill_already_imported"):
        _add(store, skill, NOTE, text="dato")
    archived = store.archive_workshop(AGENT, duplicate.skill_id, **_revision(duplicate),
                                      assert_current=lambda: None)
    for target, reason in ((duplicate, "skill_revision_conflict"), (archived, "skill_archived")):
        with pytest.raises(SkillError, match=reason):
            _add(store, target, OTHER, text="dato")
    first, *_ = _add(store, skill, OTHER, text="datos")
    second, *_ = _add(store, first, "scripts/test.py", text="raise Exception")
    third, *_ = _add(store, second, "examples/nota", text="otro")
    after = store.document.path.read_bytes()
    with pytest.raises(SkillError, match="skill_history_limit"):
        _add(store, third, BINARY, content_base64="YQ==")
    with pytest.raises(SkillError, match="skill_revision_conflict"):
        _add(store, first, BINARY, content_base64="YQ==")
    assert after == store.document.path.read_bytes()


def test_add_cannot_make_a_manifest_unreadable_in_the_workshop(store):
    prefix = _manifest(body="x")
    text = prefix + "x" * (8192 - len(prefix.encode()))
    skill = store.create_workshop(AGENT, skill_id="skill_" + uuid4().hex,
                                  text=text, assert_current=lambda: None)
    before = store.document.path.read_bytes()
    with pytest.raises(SkillError, match="skill_text_invalid"):
        _add(store, skill, NOTE, text="")
    assert store.document.path.read_bytes() == before
    assert _view(store, skill)["text"] == text
