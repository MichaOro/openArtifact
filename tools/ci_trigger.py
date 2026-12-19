#!/usr/bin/env python3
"""A push to a branch that has an open pull request does not run the CI twice (card #465). Standard library only.

``ci.yml`` runs on ``pull_request`` and on ``push`` to ``main`` and ``develop`` (ADR-187). When a pull request is open for the
branch, the pull request run is the one the ruleset requires, so the push run steps aside: this tool writes ``skip=true`` to
``$GITHUB_OUTPUT`` and the jobs of the run do not start. A push to ``main`` or ``develop`` (``ALWAYS_RUN``) never steps aside:
each of their commits keeps its own result, also while the pull request of ``develop`` into ``main`` is open, whose runs a newer
push cancels. Only a push is ever skipped, and whatever goes wrong (no network, no permission, a limit of the API, a reply that
is not a list) means ``skip=false``: run.

Environment: ``GITHUB_REPOSITORY``, ``BRANCH``, ``EVENT`` (the event name), ``GITHUB_TOKEN`` (optional), ``GITHUB_OUTPUT``.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

API = "https://api.github.com"
# the branches whose every commit keeps its own result (ADR-187; ci.yml never cancels their runs): a push to them always runs
ALWAYS_RUN = frozenset({"main", "develop"})


def fetch_json(url: str, token: str | None) -> Any:
    request = urllib.request.Request(
        url, headers={"Accept": "application/vnd.github+json", "User-Agent": "ci-trigger"}
    )
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=15) as reply:
        return json.loads(reply.read().decode("utf-8"))


def should_skip(
    repository: str,
    branch: str,
    token: str | None,
    fetch: Callable[[str, str | None], Any] = fetch_json,
) -> bool:
    if not repository or not branch or "/" not in repository or branch in ALWAYS_RUN:
        return False
    owner = repository.split("/", 1)[0]
    query = urllib.parse.urlencode({"state": "open", "head": f"{owner}:{branch}", "per_page": 1})
    url = f"{API}/repos/{repository}/pulls?{query}"
    # the token first; when it is refused (no right to read pull requests) the same public question without it
    for attempt in [token, None] if token else [None]:
        try:
            reply = fetch(url, attempt)
        except Exception:  # any failure means: run
            continue
        return isinstance(reply, list) and len(reply) > 0
    return False


def main() -> int:
    skip = False
    if os.environ.get("EVENT") == "push":
        skip = should_skip(
            os.environ.get("GITHUB_REPOSITORY", ""),
            os.environ.get("BRANCH", ""),
            os.environ.get("GITHUB_TOKEN") or None,
            fetch_json,
        )
    line = f"skip={'true' if skip else 'false'}\n"
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(line)
    print(line, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
