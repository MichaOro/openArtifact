"""What the start finds that is wrong or weak, without refusing to start (card #295; addendum to ADR-101 and ADR-106).

Before this, a mistake in the configuration was either silent (``Settings`` ignores a name it does not know, so ``OPENARTIFACT_API_TOCKEN``
changes nothing) or only a line in the log nobody reads. Three things are found here and handed to the service that stores and shows them
(``startup_findings_service.py``):

* **unknown setting names** with the application's prefix, in the environment and in the ``.env`` file, with a "did you mean" when a known
  name is close;
* **the security warnings** of ``Settings.security_warnings()`` (allowed, but weak);
* **a directory the configuration needs** that cannot be reached (the runner's socket directory when Execute Command is switched on).

What makes the start impossible is not a finding: a data directory the application cannot write is a sentence and the exit code 2
(:func:`directory_problem`, called by ``start_check.problem``). A finding never carries a value, only names and paths: a typo of a secret's
name is reported by its name, the value is never read into a message.
"""

from __future__ import annotations

import difflib
import hashlib
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values

from openartifact.config import Settings

PREFIX = "OPENARTIFACT_"
Severity = Literal["warning", "notice"]

#: Names with the prefix that are not settings of the application but belong to the deployment around it: the variables of the compose file
#: (``deploy/docker-compose.yml`` reads them from the same ``deploy/.env``) and the runner's own settings (``OPENARTIFACT_RUNNER_*``).
DEPLOYMENT_NAMES = frozenset(
    {
        "BIND",
        "PUBLISHED_PORT",
        "TAG",
        "AGENT_IMAGE",
        "AGENT_NETWORK",
        "AGENT_TOOLS_VOLUME",
        "DOCKER_SOCKET",
    }
)
DEPLOYMENT_PREFIXES = ("RUNNER_",)
#: How alike a name must be to a known one to be offered as "did you mean" (``difflib`` ratio, 1.0 is equal).
SIMILARITY = 0.8


@dataclass(frozen=True)
class Finding:
    """One thing the start found.

    ``code`` says what kind it is (the window words it in the user's language), ``severity`` is ``warning`` (probably a mistake or a weak
    setting) or ``notice`` (may be intended), ``subject`` the name or the path it is about, ``message`` the English sentence (what the log
    and the security events carry), ``suggestion`` the known name that is close to an unknown one."""

    code: str
    severity: Severity
    subject: str
    message: str
    suggestion: str | None = None

    @property
    def fingerprint(self) -> str:
        """Identifies the finding across starts: the same kind about the same thing in the same words. A finding that reads differently
        (another name, another advice) is another one and comes back after it was acknowledged."""
        return hashlib.sha256(f"{self.code}\0{self.message}".encode()).hexdigest()


def cleaning_failed(error: BaseException) -> Finding:
    """The finding for a failed pass of the background cleaning (card #294). The reason is the kind of the error and the first line of its
    text only (a database error carries its statement and parameters on the lines after it), cut short, so that the same failure is the
    same sentence and so the same finding at every pass."""
    lines = str(error).strip().splitlines()
    reason = lines[0][:200] if lines else ""
    message = f"The automatic data cleaning failed: {type(error).__name__}" + (
        f": {reason}" if reason else ""
    )
    return Finding("cleaning_failed", "warning", "data cleaning", message)


def rule_loop(number: int, lanes: Sequence[str], rules: Sequence[str], moves: int) -> Finding:
    """The finding for card rules that moved one card in a loop (card #369): ``moves`` moves by rules within the window of the loop guard, without a
    person in between. It names the card by its number, the lanes it went through (as the lane titles, in the order of the moves) and the rules
    that were switched off (``rule 2 of lane Review``, ``board rule 1``, with the rule's name when it has one), never a title or a text of the card.
    The same loop of the same rules over the same lanes is the same sentence, so the same finding."""
    route = " > ".join(lanes)
    named = ", ".join(rules) if rules else "none"
    message = (
        f"Card #{number} was moved {moves} times by card rules in a short time without anyone doing anything to it ({route}). "
        f"The rules involved were switched off: {named}. Check them, then switch them on again."
    )
    return Finding("rule_loop", "warning", f"#{number}", message)


def known_names() -> set[str]:
    """The names of the settings of the application, upper case and with the prefix."""
    return {f"{PREFIX}{name}".upper() for name in Settings.model_fields}


