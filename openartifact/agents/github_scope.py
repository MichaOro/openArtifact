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
    """

    def __init__(
        self,
        name: str,
        call: Call,
        ask: Call,
        *,
        takes_repository: bool,
        login: Login | None = None,
    ) -> None:
        self.name = name
        self._call = call
        self._ask = ask
        self._takes_repository = takes_repository
        self._login = login or Login(ask)

    async def run(self, arguments: dict[str, Any]) -> str:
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
                return (
                    f'The tool needs the owner of the repository "{reading.repo}" and could not find the owner of '
                    f"the token. Give the repository as owner and name, for example {EXAMPLE}."
                )
            of = f"owner {owner} (the owner of the token)"
        else:
            of = f"owner {owner}"
        if owner:
            sent["owner"] = owner
        if reading.repo:
            sent["repo"] = reading.repo
        if reading.corrected:
            note = f"Read as {of}, repo {reading.repo}." if reading.repo else f"Read as {of}."
        answer = await self._call(self.name, sent)
        if (
            answer.startswith("Error:")
            and owner
            and reading.repo
            and _NOT_FOUND.search(answer)
            and await self._repository_is_missing(owner, reading.repo)
        ):
            return (
                f"The repository {owner}/{reading.repo} was not found, or the token cannot see it. "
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
