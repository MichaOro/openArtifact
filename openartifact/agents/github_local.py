"""What the GitHub MCP node answers from its local copy of a repository (ADR-166): a file, a directory, the code search and the search for
file names. The answers have the shape of the answers of GitHub's server as far as a model relies on them, and each is bounded. What the
copy cannot answer is returned as ``None`` and the tool asks GitHub.

Everything read here is text of somebody else's repository: it is read as data and never imported, run or followed.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import resource
import sys
from pathlib import Path
from typing import Any

from openartifact.agents import github_search_job as job
from openartifact.agents.github_copy import RepositoryCopy

#: The most bytes of one file the answer shows: the most a file of the copy has (5 MiB, ``github_copy.Limits.file_bytes``; a larger file is not in the copy and GitHub
#: answers), so a file is never cut here (ADR-142, second pass; it was 100,000 bytes, with no way to read the rest). What the model gets is bounded by the agent's own
#: setting *Tool result limit* (ADR-170), which has no upper limit and names itself where it cuts.
CONTENT_LIMIT = 5 * 1024 * 1024
LISTING_LIMIT = 300
FIND_LIMIT = 100
#: How long a search may take, and how long a child that does not answer in time is given beyond that before it is ended.
SEARCH_SECONDS = 8.0
GRACE_SECONDS = 1.5
#: What the child process may use.
CHILD_MEMORY = 1024 * 1024 * 1024
RESULT_LIMIT = 2 * 1024 * 1024

_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@+-]*$")


def archive_ref(arguments: dict[str, Any]) -> str | None:
    """The ref of a read as an archive of GitHub names it ("" is the default branch), or ``None`` when it is none (a pull request's ref,
    or a text that is no ref): such a read goes to GitHub. ``sha`` wins over ``ref``."""
    given = str(arguments.get("sha") or "").strip() or str(arguments.get("ref") or "").strip()
    for prefix in ("refs/heads/", "refs/tags/"):
        if given.startswith(prefix):
            given = given[len(prefix) :]
            break
    else:
        if given.startswith("refs/"):
            return None
    if not given:
        return ""
    if not _REF.match(given) or ".." in given.split("/") or given.endswith("/"):
        return None
    return given


# ── get_file_contents ─────────────────────────────────────────────────────────────────────────────────────────────


def read_contents(copy: RepositoryCopy, arguments: dict[str, Any]) -> str | None:
    """The answer of ``get_file_contents`` from the copy: the text of a file, the listing of a directory, or an ``Error:`` for a path
    that is not there. ``None`` for a file the copy leaves out (too large): GitHub has it."""
    path = str(arguments.get("path") or "").strip()
    parts = [part for part in path.split("/") if part not in ("", ".")]
    if ".." in parts:
        return f'The path "{path}" is not inside the repository. Give a path from the root of the repository.'
    relative = "/".join(parts)
    where = f"{copy.label} ({copy.ref_text}, local copy)"
    if not relative:
        return _listing(copy, "")
    if relative in copy.files:
        return _file(copy, relative)
    if relative in copy.skipped:
        return None
    prefix = relative + "/"
    if any(name.startswith(prefix) for name in (*copy.files, *copy.skipped)):
        return _listing(copy, relative)
    return f'Error: the path "{relative}" was not found in {where}'


def _file(copy: RepositoryCopy, relative: str) -> str:
    size = copy.files[relative]
    data = (copy.root / relative).read_bytes()
    if b"\0" in data[: job.BINARY_PROBE]:
        return f'"{relative}" is a binary file ({size} bytes), it is not shown as text.'
    text = data.decode("utf-8", "replace")
    if len(text.encode("utf-8")) <= CONTENT_LIMIT:
        return text
    lines = text.split("\n")
    shown: list[str] = []
    used = 0
    for line in lines:
        cost = len(line.encode("utf-8")) + 1
        if used + cost > CONTENT_LIMIT:
            break
        shown.append(line)
        used += cost
    if not shown:  # one line longer than the limit
        cut = text.encode("utf-8")[:CONTENT_LIMIT].decode("utf-8", "ignore")
        return f"{cut}\n[cut: the first {CONTENT_LIMIT} bytes of a file of {size} bytes shown]"
    total = len(lines) - 1 if text.endswith("\n") else len(lines)
    return "\n".join(shown) + f"\n[cut: lines 1-{len(shown)} of {total} shown]"


def _listing(copy: RepositoryCopy, relative: str) -> str:
    base = f"{relative}/" if relative else ""
    directories: set[str] = set()
    files: dict[str, int] = {}
    for name, size in {**{n: -1 for n in copy.skipped}, **copy.files}.items():
        if not name.startswith(base):
            continue
        head, slash, _ = name[len(base) :].partition("/")
        if slash:
            directories.add(head)
        else:
            files[head] = size
    entries: list[dict[str, Any]] = [
        {"type": "dir", "name": name, "path": f"{base}{name}", "size": 0}
        for name in sorted(directories)
    ]
    entries += [
        {"type": "file", "name": name, "path": f"{base}{name}", "size": max(size, 0)}
        for name, size in sorted(files.items())
    ]
    text = json.dumps(entries[:LISTING_LIMIT])
    if len(entries) > LISTING_LIMIT:
        text += f"\n[cut: {LISTING_LIMIT} of {len(entries)} entries shown]"
    return text


# ── search_code ───────────────────────────────────────────────────────────────────────────────────────────────────


async def search_code(
    copy: RepositoryCopy, query: job.Query, *, seconds: float = SEARCH_SECONDS
) -> str:
    """The answer of ``search_code`` from the copy, in the shape of GitHub's: ``total_count``, ``incomplete_results``, ``items``."""
    candidates = [
        path
        for path in job.matching_paths(query, list(copy.files))
        if copy.files[path] <= job.MAX_FILE_BYTES
    ]
    note = ""
    if query.regexes:
        found = await _in_child(copy.root, candidates, query, seconds)
        if found is None:
            found = {"total": 0, "incomplete": True, "items": []}
            note = (
                "The search with the regular expression did not finish in time and was stopped: "
                "use a simpler pattern, or words."
            )
    else:
        found = await asyncio.to_thread(
            job.search, str(copy.root), candidates, query, seconds=seconds
        )
    if found["incomplete"] and not note:
        note = "The search ran out of time before every file was read; the list may be incomplete."
    answer: dict[str, Any] = {
        "total_count": found["total"],
        "incomplete_results": found["incomplete"],
        "items": [
            {
                "name": item["path"].rsplit("/", 1)[-1],
                "path": item["path"],
                "repository": {"full_name": copy.label},
                "text_matches": [
                    {"line": number, "fragment": fragment} for number, fragment in item["lines"]
                ],
            }
            for item in found["items"]
        ],
    }
    if note:
        answer["note"] = note
    return json.dumps(answer)


