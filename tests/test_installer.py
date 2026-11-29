"""The installer of an external coding agent's CLI (ADR-116): manifest, SHA256, the release signature, an atomic pointer, a lock.

The installer is a constant of the application (``openartifact/runtime/installer.py``) that the runner runs in an install job. Here it
runs against local files: a manifest, its detached signature made with a key of the test's own, and a stand-in for the binary. The
real signing key's fingerprint is pinned in the installer and the real public key ships in the repository.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from openartifact.runtime import installer
from openartifact.runtime.installer import InstallBusyError, InstallError

pytestmark = pytest.mark.skipif(
    shutil.which("gpg") is None or shutil.which("gpgv") is None, reason="needs gpg and gpgv"
)

PINNED = "31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE"


# ── the signing keys of the test ─────────────────────────────────────


@dataclass(frozen=True)
class Key:
    home: Path
    fingerprint: str
    armored: Path


def _make_key(name: str) -> Key:
    home = Path(
        tempfile.mkdtemp(prefix="oa-gpg-", dir="/tmp")
    )  # a short path: gpg's agent socket lives in it
    home.chmod(0o700)
    env = {**os.environ, "GNUPGHOME": str(home)}
    subprocess.run(
        ["gpg", "--batch", "--pinentry-mode", "loopback", "--passphrase", "", "--quick-generate-key", f"{name} <{name}@example.org>", "ed25519", "sign", "never"],
        env=env, check=True, capture_output=True,
    )  # fmt: skip
    listing = subprocess.run(
        ["gpg", "--batch", "--with-colons", "--list-keys"],
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    fingerprint = next(
        line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr:")
    )
    armored = home / "public.asc"
    armored.write_bytes(
        subprocess.run(
            ["gpg", "--batch", "--armor", "--export", fingerprint],
            env=env,
            check=True,
            capture_output=True,
        ).stdout
    )
    return Key(home, fingerprint, armored)


@pytest.fixture(scope="module")
def release_key() -> Iterator[Key]:
    key = _make_key("release")
    yield key
    shutil.rmtree(key.home, ignore_errors=True)


@pytest.fixture(scope="module")
def other_key() -> Iterator[Key]:
    key = _make_key("other")
    yield key
    shutil.rmtree(key.home, ignore_errors=True)


def _sign(key: Key, path: Path) -> None:
    subprocess.run(
        ["gpg", "--batch", "--pinentry-mode", "loopback", "--passphrase", "", "--detach-sign", "--output", f"{path}.sig", str(path)],
        env={**os.environ, "GNUPGHOME": str(key.home)}, check=True, capture_output=True,
    )  # fmt: skip


# ── a release on the disk ────────────────────────────────────────────


class Release:
    """A directory laid out like downloads.claude.ai/claude-code-releases, for the platform of this machine."""

    def __init__(self, root: Path, key: Key) -> None:
        self.root, self.key = root, key
        self.platform = installer.platform_key()

    def publish(
        self,
        version: str,
        body: bytes = b"#!/bin/sh\necho claude\n",
        *,
        sign: Key | None = None,
        **manifest_changes: Any,
    ) -> bytes:
        directory = self.root / version
        (directory / self.platform).mkdir(parents=True, exist_ok=True)
        (directory / self.platform / "claude").write_bytes(body)
        entry = {
            "binary": "claude",
            "checksum": hashlib.sha256(body).hexdigest(),
            "size": len(body),
        }
        manifest = {"version": version, "platforms": {self.platform: {**entry, **manifest_changes}}}
        path = directory / "manifest.json"
        path.write_text(json.dumps(manifest))
        _sign(sign or self.key, path)
        return body


@pytest.fixture
def release(tmp_path: Path, release_key: Key) -> Release:
    return Release(tmp_path / "release", release_key)


@pytest.fixture
def tools(tmp_path: Path) -> Path:
    path = tmp_path / "tools"
    path.mkdir()
    return path


def _install(release: Release, tools: Path, version: str, **changes: Any) -> dict[str, Any]:
    arguments: dict[str, Any] = {
        "tools": tools,
        "base_url": release.root.as_uri(),
        "key_path": release.key.armored,
        "fingerprint": release.key.fingerprint,
    }
    return installer.install(version, **{**arguments, **changes})


# ── the pinned key ───────────────────────────────────────────────────


def test_the_public_key_in_the_repository_is_the_one_whose_fingerprint_is_pinned() -> None:
    shipped = Path(installer.__file__).parent / "keys" / "claude-code.asc"
    listing = subprocess.run(
        ["gpg", "--batch", "--show-keys", "--with-colons", str(shipped)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    fingerprints = [line.split(":")[9] for line in listing.splitlines() if line.startswith("fpr:")]
    assert fingerprints[0] == PINNED == installer.KEY_FINGERPRINT
    assert installer.DOWNLOAD_BASE == "https://downloads.claude.ai/claude-code-releases"


# ── a good install ───────────────────────────────────────────────────


def test_an_install_checks_the_manifest_and_the_hash_and_lays_the_version_out(
    release: Release, tools: Path
) -> None:
    body = release.publish("2.1.326")
    status = _install(release, tools, "2.1.326")
    home = tools / "claude-code"
    assert (home / "versions" / "2.1.326" / "claude").read_bytes() == body
    assert os.access(home / "versions" / "2.1.326" / "claude", os.X_OK)
    assert (
        os.readlink(home / "current") == "versions/2.1.326"
    )  # relative: the volume is mounted at /tools in every job
    assert (home / "current" / "claude").read_bytes() == body
    assert status["active"] == "2.1.326" and status["previous"] is None
    [entry] = status["installed"]
    assert (entry["version"], entry["sha256"], entry["size"]) == (
        "2.1.326",
        hashlib.sha256(body).hexdigest(),
        len(body),
    )
    assert entry["installed_at"].endswith("Z")
    assert json.loads((home / "status.json").read_text()) == status
    assert not list(home.rglob("*.part")) and not (home / "current.new").exists()


def test_the_status_says_which_versions_are_installed_and_which_is_active(
    release: Release, tools: Path
) -> None:
    release.publish("2.1.326")
    release.publish("2.1.327", b"#!/bin/sh\necho newer\n")
    _install(release, tools, "2.1.326")
    status = _install(release, tools, "2.1.327")
    assert (status["active"], status["previous"]) == ("2.1.327", "2.1.326")
    assert [e["version"] for e in status["installed"]] == ["2.1.326", "2.1.327"]
    assert installer.read_status(tools) == status


def test_installing_the_active_version_again_downloads_nothing(
    release: Release, tools: Path
) -> None:
    release.publish("2.1.326")
    first = _install(release, tools, "2.1.326")
    shutil.rmtree(release.root)  # the source is gone: a second download would fail
    again = _install(release, tools, "2.1.326")
    assert again["active"] == "2.1.326" and again["previous"] is None
    assert again["installed"][0]["sha256"] == first["installed"][0]["sha256"]


# ── what is refused, and what stays as it was ────────────────────────


def _nothing_installed(tools: Path) -> None:
    home = tools / "claude-code"
    assert not (home / "current").exists() and not os.path.lexists(home / "current")
    assert not list(home.rglob("claude")) if home.exists() else True


def test_a_binary_that_does_not_match_the_manifest_is_refused_and_nothing_is_activated(
    release: Release, tools: Path
) -> None:
    release.publish("2.1.326", checksum="0" * 64)
    with pytest.raises(InstallError, match="SHA256"):
        _install(release, tools, "2.1.326")
    _nothing_installed(tools)


def test_a_binary_of_another_size_than_the_manifest_says_is_refused(
    release: Release, tools: Path
) -> None:
    release.publish("2.1.326", size=7)
    with pytest.raises(InstallError, match="size"):
        _install(release, tools, "2.1.326")
    _nothing_installed(tools)


def test_a_manifest_that_was_changed_after_it_was_signed_is_refused(
    release: Release, tools: Path
) -> None:
    body = release.publish("2.1.326")
    manifest = release.root / "2.1.326" / "manifest.json"
    changed = json.loads(manifest.read_text())
    changed["platforms"][release.platform]["checksum"] = hashlib.sha256(b"evil").hexdigest()
    manifest.write_text(json.dumps(changed))
    (release.root / "2.1.326" / release.platform / "claude").write_bytes(
        b"evil"
    )  # a consistent binary: only the signature can tell
    assert body != b"evil"
    with pytest.raises(InstallError, match="signature"):
        _install(release, tools, "2.1.326")
    _nothing_installed(tools)


def test_a_manifest_signed_by_another_key_is_refused_even_though_the_signature_is_good(
    release: Release, tools: Path, other_key: Key
) -> None:
    release.publish("2.1.326", sign=other_key)
    # the other key is in the keyring too (a keyring may hold any key): the pinned fingerprint is what counts
    ring = release.root / "ring.asc"
    ring.write_text(release.key.armored.read_text() + other_key.armored.read_text())
    with pytest.raises(InstallError, match="another key than the pinned fingerprint"):
        _install(release, tools, "2.1.326", key_path=ring)
    _nothing_installed(tools)


def test_a_manifest_without_a_signature_is_refused(release: Release, tools: Path) -> None:
    release.publish("2.1.326")
    (release.root / "2.1.326" / "manifest.json.sig").unlink()
    with pytest.raises(InstallError, match="signature"):
        _install(release, tools, "2.1.326")
    _nothing_installed(tools)


def test_a_manifest_of_another_version_than_asked_for_is_refused(
    release: Release, tools: Path
) -> None:
    release.publish("2.1.326")
    (release.root / "2.1.327").mkdir()
    for name in ("manifest.json", "manifest.json.sig"):
        shutil.copy(release.root / "2.1.326" / name, release.root / "2.1.327" / name)
    with pytest.raises(InstallError, match=r"2\.1\.326"):
        _install(release, tools, "2.1.327")


@pytest.mark.parametrize(
    "version", ["stable", "latest", "../../etc", "2.1", "2.1.3/../4", "2.1.326 ", "v2.1.326", ""]
)
def test_only_a_fixed_version_is_installed_never_a_channel_or_a_path(
    release: Release, tools: Path, version: str
) -> None:
    with pytest.raises(InstallError, match="fixed version"):
        _install(release, tools, version)


def test_a_failed_install_leaves_the_active_version_and_the_pointer_as_they_were(
    release: Release, tools: Path
) -> None:
    release.publish("2.1.326")
    _install(release, tools, "2.1.326")
    release.publish("2.1.327", checksum="f" * 64)
    with pytest.raises(InstallError):
        _install(release, tools, "2.1.327")
    home = tools / "claude-code"
    assert os.readlink(home / "current") == "versions/2.1.326"
    assert installer.read_status(tools)["active"] == "2.1.326"
    assert not (home / "versions" / "2.1.327").exists()


# ── the pointer, the previous version, the lock ──────────────────────


def test_the_previous_version_is_kept_for_rollback_and_older_ones_go(
    release: Release, tools: Path
) -> None:
    for number in (326, 327, 328):
        release.publish(f"2.1.{number}", f"#!/bin/sh\necho {number}\n".encode())
    for number in (326, 327, 328):
        status = _install(release, tools, f"2.1.{number}")
    home = tools / "claude-code"
    assert sorted(p.name for p in (home / "versions").iterdir()) == ["2.1.327", "2.1.328"]
    assert (status["active"], status["previous"]) == ("2.1.328", "2.1.327")
    assert [e["version"] for e in status["installed"]] == ["2.1.327", "2.1.328"]


def test_a_rollback_makes_the_previous_version_the_active_one_and_back(
    release: Release, tools: Path
) -> None:
    release.publish("2.1.326")
    release.publish("2.1.327", b"#!/bin/sh\necho newer\n")
    _install(release, tools, "2.1.326")
    _install(release, tools, "2.1.327")
    back = installer.rollback(tools)
    assert (back["active"], back["previous"]) == ("2.1.326", "2.1.327")
    assert os.readlink(tools / "claude-code" / "current") == "versions/2.1.326"
    forth = installer.rollback(tools)
    assert (forth["active"], forth["previous"]) == ("2.1.327", "2.1.326")


def test_a_rollback_without_a_previous_version_is_refused(release: Release, tools: Path) -> None:
    with pytest.raises(InstallError, match="no previous version"):
        installer.rollback(tools)
    release.publish("2.1.326")
    _install(release, tools, "2.1.326")
    with pytest.raises(InstallError, match="no previous version"):
        installer.rollback(tools)


def test_the_pointer_is_switched_by_a_rename_so_no_job_sees_it_missing(
    release: Release, tools: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    release.publish("2.1.326")
    release.publish("2.1.327", b"#!/bin/sh\necho newer\n")
    _install(release, tools, "2.1.326")
    seen: list[tuple[str, str]] = []
    real = os.replace

    def spy(source: Any, target: Any) -> None:
        if Path(target).name == "current":
            seen.append((str(Path(source).name), os.readlink(source)))
            assert os.path.lexists(target)  # the old pointer is still there until the rename
        real(source, target)

    monkeypatch.setattr(os, "replace", spy)
    _install(release, tools, "2.1.327")
    assert seen == [("current.new", "versions/2.1.327")]


def test_a_second_install_while_one_runs_is_refused(release: Release, tools: Path) -> None:
    release.publish("2.1.326")
    lock = tools / "claude-code" / ".lock"
    lock.parent.mkdir(parents=True)
    with lock.open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(InstallBusyError, match="Another install"):
            _install(release, tools, "2.1.326")
        with pytest.raises(InstallBusyError):
            installer.rollback(tools)
    assert _install(release, tools, "2.1.326")["active"] == "2.1.326"  # the lock is free again


# ── the entry of the install job ─────────────────────────────────────


def test_the_job_reads_its_orders_from_three_environment_variables_and_prints_the_status_last(
    release: Release, tools: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    release.publish("2.1.326")
    arguments: dict[str, Any] = {
        "tools": tools,
        "base_url": release.root.as_uri(),
        "key_path": release.key.armored,
        "fingerprint": release.key.fingerprint,
    }
    code = installer.main(
        {"INSTALL_CLI": "claude-code", "INSTALL_VERSION": "2.1.326", "INSTALL_ACTION": "install"},
        **arguments,
    )
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert code == 0 and last.startswith(installer.RESULT_MARK)
    assert json.loads(last[len(installer.RESULT_MARK) :])["active"] == "2.1.326"


@pytest.mark.parametrize(
    "env",
    [
        {"INSTALL_CLI": "opencode", "INSTALL_VERSION": "2.1.326", "INSTALL_ACTION": "install"},
        {"INSTALL_CLI": "claude-code", "INSTALL_VERSION": "stable", "INSTALL_ACTION": "install"},
        {"INSTALL_CLI": "claude-code", "INSTALL_VERSION": "2.1.326", "INSTALL_ACTION": "update"},
        {"INSTALL_CLI": "claude-code", "INSTALL_ACTION": "install"},
    ],
)
def test_the_job_does_nothing_for_orders_it_does_not_know(
    env: dict[str, str], tools: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert installer.main(env, tools=tools) == 1
    assert "error" in capsys.readouterr().err.lower()
    assert not (tools / "claude-code").exists()


def test_the_job_reports_a_refusal_on_stderr_with_exit_status_1(
    release: Release, tools: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    release.publish("2.1.326", checksum="0" * 64)
    arguments: dict[str, Any] = {
        "tools": tools,
        "base_url": release.root.as_uri(),
        "key_path": release.key.armored,
        "fingerprint": release.key.fingerprint,
    }
    code = installer.main(
        {"INSTALL_CLI": "claude-code", "INSTALL_VERSION": "2.1.326", "INSTALL_ACTION": "install"},
        **arguments,
    )
    assert code == 1 and "SHA256" in capsys.readouterr().err


def test_the_orders_of_an_install_job_are_checked_by_the_runner_with_the_same_rules() -> None:
    ok = {"INSTALL_CLI": "claude-code", "INSTALL_VERSION": "2.1.326", "INSTALL_ACTION": "install"}
    assert installer.orders_problem(ok) is None
    assert (
        installer.orders_problem({**ok, "INSTALL_ACTION": "rollback", "INSTALL_VERSION": "2.1.326"})
        is None
    )
    assert installer.orders_problem({**ok, "OTHER": "x"}) is not None
    assert installer.orders_problem({**ok, "INSTALL_VERSION": "latest"}) is not None
    assert installer.orders_problem({}) is not None
