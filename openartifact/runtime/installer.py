"""The installer of an external coding agent's CLI (ADR-116): the code of the install job, a constant of the application.

The runner runs this file's text in an install job (the agent image, the tools volume mounted read-write at ``/tools``) and nothing
else: a request cannot bring code of its own into that kind of job. The file therefore uses the standard library only and does not
import the application (the job's image has none of it), and it is also imported by the application and the runner for its constants
and for :func:`orders_problem`.

What it does for ``INSTALL_VERSION`` of ``INSTALL_CLI`` (Claude Code; OpenCode is below):

1. a **fixed version** only (``2.1.326``), never a channel (``stable``, ``latest``): two channels pointed at different versions in S0;
2. downloads the version's manifest and its detached GPG signature from :data:`DOWNLOAD_BASE`, and checks the signature with ``gpgv``
   against the public key that ships in the image, accepting **only** the pinned :data:`KEY_FINGERPRINT`;
3. downloads the binary of this machine's platform and checks its size and SHA256 against the signed manifest;
4. puts it in ``/tools/claude-code/versions/<version>/claude`` and switches the pointer ``/tools/claude-code/current`` to that
   directory with a rename (so a job never sees it missing), under a lock against a second install;
5. keeps the version that was active as ``previous`` (rollback) and deletes older ones, and writes ``status.json``.

A running job keeps the version it started with: it resolved the pointer when it began, and a switch only changes later jobs.

**OpenCode** (``INSTALL_CLI=opencode``) has no signed manifest: its releases (github.com/anomalyco/opencode) carry no signature and no
checksum file for the CLI. So the SHA256 and the size of every archive of every installable version are **constants of this file**
(:data:`OPENCODE_PINS`): only a pinned version can be installed, and an archive that differs by a single byte is refused. The archive
(``opencode-linux-<arch>.tar.gz``) holds one file, the binary (glibc, no Node), which is extracted from the stream (a member of
another name or type is refused) to ``/tools/opencode/versions/<version>/opencode``. Pointer, lock, rollback and status are the same.
"""

from __future__ import annotations

import base64
import contextlib
import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

CLI = "claude-code"
OPENCODE = "opencode"
#: The CLIs this installer can install, and the name of the file each one's binary has in ``versions/<version>/``.
BINARY_NAMES = {CLI: "claude", OPENCODE: "opencode"}
DOWNLOAD_BASE = "https://downloads.claude.ai/claude-code-releases"
#: The fingerprint of the key that signs the manifests (https://downloads.claude.ai/keys/claude-code.asc, checked when it was added).
KEY_FINGERPRINT = "31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE"
#: Where the agent image keeps the public key (``openartifact/runtime/keys/claude-code.asc`` of the repository).
KEY_PATH = Path("/usr/share/openartifact/keys/claude-code.asc")
#: Where OpenCode's release archives are (``<base>/v<version>/opencode-linux-<arch>.tar.gz``); github.com/sst/opencode redirects here.
OPENCODE_DOWNLOAD_BASE = "https://github.com/anomalyco/opencode/releases/download"
#: The installable versions of OpenCode: the SHA256 and the size of each archive, copied from the release page's own asset digests
#: (checked against a download on 2026-11-30). A new version is installable only after a commit adds its line here.
OPENCODE_PINS: dict[str, dict[str, tuple[str, int]]] = {
    "1.19.6": {
        "linux-x64": (
            "47734e08968b30cc22a0bffb6d9feeed76ad4aa743213a12122040392d09a057",
            79862500,
        ),
        "linux-arm64": (
            "5b68c1f4c5e75b4134e664cc8f36d634d64208d4fcfe5bcf3b48bab699c2dbac",
            78729407,
        ),
    },
}
#: The extracted binary of OpenCode is about 216 MB; this is the most a stream may unpack to.
MAX_OPENCODE_BINARY_BYTES = 600 * 1024 * 1024
TOOLS = Path("/tools")
#: The last line of stdout of a good run: this mark and the status as JSON.
RESULT_MARK = "OA-INSTALL-RESULT "
VERSION_PATTERN = re.compile(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}")
ORDER_NAMES = ("INSTALL_CLI", "INSTALL_VERSION", "INSTALL_ACTION")
ACTIONS = ("install", "rollback")
#: What is read from the network, at most: a manifest and the binary (about 400 MB today).
MAX_MANIFEST_BYTES = 256 * 1024
MAX_BINARY_BYTES = 1024 * 1024 * 1024
NETWORK_TIMEOUT_SECONDS = 60


