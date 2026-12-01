"""The sync of the handbook from the repository (card #283): the service (``sync``) against injected fetches and archives built from
fixture pages, the checks of repository and branch, and the guarded request against a local fake server. No real network."""

from __future__ import annotations

import asyncio
import gzip
import io
import sqlite3
import tarfile
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from openartifact.config import Settings
from openartifact.handbook import store, sync
from openartifact.handbook.fetch import guarded_fetch
from openartifact.handbook.sync import Download, FetchError, SettingsError, SyncResult, SyncSettings
from tests.handbook_sync_support import (
    PATH,
    TOP,
    archive,
    fake_codeload,
    page,
    pages,
    raw_member,
    symlink,
)


@pytest.fixture
def conn(migrated_settings: Settings) -> Iterator[sqlite3.Connection]:
    path = migrated_settings.data_dir / migrated_settings.database_filename
    with closing(
        sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    ) as connection:
        yield connection


class Server:
    """An injected fetch that serves ``body`` with an ETag and counts the requests, like codeload does."""

    def __init__(self, body: bytes, etag: str = '"v1"') -> None:
        self.body, self.etag = body, etag
        self.calls: list[tuple[str, str | None]] = []

    async def __call__(self, url: str, etag: str | None, limit: int) -> Download:
        self.calls.append((url, etag))
        if etag == self.etag:
            return Download(304, self.etag, b"")
        return Download(200, self.etag, self.body)


def run(conn: sqlite3.Connection, fetch: object, **changes: object) -> SyncResult:
    settings = SyncSettings(**{"repository": "MichaOro/openArtifact", "ref": "main", **changes})  # type: ignore[arg-type]
    return asyncio.run(sync.sync(conn, settings, fetch))  # type: ignore[arg-type]


