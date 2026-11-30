"""CLI entry point (``openartifact``): the one way the server is started, by hand and in the image.

Logging is configured by the application factory itself, so it does not depend on who starts it.
"""

from __future__ import annotations

import sys

import uvicorn
from uvicorn.config import LOG_LEVELS

from openartifact.config import get_settings
from openartifact.start_check import problem


def main() -> None:
    """Start uvicorn with the application; Ctrl+C or SIGTERM ends it gracefully. ``rekey``, ``backup`` and ``restore`` are
    the maintenance commands (``openartifact/maintenance.py``); ``external`` is the operator's door to external coding agents
    (``openartifact/external_cli.py``, ADR-116)."""
    settings = get_settings()
    # only the maintenance commands change what the command does; any other argument is ignored, as it always was
    if len(sys.argv) > 1 and sys.argv[1] in ("rekey", "backup", "restore"):
        from openartifact import maintenance

        sys.exit(maintenance.main(sys.argv[1], sys.argv[2:], settings))
    if len(sys.argv) > 1 and sys.argv[1] == "external":
        from openartifact import external_cli

        sys.exit(external_cli.main(sys.argv[2:], settings))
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