class InstallError(Exception):
    """The install may not go on; the message is for the operator."""


class InstallBusyError(InstallError):
    """Another install or rollback holds the lock."""


# ── the orders ───────────────────────────────────────────────────────


def orders_problem(env: Mapping[str, str]) -> str | None:
    """Why ``env`` (the environment of an install job) is not an order this installer takes; ``None`` when it is one.

    The runner calls this before it starts the job, so a request cannot carry any other variable into an install job.
    """
    extra = sorted(set(env) - set(ORDER_NAMES))
    if extra:
        return f"An install job takes {', '.join(ORDER_NAMES)}, not {extra[0][:32]}"
    cli = env.get("INSTALL_CLI")
    if cli not in BINARY_NAMES:
        return f"Only {' and '.join(BINARY_NAMES)} can be installed"
    action = env.get("INSTALL_ACTION")
    if action not in ACTIONS:
        return "INSTALL_ACTION is install or rollback"
    version = env.get("INSTALL_VERSION")
    if action == "install" and version is None:
        return "An install needs a fixed version"
    if version is not None and VERSION_PATTERN.fullmatch(version) is None:
        return "Only a fixed version such as 2.1.326 can be installed, never a channel or a path"
    if cli == OPENCODE and version is not None and version not in OPENCODE_PINS:
        return (
            f"OpenCode {version} is not a pinned version (installable: {', '.join(OPENCODE_PINS)})"
        )
    return None


# ── pieces ───────────────────────────────────────────────────────────


def platform_key(machine: str | None = None) -> str:
    """The manifest's name for this machine (the agent image is Debian: glibc)."""
    found = (machine or platform.machine()).lower()
    if found in ("x86_64", "amd64"):
        return "linux-x64"
    if found in ("aarch64", "arm64"):
        return "linux-arm64"
    raise InstallError(f"There is no build of the CLI for {found}")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _open(url: str) -> Any:
    if not url.startswith(
        ("https://", "file://")
    ):  # file: only the tests give it; the job's base is the constant above
        raise InstallError("Only https addresses are fetched")
    return urllib.request.urlopen(url, timeout=NETWORK_TIMEOUT_SECONDS)


def _fetch(url: str, limit: int) -> bytes:
    try:
        with _open(url) as response:
            data: bytes = response.read(limit + 1)
    except (urllib.error.URLError, OSError) as error:
        raise InstallError(f"{url} cannot be fetched ({type(error).__name__})") from None
    if len(data) > limit:
        raise InstallError(f"{url} is larger than {limit} bytes")
    return data


def dearmor(text: str) -> bytes:
    """The binary form of ASCII-armored OpenPGP blocks (what ``gpgv --keyring`` reads), without a ``gpg`` of its own."""
    blocks: list[bytes] = []
    body: list[str] = []
    inside = False
    for line in (raw.strip() for raw in text.splitlines()):
        if line.startswith("-----BEGIN PGP"):
            inside, body = True, []
        elif line.startswith("-----END PGP"):
            if body:
                blocks.append(base64.b64decode("".join(body)))
            inside = False
        elif (
            inside and line and not line.startswith("=") and ":" not in line
        ):  # not the checksum line, not a header
            body.append(line)
    if not blocks:
        raise InstallError("The public key is not an armored OpenPGP block")
    return b"".join(blocks)