def ids(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT id FROM handbook_pages ORDER BY id")]


def filled(conn: sqlite3.Connection) -> SyncResult:
    result = run(conn, Server(archive(pages())))
    assert result.status == "updated", result.error
    return result


def test_the_first_sync_fills_the_table_and_the_index_finds_a_page(
    conn: sqlite3.Connection, migrated_settings: Settings
) -> None:
    result = filled(conn)
    assert (result.pages, result.source_version, result.source_ref) == (3, "0.2.0", "main")
    assert result.etag == '"v1"' and result.error is None
    assert ids(conn) == ["explicit", "getting-started", "index"]
    db = store.DbHandbook(migrated_settings.data_dir / migrated_settings.database_filename)
    hits = db.search("zebra")
    assert [p.id for p, _ in hits] == ["getting-started"]
    row = conn.execute("SELECT source, source_version, source_ref FROM handbook_pages LIMIT 1")
    assert row.fetchone() == ("repository", "0.2.0", "main")


def test_the_url_is_the_fixed_host_over_https_and_the_request_is_conditional(
    conn: sqlite3.Connection,
) -> None:
    server = Server(archive(pages()))
    run(conn, server, repository="a-b/c.d", ref="release/1.x")
    assert server.calls[0] == (
        "https://codeload.github.com/a-b/c.d/tar.gz/refs/heads/release/1.x",
        None,
    )


def test_the_second_sync_with_the_etag_is_up_to_date_and_writes_nothing(
    conn: sqlite3.Connection,
) -> None:
    server = Server(archive(pages()))
    first = run(conn, server)
    before = conn.execute(
        "SELECT id, fetched_at, sha256 FROM handbook_pages ORDER BY id"
    ).fetchall()
    conn.execute(
        "CREATE TEMP TRIGGER no_write BEFORE INSERT ON handbook_pages BEGIN SELECT RAISE(ABORT, 'written'); END"
    )
    second = run(conn, server, etag=first.etag)
    assert server.calls[1][1] == '"v1"'
    assert (second.status, second.pages, second.source_version) == ("up_to_date", 3, "0.2.0")
    assert second.error is None
    after = conn.execute("SELECT id, fetched_at, sha256 FROM handbook_pages ORDER BY id").fetchall()
    assert after == before


def test_an_empty_table_is_filled_even_with_an_etag(conn: sqlite3.Connection) -> None:
    server = Server(archive(pages()))
    result = run(conn, server, etag='"v1"')
    assert server.calls == [(server.calls[0][0], None)]  # no If-None-Match for an empty table
    assert result.status == "updated"


def test_a_changed_archive_replaces_the_set(conn: sqlite3.Connection) -> None:
    filled(conn)
    changed = pages({"new-page.md": page("new-page", "New", "Brand new.", 3)}, version="0.3.0")
    del changed["explicit.md"]
    server = Server(archive(changed), etag='"v2"')
    result = run(conn, server, etag='"v1"')
    assert (result.status, result.pages, result.source_version) == ("updated", 3, "0.3.0")
    assert result.etag == '"v2"'
    assert ids(conn) == ["getting-started", "index", "new-page"]


def failing(conn: sqlite3.Connection, body: bytes, *words: str, **changes: object) -> SyncResult:
    """A sync that fails with every one of ``words`` in its reason, and leaves the set of ``filled`` as it was."""
    if not ids(conn):
        filled(conn)
    before = conn.execute("SELECT * FROM handbook_pages ORDER BY id").fetchall()
    result = run(conn, Server(body, etag='"v9"'), etag='"v1"', **changes)
    assert result.status == "failed" and result.error, result
    assert result.etag is None
    for word in words:
        assert word in result.error
    assert conn.execute("SELECT * FROM handbook_pages ORDER BY id").fetchall() == before
    return result


def test_an_invalid_page_names_its_file_and_keeps_the_old_set(conn: sqlite3.Connection) -> None:
    broken = pages({"broken.md": "---\nid: broken\ntitle: Broken\n---\nno summary\n"})
    failing(conn, archive(broken), "broken.md", "summary")


def test_a_missing_index_keeps_the_old_set(conn: sqlite3.Connection) -> None:
    without = pages()
    del without["index.md"]
    failing(conn, archive(without), "index.md", "missing")


def test_a_duplicate_id_keeps_the_old_set(conn: sqlite3.Connection) -> None:
    # the second file has another name, so the check "id equals the file name" fires first for a copy; a nested copy keeps the stem
    twice = pages({"more/explicit.md": page("explicit", "Again", "Twice.", 5)})
    failing(conn, archive(twice), "explicit", "also used")


def test_an_archive_over_the_limit_is_refused(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = archive(pages())
    filled(conn)
    monkeypatch.setattr(sync, "ARCHIVE_MAX_BYTES", len(body) - 1)
    failing(conn, body, "larger than the limit")


def test_a_truncated_download_is_refused_as_too_large(conn: sqlite3.Connection) -> None:
    filled(conn)

    async def cut(url: str, etag: str | None, limit: int) -> Download:
        return Download(200, '"v9"', b"x" * 10, truncated=True)

    result = run(conn, cut)
    assert result.status == "failed" and "larger than the limit of 64 MiB" in (result.error or "")
    assert len(ids(conn)) == 3


def test_a_file_over_512_kib_is_refused(conn: sqlite3.Connection) -> None:
    big = pages({"big.md": page("big", "Big", "x" * (512 * 1024 + 1), 4)})
    failing(conn, archive(big), "big.md", "512 KiB")


def test_a_path_with_dot_dot_refuses_the_archive(conn: sqlite3.Connection) -> None:
    evil = archive(pages(), members=raw_member(f"{TOP}/docs/handbook/../../../evil.md"))
    failing(conn, evil, "unsafe path")
    absolute = archive(pages(), members=raw_member("/etc/evil.md"))
    failing(conn, absolute, "unsafe path")


def test_a_link_inside_the_handbook_refuses_the_archive_and_one_outside_is_ignored(
    conn: sqlite3.Connection,
) -> None:
    failing(
        conn,
        archive(pages(), members=symlink(f"{TOP}/docs/handbook/link.md")),
        "link.md",
        "link or a special file",
    )
    outside = archive(pages(), members=symlink(f"{TOP}/README.md", "docs/x.md"))
    result = run(conn, Server(outside, etag='"v3"'))
    assert result.status == "updated" and result.pages == 3


def test_only_md_files_below_the_handbook_are_read(
    conn: sqlite3.Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    elsewhere = tmp_path / "cwd"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    mixed = archive(
        pages(
            {
                "notes.txt": "not a page",
                "image.png": b"\x89PNG",
                "sub/deep.md": page("deep", "Deep", "Nested.", 6),
            }
        ),
        others={
            "README.md": b"# not a handbook page, no front matter",
            "docs/other.md": b"no front matter either",
            "docs/handbook-extra/x.md": b"nor this",
            "src/handbook.md": b"nor this",
        },
    )
    result = run(conn, Server(mixed))
    assert result.status == "updated", result.error
    assert ids(conn) == ["deep", "explicit", "getting-started", "index"]
    assert list(elsewhere.iterdir()) == []  # nothing was extracted anywhere


def test_more_than_500_files_are_refused(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    filled(conn)
    monkeypatch.setattr(sync, "FILES_MAX", 2)
    failing(conn, archive(pages()), "more than 2 files")


def test_an_archive_that_unpacks_to_too_much_is_refused(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    filled(conn)
    monkeypatch.setattr(sync, "UNPACKED_MAX_BYTES", 4096)
    padded = archive(pages(), others={"big.bin": b"0" * 100_000})
    failing(conn, padded, "unpacks to more than")


def test_a_second_top_directory_and_a_bad_file_are_refused(conn: sqlite3.Connection) -> None:
    failing(conn, archive(pages(), members=raw_member("elsewhere/x.md")), "more than one top")
    failing(conn, b"this is not an archive", "not a valid archive")
    plain = io.BytesIO()
    with tarfile.open(fileobj=plain, mode="w"):
        pass
    failing(conn, gzip.compress(plain.getvalue()), "index.md", "missing")
    latin = {**pages(), "latin.md": b"---\nid: latin\n---\n\xe9"}
    failing(conn, archive(latin), "latin.md", "UTF-8")


def test_the_commit_of_the_archive_is_part_of_the_source_ref(conn: sqlite3.Connection) -> None:
    sha = "0123456789abcdef0123456789abcdef01234567"
    result = run(conn, Server(archive(pages(), top=f"openArtifact-{sha}")))
    assert result.source_ref == "main@0123456"
    assert conn.execute("SELECT DISTINCT source_ref FROM handbook_pages").fetchall() == [
        ("main@0123456",)
    ]


def test_a_network_error_a_404_and_a_server_error_keep_the_old_set(
    conn: sqlite3.Connection,
) -> None:
    filled(conn)
    before = conn.execute("SELECT * FROM handbook_pages ORDER BY id").fetchall()

    async def down(url: str, etag: str | None, limit: int) -> Download:
        raise FetchError("the repository could not be reached (ConnectError)")

    async def boom(url: str, etag: str | None, limit: int) -> Download:
        raise RuntimeError("internal detail")

    async def status(code: int) -> Download:
        return Download(code, None, b"")

    async def not_found(url: str, etag: str | None, limit: int) -> Download:
        return await status(404)

    async def broken(url: str, etag: str | None, limit: int) -> Download:
        return await status(503)

    assert "could not be reached" in (run(conn, down).error or "")
    unexpected = run(conn, boom)
    assert unexpected.status == "failed" and "RuntimeError" in (unexpected.error or "")
    assert "internal detail" not in (unexpected.error or "")
    missing = run(conn, not_found)
    assert missing.status == "failed" and "not found" in (missing.error or "")
    assert "status 503" in (run(conn, broken).error or "")
    assert conn.execute("SELECT * FROM handbook_pages ORDER BY id").fetchall() == before


def test_the_timeout_is_a_failure_with_a_reason(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sync, "TIMEOUT_SECONDS", 0.05)

    async def slow(url: str, etag: str | None, limit: int) -> Download:
        await asyncio.sleep(5)
        return Download(200, None, b"")

    result = run(conn, slow)
    assert result.status == "failed" and "did not answer" in (result.error or "")


def test_a_failing_write_rolls_back_the_old_set_stays(conn: sqlite3.Connection) -> None:
    filled(conn)
    conn.execute(
        "CREATE TEMP TRIGGER stop BEFORE INSERT ON handbook_pages WHEN new.id = 'explicit' "
        "BEGIN SELECT RAISE(ABORT, 'stop'); END"
    )
    changed = pages(version="0.9.0")
    result = run(conn, Server(archive(changed), etag='"v7"'))
    assert result.status == "failed" and "could not be stored" in (result.error or "")
    assert conn.execute("SELECT DISTINCT source_version FROM handbook_pages").fetchall() == [
        ("0.2.0",)
    ]
    assert len(ids(conn)) == 3


@pytest.mark.parametrize("repository", ["owner/name", "a.b_c-d/e.f", "A1/b2"])
def test_a_repository_is_owner_slash_name(repository: str) -> None:
    assert sync.check_repository(f" {repository} ") == repository


@pytest.mark.parametrize(
    "repository",
    [
        "",
        "name",
        "a/b/c",
        "../x",
        "x/..",
        "./x",
        "a b/c",
        "a/b?x=1",
        "a/b#",
        "http://evil/x/y",
        "a@evil.com/b",
        "ä/b",
    ],
)
def test_a_bad_repository_is_refused(repository: str) -> None:
    with pytest.raises(SettingsError, match="Repository"):
        sync.check_repository(repository)


@pytest.mark.parametrize("ref", ["main", "release/1.2", "v1.0.0", "feat/x_y-z"])
def test_a_branch_is_a_safe_name(ref: str) -> None:
    assert sync.check_ref(ref) == ref


@pytest.mark.parametrize(
    "ref",
    [
        "",
        "-x",
        "a..b",
        "../main",
        "a//b",
        "/a",
        "a/",
        ".hidden",
        "a/.b",
        "x.lock",
        "a b",
        "a?b",
        "a#b",
        "a%2e",
        "x" * 101,
        "a\\b",
        "a:b",
    ],
)
def test_a_bad_branch_is_refused(ref: str) -> None:
    with pytest.raises(SettingsError, match="Branch"):
        sync.check_ref(ref)


def test_a_bad_setting_makes_a_failed_result_without_a_request(conn: sqlite3.Connection) -> None:
    server = Server(archive(pages()))
    result = run(conn, server, repository="../x/y")
    assert result.status == "failed" and "Repository" in (result.error or "")
    assert server.calls == []


def test_the_host_cannot_be_chosen_by_the_settings() -> None:
    # no setting takes a host or a scheme: whatever a user types is checked as owner/name and branch and put behind the fixed host
    for hostile in ("evil.com:443/x", "x@evil.com/y", "https://evil.com/x/y", "//evil.com/x"):
        with pytest.raises(SettingsError):
            sync.archive_url(hostile, "main")
    # a host-like owner is only a name behind the fixed host
    assert sync.archive_url("evil.com/x", "main") == (
        "https://codeload.github.com/evil.com/x/tar.gz/refs/heads/main"
    )
    assert sync.archive_url("a/b", "main").startswith("https://codeload.github.com/a/b/")


def test_the_guarded_request_sends_the_etag_and_reads_the_archive_from_a_fake_server(
    conn: sqlite3.Connection,
) -> None:
    body = archive(pages())
    with fake_codeload(body) as server:
        fetch = guarded_fetch(allow_private=True)
        first = run(conn, fetch, base=server.base)
        assert first.status == "updated" and first.etag == server.etag
        second = run(conn, fetch, base=server.base, etag=first.etag)
        assert second.status == "up_to_date"
        assert server.requests == [(PATH, None), (PATH, '"v1"')]
        server.status = 404
        gone = run(conn, fetch, base=server.base)
        assert gone.status == "failed" and "not found" in (gone.error or "")
        server.status = None
    assert len(ids(conn)) == 3


def test_the_guarded_request_refuses_a_private_address_without_the_test_switch(
    conn: sqlite3.Connection,
) -> None:
    with fake_codeload(archive(pages())) as server:
        result = run(conn, guarded_fetch(), base=server.base)
        assert result.status == "failed" and "could not be reached" in (result.error or "")
        assert server.requests == []  # the vetting stops it before any connection


def test_the_guarded_request_does_not_follow_a_redirect(conn: sqlite3.Connection) -> None:
    with fake_codeload(archive(pages())) as server:
        server.status = 302
        result = run(conn, guarded_fetch(allow_private=True), base=server.base)
        assert result.status == "failed" and "status 302" in (result.error or "")
