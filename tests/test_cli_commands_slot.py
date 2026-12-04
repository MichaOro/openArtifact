"""The slot ``cli.commands`` (ADR-131, addendum 22): distribution 0 fills it in the order the dispatcher always had, a foreign
distribution adds a command that is run and listed, and a name that is taken refuses the distribution that came second."""

from __future__ import annotations

import sys
from typing import Any

import pytest

from openartifact import cli
from openartifact.config import Settings
from openartifact.distribution import DISTRIBUTION, build_core
from openartifact_core import (
    COMMANDS_SLOT,
    Command,
    Distribution,
    DistributionContext,
    commands_of,
    contribute_command,
    help_text,
)

ZERO = ["registry", "rekey", "backup", "restore", "external"]


def extra(*commands: Command, name: str = "extra", order: int = 1000) -> Distribution:
    def register(ctx: DistributionContext) -> None:
        for command in commands:
            contribute_command(ctx, command, order=order)

    return Distribution(name, "0.1", register, needs=("openartifact",))


def ran(output: list[list[str]], code: int = 0) -> Command:
    def run(args: list[str]) -> int:
        output.append(args)
        return code

    return Command("extra-count", "count the extra things", run)


@pytest.fixture
def invoke(monkeypatch: pytest.MonkeyPatch, migrated_settings: Settings) -> Any:
    monkeypatch.setattr(cli, "get_settings", lambda: migrated_settings)

    def call(*arguments: str, found: tuple[Distribution, ...] = ()) -> int:
        monkeypatch.setattr(
            "openartifact.distribution.discover", lambda group: [DISTRIBUTION, *found]
        )
        monkeypatch.setattr(sys, "argv", ["openartifact", *arguments])
        with pytest.raises(SystemExit) as stopped:
            cli.main()
        assert isinstance(stopped.value.code, int)
        return stopped.value.code

    return call


def test_distribution_zero_fills_the_slot_in_the_order_of_the_dispatcher() -> None:
    core = build_core()
    assert [c.name for c in commands_of(core)] == ZERO
    assert [c.order for c in core.contributions(COMMANDS_SLOT)] == [100, 200, 300, 400, 500]
    assert {c.distribution for c in core.contributions(COMMANDS_SLOT)} == {"openartifact"}


def test_the_help_lists_every_command_with_its_line_and_is_the_same_without_a_distribution_besides(
    invoke: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    assert invoke("help") == 0
    out = capsys.readouterr().out
    assert out == help_text("openartifact", commands_of(build_core()))
    assert out.startswith(
        "usage: openartifact [COMMAND [ARGS...]]\n\nWithout a command the server starts.\n\ncommands:\n"
    )
    assert [line.split()[0] for line in out.splitlines()[5:]] == ZERO
    for word in ("--help", "-h"):
        assert invoke(word) == 0
        assert capsys.readouterr().out == out


def test_a_foreign_command_is_run_with_its_arguments_and_its_status(
    invoke: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[list[str]] = []
    foreign = extra(ran(seen, 5))
    assert invoke("extra-count", "a", "--b", found=(foreign,)) == 5
    assert seen == [["a", "--b"]]
    assert invoke("help", found=(foreign,)) == 0
    assert "  extra-count  count the extra things\n" in capsys.readouterr().out


def test_a_foreign_command_comes_after_the_commands_of_distribution_zero_by_its_number() -> None:
    core = build_core([extra(ran([]))])
    assert [c.name for c in commands_of(core)] == [*ZERO, "extra-count"]
    early = build_core([extra(ran([]), order=50)])
    assert next(c.name for c in commands_of(early)) == "extra-count"


def test_a_taken_name_refuses_the_second_distribution_and_the_others_still_work(
    invoke: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[list[str]] = []
    clash = extra(Command("registry", "take over", lambda args: 9), name="clash")
    good = extra(ran(seen))
    core = build_core([clash, good])
    assert [r.name for r in core.refused] == ["clash"]
    assert (
        "its register hook failed (RegistryError: the key 'registry' is in the slot 'cli.commands' already"
        in core.refused[0].reason
    )
    assert invoke("extra-count", found=(clash, good)) == 0
    assert seen == [[]]
    err = capsys.readouterr().err
    assert err.startswith("the distribution clash 0.1 is refused: its register hook failed")
    assert (
        invoke("registry", "--json", found=(clash, good)) == 0
    )  # distribution 0's command, not the foreign one
    assert "take over" not in capsys.readouterr().out


def test_a_name_of_a_wrong_shape_or_a_help_of_two_lines_refuses_the_distribution() -> None:
    for bad in (
        Command("-x", "h", lambda a: 0),
        Command("Up", "h", lambda a: 0),
        Command("ok", "a\nb", lambda a: 0),
    ):
        core = build_core([extra(bad)])
        assert [r.name for r in core.refused] == ["extra"], bad
        assert "its register hook failed (ValueError:" in core.refused[0].reason
        assert [c.name for c in commands_of(core)] == ZERO


def test_the_registry_shows_the_slot_and_the_commands() -> None:
    from openartifact_core import format_tree

    text = format_tree(build_core([extra(ran([]))]).describe())
    assert "cli.commands  [additive, owner core]" in text
    assert "    5. extra-count  order 1000 (number)  from extra  (Command)" in text


def test_no_server_starts_for_a_command_that_is_unknown(
    invoke: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "problem", lambda _: "stop here")
    assert invoke("nothing-of-the-sort") == 2