def verify_signature(
    manifest: bytes,
    signature: bytes,
    key_path: Path,
    fingerprint: str,
    *,
    gpgv: str = "gpgv",
) -> None:
    """Check the detached ``signature`` of ``manifest``: good, and made by the key with ``fingerprint``. :class:`InstallError` otherwise."""
    with tempfile.TemporaryDirectory(prefix="oa-gpgv-") as work:
        directory = Path(work)
        ring = directory / "ring.gpg"
        ring.write_bytes(dearmor(key_path.read_text()))
        (directory / "manifest.json").write_bytes(manifest)
        (directory / "manifest.json.sig").write_bytes(signature)
        try:
            done = subprocess.run(
                [gpgv, "--homedir", str(directory), "--status-fd", "1", "--keyring", str(ring), str(directory / "manifest.json.sig"), str(directory / "manifest.json")],
                capture_output=True, text=True, timeout=60, check=False,
            )  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as error:
            raise InstallError(
                f"The signature cannot be checked ({type(error).__name__})"
            ) from None
    valid = [
        line.split() for line in done.stdout.splitlines() if line.startswith("[GNUPG:] VALIDSIG ")
    ]
    if done.returncode != 0 or not valid:
        raise InstallError("The signature of the manifest is not valid")
    fields = valid[0]
    signers = {fields[2].upper(), fields[-1].upper()}  # the signing key and its primary key
    if fingerprint.upper() not in signers:
        raise InstallError(
            f"The manifest is signed by another key than the pinned fingerprint {fingerprint[:8]}..."
        )


# ── the lock and the files ───────────────────────────────────────────


