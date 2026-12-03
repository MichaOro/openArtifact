"""Key rotation (SA-07) and backup and restore (SA-15): the maintenance commands of the security remediation (WP-08)."""

from __future__ import annotations

import asyncio
import contextlib
import io
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import maintenance
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.credentials.crypto import decrypt, encrypt
from openartifact.credentials.store import SecretResolveError, SecretStore
from openartifact.database import create_engine_for
from tests.helpers import bare_settings

OLD_KEY = "old-secret-key-0123456789abcdef0123"
NEW_KEY = "new-secret-key-fedcba9876543210fedc"
TOKEN = "maintenance-token-0123456789abcdef"


def _settings(base: Settings, **changes: Any) -> Settings:
    return base.model_copy(update={"api_token": TOKEN, **changes})


def _store_with_old_key(
    settings: Settings, name: str = "API_KEY", value: str = "the-value-123"
) -> None:
    with TestClient(_create_app(_settings(settings, secret_key=OLD_KEY))) as client:
        put = client.put(
            f"/api/secrets/{name}",
            json={"value": value},
            headers={"Authorization": f"Bearer {TOKEN}"},
        )
        assert put.status_code == 201, put.text


def _resolve(settings: Settings, names: list[str]) -> dict[str, str]:
    async def run() -> dict[str, str]:
        engine = create_engine_for(settings)
        from sqlalchemy.ext.asyncio import async_sessionmaker

        try:
            return await SecretStore(async_sessionmaker(engine), settings).resolve(names)
        finally:
            await engine.dispose()

    return asyncio.run(run())


def _blob(settings: Settings, name: str) -> bytes:
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        return db.execute("SELECT value FROM secrets WHERE name = ?", (name,)).fetchone()[0]  # type: ignore[no-any-return]


@contextlib.contextmanager
def _held_by_another_process(data_dir: Path) -> Iterator[None]:
    """The data directory's lock held by another process, as a running application holds it (the lock is per process)."""
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys, time; from pathlib import Path; from openartifact import process_lock\n"
            "with process_lock.hold(Path(sys.argv[1])):\n    print('held', flush=True); time.sleep(60)",
            str(data_dir),
        ],
        stdout=subprocess.PIPE,
        cwd=Path(__file__).resolve().parent.parent,
    )
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == b"held"
        yield
    finally:
        holder.kill()
        holder.wait()
        if holder.stdout is not None:
            holder.stdout.close()


# ── SA-07: rotation of the secret key ───────────────────────────────────────────────────────────


def test_a_new_key_with_the_old_one_listed_keeps_every_credential_readable(
    migrated_settings: Settings,
) -> None:
    _store_with_old_key(migrated_settings)
    rotated = _settings(migrated_settings, secret_key=NEW_KEY, secret_keys_previous=OLD_KEY)
    assert _resolve(rotated, ["API_KEY"]) == {"API_KEY": "the-value-123"}
    without = _settings(migrated_settings, secret_key=NEW_KEY)
    with pytest.raises(SecretResolveError, match="cannot be read"):
        _resolve(without, ["API_KEY"])


def test_rekey_writes_every_value_with_the_new_key_so_the_old_one_can_go(
    migrated_settings: Settings,
) -> None:
    _store_with_old_key(migrated_settings, "API_KEY")
    _store_with_old_key(migrated_settings, "OTHER", "second-value-456")
    rotated = _settings(migrated_settings, secret_key=NEW_KEY, secret_keys_previous=OLD_KEY)
    report = maintenance.rekey(rotated)
    assert (report.rewritten, report.current, report.unreadable) == (2, 0, [])
    assert decrypt(NEW_KEY, "API_KEY", _blob(rotated, "API_KEY")) == "the-value-123"
    only_new = _settings(migrated_settings, secret_key=NEW_KEY)
    assert _resolve(only_new, ["API_KEY", "OTHER"]) == {
        "API_KEY": "the-value-123",
        "OTHER": "second-value-456",
    }
    again = maintenance.rekey(only_new)
    assert (again.rewritten, again.current) == (0, 2)


def test_rekey_names_a_value_no_key_opens_and_leaves_it(migrated_settings: Settings) -> None:
    _store_with_old_key(migrated_settings)
    with sqlite3.connect(migrated_settings.data_dir / migrated_settings.database_filename) as db:
        db.execute(
            "UPDATE secrets SET value = ? WHERE name = 'API_KEY'",
            (encrypt("a-key-nobody-has-" + "x" * 20, "API_KEY", "v"),),
        )
    before = _blob(migrated_settings, "API_KEY")
    report = maintenance.rekey(
        _settings(migrated_settings, secret_key=NEW_KEY, secret_keys_previous=OLD_KEY)
    )
    assert report.unreadable == ["API_KEY"] and _blob(migrated_settings, "API_KEY") == before
    assert maintenance.main("rekey", [], _settings(migrated_settings, secret_key=NEW_KEY)) == 1


