"""CLI entry point (``openartifact``): the one way the server is started, by hand and in the image.

Logging is configured by the application factory itself, so it does not depend on who starts it.
"""

from __future__ import annotations

import json
import sys

import uvicorn
from uvicorn.config import LOG_LEVELS

from openartifact.config import get_settings as get_settings
from openartifact.start_check import problem
from openartifact_core import (
    Command,
    FailClosedError,
    Registry,
    commands_of,
    format_tree,
    help_text,
)
from openartifact_core.mcp import status as mcp_status


def registry_command(args: list[str]) -> int:
    """``openartifact registry [--json]``: the tree of slots, contributions and distributions, with the refused ones and why."""
    if args not in ([], ["--json"]):
        sys.stderr.write("usage: openartifact registry [--json]\n")
        return 2
    from openartifact.distribution import build_core, read_layout_file_of

    layout_file = read_layout_file_of(get_settings().layout)
    core = build_core(discovery=True, layout=layout_file.order, hide=layout_file.hide)
    if args:  # the JSON keeps the schema of GET /api/system/registry; the adaptation levels are in the text form
        sys.stdout.write(json.dumps(core.describe(), indent=2) + "\n")
    else:
        sys.stdout.write(
            format_tree(core.describe(adaptation=True)) + mcp_section(core) + events_section(core)
        )
    return 0


def mcp_section(core: Registry) -> str:
    """Whether the MCP server of the core is served (ADR-131, add. 28): the core mounts it only behind a gate a distribution provides."""
    return f"\nmcp server\n  {mcp_status(core)}\n"


def events_section(core: Registry) -> str:
    """The event catalogue for a person (ADR-131, add. 22): name, who declared it, whether it reaches the browser, the sentence."""
    from openartifact.event_catalogue import EVENTS_SLOT, catalogue_of

    try:
        events = catalogue_of(core)
    except FailClosedError as failure:  # the registry is shown even when the catalogue breaks the rules; the start refuses it
        return f"\nevent catalogue\n  not readable: {failure.summary}\n"
    if not events:
        return ""
    owner = {c.key: c.distribution for c in core.contributions(EVENTS_SLOT)}
    lines = ["", "event catalogue (name, from, reaches the browser, description)"]
    for event in events:
        reach = "browser" if event.browser else "server  "
        lines.append(f"  {event.name}  {owner[event.name]}  {reach}  {event.description}")
    return "\n".join(lines) + "\n"


#: The words that print the list of commands instead of starting the server.
HELP_WORDS = ("help", "--help", "-h")


def _commands() -> list[Command]:
    """The commands of the slot ``cli.commands``: the core is built with discovery (as ``registry`` does), the distributions it
    refused are said on stderr, and the others still work. A command of a foreign distribution that is no command refuses that
    distribution (the core is built again without it, as the application does, ADR-131 add. 15); one of the host or the core is no
    start: one sentence and the exit code 2."""
    from openartifact.distribution import NAME, build_core, read_layout_file_of
    from openartifact_core.contract import CORE_OWNER

    layout_file = read_layout_file_of(get_settings().layout)
    refuse: dict[str, str] = {}
    while True:
        core = build_core(
            discovery=True, layout=layout_file.order, hide=layout_file.hide, refuse=refuse
        )
        try:
            commands = commands_of(core)
            break
        except FailClosedError as failure:
            if failure.distribution in (NAME, CORE_OWNER) or failure.distribution in refuse:
                sys.stderr.write(
                    f"OpenArtifact cannot start: {failure.summary} (made by {failure.distribution}, which is the host or the core: "
                    "it is never left out)\n"
                )
                sys.exit(2)
            refuse[failure.distribution] = (
                f"{failure.summary}; it is refused as a whole (fail closed), nothing of it is active"
            )
    for refusal in core.refused:
        sys.stderr.write(
            f"the distribution {' '.join(p for p in (refusal.name, refusal.version) if p)} is refused: {refusal.reason}\n"
        )
    return commands


def main() -> None:
    """Start uvicorn with the application, or run a command of the slot ``cli.commands`` (ADR-131, add. 22): ``registry`` prints what
    the core loaded, ``rekey``, ``backup`` and ``restore`` are the maintenance commands (``openartifact/maintenance.py``), ``external``
    is the operator's door to external coding agents (``openartifact/external_cli.py``, ADR-116), and distributions add their own.
    ``help`` lists them. Ctrl+C or SIGTERM ends the server gracefully."""
    # only a word that is no option can be a command; any other argument is ignored, as it always was
    first = sys.argv[1] if len(sys.argv) > 1 else ""
    if (first and not first.startswith("-")) or first in HELP_WORDS:
        commands = _commands()
        if first in HELP_WORDS:
            sys.stdout.write(help_text("openartifact", commands))
            sys.exit(0)
        for command in commands:
            if command.name == first:
                sys.exit(command.run(sys.argv[2:]))
    settings = get_settings()
    # a taken port and a database that is not at the revision of the code are said as a sentence, before anything starts (ADR-101)
    message = problem(settings)
    if message:
        sys.stderr.write(f"OpenArtifact cannot start: {message}\n")
        sys.exit(2)
    level = settings.log_level.lower()

    config = uvicorn.Config(
        "openartifact.app:create_app",
        host=settings.host,
        port=settings.port,
        log_level=level if level in LOG_LEVELS else "info",
        factory=True,
        # an open event stream (a browser tab) must not hold up the shutdown
        timeout_graceful_shutdown=3,
    )
    try:
        uvicorn.Server(config).run()
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
