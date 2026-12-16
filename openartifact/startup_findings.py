"""What the start finds that is wrong or weak, without refusing to start (card #295; addendum to ADR-101 and ADR-106).

Before this, a mistake in the configuration was either silent (``Settings`` ignores a name it does not know, so ``OPENARTIFACT_API_TOCKEN``
changes nothing) or only a line in the log nobody reads. Three things are found here and handed to the service that stores and shows them
(``startup_findings_service.py``):

* **unknown setting names** with the application's prefix, in the environment and in the ``.env`` file, with a "did you mean" when a known
  name is close;
* **the security warnings** of ``Settings.security_warnings()`` (allowed, but weak);
* **a directory the configuration needs** that cannot be reached (the runner's socket directory when Execute Command is switched on);
* **a refused distribution** (any slot, any reason: ADR-131, addendum 10): its name, version and the sentence of the registry;
* **a hide of the layout file that was not applied** (a key that is locked, only ordered or not there: ADR-131, addendum 19);
* **a distribution that did not start completely** (a step or task that failed at the start, ADR-131, addendum 15);
* **what the checks of other distributions find** (the slot ``openartifact.system.findings``, ADR-131, addendum 25): a check that raises is
  reported as a finding of its distribution and never stops the start.

What makes the start impossible is not a finding: a data directory the application cannot write is a sentence and the exit code 2
(:func:`directory_problem`, called by ``start_check.problem``). A finding never carries a value, only names and paths: a typo of a secret's
name is reported by its name, the value is never read into a message.
"""

from __future__ import annotations

import difflib
import hashlib
import logging
import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values

from openartifact.config import Settings
from openartifact_core import Registry, claimed_names

PREFIX = "OPENARTIFACT_"
Severity = Literal["warning", "notice"]
SEVERITIES = ("warning", "notice")
#: The slot of the checks (ADR-131, addendum 25); declared by ``ui/regions/system.py``.
CHECKS_SLOT = "openartifact.system.findings"
#: How many findings one check of another distribution may make; the rest is dropped (a broken check must not flood the window).
MAX_PER_CHECK = 50

logger = logging.getLogger("openartifact.startup")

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
        "RELAY_VOLUME",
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
    def distribution(self) -> str:
        """The distribution that made the finding when it is not distribution 0: its name is the part of the code before ``:`` (the
        checks of other distributions are stamped by :func:`foreign_findings`); empty for the findings of distribution 0."""
        return self.code.partition(":")[0] if ":" in self.code else ""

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


def _who(name: str, version: str) -> str:
    """A distribution's name and version for a sentence; a version that is not known (an entry point that did not load) is left out."""
    return " ".join(part for part in (name[:80], version[:40]) if part)


def distribution_refused(name: str, version: str, reason: str) -> Finding:
    """The finding for a distribution the core refused (ADR-131, add. 10): it is not active, none of its contributions is there. The reason is
    the registry's sentence, its first line only and cut short (the text of an error can carry more than a sentence), so that the same
    refusal is the same sentence and so the same finding at every start; it goes away when the refusal does."""
    lines = reason.strip().splitlines()
    shown = lines[0][:300] if lines else ""
    message = f"The distribution {_who(name, version)} was refused and is not active: {shown}"
    return Finding("distribution_refused", "warning", name[:80], message)


def distribution_start_failed(name: str, version: str, reason: str) -> Finding:
    """The finding for a distribution whose step or task failed to start (ADR-131, add. 15). The application was built already, so the
    distribution cannot be left out any more: its steps that started were stopped and its tasks cancelled, and nothing of it that
    needs them runs; its routes, pages and forms are there. The reason is the kind of the error, never its text."""
    lines = reason.strip().splitlines()
    shown = lines[0][:300] if lines else ""
    message = (
        f"The distribution {_who(name, version)} did not start completely: {shown}. Its other steps and background tasks were "
        "stopped; fix it and restart."
    )
    return Finding("distribution_start_failed", "warning", name[:80], message)


def part_draw_failed(name: str, version: str, slot: str, key: str, kind: str) -> Finding:
    """The finding for a part of a distribution (in a region of the shell or of a page) whose template failed while a page was drawn:
    the build could not see it (the template loads), so the distribution is active and the part is left empty on every page from then
    on. One per part and start; the reason is the kind of the error, never its text."""
    message = (
        f"The distribution {_who(name, version)} failed to draw its part {key[:80]} in {slot[:120]} ({kind[:80]}): it is left "
        "empty on every page until the application is restarted; fix it and restart."
    )
    return Finding("part_draw_failed", "warning", name[:80], message)


def layout_hide_refused(slot: str, key: str, reason: str, section: str = "hide") -> Finding:
    """The finding for an entry of the layout file that was not applied (ADR-131, add. 19): a key of the ``hide`` section stays where
    it is, and the order of a slot that is not arrangeable (``section`` ``"order"``, no key) stays the order of its numbers. The window
    words it with the generic headline; the sentence names the slot, the key and why."""
    if section == "order":
        message = f"The layout file orders {slot[:120]}, which is not applied: {reason}"
        return Finding("layout_hide_refused", "warning", slot[:120], message)
    message = f"The layout file hides {key[:80]} in {slot[:120]}, which is not applied: {reason}"
    return Finding("layout_hide_refused", "warning", f"{slot[:120]} {key[:80]}", message)


def _hide_findings(registry: Registry | None) -> list[Finding]:
    return (
        []
        if registry is None
        else [
            layout_hide_refused(h.slot, h.key, h.reason, h.section) for h in registry.hide_refused
        ]
    )