def _is_deployment(name: str) -> bool:
    rest = name[len(PREFIX) :]
    return rest in DEPLOYMENT_NAMES or rest.startswith(DEPLOYMENT_PREFIXES)


def unknown_settings(names: Iterable[str]) -> list[Finding]:
    """The names that carry the prefix and are neither a setting nor part of the deployment, each with the closest known name when one is
    alike. The case does not matter (settings are not case sensitive); the result is sorted by name."""
    known = known_names()
    found: list[Finding] = []
    for name in sorted({n.upper() for n in names if n.upper().startswith(PREFIX)}):
        if name in known or _is_deployment(name):
            continue
        close = difflib.get_close_matches(name, sorted(known), n=1, cutoff=SIMILARITY)
        shown = name[:80]
        if close:
            message = (
                f"{shown} is not a setting of OpenArtifact and is ignored. Did you mean {close[0]}?"
            )
            found.append(Finding("unknown_setting", "warning", shown, message, close[0]))
        else:
            message = f"{shown} is not a setting of OpenArtifact and is ignored."
            found.append(Finding("unknown_setting", "notice", shown, message))
    return found


def _env_file_names(env_file: Path | None) -> list[str]:
    """The names (never the values) in the ``.env`` file, when there is one that can be read."""
    if env_file is None or not env_file.is_file():
        return []
    try:
        return [name for name in dotenv_values(env_file) if name]
    except OSError:
        return []


def _security_findings(settings: Settings) -> list[Finding]:
    found: list[Finding] = []
    for message in settings.security_warnings():
        subject = message.split(" ", 1)[0]
        found.append(
            Finding(
                "security_warning",
                "warning",
                subject if subject.startswith(PREFIX) else "",
                message,
            )
        )
    return found


def _runner_findings(settings: Settings) -> list[Finding]:
    """Execute Command runs in a container through the runner (ADR-113): when it is switched on and the directory of the runner's socket
    is not there, every node fails until it is (the volume shared with the runner is missing)."""
    if not settings.code_nodes_enabled or settings.code_runtime != "sandbox":
        return []
    directory = settings.code_runner_socket.parent
    if directory.is_dir() and os.access(directory, os.R_OK | os.X_OK):
        return []
    message = (
        f"The directory {directory} of the runner's socket (OPENARTIFACT_CODE_RUNNER_SOCKET) cannot be reached: Execute Command nodes "
        "fail until the runner's volume is mounted there."
    )
    return [Finding("runner_directory", "warning", str(directory), message)]


def collect(
    settings: Settings,
    *,
    environ: Mapping[str, str] | None = None,
    env_file: Path | None = Path(".env"),
) -> list[Finding]:
    """Everything the start finds, the unknown names first. ``environ`` is the process environment (default), ``env_file`` the file the
    settings read next to it (``.env`` in the working directory; ``None``: none)."""
    names = [*(os.environ if environ is None else environ), *_env_file_names(env_file)]
    return [*unknown_settings(names), *_security_findings(settings), *_runner_findings(settings)]


def _nearest_existing(path: Path) -> Path:
    current = path
    while not current.exists() and current != current.parent:
        current = current.parent
    return current


def directory_problem(settings: Settings) -> str | None:
    """The sentence that says why the data directory cannot be used, or ``None``. This one makes the start impossible: the application
    writes the database, the lock file of the directory and its backups there. A directory that does not exist yet is judged by the nearest
    one that does, since the application makes it."""
    data_dir = settings.data_dir
    if data_dir.exists():
        if not data_dir.is_dir():
            return f"The data directory {data_dir} is not a directory. Set OPENARTIFACT_DATA_DIR to one."
        if not os.access(data_dir, os.W_OK | os.X_OK):
            return (
                f"The data directory {data_dir} is not writable for this user. Fix its permissions or set "
                "OPENARTIFACT_DATA_DIR to a directory the application may write to."
            )
        database = data_dir / settings.database_filename
        if database.is_file() and not os.access(database, os.R_OK | os.W_OK):
            return (
                f"The database file {database} cannot be read and written by this user. Fix its permissions or set "
                "OPENARTIFACT_DATA_DIR to another directory."
            )
        return None
    parent = _nearest_existing(data_dir)
    if not parent.is_dir() or not os.access(parent, os.W_OK | os.X_OK):
        return (
            f"The data directory {data_dir} does not exist and cannot be created: {parent} is not writable for this user. "
            "Make it or set OPENARTIFACT_DATA_DIR to a directory the application may write to."
        )
    return None
