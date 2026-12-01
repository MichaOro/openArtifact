"""The error kinds of a node result (ADR-112): the one small list of keywords a failed node names its failure by.

A failed node says *why* in two ways: ``reason`` (free text for people, it changes with the wording and the language) and ``error_kind``
(a keyword from this list, for a condition: ``${(Node).error_kind}`` is read by an If, a Switch, a Set and a guard as a plain text). The
list is **small and stable**: a keyword stays what it means, a new one is added only when a failure that really exists fits none. The
keywords are never translated; the labels people read come from the language files (``error_kinds.<keyword>`` in ``i18n``).

Every failure site of every kind of node names its keyword when it makes the failed result (``engine.results.failed(reason, kind=...)``);
a result that fails without one gets ``unknown``, so the field is never empty on a failure and never set on a success.
"""

from __future__ import annotations

from typing import Final, Literal

ErrorKind = Literal[
    "result_missing",
    "result_invalid",
    "script_failed",
    "invalid_input",
    "credentials_missing",
    "permission_denied",
    "not_found",
    "refused",
    "unavailable",
    "timeout",
    "budget_tokens",
    "budget_time",
    "iterations_limit",
    "stalled",
    "limit_reached",
    "unknown",
]

#: The keywords and what each one means (English, one line; the labels for people are in the language files).
ERROR_KINDS: Final[dict[str, str]] = {
    "result_missing": "an agent did not report its result: it answered in text although its answer format asks for the report tool",
    "result_invalid": "the result does not fit the answer format, also after the one correction",
    "script_failed": "a command or script ran and reported failure: a non-zero exit code, or the result protocol said ok false",
    "invalid_input": "a setting or a value the node was given cannot be used: empty, malformed, out of range, a reference that does not resolve",
    "credentials_missing": "a secret or a credential the node needs is not set or cannot be read",
    "permission_denied": "the node or the service it called is not allowed to do this: HTTP 401 or 403, a switched-off kind, a refused login",
    "not_found": "what the node was pointed at is not there: a file, a data source, a card, an HTTP 404 or 410",
    "refused": "the service or the application said no for another reason: an HTTP 4xx, a SQL error, an address the node may not reach, a card that is archived",
    "unavailable": "the service could not be reached or failed on its side: no connection, a network error, HTTP 5xx, 408 or 429",
    "timeout": "a time limit of the node or of its request was reached",
    "budget_tokens": "an agent used up its token budget (only with the agent setting On limit: Fail)",
    "budget_time": "an agent used up the time of its node (only with the agent setting On limit: Fail)",
    "iterations_limit": "an agent reached its limit of rounds (only with the agent setting On limit: Fail)",
    "stalled": "an agent made no progress: the same call with the same result again and again (only with the agent setting On limit: Fail)",
    "limit_reached": "a limit of a list or a loop was reached: too many items or rounds, a joined or collected text too long",
    "unknown": "a failure that fits no other keyword",
}

#: The keywords in the order the editors offer them.
KIND_NAMES: Final[tuple[str, ...]] = tuple(ERROR_KINDS)


def is_kind(value: object) -> bool:
    """Whether ``value`` is one of the keywords."""
    return isinstance(value, str) and value in ERROR_KINDS


def kind_for_http_status(status: int) -> ErrorKind:
    """The keyword for an HTTP status that a service answered with and the node does not accept (401 and 403 are a refused permission, 404
    and 410 a missing target, 408, 429 and 5xx a service that is not available now, every other status a refusal)."""
    if status in (401, 403):
        return "permission_denied"
    if status in (404, 410):
        return "not_found"
    if status in (408, 429) or status >= 500:
        return "unavailable"
    return "refused"


def kind_for_application_status(status: int) -> ErrorKind:
    """The keyword for a request of the application itself that was refused with this HTTP status (an ``ArtifactError``): 400 and 422 are a
    value that cannot be used, every other status reads as for a service (404 a missing target, 403 a refused permission, 409 a refusal)."""
    if status in (400, 422):
        return "invalid_input"
    return kind_for_http_status(status)
