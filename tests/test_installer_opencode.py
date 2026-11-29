"""The installer for OpenCode (ADR-116): no signed manifest exists, so the SHA256 and the size of the archive are pinned in the code.

A release is a directory with ``v<version>/opencode-linux-<arch>.tar.gz`` on the disk (``file://``); the pins of the test are its own.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import tarfile
from pathlib import Path

import pytest

from openartifact.runtime import installer
from openartifact.runtime.installer import InstallError

BODY = b"#!/bin/sh\necho opencode\n"


def _archive(members: list[tuple[str, bytes]] | None = None, *, link: bool = False) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as bundle:
        for name, data in members if members is not None else [("opencode", BODY)]:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o755
            if link:
                info.type, info.linkname, info.size = tarfile.SYMTYPE, "/etc/passwd", 0
                bundle.addfile(info)
            else:
                bundle.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class Releases:
    """Archives on the disk and the pins that belong to them."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.platform = installer.platform_key()
        self.pins: dict[str, dict[str, tuple[str, int]]] = {}

    @property
    def base(self) -> str:
        return f"file://{self.root}"

    def publish(
        self, version: str, data: bytes | None = None, *, pin: bytes | None = None
    ) -> bytes:
        """Put ``data`` online; the pin is the one of ``pin`` (default: the same bytes)."""
        data = _archive() if data is None else data
        directory = self.root / f"v{version}"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"opencode-{self.platform}.tar.gz").write_bytes(data)
        pinned = data if pin is None else pin
        self.pins[version] = {self.platform: (hashlib.sha256(pinned).hexdigest(), len(pinned))}
        return data


@pytest.fixture
def releases(tmp_path: Path) -> Releases:
    (tmp_path / "online").mkdir()
    return Releases(tmp_path / "online")


@pytest.fixture
def tools(tmp_path: Path) -> Path:
    path = tmp_path / "tools"
    path.mkdir()
    return path


def _install(releases: Releases, tools: Path, version: str) -> dict[str, object]:
    return installer.install_opencode(
        version, tools=tools, base_url=releases.base, pins=releases.pins
    )


def test_installs_a_pinned_version_with_pointer_and_status(releases: Releases, tools: Path) -> None:
    releases.publish("1.2.3")
    status = _install(releases, tools, "1.2.3")
    home = tools / "opencode"
    assert status["cli"] == "opencode"
    assert status["active"] == "1.2.3"
    assert os.readlink(home / "current") == "versions/1.2.3"
    binary = home / "versions" / "1.2.3" / "opencode"
    assert binary.read_bytes() == BODY
    assert os.access(binary, os.X_OK)
    on_disk = json.loads((home / "status.json").read_text())
    assert on_disk["installed"][0]["version"] == "1.2.3"
    assert on_disk["installed"][0]["sha256"] == hashlib.sha256(BODY).hexdigest()


def test_a_changed_archive_is_refused_and_nothing_is_switched(
    releases: Releases, tools: Path
) -> None:
    good = _archive()
    changed = good[:-1] + bytes([good[-1] ^ 1])  # the same size: only the SHA256 can tell
    releases.publish("1.2.3", changed, pin=good)
    with pytest.raises(InstallError, match="SHA256 does not match the pinned"):
        _install(releases, tools, "1.2.3")
    assert not (tools / "opencode" / "current").exists()
    assert list((tools / "opencode" / "versions").iterdir()) == []


def test_an_archive_of_another_size_is_refused(releases: Releases, tools: Path) -> None:
    releases.publish("1.2.3", _archive([("opencode", BODY * 3)]), pin=_archive())
    with pytest.raises(InstallError, match="size other than the pinned"):
        _install(releases, tools, "1.2.3")
    assert not (tools / "opencode" / "current").exists()


def test_a_version_that_is_not_pinned_is_refused(releases: Releases, tools: Path) -> None:
    releases.publish("1.2.3")
    with pytest.raises(InstallError, match="not a pinned version"):
        _install(releases, tools, "1.2.4")
    with pytest.raises(InstallError, match="never a channel"):
        _install(releases, tools, "latest")


@pytest.mark.parametrize(
    "members",
    [
        [("opencode", BODY), ("extra", b"x")],
        [("../opencode", BODY)],
        [("bin/opencode", BODY)],
    ],
)
def test_an_archive_with_anything_but_the_one_file_is_refused(
    releases: Releases, tools: Path, members: list[tuple[str, bytes]]
) -> None:
    releases.publish("1.2.3", _archive(members))
    with pytest.raises(InstallError, match="exactly the file opencode"):
        _install(releases, tools, "1.2.3")
    assert not (tools / "opencode" / "current").exists()


def test_a_link_in_place_of_the_file_is_refused(releases: Releases, tools: Path) -> None:
    releases.publish("1.2.3", _archive(link=True))
    with pytest.raises(InstallError, match="exactly the file opencode"):
        _install(releases, tools, "1.2.3")


