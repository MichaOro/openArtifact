"""What the OpenAPI document says about errors and limits, defined once for every router.

The error answers are real: ``{"detail": "..."}`` from the application's handlers and middlewares
(``app.py``, ``security.py``, ``hardening.py``). The exception is ``413``, which the body limit
answers as plain text. A route lists the statuses its code can produce with :func:`errors`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import Response, status
from pydantic import BaseModel

from openartifact.models.enums import RunStatus

if TYPE_CHECKING:
    from openartifact.engine.schemas import RunRead

#: Executions of one artifact: ``GET .../executions`` returns the newest ``limit`` (no cursor; ``total``
#: says how many exist). The global list (``engine/history_query.py``) pages with a cursor, 1 to 200.
ARTIFACT_EXECUTIONS_DEFAULT_LIMIT = 100
ARTIFACT_EXECUTIONS_MAX_LIMIT = 500


class ErrorDetail(BaseModel):
    """The body of every refused request (except ``413`` and ``422``)."""

    detail: str


class ValidationIssue(BaseModel):
    """One value a request got wrong: where (``loc``), what kind of problem (``type``) and in words (``msg``); the value itself is
    never repeated."""

    type: str
    loc: list[str | int]
    msg: str


class ValidationErrorDetail(BaseModel):
    """The body of a ``422``: a sentence when a service refuses a value, a list when the request does not match its schema
    (``app.py``, the handler of ``RequestValidationError``; SA-09)."""

    detail: str | list[ValidationIssue]


_JSON = {"model": ErrorDetail}
_RESPONSES: dict[int, dict[str, Any]] = {
    401: {
        **_JSON,
        "description": "No or a wrong API token (or session cookie). Only when a token is configured; "
        "``/api/v1`` always needs it. Sent with ``WWW-Authenticate: Bearer``.",
    },
    403: {
        **_JSON,
        "description": "A browser request from another site or origin (state-changing methods only).",
    },
    404: {
        **_JSON,
        "description": "The artifact, lane, graph, node, edge, execution, step or secret does not exist.",
    },
    409: {
        **_JSON,
        "description": "The request conflicts with the current state (e.g. the artifact is being processed, or a lane to delete still holds artifacts).",
    },
    413: {
        "description": "The request body is larger than the limit (``OPENARTIFACT_MAX_REQUEST_BYTES``). Plain text.",
        "content": {"text/plain": {"schema": {"type": "string"}}},
    },
    415: {**_JSON, "description": "The body is not sent as ``application/json``."},
    422: {
        "model": ValidationErrorDetail,
        "description": "A value is invalid; ``detail`` says which: a sentence, or a list of ``loc``/``type``/``msg`` when the "
        "request does not match the schema.",
    },
    429: {
        **_JSON,
        "description": "Too close to the last request of its kind (the minimum spacing of a guard heartbeat).",
    },
    502: {**_JSON, "description": "A provider could not be reached or did not answer usably."},
    503: {
        **_JSON,
        "description": "The server cannot take this request now (e.g. too many open event streams).",
    },
}


def errors(*codes: int, write: bool = False, body: bool = False) -> dict[int | str, dict[str, Any]]:
    """The ``responses=`` of a route: ``codes``, plus ``403``/``413`` for a state-changing method
    (``write``) and ``415`` when it takes a JSON body (``body``)."""
    chosen = list(codes)
    if write:
        chosen += [403, 413]
    if body:
        chosen.append(415)
    return {code: _RESPONSES[code] for code in sorted(set(chosen))}


#: Every router of ``/api`` answers 401 (with a token configured, the access gate asks for it).
GATED = errors(401)


#: The documented answer of a route that starts an execution: ``201`` when it began, ``202`` when it was queued (ADR-129).
STARTED_OR_QUEUED: dict[int | str, dict[str, Any]] = {
    202: {
        "description": "The start had to wait (a limit of executions at the same time is reached, or others wait already): the execution is "
        "``queued`` and ``queue_position`` says its place (1 is next). It begins by itself, first in first out."
    }
}


def accepted_if_queued(response: Response, run: RunRead | None) -> None:
    """Answer ``202`` instead of the route's ``201`` when the execution it started is queued."""
    if run is not None and run.status == RunStatus.QUEUED:
        response.status_code = status.HTTP_202_ACCEPTED
