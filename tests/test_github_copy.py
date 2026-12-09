"""The throw-away copy of a repository for one run of a GitHub MCP node (ADR-166): the download of the archive, its extraction (the
archive is somebody else's data, so hostile ones are tested), the copies of a run and the sweeper. No real network: a small HTTP
server on the loopback stands in for GitHub's API and for its download host."""

from __future__ import annotations

import asyncio
import gzip
import io
import tarfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openartifact.agents.github_copy import (
    Copies,
    CopyError,
    CopyLimits,
    extract_archive,
    sweep,
)
from openartifact.app import _create_app
from openartifact.config import Settings

TOP = "octo-hello-0123abc"
SMALL = CopyLimits(
    download_bytes=200_000, extracted_bytes=100_000, files=50, file_bytes=20_000, seconds=10
)

# ── archives built in memory ──────────────────────────────────────────────────────────────────────────────────────


@dataclass
class Member:
    name: str
    data: bytes = b""
    kind: bytes = tarfile.REGTYPE
    link: str = ""


def tarball(members: list[Member], *, gz: bool = True) -> bytes:
    """What GitHub serves: a pax global header and one top directory, with ``members`` below it (their names are written as they are)."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tar:
        top = tarfile.TarInfo(TOP + "/")
        top.type = tarfile.DIRTYPE
        tar.addfile(top)
        for member in members:
            info = tarfile.TarInfo(member.name)
            info.type = member.kind
            info.linkname = member.link
            if member.kind == tarfile.REGTYPE:
                info.size = len(member.data)
                tar.addfile(info, io.BytesIO(member.data))
            else:
                tar.addfile(info)
    data = raw.getvalue()
    return gzip.compress(data) if gz else data


def _good() -> list[Member]:
    return [
        Member(f"{TOP}/README.md", b"# Hello\nworld\n"),
        Member(f"{TOP}/src/app.css", b".a { color: red; }\n"),
        Member(f"{TOP}/src/deep/er/file.py", b"print('x')\n"),
    ]


def _extract(tmp_path: Path, data: bytes, limits: CopyLimits = SMALL) -> tuple[Path, object]:
    archive = tmp_path / "a.tgz"
    archive.write_bytes(data)
    dest = tmp_path / "tree"
    return dest, extract_archive(archive, dest, limits)


def _everything(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*")}


# ── extraction ────────────────────────────────────────────────────────────────────────────────────────────────────


def test_an_archive_is_extracted_without_its_top_directory(tmp_path: Path) -> None:
    dest, result = _extract(tmp_path, tarball(_good()))
    assert (dest / "README.md").read_text() == "# Hello\nworld\n"
    assert (dest / "src/deep/er/file.py").read_text() == "print('x')\n"
    assert result.files == {  # type: ignore[attr-defined]
        "README.md": 14,
        "src/app.css": 19,
        "src/deep/er/file.py": 11,
    }
    assert not (dest / TOP).exists()
    assert not list(dest.rglob("pax_global_header"))


def test_files_are_not_executable_and_directories_are_private(tmp_path: Path) -> None:
    dest, _ = _extract(tmp_path, tarball([Member(f"{TOP}/run.sh", b"#!/bin/sh\n")]))
    assert (dest / "run.sh").stat().st_mode & 0o777 == 0o600
    assert dest.stat().st_mode & 0o777 == 0o700


@pytest.mark.parametrize(
    "name",
    [
        f"{TOP}/../../evil.txt",
        "../evil.txt",
        f"{TOP}/a/../../../evil.txt",
        "/etc/evil.txt",
        f"/{TOP}/evil.txt",
        f"{TOP}//evil.txt",
        f"{TOP}/./evil.txt",
    ],
)
def test_a_name_that_leaves_the_directory_or_is_odd_is_skipped(tmp_path: Path, name: str) -> None:
    hostile = [Member(name, b"owned"), *_good()]
    _, result = _extract(tmp_path, tarball(hostile))
    assert sorted(result.files) == ["README.md", "src/app.css", "src/deep/er/file.py"]  # type: ignore[attr-defined]
    assert result.refused == 1  # type: ignore[attr-defined]
    outside = {p.name for p in tmp_path.rglob("evil*")}
    assert outside == set(), "nothing was written next to or above the directory"
    assert not Path("/etc/evil.txt").exists()


def test_a_symlink_is_skipped_and_nothing_is_written_through_it(tmp_path: Path) -> None:
    target = tmp_path / "outside"
    target.mkdir()
    hostile = [
        Member(f"{TOP}/link", kind=tarfile.SYMTYPE, link=str(target)),
        Member(f"{TOP}/link/owned.txt", b"owned"),
        Member(f"{TOP}/rel", kind=tarfile.SYMTYPE, link="../../.."),
        *_good(),
    ]
    dest, result = _extract(tmp_path, tarball(hostile))
    assert list(target.iterdir()) == [], "nothing went out through the link"
    assert not (dest / "link").is_symlink() and not (dest / "rel").exists()
    assert (dest / "link/owned.txt").read_text() == "owned", "inside the copy, in a plain directory"
    assert result.refused == 2  # type: ignore[attr-defined]
    assert "README.md" in result.files  # type: ignore[attr-defined]


def test_a_hardlink_and_a_device_and_a_fifo_are_skipped(tmp_path: Path) -> None:
    secret = tmp_path / "secret.txt"
    secret.write_text("keep")
    hostile = [
        Member(f"{TOP}/hard", kind=tarfile.LNKTYPE, link=str(secret)),
        Member(f"{TOP}/dev", kind=tarfile.CHRTYPE),
        Member(f"{TOP}/pipe", kind=tarfile.FIFOTYPE),
        *_good(),
    ]
    dest, result = _extract(tmp_path, tarball(hostile))
    assert not (dest / "hard").exists() and not (dest / "dev").exists()
    assert not (dest / "pipe").exists()
    assert secret.read_text() == "keep"
    assert result.refused == 3  # type: ignore[attr-defined]


def test_a_file_that_is_a_directory_elsewhere_and_a_repeated_name_are_skipped(
    tmp_path: Path,
) -> None:
    hostile = [
        Member(f"{TOP}/a", b"file"),
        Member(f"{TOP}/a/b.txt", b"below a file"),
        Member(f"{TOP}/a", b"again"),
    ]
    dest, result = _extract(tmp_path, tarball(hostile))
    assert (dest / "a").read_text() == "file", "the first one stays"
    assert result.files == {"a": 4}  # type: ignore[attr-defined]
    assert result.refused == 2  # type: ignore[attr-defined]


def test_too_many_files_end_the_copy(tmp_path: Path) -> None:
    many = [Member(f"{TOP}/f{n}.txt", b"x") for n in range(SMALL.files + 1)]
    with pytest.raises(CopyError, match="more than 50 files") as raised:
        _extract(tmp_path, tarball(many))
    assert raised.value.kind == "too_big"


def test_too_many_bytes_end_the_copy_even_when_the_archive_is_small(tmp_path: Path) -> None:
    # 400 KB of zeros are about 400 bytes compressed: the size is read from what comes out
    parts = [Member(f"{TOP}/z{n}.bin", b"\0" * 15_000) for n in range(30)]
    data = tarball(parts)
    assert len(data) < 5_000
    with pytest.raises(CopyError, match="more than 100000 bytes") as raised:
        _extract(tmp_path, data)
    assert raised.value.kind == "too_big"


def test_a_stream_that_swells_is_stopped_by_what_comes_out_not_by_the_headers(
    tmp_path: Path,
) -> None:
    one = Member(f"{TOP}/big.bin", b"\0" * 3_000_000)
    with pytest.raises(CopyError, match="more than 100000 bytes") as raised:
        _extract(tmp_path, tarball([one]))
    assert raised.value.kind == "too_big"


def test_one_file_over_its_cap_is_left_out_and_noted(tmp_path: Path) -> None:
    members = [Member(f"{TOP}/data.bin", b"x" * 30_000), *_good()]
    dest, result = _extract(tmp_path, tarball(members))
    assert not (dest / "data.bin").exists()
    assert "data.bin" not in result.files  # type: ignore[attr-defined]
    assert "20000" in result.skipped["data.bin"]  # type: ignore[attr-defined]
    assert "README.md" in result.files  # type: ignore[attr-defined]


def test_a_truncated_archive_is_an_error(tmp_path: Path) -> None:
    data = tarball([Member(f"{TOP}/a.txt", b"x" * 5000), Member(f"{TOP}/b.txt", b"y" * 5000)])
    with pytest.raises(CopyError, match="could not be read") as raised:
        _extract(tmp_path, data[: len(data) // 2])
    assert raised.value.kind == "bad_archive"


def test_what_is_no_archive_is_an_error(tmp_path: Path) -> None:
    for junk in (b"<html>not found</html>", b"", gzip.compress(b"not a tar file at all" * 100)):
        with pytest.raises(CopyError, match="could not be read") as raised:
            _extract(tmp_path, junk)
        assert raised.value.kind == "bad_archive"


def test_a_stop_ends_the_extraction(tmp_path: Path) -> None:
    archive = tmp_path / "a.tgz"
    archive.write_bytes(tarball(_good()))
    stop = threading.Event()
    stop.set()
    with pytest.raises(CopyError, match="stopped") as raised:
        extract_archive(archive, tmp_path / "tree", SMALL, stop)
    assert raised.value.kind == "stopped"


# ── a stand-in for GitHub ─────────────────────────────────────────────────────────────────────────────────────────


@dataclass
class Fake:
    """What the two servers answer (``api``: the REST API, ``dl``: the download host) and what reached them."""

    api: str = ""
    dl: str = ""
    archive: bytes = b""
    api_requests: list[tuple[str, str | None]] = field(default_factory=list)
    dl_requests: list[tuple[str, str | None]] = field(default_factory=list)
    gate: threading.Event | None = None
    #: A path (below ``/repos/``) mapped to what it answers instead of the redirect: (status, headers, body).
    answers: dict[str, tuple[int, dict[str, str], bytes]] = field(default_factory=dict)


def _handler(fake: Fake, role: str) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:  # silence
            pass

        def do_GET(self) -> None:
            auth = self.headers.get("Authorization")
            if role == "dl":
                fake.dl_requests.append((self.path, auth))
                self._send(200, {"Content-Type": "application/x-gzip"}, fake.archive)
                return
            fake.api_requests.append((self.path, auth))
            if fake.gate is not None:
                fake.gate.wait(10)
            if auth == "Bearer bad":
                self._send(401, {}, b'{"message":"Bad credentials"}')
            elif (found := fake.answers.get(self.path)) is not None:
                self._send(*found)
            elif "/nothing/" in self.path:
                self._send(404, {}, b'{"message":"Not Found"}')
            else:
                self._send(302, {"Location": f"{fake.dl}/codeload{self.path}"}, b"")

        def _send(self, status: int, headers: dict[str, str], body: bytes) -> None:
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


@contextmanager
def github(archive: bytes) -> Iterator[Fake]:
    fake = Fake(archive=archive)
    servers = [ThreadingHTTPServer(("127.0.0.1", 0), _handler(fake, r)) for r in ("api", "dl")]
    fake.api = f"http://127.0.0.1:{servers[0].server_address[1]}"
    fake.dl = f"http://127.0.0.1:{servers[1].server_address[1]}"
    threads = [
        threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        for s in servers
    ]
    for thread in threads:
        thread.start()
    try:
        yield fake
    finally:
        if fake.gate is not None:
            fake.gate.set()
        for server in servers:
            server.shutdown()
            server.server_close()


def _copies(tmp_path: Path, fake: Fake, token: str = "ghp_secret", **more: object) -> Copies:
    return Copies(
        tmp_path / "github-copies",
        token,
        base_url=fake.api,
        allow_private=True,
        limits=more.pop("limits", SMALL),  # type: ignore[arg-type]
        **more,  # type: ignore[arg-type]
    )


def _left(tmp_path: Path) -> set[str]:
    root = tmp_path / "github-copies"
    return {str(p.relative_to(root)) for p in root.rglob("*")} if root.exists() else set()


# ── the download ──────────────────────────────────────────────────────────────────────────────────────────────────


async def test_the_archive_of_the_default_branch_is_fetched_and_the_token_stays_on_the_api(
    tmp_path: Path,
) -> None:
    with github(tarball(_good())) as fake:
        copies = _copies(tmp_path, fake)
        copy = await copies.get("octo", "hello", "")
    assert fake.api_requests == [("/repos/octo/hello/tarball", "Bearer ghp_secret")]
    assert [p for p, _ in fake.dl_requests] == ["/codeload/repos/octo/hello/tarball"]
    assert fake.dl_requests[0][1] is None, "the token is not sent to the download address"
    assert (copy.root / "src/app.css").read_text() == ".a { color: red; }\n"
    assert copy.files["README.md"] == 14
    assert copy.ref == "" and copy.owner == "octo" and copy.repo == "hello"
    copies.close()


async def test_a_ref_goes_into_the_address(tmp_path: Path) -> None:
    with github(tarball(_good())) as fake:
        copies = _copies(tmp_path, fake)
        await copies.get("octo", "hello", "feature/x y")
    assert fake.api_requests[0][0] == "/repos/octo/hello/tarball/feature/x%20y"
    copies.close()


@pytest.mark.parametrize(
    ("status", "kind", "match"),
    [
        (404, "not_found", "not found, or the token cannot see it"),
        (401, "refused", "did not accept the token"),
        (403, "refused", "refused the download"),
    ],
)
async def test_what_github_refuses_is_said_in_a_sentence(
    tmp_path: Path, status: int, kind: str, match: str
) -> None:
    with github(tarball(_good())) as fake:
        fake.answers["/repos/octo/hello/tarball"] = (status, {}, b'{"message":"x"}')
        copies = _copies(tmp_path, fake)
        with pytest.raises(CopyError, match=match) as raised:
            await copies.get("octo", "hello", "")
    assert raised.value.kind == kind
    assert "ghp_secret" not in str(raised.value)
    copies.close()
    assert _left(tmp_path) == set()


async def test_a_token_that_is_refused_is_a_sentence(tmp_path: Path) -> None:
    with github(tarball(_good())) as fake:
        copies = _copies(tmp_path, fake, token="bad")
        with pytest.raises(CopyError, match="did not accept the token") as raised:
            await copies.get("octo", "hello", "")
    assert raised.value.kind == "refused"
    copies.close()


async def test_a_redirect_to_another_origin_does_not_carry_the_token(tmp_path: Path) -> None:
    with github(tarball(_good())) as fake:
        copies = _copies(tmp_path, fake)
        await copies.get("octo", "hello", "")
    assert all(auth is None for _, auth in fake.dl_requests)
    copies.close()


async def test_a_redirect_to_the_same_origin_keeps_the_token(tmp_path: Path) -> None:
    with github(tarball(_good())) as fake:
        fake.answers["/repos/octo/hello/tarball"] = (
            302,
            {"Location": f"{fake.api}/elsewhere/a.tgz"},
            b"",
        )
        fake.answers["/elsewhere/a.tgz"] = (200, {}, fake.archive)
        copies = _copies(tmp_path, fake)
        await copies.get("octo", "hello", "")
    assert fake.api_requests[-1] == ("/elsewhere/a.tgz", "Bearer ghp_secret")
    copies.close()


@pytest.mark.parametrize("target", ["file:///etc/passwd", "ftp://example.com/a.tgz"])
async def test_a_redirect_to_a_place_that_is_not_http_is_not_followed(
    tmp_path: Path, target: str
) -> None:
    with github(tarball(_good())) as fake:
        fake.answers["/repos/octo/hello/tarball"] = (302, {"Location": target}, b"")
        copies = _copies(tmp_path, fake)
        with pytest.raises(CopyError, match="redirect") as raised:
            await copies.get("octo", "hello", "")
    assert raised.value.kind == "network"
    copies.close()


async def test_a_chain_of_redirects_ends(tmp_path: Path) -> None:
    with github(tarball(_good())) as fake:
        for n in range(10):
            fake.answers[f"/hop{n}"] = (302, {"Location": f"{fake.api}/hop{n + 1}"}, b"")
        fake.answers["/repos/octo/hello/tarball"] = (302, {"Location": f"{fake.api}/hop0"}, b"")
        copies = _copies(tmp_path, fake)
        with pytest.raises(CopyError, match="too many redirects"):
            await copies.get("octo", "hello", "")
    copies.close()


async def test_a_download_over_its_cap_ends_the_copy(tmp_path: Path) -> None:
    big = tarball([Member(f"{TOP}/r.bin", bytes(range(256)) * 700)], gz=True)
    limits = CopyLimits(
        download_bytes=1000, extracted_bytes=10**7, files=50, file_bytes=10**7, seconds=10
    )
    assert len(big) > 1000
    with github(big) as fake:
        copies = _copies(tmp_path, fake, limits=limits)
        with pytest.raises(CopyError, match="larger than 1000 bytes") as raised:
            await copies.get("octo", "hello", "")
    assert raised.value.kind == "too_big"
    copies.close()
    assert _left(tmp_path) == set()


async def test_a_server_that_does_not_answer_ends_in_the_time_limit(tmp_path: Path) -> None:
    limits = CopyLimits(
        download_bytes=10**6, extracted_bytes=10**6, files=50, file_bytes=10**5, seconds=0.4
    )
    with github(tarball(_good())) as fake:
        fake.gate = threading.Event()
        copies = _copies(tmp_path, fake, limits=limits)
        with pytest.raises(CopyError, match="did not finish within") as raised:
            await copies.get("octo", "hello", "")
    assert raised.value.kind == "network"
    copies.close()


async def test_a_server_that_is_not_there_is_a_sentence(tmp_path: Path) -> None:
    with github(tarball(_good())) as fake:
        pass  # the servers are shut down
    copies = _copies(tmp_path, fake)
    with pytest.raises(CopyError, match="download failed") as raised:
        await copies.get("octo", "hello", "")
    assert raised.value.kind == "network"
    copies.close()


# ── the copies of a run ───────────────────────────────────────────────────────────────────────────────────────────


async def test_the_same_repository_is_fetched_once_even_when_asked_at_the_same_time(
    tmp_path: Path,
) -> None:
    with github(tarball(_good())) as fake:
        copies = _copies(tmp_path, fake)
        first, second, third = await asyncio.gather(
            copies.get("octo", "hello", ""),
            copies.get("Octo", "Hello", ""),
            copies.get("octo", "hello", ""),
        )
    assert first is second is third
    assert len(fake.api_requests) == 1
    copies.close()


async def test_another_repository_or_ref_gets_a_copy_of_its_own(tmp_path: Path) -> None:
    with github(tarball(_good())) as fake:
        copies = _copies(tmp_path, fake)
        one = await copies.get("octo", "hello", "")
        two = await copies.get("octo", "other", "")
        three = await copies.get("octo", "hello", "v1")
    assert len({one.root, two.root, three.root}) == 3
    assert len(fake.api_requests) == 3
    copies.close()


async def test_a_run_makes_at_most_three_copies(tmp_path: Path) -> None:
    with github(tarball(_good())) as fake:
        copies = _copies(tmp_path, fake)
        for name in ("a", "b", "c"):
            await copies.get("octo", name, "")
        with pytest.raises(CopyError, match="at most 3") as raised:
            await copies.get("octo", "d", "")
    assert raised.value.kind == "limit"
    assert len(fake.api_requests) == 3
    copies.close()


async def test_a_failure_is_not_asked_again_in_the_run(tmp_path: Path) -> None:
    with github(tarball(_good())) as fake:
        copies = _copies(tmp_path, fake)
        for _ in range(3):
            with pytest.raises(CopyError, match="not found"):
                await copies.get("octo", "nothing", "")
    assert len(fake.api_requests) == 1
    copies.close()


async def test_the_copy_is_gone_after_a_success(tmp_path: Path) -> None:
    with github(tarball(_good())) as fake:
        copies = _copies(tmp_path, fake)
        copy = await copies.get("octo", "hello", "")
        assert copy.root.is_dir() and _left(tmp_path)
        copies.close()
    assert _left(tmp_path) == set()
    assert not (tmp_path / "github-copies").exists() or not list(
        (tmp_path / "github-copies").iterdir()
    )


async def test_the_copy_is_gone_after_a_failure_in_the_archive(tmp_path: Path) -> None:
    data = tarball([Member(f"{TOP}/a.txt", b"x" * 5000)])
    with github(data[: len(data) // 2]) as fake:
        copies = _copies(tmp_path, fake)
        with pytest.raises(CopyError):
            await copies.get("octo", "hello", "")
        copies.close()
    assert _left(tmp_path) == set()


async def test_the_copy_is_gone_after_a_stop_in_the_middle_of_the_download(
    tmp_path: Path,
) -> None:
    with github(tarball(_good())) as fake:
        fake.gate = threading.Event()
        copies = _copies(tmp_path, fake)
        task = asyncio.create_task(copies.get("octo", "hello", ""))
        for _ in range(100):
            if fake.api_requests:
                break
            await asyncio.sleep(0.02)
        assert fake.api_requests, "the download had begun"
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        copies.close()
    assert _left(tmp_path) == set()


async def test_close_is_safe_to_call_twice_and_before_any_copy(tmp_path: Path) -> None:
    copies = Copies(tmp_path / "github-copies", "t", limits=SMALL)
    copies.close()
    copies.close()
    assert not (tmp_path / "github-copies").exists()


async def test_after_close_no_copy_is_made(tmp_path: Path) -> None:
    with github(tarball(_good())) as fake:
        copies = _copies(tmp_path, fake)
        copies.close()
        with pytest.raises(CopyError, match="closed"):
            await copies.get("octo", "hello", "")
    assert fake.api_requests == []


async def test_all_copies_together_may_not_pass_the_disk_limit(tmp_path: Path) -> None:
    with github(tarball(_good())) as fake:
        first = _copies(tmp_path, fake, disk_bytes=60)
        one = await first.get("octo", "hello", "")  # 44 bytes
        assert one.root.is_dir()
        second = Copies(
            tmp_path / "other",
            "ghp_secret",
            base_url=fake.api,
            allow_private=True,
            limits=SMALL,
            disk_bytes=60,
            disk=first.disk,
        )
        with pytest.raises(CopyError, match="together") as raised:
            await second.get("octo", "hello", "")
        assert raised.value.kind == "disk"
        first.close()
        assert first.disk.used == 0, "closing gives the room back"
        await second.get("octo", "hello", "")
        second.close()


# ── the sweeper ───────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_sweeper_removes_what_a_crash_left(tmp_path: Path) -> None:
    root = tmp_path / "github-copies"
    (root / "run-aaa/c1/tree/src").mkdir(parents=True)
    (root / "run-aaa/c1/tree/src/x.py").write_text("x")
    (root / "run-bbb").mkdir()
    (root / "stray.txt").write_text("x")
    assert sweep(root) == 2
    assert root.exists() and list(root.iterdir()) == []


def test_the_sweeper_does_not_follow_a_link_out_of_the_directory(tmp_path: Path) -> None:
    root = tmp_path / "github-copies"
    root.mkdir()
    outside = tmp_path / "precious"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    (root / "run-x").symlink_to(outside, target_is_directory=True)
    sweep(root)
    assert (outside / "keep.txt").read_text() == "keep"
    assert not (root / "run-x").exists()


def test_the_sweeper_is_quiet_when_there_is_nothing(tmp_path: Path) -> None:
    assert sweep(tmp_path / "nothing-here") == 0


def test_a_failure_to_remove_does_not_stop_the_sweeper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "github-copies"
    (root / "run-a").mkdir(parents=True)
    (root / "run-b").mkdir()
    import shutil

    real = shutil.rmtree
    seen: list[str] = []

    def failing(path: object, *args: object, **kwargs: object) -> None:
        seen.append(Path(str(path)).name)
        if Path(str(path)).name == "run-a":
            raise OSError("busy")
        real(path, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("openartifact.agents.github_copy.shutil.rmtree", failing)
    assert sweep(root) == 1
    assert sorted(seen) == ["run-a", "run-b"]


def test_the_application_sweeps_the_copies_a_crash_left_when_it_starts(
    migrated_settings: Settings,
) -> None:
    root = migrated_settings.data_dir / "github-copies"
    (root / "run-crashed/c1/tree").mkdir(parents=True)
    (root / "run-crashed/c1/tree/leftover.py").write_text("x")
    with TestClient(_create_app(migrated_settings)):
        assert list(root.iterdir()) == []