def test_the_pointer_is_replaced_not_removed_and_the_previous_version_is_kept(
    releases: Releases, tools: Path
) -> None:
    releases.publish("1.2.3")
    releases.publish("1.3.0", _archive([("opencode", b"#!/bin/sh\necho two\n")]))
    _install(releases, tools, "1.2.3")
    status = _install(releases, tools, "1.3.0")
    home = tools / "opencode"
    assert (status["active"], status["previous"]) == ("1.3.0", "1.2.3")
    assert os.readlink(home / "current") == "versions/1.3.0"
    assert os.readlink(home / "previous") == "versions/1.2.3"
    assert not list((home / "versions").glob(".*"))  # no staging left


def test_a_failed_install_keeps_the_active_version(releases: Releases, tools: Path) -> None:
    releases.publish("1.2.3")
    releases.publish("1.3.0", pin=_archive([("opencode", b"other")]))
    _install(releases, tools, "1.2.3")
    with pytest.raises(InstallError):
        _install(releases, tools, "1.3.0")
    assert os.readlink(tools / "opencode" / "current") == "versions/1.2.3"
    assert (tools / "opencode" / "versions" / "1.2.3" / "opencode").read_bytes() == BODY


def test_rollback_goes_back_and_forth_and_names_opencode(releases: Releases, tools: Path) -> None:
    releases.publish("1.2.3")
    releases.publish("1.3.0", _archive([("opencode", b"#!/bin/sh\necho two\n")]))
    _install(releases, tools, "1.2.3")
    _install(releases, tools, "1.3.0")
    back = installer.rollback(tools, installer.OPENCODE)
    assert (back["cli"], back["active"], back["previous"]) == ("opencode", "1.2.3", "1.3.0")
    again = installer.rollback(tools, installer.OPENCODE)
    assert again["active"] == "1.3.0"
    assert installer.read_status(tools, installer.OPENCODE)["active"] == "1.3.0"


def test_rollback_without_a_previous_version_says_so(releases: Releases, tools: Path) -> None:
    releases.publish("1.2.3")
    _install(releases, tools, "1.2.3")
    with pytest.raises(InstallError, match="no previous version"):
        installer.rollback(tools, installer.OPENCODE)


def test_installing_the_active_version_again_changes_nothing(
    releases: Releases, tools: Path
) -> None:
    releases.publish("1.2.3")
    _install(releases, tools, "1.2.3")
    (releases.root / "v1.2.3" / f"opencode-{releases.platform}.tar.gz").unlink()  # offline now
    assert _install(releases, tools, "1.2.3")["active"] == "1.2.3"


def test_a_missing_pin_for_this_machine_is_refused(releases: Releases, tools: Path) -> None:
    releases.publish("1.2.3")
    other = "aarch64" if releases.platform == "linux-x64" else "x86_64"
    with pytest.raises(InstallError, match="no pinned build"):
        installer.install_opencode(
            "1.2.3", tools=tools, base_url=releases.base, pins=releases.pins, machine=other
        )


def test_the_job_takes_an_opencode_order(releases: Releases, tools: Path) -> None:
    releases.publish(
        "1.19.6"
    )  # the order is checked against the real pins; the files and their pins are the test's own
    out = io.StringIO()
    env = {"INSTALL_CLI": "opencode", "INSTALL_VERSION": "1.19.6", "INSTALL_ACTION": "install"}
    with contextlib.redirect_stdout(out):
        code = installer.main(env, tools=tools, base_url=releases.base, pins=releases.pins)
    assert code == 0
    last = out.getvalue().strip().splitlines()[-1]
    assert last.startswith(installer.RESULT_MARK)
    assert json.loads(last[len(installer.RESULT_MARK) :])["cli"] == "opencode"


def test_the_runner_refuses_an_opencode_version_that_is_not_pinned() -> None:
    order = {"INSTALL_CLI": "opencode", "INSTALL_VERSION": "9.9.9", "INSTALL_ACTION": "install"}
    assert "not a pinned version" in (installer.orders_problem(order) or "")
    order["INSTALL_VERSION"] = "1.19.6"
    assert installer.orders_problem(order) is None
    assert "Only claude-code and opencode" in (
        installer.orders_problem({**order, "INSTALL_CLI": "other"}) or ""
    )


def test_the_real_pins_are_well_formed() -> None:
    assert installer.OPENCODE_PINS
    for version, platforms in installer.OPENCODE_PINS.items():
        assert installer.VERSION_PATTERN.fullmatch(version)
        for plat, (sha, size) in platforms.items():
            assert plat in ("linux-x64", "linux-arm64")
            assert len(sha) == 64 and set(sha) <= set("0123456789abcdef")
            assert 0 < size < 200 * 1024 * 1024
