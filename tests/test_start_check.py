"""What the command says before it starts the server (ADR-101): a taken port and a database that is not at the revision of the code,
and the defaults the start depends on (the application listens on this machine only, the image says otherwise on purpose)."""

from __future__ import annotations

import re
import socket
import sqlite3
from pathlib import Path

import pytest

from openartifact import cli
from openartifact.config import Settings
from openartifact.start_check import (
    DatabaseState,
    code_revisions,
    current_revision,
    database_state,
    port_in_use,
    problem,
)

ROOT = Path(__file__).resolve().parent.parent


def _database(path: Path, revision: str | None) -> Path:
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        if revision:
            connection.execute("INSERT INTO alembic_version VALUES (?)", (revision,))
    return path


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _settings(tmp_path: Path, port: int) -> Settings:
    return Settings(data_dir=tmp_path, host="127.0.0.1", port=port)


def test_a_port_that_is_taken_is_found_and_a_free_one_is_not() -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        assert port_in_use("127.0.0.1", port)
    assert not port_in_use("127.0.0.1", port)  # the program let go


def test_the_revisions_of_the_code_are_found() -> None:
    found = code_revisions()
    assert found is not None
    head, known = found
    assert head in known and "0010" in known and len(known) > 50


def test_the_state_of_a_database_against_the_code(tmp_path: Path) -> None:
    head, known = code_revisions() or ("", ())
    assert database_state(tmp_path / "none.db", head, known) == (DatabaseState.NEW, None)
    assert database_state(_database(tmp_path / "ok.db", head), head, known) == (
        DatabaseState.OK,
        head,
    )
    assert database_state(_database(tmp_path / "old.db", "0010"), head, known) == (
        DatabaseState.BEHIND,
        "0010",
    )
    assert database_state(_database(tmp_path / "empty.db", None), head, known) == (
        DatabaseState.BEHIND,
        None,
    )
    assert database_state(_database(tmp_path / "new.db", "9999"), head, known) == (
        DatabaseState.AHEAD,
        "9999",
    )
    assert database_state(tmp_path / "x.db", None, ()) == (
        DatabaseState.UNKNOWN,
        None,
    )  # the scripts are not at hand: not judged
    assert current_revision(tmp_path / "missing.db") is None


def test_a_clean_start_and_a_new_installation_have_nothing_to_say(tmp_path: Path) -> None:
    port = _free_port()
    assert (
        problem(_settings(tmp_path, port)) is None
    )  # no database file yet: the application creates it
    head, _ = code_revisions() or ("", ())
    _database(tmp_path / "openartifact.db", head)
    assert problem(_settings(tmp_path, port)) is None


def test_a_taken_port_is_said_with_what_to_do(tmp_path: Path) -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        message = problem(_settings(tmp_path, port))
    assert message == (
        f"Port {port} is already in use on 127.0.0.1. Another program (maybe another OpenArtifact) uses it. "
        "Stop it or set OPENARTIFACT_PORT to a free port."
    )


def test_a_database_that_is_behind_or_ahead_is_said_with_what_to_do(tmp_path: Path) -> None:
    head, _ = code_revisions() or ("", ())
    port = _free_port()
    _database(tmp_path / "openartifact.db", "0010")
    assert problem(_settings(tmp_path, port)) == (
        f"The database is not up to date (revision 0010, expected {head}). Run: alembic upgrade head"
    )
    (tmp_path / "openartifact.db").unlink()
    _database(tmp_path / "openartifact.db", "9999")
    newer = problem(_settings(tmp_path, port))
    assert newer is not None and "comes from a newer version" in newer and "9999" in newer


def test_the_command_exits_with_2_and_writes_the_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = _settings(tmp_path, 1)
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(cli, "problem", lambda _: "the database is not up to date")
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 2
    assert "OpenArtifact cannot start: the database is not up to date" in capsys.readouterr().err


def test_the_command_says_why_it_will_not_listen_open_on_the_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = Settings(data_dir=tmp_path, host="0.0.0.0", port=_free_port(), api_token="")
    assert problem(settings) is not None
    assert "OPENARTIFACT_ALLOW_OPEN_NETWORK" in (problem(settings) or "")
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 2
    error = capsys.readouterr().err
    assert "OpenArtifact cannot start:" in error
    assert "OPENARTIFACT_API_TOKEN" in error
    assert problem(settings.model_copy(update={"allow_open_network": True})) is None


def test_the_application_listens_on_this_machine_only_unless_told_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OPENARTIFACT_HOST", raising=False)
    assert Settings(_env_file=None).host == "127.0.0.1"  # type: ignore[call-arg]


def test_the_image_listens_on_all_addresses_on_purpose() -> None:
    """Inside the container the application must listen on all addresses or the published port does not arrive; the compose file
    publishes it on 127.0.0.1 only (OPENARTIFACT_BIND)."""
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert re.search(r"^ENV\s+(?:.*\s)?OPENARTIFACT_HOST=0\.0\.0\.0\b", dockerfile, re.MULTILINE), (
        dockerfile
    )
    compose = (ROOT / "deploy" / "docker-compose.yml").read_text()
    assert "${OPENARTIFACT_BIND:-127.0.0.1}" in compose
