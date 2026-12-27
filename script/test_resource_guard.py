#!/usr/bin/env python3
"""Finite test jobs, source identity and private bounded diagnostics.

Local jobs use a new, capacity-limited APFS image and Seatbelt. CI is an explicit
remote profile, not proof against a hostile process running as the same user.
An owned process group is not universal custody of detached descendants. An
interruption fails the job. Cleanup additionally requires its process group to
exit, no pending-owner marker and a successful non-forced volume detachment.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import plistlib
import re
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

FORMAT = "jarvis-test-guard/1"
MIB = 1024 * 1024
GIB = 1024 * MIB
LOG_LIMIT = 256 * 1024
RECEIPT_LIMIT = 64 * 1024
MAX_FILES = 10_000
MAX_FILE_BYTES = 64 * MIB
MAX_SOURCE_BYTES = 256 * MIB
REPO = Path(__file__).resolve().parents[1]
SENSITIVE = {"auth.json", "credentials.json", "secrets.json", "id_rsa", "id_ed25519"}
SENSITIVE_RELATIVE = {".claude/settings.local.json"}
NATIVE_MEDIA_SELECTION = "NativeMedia(Executor|Diagnostics)Tests"
NATIVE_MEDIA_ENV = "JARVIS_TEST_GUARD_NATIVE_MEDIA_FRAMEWORKS"
NATIVE_MEDIA_CACHE = Path("home/Library/Caches/com.apple.dt.xctest.tool")
NATIVE_MEDIA_HOST_ENV = "JARVIS_TEST_GUARD_NATIVE_MEDIA_HOST_RUNTIME"
NATIVE_MEDIA_HOST_ENVIRONMENT = {NATIVE_MEDIA_HOST_ENV: "1",
    "JARVIS_TEST_GUARD_SANDBOX_ENFORCED": "false",
    "JARVIS_TEST_GUARD_FILESYSTEM_CONFINEMENT": "not_confined",
    "JARVIS_TEST_GUARD_NETWORK_CONFINEMENT": "not_confined",
    "JARVIS_TEST_GUARD_XPC_CONFINEMENT": "not_confined"}


class GuardError(RuntimeError):
    pass


class PreparationError(GuardError):
    def __init__(self, pending):
        super().__init__("No se preparó la cuota APFS; no se ejecutó el comando.")
        self.pending = pending


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def private_directory(path: Path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o777 != 0o700):
        raise GuardError("El directorio del supervisor no es privado.")
    return info.st_dev, info.st_ino


def write_json(path: Path, value):
    data = canonical(value) + b"\n"
    if len(data) > RECEIPT_LIMIT:
        raise GuardError("El recibo supera su límite de 64 KiB.")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "wb") as output:
        output.write(data)
        output.flush()
        os.fsync(output.fileno())


def git(root, *arguments):
    executable = os.environ.get("JARVIS_TEST_GUARD_GIT", "git")
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    environment.update({"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
                        "GIT_CONFIG_NOSYSTEM": "1"})
    result = subprocess.run([executable, "-c", "core.excludesFile=/dev/null", "-C", str(root),
                             *arguments], capture_output=True, timeout=10, check=False,
                            env=environment)
    if result.returncode:
        raise GuardError("No se pudo confirmar la identidad Git del árbol.")
    return result.stdout


def safe_source_bytes(root: Path, relative: str, remaining=MAX_SOURCE_BYTES):
    parts = Path(relative).parts
    if (not parts or len(parts) > 64 or relative.startswith("/")
            or any(p in {".", ".."} for p in parts)):
        raise GuardError("La lista Git contiene una ruta no admitida.")
    if relative.casefold() in SENSITIVE_RELATIVE:
        raise GuardError("Hay una configuración local privada en Git; no se leyó.")
    if any(p.lower() in SENSITIVE or p.lower().startswith(".env")
           or p.lower().endswith((".key", ".pem", ".p12", ".pfx")) for p in parts):
        raise GuardError("Hay un archivo posiblemente privado en el árbol; no se leyó.")
    descriptors = [os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)]
    bindings = []
    root_identity = os.fstat(descriptors[0])
    try:
        for name in parts[:-1]:
            try:
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                dir_fd=descriptors[-1])
            except FileNotFoundError:
                return {"path": relative, "kind": "deleted"}, 0
            except OSError as error:
                raise GuardError("Un ancestro de fuente no es un directorio físico.") from error
            bindings.append((descriptors[-1], name, os.fstat(child)))
            descriptors.append(child)
        parent, name = descriptors[-1], parts[-1]
        try:
            before = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return {"path": relative, "kind": "deleted"}, 0
        if stat.S_ISLNK(before.st_mode):
            payload = os.fsencode(os.readlink(name, dir_fd=parent))
            total, digest, kind = len(payload), hashlib.sha256(payload), "symlink"
        elif stat.S_ISREG(before.st_mode):
            if before.st_size > min(MAX_FILE_BYTES, remaining):
                raise GuardError("La fuente supera el presupuesto de lectura restante.")
            descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                 dir_fd=parent)
            try:
                pinned = os.fstat(descriptor)
                if (pinned.st_dev, pinned.st_ino) != (before.st_dev, before.st_ino):
                    raise GuardError("La fuente cambió antes de leerla.")
                total, digest = 0, hashlib.sha256()
                while block := os.read(descriptor, min(MIB, remaining - total + 1)):
                    total += len(block)
                    if total > min(MAX_FILE_BYTES, remaining):
                        raise GuardError("La fuente creció durante su lectura.")
                    digest.update(block)
            finally:
                os.close(descriptor)
            kind = "file"
        else:
            raise GuardError("Git referencia una fuente especial no admitida.")
        after = os.stat(name, dir_fd=parent, follow_symlinks=False)
        keys = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns", "st_mode")
        if any(getattr(before, key) != getattr(after, key) for key in keys):
            raise GuardError("La fuente cambió durante su lectura.")
        for descriptor, component, pinned in bindings:
            current = os.stat(component, dir_fd=descriptor, follow_symlinks=False)
            if (current.st_dev, current.st_ino) != (pinned.st_dev, pinned.st_ino):
                raise GuardError("Un ancestro de fuente cambió durante la lectura.")
        current_root = root.lstat()
        if (current_root.st_dev, current_root.st_ino) != (
                root_identity.st_dev, root_identity.st_ino):
            raise GuardError("La raíz de fuentes cambió durante la lectura.")
        return {"path": relative, "kind": kind, "bytes": total,
                "executable": bool(before.st_mode & 0o111), "sha256": digest.hexdigest()}, total
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def fingerprint(root: Path):
    root = root.resolve(strict=True)
    top = os.fsdecode(git(root, "rev-parse", "--show-toplevel")).strip()
    if Path(top).resolve() != root:
        raise GuardError("La raíz solicitada no es la raíz Git.")
    head = git(root, "rev-parse", "HEAD").decode().strip()
    index = git(root, "ls-files", "--stage", "-z")
    names = sorted(set(os.fsdecode(name) for name in git(
        root, "ls-files", "--cached", "--others", "--exclude-standard", "-z"
    ).split(b"\0") if name))
    if len(names) > MAX_FILES:
        raise GuardError("El árbol supera el límite de 10.000 archivos.")
    rows, total = [], 0
    for name in names:
        row, count = safe_source_bytes(root, name, MAX_SOURCE_BYTES - total)
        rows.append(row)
        total += count
        if total > MAX_SOURCE_BYTES:
            raise GuardError("El árbol supera el límite de lectura de 256 MiB.")
    identity = {"head": head, "index_sha256": hashlib.sha256(index).hexdigest(),
                "worktree_sha256": hashlib.sha256(canonical(rows)).hexdigest(),
                "files": len(rows), "source_bytes": total}
    identity["fingerprint"] = hashlib.sha256(canonical(identity)).hexdigest()
    return identity


def validate_options(options, environment, identity, root):
    if not options.command:
        raise GuardError("Falta el comando explícito que se debe comprobar.")
    if not options.selection.strip() or len(options.selection.encode()) > 4096:
        raise GuardError("Indica una selección focal explícita.")
    if getattr(options, "native_media_host_runtime", False) and not getattr(
            options, "native_media_frameworks", False):
        raise GuardError("--native-media-host-runtime requiere --native-media-frameworks.")
    if getattr(options, "native_media_frameworks", False) and (
            options.profile != "local" or options.kind != "swift" or options.full
            or options.selection != NATIVE_MEDIA_SELECTION):
        raise GuardError("--native-media-frameworks exige el focal Swift local exacto de medios.")
    if getattr(options, "native_media_frameworks", False):
        if any(getattr(options, name, None) for name in (
                "minilm_test_assets", "export_relative", "export_destination",
                "self_contained_export")):
            raise GuardError("El focal de frameworks nativos no admite modelos ni exportaciones.")
        validate_native_media_command(options.command, root)
    if options.profile == "local":
        if options.full or options.selection.strip().lower() in {"all", "full", "todos", "tests"}:
            raise GuardError("Las suites completas se ejecutan en CI; indica pruebas focales.")
        maximum = 180 if options.kind == "python" else 600
        budget = 768 if options.kind == "python" else 2048
    else:
        if (not options.full or environment.get("GITHUB_ACTIONS") != "true"
                or environment.get("GITHUB_SHA") != identity["head"]
                or Path(environment.get("GITHUB_WORKSPACE", "/")).resolve() != root):
            raise GuardError("CI exige --full, workspace y SHA exactos de GitHub Actions.")
        maximum = 1800 if options.kind == "python" else 1200
        budget = 16 * 1024
    if not 1 <= options.budget_mib <= budget or not 0 < options.deadline <= maximum:
        raise GuardError("El presupuesto o plazo supera el máximo del perfil.")
    destination = getattr(options, "export_destination", None)
    if getattr(options, "self_contained_export", False) and (
            options.profile != "ci" or options.kind != "build" or destination is None
            or getattr(options, "export_relative", None) != "output/Jarvis.app"):
        raise GuardError("La exportación autocontenida sólo admite el bundle explícito de CI.")
    if destination is not None:
        validate_export_destination(destination)


def allocated_bytes(root: Path, maximum_entries=100_000):
    """Conservative inode-accounted allocation; never follows links or reads data."""
    total, seen, pending, count = 0, set(), [root], 0
    while pending:
        path = pending.pop()
        info = path.lstat()
        count += 1
        if count > maximum_entries:
            raise GuardError("El directorio de pruebas supera su límite de entradas.")
        key = info.st_dev, info.st_ino
        if key in seen:
            continue
        seen.add(key)
        total += info.st_blocks * 512
        if stat.S_ISDIR(info.st_mode):
            with os.scandir(path) as entries:
                pending.extend(Path(entry.path) for entry in entries)
    return total


def available_bytes(path: Path):
    value = os.statvfs(path)
    return value.f_bavail * value.f_frsize


@dataclass
class Volume:
    root: Path
    image: Path | None
    device: int
    inode: int
    total_bytes: int


def create_volume(control: Path, budget_mib: int, kind: str):
    if sys.platform != "darwin":
        raise GuardError("El perfil local exige la cuota APFS de macOS; usa CI en otros sistemas.")
    capacity = 1024 if kind == "python" else max(1024, budget_mib)
    image = control / "quota.sparseimage"
    mount = Path(tempfile.mkdtemp(prefix="jq-", dir="/private/tmp"))
    mount.chmod(0o700)
    write_json(control / "preparation.json", {"image": str(image), "mount": str(mount),
               "capacity_mib": capacity, "command_dispatched": False})
    commands = (["/usr/bin/hdiutil", "create", "-size", f"{capacity}m", "-type", "SPARSE",
                 "-fs", "APFS", "-volname", "JarvisTestQuota", str(image)],
                ["/usr/bin/hdiutil", "attach", "-nobrowse", "-owners", "on",
                 "-mountpoint", str(mount), "-plist", str(image)])
    attached = False
    try:
        for command in commands:
            result = subprocess.run(command, capture_output=True, timeout=35)
            if result.returncode:
                raise GuardError("No se pudo preparar la cuota APFS; no se ejecutó el comando.")
            if command[1] == "attach":
                parsed = plistlib.loads(result.stdout)
                attached = any(entry.get("mount-point") == str(mount)
                               for entry in parsed.get("system-entities", []))
        info, fs = mount.lstat(), os.statvfs(mount)
        total = fs.f_blocks * fs.f_frsize
        if not attached or not os.path.ismount(mount) or total > capacity * MIB:
            raise GuardError("No se confirmó la capacidad del volumen propio.")
        mount.chmod(0o700)
        return Volume(mount, image, info.st_dev, info.st_ino, total)
    except BaseException as error:
        # No command was dispatched. Never force an unmount or delete a mount.
        pending = isinstance(error, (subprocess.TimeoutExpired, KeyboardInterrupt, SystemExit))
        if attached or os.path.ismount(mount):
            try:
                result = subprocess.run(["/usr/bin/hdiutil", "detach", str(mount)],
                                        capture_output=True, timeout=20)
                pending = result.returncode != 0
            except subprocess.SubprocessError:
                pending = True
        if not pending:
            mount.chmod(0)
            if image.exists() and stat.S_ISREG(image.lstat().st_mode):
                image.unlink()
        raise PreparationError(pending) from error


def detach_volume(volume: Volume):
    info = volume.root.lstat()
    if ((info.st_dev, info.st_ino) != (volume.device, volume.inode)
            or not os.path.ismount(volume.root) or volume.root.is_symlink()):
        return False
    result = subprocess.run(["/usr/bin/hdiutil", "detach", str(volume.root)],
                            capture_output=True, timeout=20)
    if result.returncode:
        return False
    # A remaining child cannot use the underlying mount directory after detach.
    volume.root.chmod(0)
    return True


def validate_native_media_command(command, root: Path, *, admitted=False):
    root = root.resolve(strict=True)
    child = ["/bin/bash", str(root / "script/test_desktop.sh"), "--guard-child",
             "--filter", NATIVE_MEDIA_SELECTION]
    expected = child if admitted else [str(root / ".venv/bin/python"), "-B",
        str(root / "script/test_resource_guard.py"), "admitted-exec", "--kind", "swift",
        "--", *child]
    path_arguments = {0, 1} if admitted else {0, 2, 7, 8}
    if len(command) != len(expected):
        raise GuardError("El argv del focal nativo debe ser la cadena exacta admitida.")
    for index, (given, wanted) in enumerate(zip(command, expected, strict=True)):
        if index not in path_arguments:
            if given != wanted:
                raise GuardError("El argv del focal nativo contiene argumentos no admitidos.")
            continue
        path = Path(given)
        if index == 0 and "/" not in given:
            raise GuardError("El argv nativo exige una ruta explícita al ejecutable.")
        if not path.is_absolute():
            path = root / path
        # Python finds pyvenv.cfg from its invoked entry point. Resolving to the
        # same host binary alone must not allow bypassing the repository venv.
        if not admitted and index == 0 and path != Path(wanted):
            raise GuardError("El argv nativo exige el Python de .venv del repositorio.")
        try:
            same = path.resolve(strict=True) == Path(wanted).resolve(strict=True)
        except (OSError, RuntimeError) as error:
            raise GuardError("No se pudo verificar una ruta del argv nativo.") from error
        if not same:
            raise GuardError("Una ruta del argv nativo no corresponde al repositorio.")


def native_media_capabilities(root: Path | None, *, host=False):
    capabilities = {"enabled": True, "mach_global_names": ["com.apple.lsd.mapdb"],
        "xpc_service_names": ["com.apple.coremedia.videoencoder"],
        "file_issue_extension": {"class": "com.apple.app-sandbox.read",
            "path": str(root / NATIVE_MEDIA_CACHE) if root is not None else None,
            "access": "read_only"},
        "argv_scope": {"parent": "repo_venv_python_B_guard_admitted_exec_swift",
            "admitted": "system_bash_repo_desktop_guard_child", "filter": NATIVE_MEDIA_SELECTION,
            "extra_arguments": False, "external_inputs": False, "exports": False},
        "external_os_xpc": {"custody_scope": "outside_owned_process_group",
            "cache_writes_outside_quota": "unconfirmed",
            "all_service_filesystem_effects_confined": False,
            "cleanup_scope": "owned_process_group_and_private_quota_only"}}
    if host:
        return {"enabled": True, "execution_mode": "host_runtime_without_seatbelt",
            "scope": "fixed_native_media_test_harness_only",
            "sandbox_enforced": False, "filesystem_confinement": "not_confined",
            "network_confinement": "not_confined", "xpc_confinement": "not_confined",
            "apfs_quota_scope": "private_test_volume_only",
            "argv_scope": capabilities["argv_scope"],
            "external_os_xpc": capabilities["external_os_xpc"]}
    return capabilities


def native_media_admitted(admission, root: Path):
    host = admission.get("native_media_host_runtime", False)
    if "native_media_host_runtime" in admission and host is not True:
        raise GuardError("La admisión de runtime host no tiene el opt-in explícito.")
    if "native_media_frameworks" not in admission:
        if host:
            raise GuardError("El runtime host exige la admisión de frameworks nativos.")
        return False
    if (admission.get("profile") != "local" or admission.get("kind") != "swift"
            or admission.get("full") is not False
            or admission.get("selection") != NATIVE_MEDIA_SELECTION
            or admission["native_media_frameworks"] != native_media_capabilities(root, host=host)):
        raise GuardError("La admisión de frameworks nativos no corresponde al focal autorizado.")
    return True


def sandbox_policy(source: Path, control: Path, mount: Path, *, extra_reads=(),
                   native_media_frameworks=False):
    reads = [source, control, mount, Path("/System"), Path("/usr"), Path("/bin"),
             Path("/sbin"), Path("/opt/homebrew"), Path("/Library/Frameworks/Python.framework"),
             Path("/Library/Developer"), Path("/Applications/Xcode.app"),
             Path("/private/var/db/dyld"), Path("/private/etc"), Path("/dev")]
    # These root-owned Apple frameworks are canonical targets of /System
    # symlinks or dependencies needed by Xcode's tool lookup. Admit their code
    # bundles, not the surrounding /Library/Apple tree or its other contents.
    apple_frameworks = Path("/Library/Apple/System/Library/PrivateFrameworks")
    reads.extend(apple_frameworks / name for name in (
        "DeviceInterface.framework", "DeviceLink.framework", "Mercury.framework",
        "MobileDevice.framework"))
    # On macOS /usr/share/zoneinfo points outside /usr. Admit only the
    # versioned public database, never its parent or an arbitrary symlink.
    zones = Path("/usr/share/zoneinfo").resolve()
    if zones.parent.parent == Path("/private/var/db/timezone/tz") and zones.name == "zoneinfo":
        reads.append(zones)
    reads.extend(extra_reads)
    # Descriptor-based custody walks from '/' without following symlinks.
    # Opening each ancestor needs read-data for that directory itself. Literal
    # grants permit the walk, never a recursive read of its other descendants.
    # xcrun reads the root-owned public receipt of an already accepted Xcode
    # licence. Grant that file alone, never the user's or system preferences tree.
    public_xcode_license = Path("/Library/Preferences/com.apple.dt.Xcode.plist")
    literal_paths = {str(public_xcode_license)}
    literal_paths.update(str(parent) for path in [*reads, public_xcode_license]
                         for parent in path.parents)
    literals = " ".join(f"(literal {json.dumps(path)})" for path in sorted(literal_paths))
    filters = " ".join(f"(subpath {json.dumps(str(path))})" for path in reads)
    quote = json.dumps(str(mount))
    rules = [
        "(version 1)", "(deny default)",
        "(allow process-exec process-fork sysctl-read file-read-metadata)",
        "(allow signal (target same-sandbox))",
        f'(allow file-read* {literals} {filters})',
        f"(allow file-read* file-write* (subpath {quote}))",
        f"(deny file-write-mode file-write-owner file-write-unlink (literal {quote}))",
        '(allow file-write-data (literal "/dev/null"))',
        f'(allow network-bind (local ip "localhost:*") (local unix-socket (subpath {quote})))',
        f'(allow network-inbound (local ip "localhost:*") (local unix-socket (subpath {quote})))',
        f'(allow network-outbound (remote ip "localhost:*") '
        f'(remote unix-socket (subpath {quote})))',
    ]
    if native_media_frameworks:
        cache = json.dumps(str(mount / NATIVE_MEDIA_CACHE))
        rules.extend([
            '(allow mach-lookup (global-name "com.apple.lsd.mapdb") '
            '(xpc-service-name "com.apple.coremedia.videoencoder"))',
            '(allow file-issue-extension (require-all '
            '(extension-class "com.apple.app-sandbox.read") '
            f'(subpath {cache})))',
        ])
    return "\n".join(rules) + "\n"


def local_test_command(command, source, control, run_root, *, extra_reads=(),
                       native_media_frameworks=False, native_media_host_runtime=False):
    if native_media_host_runtime:
        # Explicit host execution for the fixed harness; this does not confine
        # the host filesystem, network, XPC services or their cache writes.
        if not native_media_frameworks or extra_reads:
            raise GuardError("El runtime host exige el opt-in de frameworks nativos.")
        return list(command)
    policy = control / "quota.sb"
    policy.write_text(sandbox_policy(source, control, run_root, extra_reads=extra_reads,
                                    native_media_frameworks=native_media_frameworks))
    policy.chmod(0o600)
    return ["/usr/bin/sandbox-exec", "-f", str(policy), *command]


def child_environment(root: Path, control: Path, admission, original, source: Path,
                      *, qualification_data=None):
    environment = {key: original[key] for key in ("PATH", "LANG", "LC_ALL", "SDKROOT",
        "DEVELOPER_DIR", "GITHUB_ACTIONS", "GITHUB_SHA", "GITHUB_WORKSPACE", "RUNNER_OS")
                   if key in original}
    environment.update({"HOME": str(root / "home"), "TMPDIR": str(root / "tmp") + "/",
        "UV_CACHE_DIR": str(root / "uv"), "XDG_CACHE_HOME": str(root / "xdg"),
        "UV_PYTHON_DOWNLOADS": "never", "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1", "PYTHONPATH": str(source / "src"),
        "PYTEST_ADDOPTS": "-p no:cacheprovider --basetemp=" + str(root / "p"),
        "JARVIS_TEST_GUARD_PROFILE": admission["profile"],
        "JARVIS_TEST_GUARD_SELECTION": admission["selection"],
        "JARVIS_TEST_GUARD_RUN_ROOT": str(root),
        "JARVIS_TEST_GUARD_ADMISSION": str(control / "admission.json"),
        "JARVIS_TEST_GUARD_NONCE": admission["nonce"],
        "JARVIS_TEST_GUARD_CLEANUP_UNCERTAIN": str(root / "cleanup-uncertain.json"),
        "JARVIS_DESKTOP_PYTHON": str(source / ".venv/bin/python"),
        "JARVIS_DESKTOP_SOURCE": str(source / "src"),
        "JARVIS_RPC_CLIENT_KEY_FILE": str(root / "synthetic-client.key"),
        "CLANG_MODULE_CACHE_PATH": str(root / "clang-cache")})
    if native_media_admitted(admission, root):
        environment[NATIVE_MEDIA_ENV] = "1"
        if admission.get("native_media_host_runtime") is True:
            environment.update(NATIVE_MEDIA_HOST_ENVIRONMENT)
    # Values are explicit code/dependency locations, never account state.
    for key in ("JARVIS_DESKTOP_DEPENDENCIES", "JARVIS_RPC_BOOTSTRAP_PUBLIC_KEY"):
        if key in original:
            environment[key] = original[key]
    # Opt-in build product, not an arbitrary environment or account-state pass-through.
    if original.get("JARVIS_BUILD_QA_LAUNCHER") == "1":
        environment["JARVIS_BUILD_QA_LAUNCHER"] = "1"
    if qualification_data is not None:
        environment["JARVIS_MINILM_TEST_ASSETS"] = qualification_data["path"]
        environment["JARVIS_MINILM_REQUIRE_REAL"] = "1"
    return environment


def qualify_minilm_assets(path):
    """Admit only the selected public model, never an arbitrary read directory."""
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts or path.resolve(strict=True) != path:
        raise GuardError("El modelo de pruebas exige una ruta física absoluta.")
    from jarvis_core.model_artifacts import ArtifactError, inspect_model

    try:
        value = inspect_model(path, deadline=time.monotonic() + 15)
    except ArtifactError as error:
        raise GuardError("Los artefactos públicos de MiniLM no coinciden con sus pins.") from error
    if (value.get("ready") is not True or value.get("dimension") != 384
            or type(value.get("bytes")) is not int or not 0 < value["bytes"] <= 256_000_000):
        raise GuardError("El modelo de pruebas no cumple el contrato aprobado.")
    return {"kind": "approved_public_minilm_cpu", "path": str(path),
            "model_fingerprint": value["model_fingerprint"], "bytes": value["bytes"],
            "revision": value["revision"]}


def resolve_local_git(environment):
    """Resolve the installed developer binary; the /usr/bin shim needs services.

    This runs before Seatbelt and never accepts a licence, changes settings or
    broadens child permissions. A non-system developer installation fails shut.
    """
    result = subprocess.run(["/usr/bin/xcrun", "--find", "git"], capture_output=True,
                            timeout=10, check=False)
    if result.returncode:
        raise GuardError("No se pudo resolver el Git instalado para el focal aislado.")
    executable = Path(os.fsdecode(result.stdout).strip()).resolve(strict=True)
    allowed = (Path("/Applications/Xcode.app"), Path("/Library/Developer"))
    if (not any(executable.is_relative_to(base) for base in allowed)
            or not executable.is_file() or not os.access(executable, os.X_OK)):
        raise GuardError("El Git instalado queda fuera de las rutas de desarrollo admitidas.")
    environment["JARVIS_TEST_GUARD_GIT"] = str(executable)
    environment["PATH"] = str(executable.parent) + ":" + environment.get("PATH", os.defpath)


def resolve_local_swift(environment):
    # The /usr/bin shim queries host licence/preferences services denied by the
    # quota sandbox. Use the already installed toolchain; never accept licences
    # or change global developer settings as part of a test.
    # Resolve with only the child's bounded scratch locations and locale. A
    # caller-supplied developer directory must not become a child capability.
    resolution_environment = {key: environment[key] for key in (
        "PATH", "LANG", "LC_ALL", "HOME", "TMPDIR") if key in environment}
    result = subprocess.run(["/usr/bin/xcrun", "--find", "swift"], capture_output=True,
                            timeout=10, check=False, env=resolution_environment)
    if result.returncode:
        raise GuardError("No se pudo resolver Swift para el focal aislado.")
    executable = Path(os.fsdecode(result.stdout).strip()).resolve(strict=True)
    allowed = (Path("/Applications/Xcode.app"), Path("/Library/Developer"))
    if (not any(executable.is_relative_to(base) for base in allowed)
            or not executable.is_file() or not os.access(executable, os.X_OK)):
        raise GuardError("Swift queda fuera de las rutas de desarrollo admitidas.")
    # --toolchain expects the root containing usr/bin, not usr itself. This
    # covers both an Xcode .xctoolchain and CommandLineTools' root/usr layout.
    # Apple's swift entry point may resolve to swift-frontend in that same bin.
    toolchain = executable.parent.parent.parent
    if (executable.parent != toolchain / "usr/bin" or not toolchain.is_dir()
            or (toolchain / "usr/bin/swift").resolve(strict=True) != executable):
        raise GuardError("Swift no tiene una raíz de toolchain admitida.")
    developer = None
    for candidate in (Path("/Applications/Xcode.app/Contents/Developer"),
                      Path("/Library/Developer/CommandLineTools")):
        if executable.is_relative_to(candidate):
            if candidate.resolve(strict=True) != candidate or not candidate.is_dir():
                raise GuardError("El directorio de desarrollo no es una ruta física admitida.")
            developer = candidate
            resolution_environment["DEVELOPER_DIR"] = str(candidate)
            break
    result = subprocess.run(["/usr/bin/xcrun", "--sdk", "macosx", "--show-sdk-path"],
                            capture_output=True, timeout=10, check=False,
                            env=resolution_environment)
    if result.returncode:
        raise GuardError("No se pudo resolver el SDK de macOS instalado.")
    sdk = Path(os.fsdecode(result.stdout).strip()).resolve(strict=True)
    if not any(sdk.is_relative_to(base) for base in allowed) or not sdk.is_dir():
        raise GuardError("El SDK queda fuera de las rutas de desarrollo admitidas.")
    # SDKROOT does not provide the XCTest framework/library search paths.
    # SwiftPM's explicit platform override avoids another xcrun inside Seatbelt.
    result = subprocess.run(["/usr/bin/xcrun", "--sdk", "macosx", "--show-sdk-platform-path"],
                            capture_output=True, timeout=10, check=False,
                            env=resolution_environment)
    if result.returncode:
        raise GuardError("No se pudo resolver la plataforma de macOS instalada.")
    platform = Path(os.fsdecode(result.stdout).strip()).resolve(strict=True)
    if not any(platform.is_relative_to(base) for base in allowed) or not platform.is_dir():
        raise GuardError("La plataforma queda fuera de las rutas de desarrollo admitidas.")
    environment["SDKROOT"] = str(sdk)
    environment["SWIFTPM_PLATFORM_PATH_macosx"] = str(platform)
    environment["JARVIS_TEST_GUARD_TOOLCHAIN"] = str(toolchain)
    environment.pop("DEVELOPER_DIR", None)
    if developer is not None:
        environment["DEVELOPER_DIR"] = str(developer)
    environment["PATH"] = str(executable.parent) + ":" + environment.get("PATH", os.defpath)


def group_alive(pid):
    try:
        os.killpg(pid, 0)
        return True
    except ProcessLookupError:
        return False


def volume_used(descriptor):
    value = os.fstatvfs(descriptor)
    return (value.f_blocks - value.f_bfree) * value.f_frsize


def cleanup_owned_tree(root: Path, expected_identity, *, resources_closed):
    """Retire a closed synthetic corpus by pinned directory descriptors only.

    Permission fixtures may leave directories at mode 000. Restore only a
    pinned, owned directory after closure; use O_PATH where supported or a
    nofollow parent-relative chmod with identity checks before and after it.
    Files (including hardlinks) are only unlinked, never opened or chmod'ed.
    """
    if not resources_closed:
        raise GuardError("No se modifica un corpus con recursos pendientes.")
    parent = os.open(root.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    count = 0

    def open_directory(name, directory, identity):
        flags = os.O_DIRECTORY | os.O_NOFOLLOW
        try:
            descriptor = os.open(name, os.O_RDONLY | flags, dir_fd=directory)
        except PermissionError:
            metadata = getattr(os, "O_PATH", 0)
            if metadata:
                descriptor = os.open(name, metadata | flags, dir_fd=directory)
            else:
                before = os.stat(name, dir_fd=directory, follow_symlinks=False)
                if (not stat.S_ISDIR(before.st_mode) or before.st_uid != os.getuid()
                        or (before.st_dev, before.st_ino) != identity):
                    raise GuardError("El directorio protegido cambió antes de retirarlo.") from None
                os.chmod(name, 0o700, dir_fd=directory, follow_symlinks=False)
                after = os.stat(name, dir_fd=directory, follow_symlinks=False)
                if (not stat.S_ISDIR(after.st_mode) or after.st_uid != os.getuid()
                        or (after.st_dev, after.st_ino) != identity):
                    raise GuardError("El directorio cambió durante su retirada.") from None
                descriptor = os.open(name, os.O_RDONLY | flags, dir_fd=directory)
        info = os.fstat(descriptor)
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or (info.st_dev, info.st_ino) != identity):
            os.close(descriptor)
            raise GuardError("Un directorio cambió antes de su retirada.")
        try:
            if info.st_mode & 0o700 != 0o700:
                try:
                    os.fchmod(descriptor, 0o700)
                except OSError as error:
                    # Linux O_PATH cannot fchmod directly. Its process-owned FD
                    # namespace still refers to this exact pinned directory.
                    if not getattr(os, "O_PATH", 0) or error.errno != 9:
                        raise
                    os.chmod(f"/proc/self/fd/{descriptor}", 0o700)
            readable = os.open(".", os.O_RDONLY | flags, dir_fd=descriptor)
            pinned = os.fstat(readable)
            if (pinned.st_dev, pinned.st_ino) != identity:
                os.close(readable)
                raise GuardError("El directorio dejó de corresponder al descriptor fijado.")
            return readable
        finally:
            os.close(descriptor)

    def retire(name, directory, identity):
        nonlocal count
        descriptor = open_directory(name, directory, identity)
        try:
            with os.scandir(descriptor) as children:
                for child in children:
                    count += 1
                    if count > 100_000:
                        raise GuardError("El corpus excede el límite de retirada.")
                    info = os.stat(child.name, dir_fd=descriptor, follow_symlinks=False)
                    if info.st_uid != os.getuid() or info.st_dev != expected_identity[0]:
                        raise GuardError("La retirada encontró un recurso ajeno o montado.")
                    identity_child = info.st_dev, info.st_ino
                    if stat.S_ISDIR(info.st_mode):
                        retire(child.name, descriptor, identity_child)
                    else:
                        current = os.stat(child.name, dir_fd=descriptor, follow_symlinks=False)
                        if (current.st_dev, current.st_ino) != identity_child:
                            raise GuardError("Una entrada cambió durante la retirada.")
                        os.unlink(child.name, dir_fd=descriptor)
            current = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if (current.st_dev, current.st_ino) != identity:
                raise GuardError("El directorio fue reemplazado antes de retirarlo.")
            os.rmdir(name, dir_fd=directory)
        finally:
            os.close(descriptor)

    try:
        retire(root.name, parent, expected_identity)
    finally:
        os.close(parent)


_XCTEST_CASE = rb"([A-Za-z0-9_.]{1,180} test[A-Za-z0-9_]{1,180})"
_XCTEST_FAILURE = re.compile(rb"Test Case '-\[" + _XCTEST_CASE + rb"\]' failed")
_XCTEST_SITE = re.compile(
    rb"/([A-Za-z0-9_]{1,96}\.swift:[0-9]{1,7}): error: -\[" + _XCTEST_CASE + rb"\]"
)


def supervise(command, *, environment, cwd: Path, budget_root: Path, budget_bytes: int,
              deadline: float, data_root: Path, free_floor=10 * GIB,
              max_data_drop=GIB, clock=time.monotonic, poll_seconds=0.2, on_dispatch=None,
              measurement_mode="apfs_volume_delta", collect_xctest_failures=False):
    initial_free = available_bytes(data_root)
    if initial_free < free_floor:
        raise GuardError("No se inició la prueba: quedan menos de 10 GiB libres.")
    root_identity = private_directory(budget_root)
    if measurement_mode not in {"apfs_volume_used", "apfs_volume_delta", "ci_available_delta"}:
        raise GuardError("Modo de medición no admitido.")
    budget_descriptor = os.open(budget_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    initial_volume_used = volume_used(budget_descriptor)
    initial_used = initial_volume_used if measurement_mode == "apfs_volume_used" else 0
    tail, peak, reason = bytearray(), initial_used, None
    failed_tests = {}
    failure_sites = {}
    try:
        process = subprocess.Popen(command, cwd=cwd, env=environment, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    except BaseException:
        os.close(budget_descriptor)
        raise
    if on_dispatch is not None:
        on_dispatch(process.pid)
    assert process.stdout is not None
    requested_signal, previous_handlers = [], {}
    for number in (signal.SIGINT, signal.SIGTERM):
        try:
            previous_handlers[number] = signal.signal(
                number, lambda received, _frame: requested_signal.append(received))
        except ValueError:  # A component caller may be outside the main thread.
            break
    os.set_blocking(process.stdout.fileno(), False)
    selector = selectors.DefaultSelector()
    selector.register(process.stdout, selectors.EVENT_READ)
    started, next_measure, termination = clock(), clock(), None
    try:
        while process.poll() is None or selector.get_map():
            for key, _ in selector.select(timeout=poll_seconds):
                data = os.read(key.fd, 65536)
                if data:
                    # CI's XCTest summary often outlives the failed cases in the
                    # tail. Keep only identifiers and the first source location.
                    if collect_xctest_failures and len(failed_tests) < 20:
                        block = tail[-512:] + data
                        for match in _XCTEST_SITE.finditer(block):
                            if len(failure_sites) < 20:
                                failure_sites.setdefault(match[2], match[1])
                        for match in _XCTEST_FAILURE.finditer(block):
                            failed_tests[match[1]] = None
                            if len(failed_tests) == 20:
                                break
                    tail.extend(data)
                    if len(tail) > LOG_LIMIT:
                        del tail[:-LOG_LIMIT]
                else:
                    selector.unregister(key.fileobj)
            now = clock()
            if requested_signal and reason is None:
                reason = "owner_interrupt"
            if now >= next_measure and reason is None:
                next_measure = now + 0.25
                try:
                    root_now = budget_root.lstat()
                    if (root_now.st_dev, root_now.st_ino) != root_identity:
                        reason = "resource_root_changed"
                    remaining = available_bytes(data_root)
                    if measurement_mode == "ci_available_delta":
                        used = max(0, initial_free - remaining)
                    else:
                        used = volume_used(budget_descriptor)
                        if measurement_mode == "apfs_volume_delta":
                            used = max(0, used - initial_volume_used)
                    peak = max(peak, used)
                    if used > budget_bytes:
                        reason = "temporary_budget_exceeded"
                    elif remaining < free_floor or initial_free - remaining > max_data_drop:
                        reason = "global_storage_guard"
                    elif now - started > deadline:
                        reason = "deadline"
                except (OSError, GuardError):
                    reason = "resource_measurement_unconfirmed"
            if reason is not None and termination is None:
                termination = now
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGTERM)
            if termination is not None and now - termination > 5:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
                if now - termination > 8:
                    break
        code = process.wait(timeout=2)
        confirmed = not group_alive(process.pid)
    except BaseException:
        # Preserve the volume on interruption; a group is not universal custody.
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(timeout=2)
        raise
    finally:
        os.close(budget_descriptor)
        for number, handler in previous_handlers.items():
            signal.signal(number, handler)
        selector.close()
        process.stdout.close()
    if failed_tests:
        summary = b"".join(b"XCTest failed: " + case
                           + (b" " + failure_sites[case] if case in failure_sites else b"")
                           + b"\n" for case in failed_tests)
        tail = summary + tail[-(LOG_LIMIT - len(summary)):]
    return {"exit_code": code, "stop_reason": reason,
            "elapsed_seconds": round(clock() - started, 3), "peak_temporary_bytes": peak,
            "measurement_mode": measurement_mode,
            "process_group_exited": confirmed, "custody_scope": "owned_process_group_only",
            "interrupted": reason is not None}, bytes(tail)


def validate_export_destination(destination: Path):
    if (not destination.is_absolute() or destination.parent != Path("/private/tmp")
            or destination.exists() or destination.is_symlink()):
        raise GuardError("La exportación exige un directorio nuevo directamente en /private/tmp.")


def export_artifact(source: Path, destination: Path):
    return _copy_export(source, destination, maximum_bytes=256 * MIB, maximum_entries=10_000)


def export_bundled_artifact(source: Path, destination: Path, *, source_commit: str):
    """Separate remote product contract; legacy/local export limits stay fixed."""
    import plistlib

    from jarvis_core.bundled_runtime import BundledRuntimeError, verify_runtime_tree

    def check(app):
        info_path = app / "Contents/Info.plist"
        if (not app.is_absolute() or app.resolve(strict=True) != app
                or info_path.resolve(strict=True) != info_path):
            raise GuardError("El bundle exportado exige rutas físicas sin enlaces.")
        descriptor = os.open(info_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(descriptor)
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or not 0 < info.st_size <= 65536):
                raise GuardError("El bundle exportado no tiene metadatos acotados.")
            value = plistlib.loads(os.read(descriptor, 65537))
        finally:
            os.close(descriptor)
        if (value.get("JarvisDistributionChannel") != "self-contained"
                or value.get("CFBundleExecutable") != "Jarvis"):
            raise GuardError("Sólo se exporta el runtime productivo fijado de Jarvis.")
        try:
            verify_runtime_tree(app / "Contents/Resources/JarvisRuntime",
                                expected_manifest_sha256=value.get("JarvisRuntimeManifestSHA256"),
                                expected_source_commit=source_commit)
        except BundledRuntimeError as error:
            raise GuardError("El runtime exportado no coincide con el SHA cualificado.") from error

    check(source)
    result = _copy_export(source, destination, maximum_bytes=2304 * MIB,
                          maximum_entries=65_536)
    check(Path(result))
    return result


def _copy_export(source: Path, destination: Path, *, maximum_bytes, maximum_entries):
    validate_export_destination(destination)
    total, entries = 0, []
    pending = [source]
    while pending:
        path = pending.pop()
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) and not stat.S_ISREG(info.st_mode):
            raise GuardError("El artefacto contiene una entrada especial.")
        total += info.st_size if stat.S_ISREG(info.st_mode) else 0
        if total > maximum_bytes or len(entries) > maximum_entries:
            raise GuardError("El artefacto supera su límite de exportación.")
        entries.append(path)
        if stat.S_ISDIR(info.st_mode):
            with os.scandir(path) as children:
                for child in children:
                    if len(entries) + len(pending) >= maximum_entries:
                        raise GuardError("El artefacto supera su límite de entradas.")
                    pending.append(Path(child.path))
    destination.mkdir(mode=0o700)
    for path in entries:
        target = destination / source.name / path.relative_to(source)
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            target.mkdir(mode=0o700, parents=True, exist_ok=True)
        else:
            # No source symlink is followed, including a replacement during copy.
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(descriptor, "rb") as incoming, target.open("xb") as outgoing:
                if os.fstat(incoming.fileno()).st_size != info.st_size:
                    raise GuardError("El artefacto cambió durante la exportación.")
                copied = 0
                while block := incoming.read(min(MIB, info.st_size - copied + 1)):
                    copied += len(block)
                    if copied > info.st_size:
                        raise GuardError("El artefacto creció durante la exportación.")
                    outgoing.write(block)
                if copied != info.st_size:
                    raise GuardError("El artefacto cambió durante la exportación.")
            target.chmod(0o700 if info.st_mode & 0o111 else 0o600)
    return str(destination / source.name)


def registry_root(repo: Path):
    prefix = Path("/private/tmp" if sys.platform == "darwin" else tempfile.gettempdir())
    path = prefix / ("jarvis-test-resource-" + str(os.getuid()) + "-" +
                     hashlib.sha256(os.fsencode(repo)).hexdigest()[:12])
    try:
        path.mkdir(mode=0o700)
    except FileExistsError:
        pass
    private_directory(path)
    return path


def prune_evidence(registry: Path, *, keep=3, max_age=7 * 86400):
    """Only our closed, unpinned compact records; ambiguous entries are retained."""
    candidates = []
    for path in registry.iterdir():
        if not path.name.startswith("jarvis-test-evidence-") or path.is_symlink():
            continue
        try:
            private_directory(path)
            if (path / "pinned").exists():
                continue
            value = read_private_json(path / "receipt.json")
            if (value.get("format") != FORMAT or value.get("cleanup_status") != "confirmed"
                    or (path / "quota.sparseimage").exists()
                    or any(p.name not in {"admission.json", "receipt.json", "quota.sb", "tail.log",
                                         "preparation.json"}
                           for p in path.iterdir())):
                continue
            if type(value.get("created_ns")) is int:
                candidates.append((value["created_ns"], path))
        except (OSError, ValueError, KeyError, GuardError):
            continue
    for index, (created, path) in enumerate(sorted(candidates, reverse=True)):
        if index >= keep or (time.time_ns() - created) / 1e9 > max_age:
            # Contains only the four bounded metadata files checked above.
            for child in path.iterdir():
                if not stat.S_ISREG(child.lstat().st_mode):
                    break
            else:
                shutil.rmtree(path)


def reject_orphaned_evidence(registry: Path):
    """A killed supervisor cannot silently allocate another quota on restart."""
    for path in registry.iterdir():
        if not path.name.startswith("jarvis-test-evidence-"):
            continue
        try:
            private_directory(path)
            receipt = read_private_json(path / "receipt.json")
        except (OSError, ValueError, GuardError) as error:
            raise GuardError("Cierre sin confirmar; revisa inspect-pending.") from error
        if receipt.get("cleanup_status") != "confirmed" or (path / "quota.sparseimage").exists():
            raise GuardError("Una cuota anterior conserva recursos; no se inicia otra ejecución.")


def finalize_evidence(*, control, pending_path, pending_identity, options, before, after,
                      volume, run_root, run_identity, closed, result, tail,
                      qualification_data=None, inputs_unchanged=True):
    """Cleanup failure is evidence, never a replacement for the child's output."""
    bounded_tail = tail[-LOG_LIMIT:]
    descriptor = os.open(control / "tail.log",
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as output:
        output.write(bounded_tail)
    cleanup_error = None
    if closed:
        try:
            if volume is not None:
                closed = detach_volume(volume)
                if closed:
                    volume.image.unlink()
                else:
                    cleanup_error = "volume_detach_unconfirmed"
            elif run_root is not None:
                cleanup_owned_tree(run_root, run_identity, resources_closed=True)
            if closed:
                current = pending_path.lstat()
                if (current.st_dev, current.st_ino) != (
                        pending_identity.st_dev, pending_identity.st_ino):
                    raise GuardError("El registro de custodia cambió; no se retiró.")
                pending_path.unlink()
        except (OSError, GuardError, subprocess.SubprocessError) as error:
            closed = False
            cleanup_error = type(error).__name__ + ":" + str(getattr(error, "errno", "unknown"))
    receipt = {"format": FORMAT, "profile": options.profile, "kind": options.kind,
        "selection": options.selection, "full": options.full, "source_before": before,
        "source_after": after, "source_unchanged": before == after,
        "budget_bytes": options.budget_mib * MIB, "deadline_seconds": options.deadline,
        "quota_mode": "apfs_capacity" if volume is not None else
            "ci_watchdog_only" if options.profile == "ci" else "not_prepared",
        "quota_capacity_bytes": volume.total_bytes if volume is not None else None,
        "measurement_mode": result.get("measurement_mode", "not_dispatched"),
        "cleanup_status": "confirmed" if closed else "uncertain", "cleanup_error": cleanup_error,
        "log_sha256": hashlib.sha256(bounded_tail).hexdigest(),
        "full_qualification": "pending_remote_ci" if options.profile == "local" else
            "ci_job_result_requires_workflow_completion", "result": result,
        "created_ns": time.time_ns()}
    if getattr(options, "native_media_frameworks", False):
        host = getattr(options, "native_media_host_runtime", False)
        receipt["native_media_frameworks"] = native_media_capabilities(run_root, host=host)
        if host:
            receipt["native_media_host_runtime"] = True
    if qualification_data is not None:
        receipt["qualification_data"] = qualification_data
        receipt["inputs_unchanged"] = inputs_unchanged
    try:
        write_json(control / "receipt.json", receipt)
    except OSError:
        # A storage/write failure cannot manufacture a receipt. The durable
        # intent or orphan admission blocks another run. CI still gets the tail.
        print("[jarvis-test-guard] No se escribió el recibo; custodia sin confirmar.",
              file=sys.stderr)
        if options.profile == "ci":
            print(bounded_tail.decode("utf-8", errors="replace"), file=sys.stderr, end="")
        raise
    print(json.dumps({"receipt": str(control / "receipt.json"),
        "cleanup_status": receipt["cleanup_status"], "result": result,
        "source_unchanged": receipt["source_unchanged"],
        "full_qualification": receipt["full_qualification"]}))
    if options.profile == "ci":
        print(bounded_tail.decode("utf-8", errors="replace"), end="")
    return closed


def run(options):
    root = options.repo_root.resolve(strict=True)
    before = fingerprint(root)
    validate_options(options, os.environ, before, root)
    asset_path = getattr(options, "minilm_test_assets", None)
    qualification_data = qualify_minilm_assets(asset_path) if asset_path is not None else None
    data_root = Path("/System/Volumes/Data" if sys.platform == "darwin" else "/")
    free_floor = (10 if options.profile == "local" else 2) * GIB
    if available_bytes(data_root) < free_floor:
        raise GuardError("No se preparó la cuota: quedan menos de 10 GiB libres.")
    registry = registry_root(root)
    lock_fd = os.open(registry / "lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as error:
        os.close(lock_fd)
        raise GuardError("Otra comprobación conserva el presupuesto del repositorio.") from error
    try:
        if (registry / "cleanup-uncertain.json").exists():
            raise GuardError("Hay una limpieza de pruebas pendiente; no se inicia otra ejecución.")
        reject_orphaned_evidence(registry)
        prune_evidence(registry)
        control = Path(tempfile.mkdtemp(prefix="jarvis-test-evidence-", dir=str(registry)))
        control.chmod(0o700)
        pending_path = registry / "cleanup-uncertain.json"
        write_json(pending_path, {"format": FORMAT, "evidence": str(control),
                   "guard_pid": os.getpid(), "reason": "job_not_yet_confirmed_closed"})
        pending_identity = pending_path.lstat()
        volume = None
        closed = False
        dispatched = []
        run_root, run_identity = None, None
        result = {"exit_code": None, "stop_reason": "preparation_failed"}
        tail = b""
        try:
            if options.profile == "local":
                volume = create_volume(control, options.budget_mib, options.kind)
                run_root = volume.root
            else:
                # A short physical root preserves Unix-socket path budgets.
                temporary = "/private/tmp" if sys.platform == "darwin" else "/tmp"
                run_root = Path(tempfile.mkdtemp(prefix="jq-", dir=temporary))
                run_root.chmod(0o700)
            run_identity = private_directory(run_root)
            for name in ("home", "tmp", "uv", "xdg", "work"):
                (run_root / name).mkdir(mode=0o700)
            admission = {"format": FORMAT, "profile": options.profile, "kind": options.kind,
                "selection": options.selection, "full": options.full,
                "nonce": os.urandom(24).hex(), "source_fingerprint": before["fingerprint"],
                "run_root": str(run_root), "guard_pid": os.getpid()}
            native_media = getattr(options, "native_media_frameworks", False)
            native_host = getattr(options, "native_media_host_runtime", False)
            if native_media:
                admission["native_media_frameworks"] = native_media_capabilities(
                    run_root, host=native_host)
                if native_host:
                    admission["native_media_host_runtime"] = True
            write_json(control / "admission.json", admission)
            command = [part.replace("@RUN_ROOT@", str(run_root)) for part in options.command]
            environment = child_environment(run_root, control, admission, os.environ, root,
                                            qualification_data=qualification_data)
            if options.profile == "local":
                resolve_local_git(environment)
                if options.kind in {"swift", "build"}:
                    resolve_local_swift(environment)
                extra_reads = () if qualification_data is None else (Path(asset_path),)
                command = local_test_command(command, root, control, run_root,
                    extra_reads=extra_reads, native_media_frameworks=native_media,
                    native_media_host_runtime=native_host)
            result, tail = supervise(command, environment=environment, cwd=root,
                budget_root=run_root, budget_bytes=options.budget_mib * MIB,
                deadline=options.deadline, data_root=data_root, free_floor=free_floor,
                max_data_drop=GIB if options.profile == "local" else options.budget_mib * MIB,
                collect_xctest_failures=options.profile == "ci" and options.kind == "swift",
                on_dispatch=dispatched.append, measurement_mode=("apfs_volume_used"
                    if options.profile == "local" else "ci_available_delta"))
            marker = run_root / "cleanup-uncertain.json"
            closed = result["process_group_exited"] and not marker.exists()
            if closed and result["exit_code"] == 0 and options.export_relative:
                relative = Path(options.export_relative)
                if relative.is_absolute() or ".." in relative.parts:
                    raise GuardError("La exportación no admite rutas relativas ascendentes.")
                if getattr(options, "self_contained_export", False):
                    result["exported_artifact"] = export_bundled_artifact(
                        run_root / relative, options.export_destination,
                        source_commit=before["head"])
                else:
                    result["exported_artifact"] = export_artifact(
                        run_root / relative, options.export_destination)
        except BaseException as error:
            if not dispatched and (not isinstance(error, PreparationError) or not error.pending):
                closed = True
            if result.get("exit_code") == 0:
                result["exit_code"] = 1
                result["stop_reason"] = "artifact_export_failed"
            raise
        finally:
            try:
                after = fingerprint(root)
            except (GuardError, OSError, subprocess.SubprocessError):
                after = {"fingerprint_error": "source_identity_unconfirmed"}
            source_same = before == after
            inputs_unchanged = True
            if qualification_data is not None:
                try:
                    inputs_unchanged = qualify_minilm_assets(asset_path) == qualification_data
                except (OSError, GuardError):
                    inputs_unchanged = False
            closed = finalize_evidence(control=control, pending_path=pending_path,
                pending_identity=pending_identity, options=options, before=before, after=after,
                volume=volume, run_root=run_root, run_identity=run_identity, closed=closed,
                result=result, tail=tail, qualification_data=qualification_data,
                inputs_unchanged=inputs_unchanged)
        passed = closed and source_same and inputs_unchanged and result["exit_code"] == 0
        return 0 if passed and not result.get("interrupted", False) else 1
    finally:
        os.close(lock_fd)


def read_private_json(path: Path):
    if path.name not in {"admission.json", "receipt.json", "cleanup-uncertain.json"}:
        raise GuardError("Sólo se admiten los metadatos propios del supervisor.")
    private_directory(path.parent)
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(descriptor)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_mode & 0o777 != 0o600
                or info.st_size > RECEIPT_LIMIT):
            raise GuardError("El recibo no es un archivo privado acotado.")
        raw = os.read(descriptor, RECEIPT_LIMIT + 1)
        after = os.fstat(descriptor)
        named = path.lstat()
        fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
        if (any(getattr(info, key) != getattr(after, key) for key in fields)
                or (named.st_dev, named.st_ino) != (info.st_dev, info.st_ino)
                or len(raw) != info.st_size):
            raise GuardError("Los metadatos cambiaron durante la lectura.")
    finally:
        os.close(descriptor)
    return json.loads(raw)


def verify_receipt(path: Path, root: Path):
    value = read_private_json(path)
    if (value.get("format") != FORMAT or value.get("cleanup_status") != "confirmed"
            or not value.get("source_unchanged") or value.get("result", {}).get("exit_code") != 0
            or value.get("result", {}).get("interrupted", False)
            or value.get("source_after") != fingerprint(root)):
        raise GuardError("El recibo no acredita un focal cerrado del árbol actual.")
    if value.get("qualification_data") is not None:
        extra = value["qualification_data"]
        if (value.get("inputs_unchanged") is not True or not isinstance(extra, dict)
                or qualify_minilm_assets(extra.get("path", "")) != extra):
            raise GuardError("Los datos públicos de cualificación cambiaron.")
    log = path.parent / "tail.log"
    descriptor = os.open(log, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(descriptor)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_size > LOG_LIMIT):
            raise GuardError("El diagnóstico no es un archivo propio acotado.")
        data = os.read(descriptor, LOG_LIMIT + 1)
    finally:
        os.close(descriptor)
    if hashlib.sha256(data).hexdigest() != value.get("log_sha256"):
        raise GuardError("El diagnóstico cambió después de la comprobación.")
    return value


def verify_admission(root: Path, kind: str):
    environment = os.environ
    value = read_private_json(Path(environment.get("JARVIS_TEST_GUARD_ADMISSION", "")))
    expected = {"profile": "JARVIS_TEST_GUARD_PROFILE", "selection": "JARVIS_TEST_GUARD_SELECTION",
                "nonce": "JARVIS_TEST_GUARD_NONCE", "run_root": "JARVIS_TEST_GUARD_RUN_ROOT"}
    if (value.get("format") != FORMAT or value.get("kind") != kind
            or any(value.get(key) != environment.get(env) for key, env in expected.items())
            or value.get("source_fingerprint") != fingerprint(root)["fingerprint"]
            or type(value.get("guard_pid")) is not int or value["guard_pid"] <= 1
            or value["guard_pid"] != os.getppid()):
        raise GuardError("La admisión del comando no corresponde al supervisor actual.")
    private_directory(Path(value["run_root"]))
    native_media = native_media_admitted(value, Path(value["run_root"]))
    if environment.get(NATIVE_MEDIA_ENV) != ("1" if native_media else None):
        raise GuardError("El entorno de frameworks nativos no corresponde a la admisión.")
    host = value.get("native_media_host_runtime") is True
    for name, setting in NATIVE_MEDIA_HOST_ENVIRONMENT.items():
        if environment.get(name) != (setting if host else None):
            raise GuardError("El entorno de runtime host no corresponde a la admisión.")
    if value["guard_pid"] != os.getppid():
        raise GuardError("El supervisor dejó de ser el padre del comando.")
    return value


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="operation", required=True)
    identity = commands.add_parser("fingerprint")
    identity.add_argument("--repo-root", "--root", type=Path, default=REPO)
    verify = commands.add_parser("verify-receipt")
    verify.add_argument("--receipt", type=Path, required=True)
    verify.add_argument("--repo-root", type=Path, default=REPO)
    pending = commands.add_parser("inspect-pending")
    pending.add_argument("--repo-root", type=Path, default=REPO)
    admission = commands.add_parser("verify-admission")
    admission.add_argument("--repo-root", type=Path, default=REPO)
    admission.add_argument("--kind", choices=("python", "swift", "build"), required=True)
    admitted = commands.add_parser("admitted-exec")
    admitted.add_argument("--repo-root", type=Path, default=REPO)
    admitted.add_argument("--kind", choices=("swift", "build"), required=True)
    admitted.add_argument("command", nargs=argparse.REMAINDER)
    execute = commands.add_parser("run")
    execute.add_argument("--repo-root", type=Path, default=REPO)
    execute.add_argument("--profile", choices=("local", "ci"), required=True)
    execute.add_argument("--kind", choices=("python", "swift", "build"), required=True)
    execute.add_argument("--selection", required=True)
    execute.add_argument("--budget-mib", type=int, required=True)
    execute.add_argument("--deadline", type=float, required=True)
    execute.add_argument("--full", action="store_true")
    execute.add_argument("--native-media-frameworks", action="store_true")
    execute.add_argument("--native-media-host-runtime", action="store_true")
    execute.add_argument("--export-relative")
    execute.add_argument("--export-destination", type=Path)
    execute.add_argument("--self-contained-export", action="store_true")
    execute.add_argument("--minilm-test-assets", type=Path)
    execute.add_argument("command", nargs=argparse.REMAINDER)
    return result


