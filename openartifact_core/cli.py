"""The commands of the command line: the slot ``cli.commands`` (ADR-131, add. 22).

The command line starts the application, and it may do more: a distribution adds a command beside it. The slot is the core's because it
makes sense with no distribution at all (a host may have commands and nothing else). A contribution is a :class:`Command`: a name, one
line of help and a function ``run(args) -> int`` (the exit status) that gets the arguments after the name.

The key of the contribution is the command's name, so a name that is taken (by the host or another distribution) is the registry's
refusal of a duplicate key: the loader refuses the distribution that came second, with the usual sentence, and everything else works.
Use :func:`contribute_command` to add one; it also checks the shape of the name (a command never starts with a dash, so the options of
the server stay free). :func:`commands_of` reads them in the order of the slot; :func:`help_text` is the list the user sees. A value that
is no :class:`Command` of its key's name is the failure of the distribution that made it (:class:`CommandError`): it is refused as a whole.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from openartifact_core.contract import FailClosedError

if TYPE_CHECKING:
    from openartifact_core.contract import DistributionContext
    from openartifact_core.registry import Registry

COMMANDS_SLOT = "cli.commands"
#: The slots of this module with the sentence that describes each (the registry declares them).
SLOTS = {
    COMMANDS_SLOT: "the commands of the command line: a name, one line of help and a function (args) -> exit status; the name is the key",
}
#: A command name: lower case, digits and dashes, starting with a letter.
NAME_PATTERN = re.compile(r"[a-z][a-z0-9-]{0,31}")


class CommandError(FailClosedError):
    """A contribution to :data:`COMMANDS_SLOT` that is no :class:`Command` of its key's name: the distribution that made it is refused as
    a whole (ADR-131, addendum 15)."""


@dataclass(frozen=True)
class Command:
    """The command ``name``: ``run`` gets the arguments after the name and returns the exit status."""

    name: str
    help: str
    run: Callable[[list[str]], int]


def contribute_command(ctx: DistributionContext, command: Command, *, order: int = 0) -> None:
    """Add ``command`` to the slot, its name as the key. A name of a wrong shape raises :class:`ValueError`, which refuses the
    distribution (its register hook fails); a name that is taken is refused by the registry in the same way."""
    if not NAME_PATTERN.fullmatch(command.name):
        raise ValueError(
            f"the command name {command.name!r} is not allowed: it has to match {NAME_PATTERN.pattern}"
        )
    if "\n" in command.help:
        raise ValueError(f"the help of the command {command.name!r} has to be one line")
    ctx.contribute(COMMANDS_SLOT, command.name, command, order=order)


def commands_of(registry: Registry) -> list[Command]:
    """The commands in the order of the slot. A contribution that is no :class:`Command` of its key's name raises
    :class:`CommandError` naming its distribution."""
    found: list[Command] = []
    if not registry.has_slot(COMMANDS_SLOT):
        return found
    for contribution in registry.contributions(COMMANDS_SLOT):
        value = contribution.value
        if not isinstance(value, Command) or value.name != contribution.key:
            raise CommandError(
                contribution.distribution,
                f"the command {contribution.key!r} of {contribution.distribution} is no Command of that name ({type(value).__name__})",
            )
        found.append(value)
    return found


def help_text(program: str, commands: list[Command]) -> str:
    """The usage and the list of commands, one line each, in the order of the slot."""
    width = max((len(c.name) for c in commands), default=0)
    lines = [f"usage: {program} [COMMAND [ARGS...]]", "", "Without a command the server starts."]
    if commands:
        lines += ["", "commands:"]
        lines += [f"  {c.name.ljust(width)}  {c.help}" for c in commands]
    return "\n".join(lines) + "\n"
