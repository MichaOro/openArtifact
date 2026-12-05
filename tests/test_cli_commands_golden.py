"""Golden pins of the command line of distribution 0 (ADR-131, addendum 22): which command goes where, with which arguments, which exit
status, and what the usage error says. They were written before the commands became a slot and stay as they were."""

from __future__ import annotations

import sys
from typing import Any

import pytest

from openartifact import cli, external_cli, maintenance
from openartifact.config import Settings


@pytest.fixture
def argv(monkeypatch: pytest.MonkeyPatch, migrated_settings: Settings) -> Any:
    monkeypatch.setattr(cli, "get_settings", lambda: migrated_settings)

    def run(*arguments: str) -> int:
        monkeypatch.setattr(sys, "argv", ["openartifact", *arguments])
        with pytest.raises(SystemExit) as stopped:
            cli.main()
        code = stopped.value.code
        assert isinstance(code, int)
        return code

    return run


@pytest.mark.parametrize("command", ["rekey", "backup", "restore"])
def test_a_maintenance_command_gets_its_name_the_rest_of_the_arguments_and_the_settings(
    argv: Any,
    monkeypatch: pytest.MonkeyPatch,
    migrated_settings: Settings,
    command: str,
) -> None:
    seen: list[tuple[str, list[str], Settings]] = []

    def fake(name: str, args: list[str], settings: Settings) -> int:
        seen.append((name, args, settings))
        return 7

    monkeypatch.setattr(maintenance, "main", fake)
    assert argv(command, "x", "--y") == 7
    assert seen == [(command, ["x", "--y"], migrated_settings)]


def test_external_gets_the_rest_of_the_arguments_and_the_settings(
    argv: Any, monkeypatch: pytest.MonkeyPatch, migrated_settings: Settings
) -> None:
    seen: list[tuple[list[str], Settings]] = []

    def fake(args: list[str], settings: Settings) -> int:
        seen.append((args, settings))
        return 3

    monkeypatch.setattr(external_cli, "main", fake)
    assert argv("external", "status") == 3
    assert seen == [(["status"], migrated_settings)]


def test_registry_takes_no_other_argument_and_says_so(
    argv: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    assert argv("registry", "--wrong") == 2
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", "usage: openartifact registry [--json]\n")


def test_registry_prints_the_tree_and_exits_with_zero(
    argv: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    assert argv("registry") == 0
    captured = capsys.readouterr()
    assert captured.out.startswith("core api ")
    assert captured.err == ""


@pytest.mark.parametrize("arguments", [(), ("serve",), ("-v", "--tb=short"), ("registryx",)])
def test_anything_else_starts_the_server_and_its_check_comes_first(
    argv: Any, monkeypatch: pytest.MonkeyPatch, arguments: tuple[str, ...]
) -> None:
    monkeypatch.setattr(cli, "problem", lambda _: "stop here")
    assert argv(*arguments) == 2