def main():
    options = parser().parse_args()
    try:
        if options.operation == "fingerprint":
            print(json.dumps(fingerprint(options.repo_root)))
            return 0
        if options.operation == "verify-receipt":
            value = verify_receipt(options.receipt, options.repo_root)
            print(json.dumps({"verified": True, "profile": value["profile"],
                              "selection": value["selection"],
                              "full_qualification": value["full_qualification"]}))
            return 0
        if options.operation == "verify-admission":
            verify_admission(options.repo_root, options.kind)
            return 0
        if options.operation == "admitted-exec":
            command = options.command[1:] if options.command[:1] == ["--"] else options.command
            value = verify_admission(options.repo_root, options.kind)
            if "native_media_frameworks" in value:
                validate_native_media_command(command, options.repo_root, admitted=True)
            if not command:
                raise GuardError("Falta el comando interno admitido.")
            environment = dict(os.environ)
            environment["JARVIS_TEST_GUARD_CHILD_CHECKED"] = value["nonce"]
            os.execvpe(command[0], command, environment)
        if options.operation == "inspect-pending":
            path = registry_root(options.repo_root.resolve()) / "cleanup-uncertain.json"
            value = read_private_json(path) if path.exists() else {"pending": False}
            print(json.dumps(value))
            return 0
        if options.command[:1] == ["--"]:
            options.command = options.command[1:]
        if bool(options.export_relative) != bool(options.export_destination):
            raise GuardError("La exportación exige origen y destino explícitos.")
        return run(options)
    except (GuardError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"[jarvis-test-guard] {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