def test_rekey_does_not_run_beside_the_application(migrated_settings: Settings) -> None:
    settings = _settings(migrated_settings, secret_key=NEW_KEY)
    with _held_by_another_process(settings.data_dir), pytest.raises(Exception, match="in use"):
        maintenance.rekey(settings)


def test_rekey_needs_a_key_of_the_operators_own(migrated_settings: Settings) -> None:
    with pytest.raises(maintenance.MaintenanceError, match="OPENARTIFACT_SECRET_KEY"):
        maintenance.rekey(migrated_settings)


# ── SA-15: backup and restore ───────────────────────────────────────────────────────────────────


def test_a_backup_while_writes_go_on_restores_into_a_fresh_directory_with_its_credential_readable(
    migrated_settings: Settings, tmp_path: Path
) -> None:
    settings = _settings(migrated_settings, secret_key=OLD_KEY)
    _store_with_old_key(settings)
    database = settings.data_dir / settings.database_filename
    stop = threading.Event()

    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE writer_probe (n INTEGER)")

    def write() -> None:  # a writer on the live database while the backup runs
        connection = sqlite3.connect(database, timeout=30)
        number = 0
        while not stop.is_set():
            connection.execute("INSERT INTO writer_probe (n) VALUES (?)", (number,))
            connection.commit()
            number += 1
        connection.close()

    writer = threading.Thread(target=write)
    writer.start()
    try:
        target = tmp_path / "backup" / "openartifact.db"
        target.parent.mkdir()
        assert maintenance.backup(settings, str(target)) == target
    finally:
        stop.set()
        writer.join()
    fresh = settings.model_copy(update={"data_dir": tmp_path / "fresh"})
    fresh.data_dir.mkdir()
    assert maintenance.restore(fresh, target) is not None
    with sqlite3.connect(fresh.data_dir / fresh.database_filename) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert _resolve(fresh, ["API_KEY"]) == {"API_KEY": "the-value-123"}  # the same key opens it
    with TestClient(_create_app(fresh)) as client:  # the restored file starts
        assert client.get("/health").status_code == 200


def test_a_backup_to_stdout_leaves_nothing_on_the_data_volume(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    out = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(out))
    before = sorted(p.name for p in migrated_settings.data_dir.iterdir())
    assert maintenance.backup(migrated_settings, "-") is None
    assert sorted(p.name for p in migrated_settings.data_dir.iterdir()) == before
    copy = tmp_path / "copy.db"
    copy.write_bytes(out.getvalue())
    with sqlite3.connect(copy) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


@pytest.mark.parametrize("content", [b"not a database at all", b""])
def test_a_file_that_is_no_sound_database_is_not_restored(
    migrated_settings: Settings, tmp_path: Path, content: bytes
) -> None:
    bad = tmp_path / "bad.db"
    bad.write_bytes(content)
    before = (migrated_settings.data_dir / migrated_settings.database_filename).read_bytes()
    with pytest.raises(maintenance.MaintenanceError):
        maintenance.restore(migrated_settings, bad)
    assert (migrated_settings.data_dir / migrated_settings.database_filename).read_bytes() == before


def test_a_backup_of_a_newer_version_is_refused(
    migrated_settings: Settings, tmp_path: Path
) -> None:
    newer = tmp_path / "newer.db"
    maintenance.backup(migrated_settings, str(newer))
    with sqlite3.connect(newer) as db:
        db.execute("UPDATE alembic_version SET version_num = '9999'")
    with pytest.raises(maintenance.MaintenanceError, match="does not know"):
        maintenance.restore(migrated_settings, newer)


def test_a_restore_does_not_run_beside_the_application(
    migrated_settings: Settings, tmp_path: Path
) -> None:
    copy = tmp_path / "copy.db"
    maintenance.backup(migrated_settings, str(copy))
    with (
        _held_by_another_process(migrated_settings.data_dir),
        pytest.raises(Exception, match="in use"),
    ):
        maintenance.restore(migrated_settings, copy)


def test_a_backup_does_not_overwrite_a_file(migrated_settings: Settings, tmp_path: Path) -> None:
    existing = tmp_path / "x.db"
    existing.write_bytes(b"keep me")
    with pytest.raises(maintenance.MaintenanceError, match="exists"):
        maintenance.backup(migrated_settings, str(existing))
    assert existing.read_bytes() == b"keep me"


def test_the_command_line_names_its_usage(capsys: pytest.CaptureFixture[str]) -> None:
    assert maintenance.main("nope", [], bare_settings()) == 2
    assert "usage: openartifact" in capsys.readouterr().err


def test_a_backup_file_is_readable_by_its_owner_only(
    migrated_settings: Settings, tmp_path: Path
) -> None:
    target = tmp_path / "b.db"
    maintenance.backup(migrated_settings, str(target))
    assert target.stat().st_mode & 0o777 == 0o600


