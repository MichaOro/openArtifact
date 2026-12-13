"""What the GitHub MCP node does between the model and GitHub's server (ADR-165, ADR-166).

The model passes ``owner`` and ``repo`` the way it plausibly writes them, and GitHub's search is limited per token. This module is the
part of the node that reads what was written, binds a repository when the node has one, keeps the budget of searches and turns what GitHub
answers into sentences the agent can act on. It makes no call itself: the toolbox gives it the function that does. Code is read from a
throw-away copy of the repository when the node has copies (``agents/github_copy.py``): what the copy can answer is answered here and
costs nothing of the budget, the rest goes to GitHub.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from openartifact.agents import github_local
from openartifact.agents.github_copy import Copies, CopyError
from openartifact.agents.github_search_job import Query, Unsupported, parse_query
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

#: The tools the copy of the repository answers (``find_files`` only it: GitHub has no such tool).
LOCAL_TOOLS = ("get_file_contents", "search_code", "find_files")
FIND_FILES = "find_files"

#: The tools whose repository is a qualifier of the query text: a node that holds a repository adds it there.
QUERY_SCOPED = ("search_code", "search_issues", "search_pull_requests", "search_commits")
#: A place a query names (``repo:``, ``org:``, ``user:``), not one it leaves out (``-repo:``).
_PLACE = re.compile(r"(?<!\S)(?:repo|org|user):\S+", re.IGNORECASE)

#: GitHub's own words when it refuses a call for the rate limit, and the wait it names (``Retry after 27-46s``: the larger number).
_RATE_LIMIT = re.compile(r"rate limit", re.IGNORECASE)
_RETRY_AFTER = re.compile(r"retry after\s*(\d+)(?:\s*-\s*(\d+))?\s*s", re.IGNORECASE)
#: The wait when GitHub names none, and the longest wait the node reports.
DEFAULT_WAIT = 60
LONGEST_WAIT = 3600
#: The window of the budget: GitHub's search limits are counted per minute.
WINDOW = 60.0
#: Searches by default per minute for one token: GitHub allows 9 code searches and 30 others (docs.github.com, rate limits for the REST API).
CODE_PER_MINUTE = 6
SEARCH_PER_MINUTE = 20
LIMIT_BOUNDS = (1, 600)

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


def group_of(name: str) -> str | None:
    """The budget a tool counts against: ``code`` for ``search_code``, ``search`` for every other tool whose name starts with ``search_``
    (GitHub counts them together), ``None`` for a tool that does not search."""
    if name == "search_code":
        return "code"
    return "search" if name.startswith("search_") else None


def token_key(token: str | None) -> str:
    """What the budget keeps of a token to tell it from another one: a hash, never the token."""
    return hashlib.sha256((token or "").encode()).hexdigest()[:16]


def wait_of(answer: str) -> int | None:
    """The seconds GitHub says to wait when ``answer`` is its rate-limit error, ``None`` for any other answer (a file that mentions the
    words is no error)."""
    if not answer.startswith("Error:") or not _RATE_LIMIT.search(answer):
        return None
    found = _RETRY_AFTER.search(answer)
    seconds = max(int(n) for n in found.groups() if n) if found else DEFAULT_WAIT
    return max(1, min(seconds, LONGEST_WAIT))


@dataclass(frozen=True)
class Limits:
    """The calls a minute a node allows itself for one token (its Advanced settings)."""

    code: int = CODE_PER_MINUTE
    search: int = SEARCH_PER_MINUTE

    @classmethod
    def of(cls, config: Mapping[str, Any]) -> Limits:
        def number(key: str, default: int) -> int:
            given = config.get(key)
            try:
                value = int(given) if given is not None else default
            except (TypeError, ValueError):
                return default
            return max(LIMIT_BOUNDS[0], min(value, LIMIT_BOUNDS[1]))

        return cls(
            number("search_code_per_minute", CODE_PER_MINUTE),
            number("search_per_minute", SEARCH_PER_MINUTE),
        )

    def of_group(self, group: str) -> int:
        return self.code if group == "code" else self.search


class Budget:
    """The searches made with a token in the last minute, kept in memory by the process (one process per data directory, ADR-094) and
    shared by every run that uses the token. It never waits and never sleeps: ``take`` says how long it would be."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._calls: dict[tuple[str, str], deque[float]] = {}
        self._closed: dict[tuple[str, str], float] = {}

    def take(self, key: str, group: str, limit: int) -> int:
        """``0`` and the call is counted, or the seconds (rounded up, at least one) until a call is free: then nothing is counted."""
        now = self._clock()
        place = (key, group)
        if (until := self._closed.get(place, 0.0)) > now:
            return max(1, math.ceil(until - now))
        calls = self._calls.setdefault(place, deque())
        while calls and calls[0] <= now - WINDOW:
            calls.popleft()
        if len(calls) >= limit:
            return max(1, math.ceil(calls[len(calls) - limit] + WINDOW - now))
        calls.append(now)
        return 0

    def close(self, key: str, group: str, seconds: int) -> None:
        """GitHub itself refused for ``seconds``: every call of the group is answered here until then."""
        self._closed[(key, group)] = self._clock() + seconds


#: The budget of the process.
BUDGET = Budget()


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


