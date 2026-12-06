"""The catalogue of the event types of the in-process bus: the types distribution 0 declares into the core's slot ``events.types`` (ADR-131, add. 22 and 30).

Every event type that is published on :class:`openartifact.events.EventBus` is declared once here: its name, one sentence, the shape of
its payload (as text) and whether it reaches the browser (is in the list of the page client, ``static/js/tasks/events.js``). The
tests pin the catalogue to the code: ``tests/test_event_catalogue_golden.py`` reads the same publish calls and the same list as the event
contract does.

A distribution declares its own types with :func:`contribute_event`: the name starts with
``<distribution>.`` (so two distributions never meet and none takes a name of distribution 0), and ``browser`` is false, because the
list of the page client is not filled from the catalogue yet. It may *listen* to any declared type through the subscription the bus
has (``subscribe()`` returns the queue of every event; the type of an event is ``event.type``). Publishing a name that is not declared is
never refused: the bus only says so in the log when it was told to (development and tests).
"""

from __future__ import annotations

from openartifact_core import DistributionContext, Registry
from openartifact_core.events import (
    EVENTS_SLOT,
    NAME_PATTERN,
    EventCatalogueError,
    EventType,
)
from openartifact_core.events import catalogue_of as _catalogue_of
from openartifact_core.events import contribute_event as _contribute_event

HOST = "openartifact"

__all__ = [
    "EVENTS",
    "EVENTS_SLOT",
    "NAME_PATTERN",
    "EventCatalogueError",
    "EventType",
    "catalogue_of",
    "contribute_event",
    "contribute_events",
]


def contribute_event(ctx: DistributionContext, event: EventType, *, order: int = 0) -> None:
    """The core's :func:`~openartifact_core.events.contribute_event` (a name of the distribution's own space, no browser claim)."""
    _contribute_event(ctx, event, order=order)


def catalogue_of(registry: Registry, *, host: str = HOST) -> list[EventType]:
    """The declared event types in the order of the slot, distribution 0 being the host that is exempt from the name rule."""
    return _catalogue_of(registry, host=host)


def _t(name: str, description: str, payload: str, browser: bool = True) -> EventType:
    return EventType(name, description, payload, browser)


#: The types distribution 0 publishes, in the order of the slot (numbers 100, 200, ...). ``browser`` is false exactly for the
#: ones ``SERVER_ONLY`` of ``tests/test_event_contract.py`` names.
EVENTS: tuple[EventType, ...] = (
    _t("activity.created", "an entry of the activity feed was recorded", "the ActivityRead model"),
    _t(
        "agent.tool_call",
        "a call of a tool node of an agent started or ended",
        "task_id, execution_id, the node and the state (names and counts, never arguments)",
    ),
    _t(
        "agent.turn",
        "a request of an agent node started or ended",
        "task_id, execution_id, the node, the state and the token counts",
    ),
    _t("agents.changed", "the agents were changed", "{}"),
    _t("artifact_fields.changed", "the artifact fields were saved", "the ArtifactFieldsRead model"),
    _t(
        "assistant.context_request",
        "the assistant asks the open page what it shows",
        "session_id, request_id",
    ),
    _t(
        "assistant.notice",
        "a small fact of the assistant, such as a provider's limit",
        "the public notice: kind, resets_at",
        False,
    ),
    _t(
        "assistant.tool_call",
        "a tool call of an assistant session",
        "session_id and the name and state of the call",
        False,
    ),
    _t(
        "assistant.turn",
        "a round of an assistant session",
        "session_id, the counts and the token split of the round",
    ),
    _t("board.labels", "the labels of the board were changed", "the labels as the page shows them"),
    _t("board.lane_header", "the header of a lane was changed", "the lane header model"),
    _t("board.lanes", "the lanes were changed", "lanes: the list of lane models"),
    _t("board.resync", "the page reads the board again", "{}"),
    _t("board.sort", "the sort of a lane was changed", "the sort model (empty keys left out)"),
    _t("board.states", "the states of cards were changed", "the states as the page shows them"),
    _t("board.updated", "cards were archived or deleted in bulk", "archived, deleted: counts"),
    _t("cards.rules.changed", "the rules of the lanes were applied", "{}"),
    _t("comment.created", "a comment was added to a card", "the CommentRead model"),
    _t("comment.deleted", "a comment was deleted", "id, task_id"),
    _t("comment.updated", "a comment was edited", "the CommentRead model"),
    _t(
        "credentials.changed",
        "a stored credential was created, changed or removed",
        "id, name, action",
    ),
    _t(
        "definition.changed",
        "a definition (graph, guard, agent, ...) was changed",
        "the change entry without values",
    ),
    _t("execution.deleted", "an execution was deleted", "task_id, id"),
    _t("execution.updated", "an execution changed", "task_id, execution: the ExecutionRead model"),
    _t("executions.acknowledged", "the owner acknowledged endings by the system", "ids"),
    _t("executions.uncontrolled", "the system ended executions nobody stopped", "ids"),
    _t("graph.changed", "graphs were changed through another graph", "graph_ids"),
    _t("graph.contract_changed", "the inputs or outputs of a graph changed", "graph_id"),
    _t("guard.fired", "a guard fired in a run", "task_id, execution_id and the firing", False),
    _t(
        "guards.changed",
        "the guards were changed",
        "the change, with graph_id where it has one",
        False,
    ),
    _t("providers.changed", "the providers of the agents were changed", "{}"),
    _t("run.updated", "the run of a card changed", "the RunRead model"),
    _t(
        "settings.changed",
        "a setting was changed",
        "one key of the group that changed: personal, stop, assistant, run_limits, retention or runtimes",
    ),
    _t("startup_findings.acknowledged", "findings of the start were acknowledged", "ids"),
    _t("startup_findings.changed", "a finding of the start was recorded or withdrawn", "code"),
    _t("storage.cleaned", "a clean-up of the storage ran", "at, entries"),
    _t("task.created", "a card was created", "the card model, without warnings"),
    _t("task.deleted", "a card was deleted", "id"),
    _t(
        "task.moved",
        "a card moved to another lane or position and nothing else changed",
        "the card model",
    ),
    _t("task.questions", "the open questions of a card changed", "the questions of the card"),
    _t("task.updated", "the content of a card changed", "the card model"),
    # after the others, so the numbers of the types that were declared before stay what they were
    _t(
        "notification.sent",
        "a short, temporary hint for the user (never stored)",
        "type, kind, params, text, link, at",
    ),
)


def contribute_events(ctx: DistributionContext) -> None:
    """Distribution 0 declares its types (it is the host: its names need no prefix and may reach the browser)."""
    for number, event in enumerate(EVENTS, start=1):
        _contribute_event(ctx, event, order=number * 100, host=True)
