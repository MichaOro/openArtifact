"""The commands of distribution 0 in the slot ``cli.commands`` of the core (ADR-131, add. 22), in the order they always had:
``registry``, the maintenance commands ``rekey``, ``backup`` and ``restore``, and ``external``.

Every function imports what it needs when it runs, so the command line starts as lightly as it did when ``cli.main`` called them
directly, and reads the settings through :func:`openartifact.cli.get_settings` at that moment.
"""

from __future__ import annotations

from collections.abc import Callable

from openartifact_core import Command, DistributionContext, contribute_command


def _registry(args: list[str]) -> int:
    from openartifact import cli

    return cli.registry_command(args)


def _maintenance(name: str) -> Callable[[list[str]], int]:
    def run(args: list[str]) -> int:
        from openartifact import cli, maintenance

        return maintenance.main(name, args, cli.get_settings())

    return run


def _external(args: list[str]) -> int:
    from openartifact import cli, external_cli

    return external_cli.main(args, cli.get_settings())


#: ``(name, help, function)`` in the order of the slot; the numbers are 100, 200, ...
COMMANDS: tuple[Command, ...] = (
    Command(
        "registry",
        "print what the core loaded: distributions, slots, refusals (--json for data)",
        _registry,
    ),
    Command(
        "rekey",
        "write every stored credential again with the current secret key",
        _maintenance("rekey"),
    ),
    Command("backup", "copy the database to TARGET (- is stdout), checked", _maintenance("backup")),
    Command(
        "restore",
        "put a backup in place of the database (the application stopped)",
        _maintenance("restore"),
    ),
    Command("external", "the operator's commands for external coding agents", _external),
)


def contribute_commands(ctx: DistributionContext) -> None:
    for number, command in enumerate(COMMANDS, start=1):
        contribute_command(ctx, command, order=number * 100)