def _limits() -> None:  # runs in the child before it starts
    resource.setrlimit(resource.RLIMIT_AS, (CHILD_MEMORY, CHILD_MEMORY))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


async def _in_child(
    root: Path, paths: list[str], query: job.Query, seconds: float
) -> dict[str, Any] | None:
    """The search in a process of its own that is ended when it does not answer in time (``None`` then): the pattern cannot be
    interrupted from inside. The child gets no environment and the files it reads are the copy's only."""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        job.__file__,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={},
        preexec_fn=_limits,
        start_new_session=True,
    )
    request = job.job_of(str(root), paths, query, seconds, job.MAX_ITEMS).encode()
    try:
        async with asyncio.timeout(seconds + GRACE_SECONDS):
            out, _ = await process.communicate(request)
    except TimeoutError:
        return None
    finally:
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
    if process.returncode != 0 or len(out) > RESULT_LIMIT:
        return None
    try:
        result = json.loads(out)
    except ValueError:
        return None
    return result if isinstance(result, dict) else None


# ── find_files ────────────────────────────────────────────────────────────────────────────────────────────────────


def _glob(pattern: str) -> re.Pattern[str]:
    """A glob on the path as a regular expression: ``*`` and ``?`` stay inside a directory, ``**`` crosses them."""
    out = []
    i = 0
    while i < len(pattern):
        char = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
            continue
        if pattern.startswith("**", i):
            out.append(".*")
            i += 2
            continue
        out.append("[^/]*" if char == "*" else "[^/]" if char == "?" else re.escape(char))
        i += 1
    return re.compile("".join(out) + r"\Z", re.IGNORECASE)


def find_files(copy: RepositoryCopy, pattern: str) -> str:
    """The paths of the copy that match the glob ``pattern`` (without a slash it is matched against the file name), at most
    :data:`FIND_LIMIT`."""
    text = (pattern or "").strip().lstrip("/")
    if not text:
        return 'find_files needs a pattern, for example "*.css" or "src/**/*.py".'
    compiled = _glob(text)
    on_name = "/" not in text
    found = sorted(
        path
        for path in (*copy.files, *copy.skipped)
        if compiled.match(path.rsplit("/", 1)[-1] if on_name else path)
    )
    noun = "file" if len(found) == 1 else "files"
    lines = [f'{len(found)} {noun} match "{text}" in {copy.label} ({copy.ref_text}, local copy)']
    lines += found[:FIND_LIMIT]
    if len(found) > FIND_LIMIT:
        lines.append(f"[showing the first {FIND_LIMIT} of {len(found)}]")
    return "\n".join(lines)