def _refusal_findings(registry: Registry | None) -> list[Finding]:
    return (
        []
        if registry is None
        else [distribution_refused(r.name, r.version, r.reason) for r in registry.refused]
    )


def known_names(registry: Registry | None = None) -> set[str]:
    """The names of the settings of the application, upper case and with the prefix, and with a ``registry`` the names the settings
    models of the distributions in it claim (ADR-131, addendum 11)."""
    names = {f"{PREFIX}{name}".upper() for name in Settings.model_fields}
    if registry is not None:
        names |= claimed_names(registry)
    return names


def _is_deployment(name: str) -> bool:
    rest = name[len(PREFIX) :]
    return rest in DEPLOYMENT_NAMES or rest.startswith(DEPLOYMENT_PREFIXES)


def unknown_settings(names: Iterable[str], registry: Registry | None = None) -> list[Finding]:
    """The names that carry the prefix and are neither a setting nor part of the deployment, each with the closest known name when one is
    alike. The case does not matter (settings are not case sensitive); the result is sorted by name."""
    known = known_names(registry)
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


@dataclass(frozen=True)
class CheckContext:
    """What a check of the slot ``openartifact.system.findings`` gets: the ``settings`` of the application, the ``names`` (never the
    values) of the variables of the environment and of the ``.env`` file, and the ``registry`` (``None`` where there is none)."""

    settings: Settings
    names: tuple[str, ...]
    registry: Registry | None


#: A check: ``check(context)`` returns the findings it makes (``Finding``) or nothing.
Check = Callable[[CheckContext], Iterable[Finding]]

#: The checks of distribution 0 in the order the findings have always had: key, order, check. They are ``locked`` in the slot.
BUILTIN_CHECKS: tuple[tuple[str, int, Check], ...] = (
    ("unknown-settings", 100, lambda c: unknown_settings(c.names, c.registry)),
    ("security", 200, lambda c: _security_findings(c.settings)),
    ("runner-directory", 300, lambda c: _runner_findings(c.settings)),
    ("distributions-refused", 400, lambda c: _refusal_findings(c.registry)),
    ("layout-hide", 500, lambda c: _hide_findings(c.registry)),
)


def _failed(distribution: str, key: str, reason: str) -> Finding:
    """The finding for a check of another distribution that raised or answered wrongly. ``reason`` is the kind of the error and the first
    line of its text, cut short, so that the same failure is the same sentence and so the same finding at every start."""
    message = f"The check {key[:80]} of the distribution {distribution[:80]} for startup findings failed and was skipped: {reason[:240]}"
    return Finding(
        f"{distribution}:check_failed"[:32], "warning", f"{distribution[:80]} {key[:80]}", message
    )


def foreign_findings(
    distribution: str, key: str, check: Check, context: CheckContext
) -> list[Finding]:
    """Run one check of another distribution. Whatever it does wrong stays inside: an exception, an answer that is not an iterable of
    ``Finding``, a severity that is none. Each finding it makes is stamped with the distribution (code ``<distribution>:<code>``, the
    sentence names it); a check that fails is one warning finding of that distribution, and the start goes on."""
    try:
        produced = list(check(context))
    except Exception as error:
        logger.warning(
            "The check %s of %s failed: %s: %s", key, distribution, type(error).__name__, error
        )
        lines = str(error).strip().splitlines()
        return [
            _failed(distribution, key, type(error).__name__ + (f": {lines[0]}" if lines else ""))
        ]
    found: list[Finding] = []
    for item in produced[:MAX_PER_CHECK]:
        if not isinstance(item, Finding) or item.severity not in SEVERITIES:
            return [
                _failed(
                    distribution,
                    key,
                    "it returned something that is not a finding or has an unknown severity",
                )
            ]
        code = item.code if item.distribution == distribution else f"{distribution}:{item.code}"
        message = f"The distribution {distribution[:80]} reports: {item.message}"
        found.append(replace(item, code=code[:32], message=message))
    return found


def check_findings(context: CheckContext) -> list[Finding]:
    """What every check finds, in the order of the slot: those of distribution 0 (in the order the findings have always had), then
    those of other distributions at their numbers. Without a registry, or one that has no such slot, only the checks of distribution 0 run."""
    registry = context.registry
    if registry is None or not registry.has_slot(CHECKS_SLOT):
        return [f for _, _, check in BUILTIN_CHECKS for f in check(context)]
    found: list[Finding] = []
    for contribution in registry.contributions(CHECKS_SLOT):
        if contribution.distribution == "openartifact":
            found.extend(contribution.value(context))
        else:
            found.extend(
                foreign_findings(
                    contribution.distribution, contribution.key, contribution.value, context
                )
            )
    return found


def collect(
    settings: Settings,
    *,
    environ: Mapping[str, str] | None = None,
    env_file: Path | None = Path(".env"),
    registry: Registry | None = None,
    late: Sequence[Finding] = (),
) -> list[Finding]:
    """Everything the start finds, the unknown names first. ``late`` are findings that only the running start knows (a step that failed). ``environ`` is the process environment (default), ``env_file`` the file the
    settings read next to it (``.env`` in the working directory; ``None``: none). With a ``registry`` the names that the settings
    models of distributions claim are known."""
    names = (*(os.environ if environ is None else environ), *_env_file_names(env_file))
    return [*check_findings(CheckContext(settings, names, registry)), *late]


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
