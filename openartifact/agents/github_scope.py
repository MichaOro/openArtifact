"""What the GitHub MCP node does between the model and GitHub's server (ADR-165).

The model passes ``owner`` and ``repo`` the way it plausibly writes them, and GitHub's search is limited per token. This module is the
part of the node that reads what was written, binds a repository when the node has one, keeps the budget of searches and turns what GitHub
answers into sentences the agent can act on. It makes no call itself: the toolbox gives it the function that does.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from openartifact.engine.context import ContextError

#: A name GitHub allows for an owner or a repository (letters, digits, ``.``, ``_``, ``-``).
_NAME = re.compile(r"^[A-Za-z0-9._-]+$")
#: A text that is an address and not a name: a scheme, ``git@``, or a ``github.com`` at the start.
_ADDRESS = re.compile(r"^(?:[a-z][a-z0-9+.-]*://|git@|(?:www\.)?github\.com/)", re.IGNORECASE)
_HOSTS = ("github.com", "www.github.com")
EXAMPLE = "MichaOro/openArtifact"
#: GitHub's answer for a repository, a file or an issue that is not there or that the token cannot see.
_NOT_FOUND = re.compile(r"\b404\b|not found", re.IGNORECASE)
_LOGIN = re.compile(r'"login"\s*:\s*"([^"]+)"')

#: The tools the node asks of the server for itself, though the model may not be offered them: the login of the token and a look at a
#: repository's branches. Both only read.
HIDDEN_READS = ("get_me", "list_branches")

#: The tools whose repository is a qualifier of the query text: a node that holds a repository adds it there.
QUERY_SCOPED = ("search_code", "search_issues", "search_pull_requests", "search_commits")
#: A place a query names (``repo:``, ``org:``, ``user:``), not one it leaves out (``-repo:``).
_PLACE = re.compile(r"(?<!\S)(?:repo|org|user):\S+", re.IGNORECASE)

#: A call of the connection: the name of a tool and its arguments, the text of the answer (``Error: ...`` when it failed).
Call = Callable[[str, Mapping[str, Any]], Awaitable[str]]


@dataclass(frozen=True)
class Reading:
    """Owner and repository as the tool takes them. ``owner`` is empty when only a name was given (the owner is then the login of the
    token's user); ``corrected`` is true when the text the model wrote was changed to get here."""

    owner: str
    repo: str
    corrected: bool


def _not_understood(text: str, why: str) -> str:
    return (
        f'"{text}" is not a repository the tool can read ({why}). '
        f"Give it as owner and name, for example {EXAMPLE}."
    )


def _parts(text: str, *, name_is_repo: bool) -> list[str] | str:
    """The owner and repository named by ``text`` (one entry when it names one thing), or a sentence when it names none.

    ``text`` is ``owner``, ``owner/repo``, or an address of github.com (``https``, ``git@``, ``.git``, a path after the repository)."""
    path = text
    if _ADDRESS.match(text):
        if text.lower().startswith("git@"):
            host, _, path = text[4:].partition(":")
        else:
            address = urlsplit(text if "://" in text else f"https://{text}")
            host, path = address.hostname or "", address.path
        if host.lower() not in _HOSTS:
            return _not_understood(text, f"{host or 'that address'} is not a github.com address")
    segments = [s for s in path.split("/") if s]
    if not segments:
        return _not_understood(text, "no owner or name in it")
    found = segments[:2]
    if len(found) == 2 or name_is_repo:
        last = len(found) - 1
        if found[last].endswith(".git"):
            found[last] = found[last][: -len(".git")]
    for name in found:
        if not _NAME.match(name) or not name.strip("."):
            return _not_understood(text, f'"{name}" is not a name GitHub allows')
    return found


def read_repository(owner: Any, repo: Any) -> Reading | str:
    """The owner and repository the model meant, or one sentence for a text that is none (nothing is sent then).

    The full form ``owner/repo`` or an address wins wherever it stands. Only a repository name leaves the owner empty (the login of the
    token's user is asked for it by the caller). Nothing to read, or an owner alone, is passed on as it is: the server says what is
    missing in its own words."""
    given_owner = str(owner or "").strip()
    given_repo = str(repo or "").strip()
    from_owner = _parts(given_owner, name_is_repo=False) if given_owner else []
    from_repo = _parts(given_repo, name_is_repo=True) if given_repo else []
    for found in (from_owner, from_repo):
        if isinstance(found, str):
            return found
    if len(from_repo) == 2:
        return Reading(from_repo[0], from_repo[1], True)
    if len(from_repo) == 1:
        if len(from_owner) == 2:
            return Reading(from_owner[0], from_repo[0], True)
        if from_owner:
            return Reading(
                from_owner[0],
                from_repo[0],
                from_owner[0] != given_owner or from_repo[0] != given_repo,
            )
        return Reading("", from_repo[0], True)
    if len(from_owner) == 2:
        return Reading(from_owner[0], from_owner[1], True)
    if from_owner:
        return Reading(from_owner[0], "", from_owner[0] != given_owner)
    return Reading("", "", False)


@dataclass(frozen=True)
class Bound:
    """The repository a node holds (its settings *Owner* and *Repository*, read with the card of the run). ``owner`` is empty when only a
    name is set (the owner is then the login of the token's user). ``problem`` is the sentence a tool answers when the setting cannot be
    used on this card: the node stays bound, it never falls back to what the model passes."""

    owner: str
    repo: str
    problem: str = ""

    @property
    def label(self) -> str:
        return f"{self.owner}/{self.repo}" if self.owner else f"{self.repo} (of the token's user)"


def bound_repository(config: Mapping[str, Any], render: Callable[[str], str]) -> Bound | None:
    """The repository the node holds, or ``None`` when its settings leave it to the agent. ``render`` puts the references of the settings
    (``${card.NAME}``) into the text; it raises :class:`ContextError` for one it cannot."""
    owner, repository = (str(config.get(key) or "").strip() for key in ("owner", "repository"))
    if not owner and not repository:
        return None
    try:
        owner, repository = render(owner).strip(), render(repository).strip()
    except ContextError as error:
        return Bound(
            "",
            "",
            f"The repository of this node comes from the card and could not be read ({error}). "
            "Say in your answer that the repository is not known.",
        )
    if not owner and not repository:
        return Bound(
            "",
            "",
            "The repository of this node is empty on this card. "
            "Say in your answer that the repository is not known.",
        )
    reading = read_repository(owner, repository)
    if isinstance(reading, str):
        return Bound("", "", reading)
    if not reading.repo:
        return Bound(
            "",
            "",
            f'The node has an owner ("{reading.owner}") but no repository name. '
            "Say in your answer that the repository is not known.",
        )
    return Bound(reading.owner, reading.repo)


def narrow_query(query: str, owner: str, repo: str) -> str:
    """``query`` with the places the model named taken out and the repository the node holds put in (an exclusion stays)."""
    kept = " ".join(_PLACE.sub(" ", query).split())
    return f"{kept} repo:{owner}/{repo}".strip()


def offered_schema(
    schema: Mapping[str, Any],
    description: str,
    fixed: Bound | None,
    *,
    takes_repository: bool,
    scoped: bool = False,
) -> tuple[dict[str, Any], str]:
    """The schema and the description the model is told for a tool of the server (the server's own are not changed).

    A node that holds a repository takes ``owner`` and ``repo`` out and says which repository the tool works on. Any other node lets
    ``owner`` be left out (a name alone is enough) and says in its text what may stand in it."""
    offered: dict[str, Any] = {**schema}
    properties = {name: dict(spec) for name, spec in (schema.get("properties") or {}).items()}
    required = list(schema.get("required") or [])
    if fixed is None:
        if takes_repository:
            note = (
                "Either the owner (user or organisation) alone, or owner/repo, or the address of the repository. "
                "May be left out when the repository belongs to the user of the token."
            )
            properties["owner"]["description"] = (
                f"{properties['owner'].get('description', '')} {note}".strip()
            )
            required = [name for name in required if name != "owner"]
    elif takes_repository:
        for name in ("owner", "repo"):
            properties.pop(name, None)
        required = [name for name in required if name not in ("owner", "repo")]
    if properties or "properties" in schema:
        offered["properties"] = properties
    if "required" in schema or required:
        offered["required"] = required
    if fixed is not None and (takes_repository or scoped):
        where = (
            f"This node works on the repository {fixed.label} only."
            if not fixed.problem
            else "The repository of this node is not set on this card."
        )
        description = f"{description}\n\n{where}"
    return offered, description


def takes_repository(schema: Mapping[str, Any]) -> bool:
    """Whether a tool takes both ``owner`` and ``repo`` (by its schema, not by its name)."""
    properties = schema.get("properties")
    return isinstance(properties, Mapping) and "owner" in properties and "repo" in properties


class Login:
    """The login of the token's user, asked of the server once for a run (when a call names only a repository) and kept."""

    def __init__(self, ask: Call) -> None:
        self._ask = ask
        self._value: str | None = None

    async def get(self) -> str | None:
        """The login, or ``None`` when the server does not tell it (asked again at the next call)."""
        if self._value is None:
            self._value = _login_of(await self._ask("get_me", {}))
        return self._value


def _login_of(answer: str) -> str | None:
    if answer.startswith("Error:"):
        return None
    try:
        data = json.loads(answer)
    except ValueError:
        data = None
    if isinstance(data, dict) and isinstance(data.get("login"), str) and data["login"].strip():
        return str(data["login"]).strip()
    found = _LOGIN.search(answer)
    return found[1] if found else None


class GithubTool:
    """One tool of GitHub's server as the model calls it: ``run`` reads owner and repository, makes the call, and turns what comes back
    into what the agent can act on (ADR-165).

    ``call`` is the tool of the connection (only what the node offers); ``ask`` calls a tool of the server the model is not offered (the
    login of the token, the probe of a repository). ``takes_repository`` is true for a tool whose schema has both ``owner`` and ``repo``.
    ``fixed`` is the repository the node holds: the model's ``owner`` and ``repo`` are then not read, the node's are sent.
    """

    def __init__(
        self,
        name: str,
        call: Call,
        ask: Call,
        *,
        takes_repository: bool,
        login: Login | None = None,
        fixed: Bound | None = None,
    ) -> None:
        self.name = name
        self._call = call
        self._ask = ask
        self._takes_repository = takes_repository
        self._login = login or Login(ask)
        self._fixed = fixed

    @property
    def scoped(self) -> bool:
        """Whether a repository the node holds goes into this tool's query text."""
        return self._fixed is not None and self.name in QUERY_SCOPED

    async def run(self, arguments: dict[str, Any]) -> str:
        fixed = self._fixed
        if fixed is not None and (self._takes_repository or self.scoped):
            return await self._run_bound(fixed, arguments)
        if not self._takes_repository:
            return await self._call(self.name, arguments)
        reading = read_repository(arguments.get("owner"), arguments.get("repo"))
        if isinstance(reading, str):
            return reading
        sent = dict(arguments)
        owner, note = reading.owner, ""
        if reading.repo and not owner:
            owner = await self._login.get() or ""
            if not owner:
                return self._no_owner(reading.repo)
            of = f"owner {owner} (the owner of the token)"
        else:
            of = f"owner {owner}"
        if owner:
            sent["owner"] = owner
        if reading.repo:
            sent["repo"] = reading.repo
        if reading.corrected:
            note = f"Read as {of}, repo {reading.repo}." if reading.repo else f"Read as {of}."
        return await self._answer(await self._call(self.name, sent), owner, reading.repo, note)

    async def _run_bound(self, fixed: Bound, arguments: dict[str, Any]) -> str:
        if fixed.problem:
            return fixed.problem
        owner = fixed.owner or await self._login.get() or ""
        if not owner:
            return self._no_owner(fixed.repo)
        sent = dict(arguments)
        if self._takes_repository:
            sent["owner"], sent["repo"] = owner, fixed.repo
        if self.scoped and "query" in sent:
            sent["query"] = narrow_query(str(sent["query"]), owner, fixed.repo)
        answer = await self._call(self.name, sent)
        return await self._answer(answer, owner if self._takes_repository else "", fixed.repo, "")

    @staticmethod
    def _no_owner(repo: str) -> str:
        return (
            f'The tool needs the owner of the repository "{repo}" and could not find the owner of '
            f"the token. Give the repository as owner and name, for example {EXAMPLE}."
        )

    async def _answer(self, answer: str, owner: str, repo: str, note: str) -> str:
        """What the agent reads: GitHub's answer, with the sentence for a repository that is not there, and the note of what was corrected."""
        if (
            answer.startswith("Error:")
            and owner
            and repo
            and _NOT_FOUND.search(answer)
            and await self._repository_is_missing(owner, repo)
        ):
            return (
                f"The repository {owner}/{repo} was not found, or the token cannot see it. "
                "Check the name and say in your answer that it could not be read."
            )
        if not note:
            return answer
        return f"{answer}\n{note}" if answer.startswith("Error:") else f"{note}\n{answer}"

    async def _repository_is_missing(self, owner: str, repo: str) -> bool:
        """Whether GitHub does not know the repository for this token: one cheap read of its branches, told apart from a file or an
        issue that is missing in a repository that is there."""
        probe = await self._ask("list_branches", {"owner": owner, "repo": repo, "perPage": 1})
        return probe.startswith("Error:") and bool(_NOT_FOUND.search(probe))