def used_up(seconds: int, *, search: bool) -> str:
    """What the agent reads when the budget of searches, or GitHub's own limit, is used up: it is told to go on with other work."""
    what = "Search budget used up" if search else "GitHub's rate limit is used up"
    return f"{what}, available again in {seconds} s. Do not repeat this call now: use other tools (for example read files directly) or continue with other work."


def _missing(owner: str, repo: str) -> str:
    return (
        f"The repository {owner}/{repo} was not found, or the token cannot see it. "
        "Check the name and say in your answer that it could not be read."
    )


def _invalid(problem: Unsupported) -> str:
    return (
        f"This search cannot be run: {problem.reason}. "
        "Write the pattern again, or search for words."
    )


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
        budget: Budget | None = None,
        key: str = "",
        limits: Limits | None = None,
        copies: Copies | None = None,
    ) -> None:
        self.name = name
        self._copies = copies
        self._budget = budget
        self._key = key
        self._limits = limits or Limits()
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
            return await self._dispatch(arguments, None, "", "", "")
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
        where = (owner, reading.repo) if reading.repo else None
        return await self._dispatch(sent, where, owner, reading.repo, note)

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
        return await self._dispatch(
            sent, (owner, fixed.repo), owner if self._takes_repository else "", fixed.repo, ""
        )

    async def _dispatch(
        self,
        sent: dict[str, Any],
        where: tuple[str, str] | None,
        owner: str,
        repo: str,
        note: str,
    ) -> str:
        """The answer to a call whose repository is read: from the local copy when it can answer, else from GitHub (``owner`` and
        ``repo`` are what the not-found sentence names, ``where`` the repository a copy is made of)."""
        local, why = await self._local(sent, where)
        if local is not None:
            if not note:
                return local
            return f"{local}\n{note}" if local.startswith("Error:") else f"{note}\n{local}"
        answer = await self._send(sent)
        return await self._answer(answer, owner, repo, " ".join(t for t in (note, why) if t))

    async def _local(
        self, sent: dict[str, Any], where: tuple[str, str] | None
    ) -> tuple[str | None, str]:
        """``(answer, "")`` from the local copy; ``(None, note)`` when GitHub is to answer (the note says why, when the copy was meant
        to answer)."""
        copies = self._copies
        if copies is None or self.name not in LOCAL_TOOLS:
            return None, ""
        query: Query | None = None
        ref = ""
        if self.name == "search_code":
            parsed = parse_query(str(sent.get("query") or ""))
            if isinstance(parsed, Unsupported):
                return (_invalid(parsed), "") if parsed.invalid else (None, "")
            query = parsed
            if where is None and parsed.repo:
                owner_name, _, repo_name = parsed.repo.partition("/")
                where = (owner_name, repo_name)
        elif self.name == "get_file_contents":
            found = github_local.archive_ref(sent)
            if found is None:
                return None, ""
            ref = found
        if where is None:
            if self.name == FIND_FILES:
                return "find_files needs a repository: give the owner and the name.", ""
            return None, ""
        owner, repo = where
        try:
            copy = await copies.get(owner, repo, ref)
        except CopyError as error:
            return await self._without_copy(error, owner, repo, ref)
        copy.served += 1
        if query is not None:
            return await github_local.search_code(copy, query), ""
        if self.name == FIND_FILES:
            return github_local.find_files(copy, str(sent.get("pattern") or "")), ""
        text = github_local.read_contents(copy, sent)
        if text is None:
            return None, "Read from GitHub: the file is larger than the local copy keeps."
        return text, ""

    async def _without_copy(
        self, error: CopyError, owner: str, repo: str, ref: str
    ) -> tuple[str | None, str]:
        if error.kind == "not_found":
            if await self._repository_is_missing(owner, repo):
                return _missing(owner, repo), ""
            if ref:
                return (
                    f"The ref {ref} was not found in the repository {owner}/{repo}. "
                    "Check the name of the branch, the tag or the commit.",
                    "",
                )
        if self.name == FIND_FILES:
            return (
                f"find_files could not read {owner}/{repo}: {error}. "
                "Use get_file_contents with the path of a directory to list its files.",
                "",
            )
        return None, f"Read from GitHub, not from a local copy: {error}."

    async def _send(self, arguments: dict[str, Any]) -> str:
        """The call itself, inside the budget: a search over the budget is answered here, and GitHub's rate-limit error becomes the same
        kind of answer (the group is then closed for the time GitHub named). Nothing waits."""
        group = group_of(self.name)
        if self._budget is not None and group is not None:
            wait = self._budget.take(self._key, group, self._limits.of_group(group))
            if wait:
                return used_up(wait, search=True)
        answer = await self._call(self.name, arguments)
        if (seconds := wait_of(answer)) is None:
            return answer
        if self._budget is not None and group is not None:
            self._budget.close(self._key, group, seconds)
        return used_up(seconds, search=group is not None)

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
            return _missing(owner, repo)
        if not note:
            return answer
        return f"{answer}\n{note}" if answer.startswith("Error:") else f"{note}\n{answer}"

    async def _repository_is_missing(self, owner: str, repo: str) -> bool:
        """Whether GitHub does not know the repository for this token: one cheap read of its branches, told apart from a file or an
        issue that is missing in a repository that is there."""
        probe = await self._ask("list_branches", {"owner": owner, "repo": repo, "perPage": 1})
        return probe.startswith("Error:") and bool(_NOT_FOUND.search(probe))