def test_a_restore_ends_every_session_of_the_backup_and_names_the_active_tokens(
    migrated_settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The independent review: a sign-out or a revocation made after the backup must not come back with it."""
    settings = _settings(migrated_settings, secret_key=OLD_KEY)
    with TestClient(_create_app(settings), follow_redirects=False) as client:
        cookie = client.post("/login", data={"token": TOKEN, "next": "/"}).cookies["oa_session"]
        made = client.post(
            "/api/credentials/internal",
            headers={"Authorization": f"Bearer {TOKEN}"},
            json={"type": "api_access_token", "name": "CI_T", "description": ""},
        )
        assert made.status_code == 201
    backup_file = tmp_path / "b.db"
    maintenance.backup(settings, str(backup_file))
    maintenance.restore(settings, backup_file)
    assert "1 managed token(s) of the backup are active again" in capsys.readouterr().err
    with TestClient(_create_app(settings)) as client:
        client.cookies.set("oa_session", cookie)
        assert client.get("/api/tasks").status_code == 401


def test_the_command_runs_a_maintenance_command_and_ignores_other_arguments(
    monkeypatch: pytest.MonkeyPatch, migrated_settings: Settings
) -> None:
    """The full CI run found that the arguments of whatever called main (pytest's, there) were taken as a command."""
    from openartifact import cli

    monkeypatch.setattr(cli, "get_settings", lambda: migrated_settings)
    monkeypatch.setattr(cli, "problem", lambda _: "stop here")
    monkeypatch.setattr(sys, "argv", ["openartifact", "-v", "--tb=short"])
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 2  # the start check, not the usage of the maintenance commands
    ran: list[tuple[str, list[str]]] = []

    def fake(command: str, args: list[str], settings: Settings) -> int:
        ran.append((command, args))
        return 0

    monkeypatch.setattr(maintenance, "main", fake)
    monkeypatch.setattr(sys, "argv", ["openartifact", "backup", "-"])
    with pytest.raises(SystemExit) as done:
        cli.main()
    assert (done.value.code, ran) == (0, [("backup", ["-"])])


# ── what a backup and a restore refuse, and the commands that call them ──────────────────────────


def test_a_backup_of_a_directory_without_a_database_is_refused(
    unmigrated_settings: Settings, tmp_path: Path
) -> None:
    target = tmp_path / "out.db"
    with pytest.raises(maintenance.MaintenanceError, match=r"^There is no database at .*test\.db$"):
        maintenance.backup(unmigrated_settings, str(target))
    assert not target.exists()


def test_a_backup_that_fails_midway_leaves_no_file_behind(
    migrated_settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(path: Path) -> None:
        raise maintenance.MaintenanceError(f"{path} does not pass the integrity check")

    monkeypatch.setattr(maintenance, "_check", broken)
    target = tmp_path / "b.db"
    with pytest.raises(maintenance.MaintenanceError, match="does not pass the integrity check"):
        maintenance.backup(migrated_settings, str(target))
    assert not target.exists()  # a half-made backup would look like a good one


def test_a_file_that_is_not_a_database_is_named_as_such(tmp_path: Path) -> None:
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"this is not a database" * 100)
    with pytest.raises(maintenance.MaintenanceError, match=r"junk\.db is not a SQLite database"):
        maintenance._check(junk)


def test_a_restore_from_a_file_that_is_not_there_is_refused(
    migrated_settings: Settings, tmp_path: Path
) -> None:
    with pytest.raises(maintenance.MaintenanceError, match=r"^There is no file at .*missing\.db$"):
        maintenance.restore(migrated_settings, tmp_path / "missing.db")


def test_the_backup_command_says_where_the_backup_is_and_the_restore_command_which_revision(
    migrated_settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "b.db"
    assert maintenance.main("backup", [str(target)], migrated_settings) == 0
    assert f"backup written and checked: {target}" in capsys.readouterr().err
    assert maintenance.main("restore", [str(target)], migrated_settings) == 0
    said = capsys.readouterr().err
    assert said.startswith("restored (revision ") and "the next start migrates it forward" in said


def test_the_rekey_command_counts_what_it_rewrote_and_what_was_already_current(
    migrated_settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    _store_with_old_key(migrated_settings)
    settings = _settings(migrated_settings, secret_key=NEW_KEY, secret_keys_previous=OLD_KEY)
    assert maintenance.main("rekey", [], settings) == 0
    assert capsys.readouterr().err == "rewritten with the current key: 1, already current: 0\n"
    assert maintenance.main("rekey", [], settings) == 0
    assert capsys.readouterr().err == "rewritten with the current key: 0, already current: 1\n"


def test_a_command_that_is_refused_names_itself_and_ends_with_status_1(
    migrated_settings: Settings, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert maintenance.main("restore", [str(tmp_path / "nope.db")], migrated_settings) == 1
    assert capsys.readouterr().err.startswith("openartifact restore: There is no file at ")
    assert (
        maintenance.main("backup", [], migrated_settings) == 2
    )  # a command with the wrong arguments is the usage
    assert "usage: openartifact" in capsys.readouterr().err