@contextlib.contextmanager
def _locked(home: Path) -> Iterator[None]:
    home.mkdir(mode=0o755, exist_ok=True)
    with (home / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise InstallBusyError(
                "Another install is running; try again when it has ended"
            ) from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _write_atomically(path: Path, text: str) -> None:
    staged = path.with_name(path.name + ".new")
    staged.write_text(text)
    os.replace(staged, path)


def _point(home: Path, name: str, version: str | None) -> None:
    """Make the symlink ``name`` point at ``versions/<version>`` by a rename (no moment without it), or remove it."""
    target = home / name
    if version is None:
        with contextlib.suppress(FileNotFoundError):
            target.unlink()
        return
    staged = home / f"{name}.new"
    with contextlib.suppress(FileNotFoundError):
        staged.unlink()
    os.symlink(f"versions/{version}", staged)  # relative: the volume is at /tools in every job
    os.replace(staged, target)


def _pointer(home: Path, name: str) -> str | None:
    try:
        target = os.readlink(home / name)
    except OSError:
        return None
    return target.rsplit("/", 1)[-1]


def read_status(tools: Path = TOOLS, cli: str = CLI) -> dict[str, Any]:
    """The status file of the CLI, or an empty status when nothing was installed."""
    try:
        data = json.loads((tools / cli / "status.json").read_text())
    except (OSError, ValueError):
        return {"cli": cli, "active": None, "previous": None, "installed": [], "updated_at": None}
    return data if isinstance(data, dict) else {}


def _sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def _entry(home: Path, version: str, *, installed_at: str | None = None) -> dict[str, Any]:
    meta = json.loads((home / "versions" / version / "MANIFEST.json").read_text())
    return {
        "version": version,
        "sha256": meta["checksum"],
        "size": meta["size"],
        "installed_at": installed_at or meta.get("installed_at") or _now(),
    }


def _publish_status(home: Path, active: str | None, previous: str | None) -> dict[str, Any]:
    versions = sorted(
        (p.name for p in (home / "versions").iterdir() if (p / BINARY_NAMES[home.name]).exists()),
        key=lambda v: tuple(int(n) for n in v.split(".")),
    )
    status = {
        "cli": home.name,
        "active": active,
        "previous": previous,
        "installed": [_entry(home, v) for v in versions],
        "updated_at": _now(),
    }
    _write_atomically(home / "status.json", json.dumps(status, indent=1))
    return status


# ── install and rollback ─────────────────────────────────────────────


def install(
    version: str,
    *,
    tools: Path = TOOLS,
    base_url: str = DOWNLOAD_BASE,
    key_path: Path = KEY_PATH,
    fingerprint: str = KEY_FINGERPRINT,
    machine: str | None = None,
    gpgv: str = "gpgv",
) -> dict[str, Any]:
    """Install ``version`` and make it the active one; the status. :class:`InstallError` when anything does not check out."""
    if VERSION_PATTERN.fullmatch(version) is None:
        raise InstallError(
            "Only a fixed version such as 2.1.326 can be installed, never a channel or a path"
        )
    plat = platform_key(machine)
    home = tools / CLI
    with _locked(home):
        (home / "versions").mkdir(mode=0o755, exist_ok=True)
        active, previous = _pointer(home, "current"), _pointer(home, "previous")
        target = home / "versions" / version
        if active == version and (target / "claude").exists():
            # already the active version: its file is checked again against the manifest that was signed when it came
            meta = json.loads((target / "MANIFEST.json").read_text())
            if _sha256_of(target / "claude") == meta["checksum"]:
                return _publish_status(home, active, previous)
        manifest_bytes = _fetch(f"{base_url}/{version}/manifest.json", MAX_MANIFEST_BYTES)
        try:
            signature = _fetch(f"{base_url}/{version}/manifest.json.sig", MAX_MANIFEST_BYTES)
        except InstallError:
            raise InstallError("The signature of the manifest cannot be fetched") from None
        verify_signature(manifest_bytes, signature, key_path, fingerprint, gpgv=gpgv)
        try:
            manifest = json.loads(manifest_bytes)
            entry = manifest["platforms"][plat]
            want, size = str(entry["checksum"]).lower(), int(entry["size"])
        except (ValueError, KeyError, TypeError):
            raise InstallError(f"The manifest has no usable entry for {plat}") from None
        if manifest.get("version") != version:
            raise InstallError(
                f"The manifest is for version {manifest.get('version')}, not {version}"
            )
        if re.fullmatch(r"[0-9a-f]{64}", want) is None or not 0 < size <= MAX_BINARY_BYTES:
            raise InstallError("The manifest's checksum or size is not usable")
        staging = home / "versions" / f".{version}.part"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(mode=0o755)
        try:
            digest, written = hashlib.sha256(), 0
            try:
                with (
                    _open(f"{base_url}/{version}/{plat}/claude") as response,
                    (staging / "claude").open("wb") as out,
                ):
                    while block := response.read(1 << 20):
                        written += len(block)
                        if written > size:
                            break
                        digest.update(block)
                        out.write(block)
            except (urllib.error.URLError, OSError) as error:
                raise InstallError(
                    f"The binary cannot be fetched ({type(error).__name__})"
                ) from None
            if written != size:
                raise InstallError(f"The binary has a size other than the manifest's {size} bytes")
            if digest.hexdigest() != want:
                raise InstallError("The binary's SHA256 does not match the signed manifest")
            os.chmod(staging / "claude", 0o755)
            (staging / "MANIFEST.json").write_text(
                json.dumps(
                    {
                        **entry,
                        "version": version,
                        "checksum": want,
                        "size": size,
                        "installed_at": _now(),
                    }
                )
            )
            shutil.rmtree(target, ignore_errors=True)
            os.replace(staging, target)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return _switch(home, version, active, previous)


def _switch(home: Path, version: str, active: str | None, previous: str | None) -> dict[str, Any]:
    """The one atomic step: everything before it only added a directory nobody points at. Older versions go, the status is written."""
    new_previous = active if active not in (None, version) else previous
    _point(home, "previous", new_previous)
    _point(home, "current", version)
    for old in (home / "versions").iterdir():
        if old.name not in (version, new_previous):
            shutil.rmtree(old, ignore_errors=True)
    return _publish_status(home, version, new_previous)


def install_opencode(
    version: str,
    *,
    tools: Path = TOOLS,
    base_url: str = OPENCODE_DOWNLOAD_BASE,
    pins: Mapping[str, Mapping[str, tuple[str, int]]] | None = None,
    machine: str | None = None,
) -> dict[str, Any]:
    """Install OpenCode ``version`` (only one of :data:`OPENCODE_PINS`) and make it the active one; the status.

    The archive is read once: its SHA256 and size must be the pinned ones (nothing is unpacked before that), then the one member
    ``opencode`` is copied out of it. :class:`InstallError` when anything does not check out.
    """
    pinned = OPENCODE_PINS if pins is None else pins
    if VERSION_PATTERN.fullmatch(version) is None:
        raise InstallError(
            "Only a fixed version such as 1.19.6 can be installed, never a channel or a path"
        )
    if version not in pinned:
        raise InstallError(
            f"OpenCode {version} is not a pinned version (installable: {', '.join(pinned)})"
        )
    plat = platform_key(machine)
    if plat not in pinned[version]:
        raise InstallError(f"There is no pinned build of OpenCode {version} for {plat}")
    want, size = pinned[version][plat]
    home = tools / OPENCODE
    with _locked(home):
        (home / "versions").mkdir(mode=0o755, exist_ok=True)
        active, previous = _pointer(home, "current"), _pointer(home, "previous")
        target = home / "versions" / version
        if active == version and (target / "opencode").exists():
            meta = json.loads((target / "MANIFEST.json").read_text())
            if _sha256_of(target / "opencode") == meta["checksum"]:
                return _publish_status(home, active, previous)
        staging = home / "versions" / f".{version}.part"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(mode=0o755)
        try:
            archive = staging / "archive.tar.gz"
            digest, written = hashlib.sha256(), 0
            try:
                with (
                    _open(f"{base_url}/v{version}/opencode-{plat}.tar.gz") as response,
                    archive.open("wb") as out,
                ):
                    while block := response.read(1 << 20):
                        written += len(block)
                        if written > size:
                            break
                        digest.update(block)
                        out.write(block)
            except (urllib.error.URLError, OSError) as error:
                raise InstallError(
                    f"The archive cannot be fetched ({type(error).__name__})"
                ) from None
            if written != size:
                raise InstallError(f"The archive has a size other than the pinned {size} bytes")
            if digest.hexdigest() != want:
                raise InstallError("The archive's SHA256 does not match the pinned one")
            binary = _extract_opencode(archive, staging / "opencode")
            archive.unlink()
            (staging / "MANIFEST.json").write_text(
                json.dumps(
                    {
                        "version": version,
                        "platform": plat,
                        "checksum": _sha256_of(binary),
                        "archive_sha256": want,
                        "size": binary.stat().st_size,
                        "installed_at": _now(),
                    }
                )
            )
            shutil.rmtree(target, ignore_errors=True)
            os.replace(staging, target)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return _switch(home, version, active, previous)


def _extract_opencode(archive: Path, destination: Path) -> Path:
    """Copy the one member ``opencode`` of the verified archive to ``destination`` (executable); nothing else is unpacked."""
    try:
        with tarfile.open(archive, "r:gz") as bundle:
            members = bundle.getmembers()
            if [m.name for m in members] != ["opencode"] or not members[0].isreg():
                raise InstallError("The archive does not hold exactly the file opencode")
            if members[0].size > MAX_OPENCODE_BINARY_BYTES:
                raise InstallError("The binary in the archive is larger than expected")
            source = bundle.extractfile(members[0])
            if source is None:
                raise InstallError("The archive does not hold exactly the file opencode")
            with source, destination.open("wb") as out:
                shutil.copyfileobj(source, out)
    except (tarfile.TarError, OSError, EOFError) as error:
        raise InstallError(f"The archive cannot be unpacked ({type(error).__name__})") from None
    os.chmod(destination, 0o755)
    return destination


def rollback(tools: Path = TOOLS, cli: str = CLI) -> dict[str, Any]:
    """Make the previous version the active one (and the active one the previous: a second call goes forward again)."""
    home = tools / cli
    if not home.is_dir():
        raise InstallError("There is no previous version to go back to")
    with _locked(home):
        active, previous = _pointer(home, "current"), _pointer(home, "previous")
        if previous is None or not (home / "versions" / previous / BINARY_NAMES[cli]).exists():
            raise InstallError("There is no previous version to go back to")
        _point(home, "previous", active)
        _point(home, "current", previous)
        return _publish_status(home, previous, active)


# ── the job ──────────────────────────────────────────────────────────


def main(env: Mapping[str, str] | None = None, **settings: Any) -> int:
    """Run the order in ``env`` (default: the job's environment); prints the status as the last line of stdout. Exit status 0 or 1."""
    env = dict(os.environ if env is None else env)
    orders = {name: env[name] for name in ORDER_NAMES if name in env}
    problem = orders_problem(orders)
    if problem is not None:
        sys.stderr.write(f"Install error: {problem}\n")
        return 1
    try:
        if orders["INSTALL_ACTION"] == "rollback":
            status = rollback(
                cli=orders["INSTALL_CLI"], **{k: v for k, v in settings.items() if k == "tools"}
            )
        elif orders["INSTALL_CLI"] == OPENCODE:
            status = install_opencode(orders["INSTALL_VERSION"], **settings)
        else:
            status = install(orders["INSTALL_VERSION"], **settings)
    except InstallError as error:
        sys.stderr.write(f"Install error: {error}\n")
        return 1
    sys.stdout.write(f"{RESULT_MARK}{json.dumps(status)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
