"""Server-sent events endpoint (``GET /api/events``)."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from openartifact.api.contract import GATED, errors
from openartifact.api.deps import EventBusDep, get_artifacts
from openartifact.events import event_stream
from openartifact.security import current_session
from openartifact_core.events import StreamCheck

router = APIRouter(prefix="/api", tags=["events"], responses=GATED)


def _session_check(request: Request) -> StreamCheck | None:
    """The stream's test that a browser session is still usable (ADR-194); ``None`` for a token, a managed token or open mode,
    which have no session to revoke. The core's stream takes it as a plain callable and knows nothing of sessions."""
    session_id = current_session.get()
    sessions = getattr(request.app.state, "sessions", None)
    if session_id is None or sessions is None:
        return None

    async def check() -> bool:
        return bool(await sessions.usable(session_id))

    return check


def _opening(request: Request, stop: str | None) -> Callable[[], Awaitable[str | None]] | None:
    """What a page that carries the switch's state in its first HTML (``stop`` is the ``mark`` it came with) is told when the stream opens:
    the state, if it is not the one the page shows. The stream is subscribed by then, so a change between the page and the stream
    reaches the page either here or as an event."""
    if not stop:
        return None

    async def opening() -> str | None:
        state = await get_artifacts(request).stop_switch_state()
        if state.mark() == stop:
            return None
        payload = json.dumps({"stop": state.model_dump(mode="json")}, separators=(",", ":"))
        return f"event: settings.changed\ndata: {payload}\n\n"

    return opening


@router.get(
    "/events",
    summary="Stream board events",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "A server-sent event stream (``event:`` name, ``data:`` JSON).",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        **errors(422, 503),
    },
)
async def stream_events(
    request: Request,
    bus: EventBusDep,
    check: Annotated[StreamCheck | None, Depends(_session_check)] = None,
    stop: Annotated[
        str | None,
        Query(
            max_length=64,
            description="The state of the emergency stop the page was rendered with (its ``mark``). When the state differs as the stream "
            "opens, a ``settings.changed`` with ``stop`` is the first frame, so the page does not have to read it again.",
        ),
    ] = None,
) -> StreamingResponse:
    """Stream the application's events, each with its ``event:`` name and a JSON ``data:`` payload. The browser listens
    to every name in this first list (``EVENT_TYPES`` in ``static/js/tasks/events.js``; ``tests/test_event_contract.py``
    checks that each is published, that every published name is in it or server-only, and that a name a page handles is
    in it):

    - ``task.created``, ``task.updated``, ``task.moved`` (lane or position only): the artifact; ``task.deleted``
      (``{"id"}``).
    - ``board.resync`` (``{}``): reload the list (positions renumbered, a parent deleted, the card rules applied).
    - ``board.updated`` (``{"archived", "deleted"}``, with ``"restored"`` when a card left the archive): a card was
      archived by hand or taken out of the archive, or the sweep of the card rules archived or deleted cards;
      ``board.resync`` follows.
    - ``board.lanes`` (``{"lanes": [...]}``): the lanes, after one was added, renamed, restyled or deleted; those changes
      never move artifacts.
    - ``cards.rules.changed`` (``{}``): the card rules of a lane or of the board were saved; ``board.resync`` follows.
    - ``artifact_fields.changed``: the artifact fields after they were saved (as ``GET /api/artifact-fields``).
    - ``run.updated``: the state of a run, see ``GET /api/runs``.
    - ``execution.updated`` (``{"task_id", "execution"}``): the summary of an execution, when it starts and whenever its
      status changes; ``execution.deleted`` (``{"task_id", "id"}``): by hand, by retention or by the operator's guard;
      each leaves a trace in the activity.
    - ``comment.created`` / ``comment.updated`` (the comment) and ``comment.deleted`` (``{"id", "task_id"}``).
    - ``activity.created``: an entry of the artifact's activity, see ``GET /api/tasks/{ref}/activity``.
    - ``agents.changed`` and ``providers.changed`` (``{}``): an agent or a model provider changed.
    - ``credentials.changed`` (``{"id", "name", "action"}``): a credential was created, updated, rotated, revoked,
      enabled, disabled, tested or deleted.
    - ``settings.changed``: one of ``{"run_limits"}``, ``{"retention"}``, ``{"personal"}``, ``{"stop"}`` (the STOP
      switch) or ``{"ui_layout"}``, with the new value.
    - ``storage.cleaned`` (``{"at", "entries"}``): a pass of the background storage cleaner ended.
    - ``notification.sent`` (``{"type", "kind", "params", "text", "link", "at"}``): a short hint for the user, shown for a while by every open page (bottom
      right) and never stored: a page that is not open does not get it and a reload does not bring it back. ``type`` is ``error``, ``success``, ``warning``
      or ``info``; ``kind`` and ``params`` say what happened (``execution.done``, ``execution.failed`` or ``execution.stopped`` with the card ``number`` and the
      ``execution_id``; ``message`` for what was sent freely) and the page words them in its language; ``text`` is the English sentence (at most 200
      characters, plain text) the page shows when it does not know the kind; ``link`` is ``null`` or a path of the application such as ``/executions``.
      Sent when an execution of a card ends (never a dry run or a hidden card) and by ``POST /api/notifications``, ``POST /api/v1/notifications`` and
      the MCP tool ``send_notification`` (ADR-143). Also sent when something of a type the user chose happens to a card they watch (``kind`` ``card.<type>``
      with the card ``number``, ``link`` to the history of the card; the user's own changes in the browser send none) and, for a watched card, the ending
      of an execution then leads to the history of the card (ADR-149). The event itself is still never stored; what happens to a watched card while no
      page is connected is kept apart, as ``GET /api/notifications/missed``.
    - ``graph.changed`` (``{"graph_ids"}``): other graphs whose nodes or edges changed with an edit (open editors
      reload); ``graph.contract_changed`` (``{"graph_id"}``): a publication or a discarded draft changed the inputs and
      outputs the pipelines that use the graph see.
    - ``agent.tool_call`` (``{"task_id", "execution_id", "agent_node_id", "tool_node_id", "tool_node_name", "tool",
      "state", "ok", "duration_ms"}``): a tool call of an agent node of a running execution started (``state``
      ``started``) or ended (``finished``, with ``ok`` and ``duration_ms``); names and states only, never arguments or
      results; the flow page shows the tool node working; ``turn`` is the round of the agent it belongs to.
    - ``agent.turn`` (``{"task_id", "execution_id", "agent_node_id", "turn", "state", "text", "finish_reason",
      "tokens", "total_tokens", "tool_calls", "wrap_up", "error"}``): a request of an agent node to its model started
      (``started``, ``wrap_up`` names the limit when it is the final answer without tools) or ended (``finished``: the
      first 300 characters of the answer, the tokens of the request and in all, the number of tool calls it asked for,
      or ``error``); the flow page shows the rounds.

    - ``assistant.turn`` (``{"session_id", "turn", "state", "finish_reason", "tokens", "prompt_tokens", "completion_tokens",
      "total_tokens", "tool_calls", "wrap_up", "error"}``) and ``assistant.tool_call`` (``{"session_id", "turn", "state", "tool", "ok", "duration_ms"}``): what a session of
      the assistant does (card #268, ADR-127), the same shape as ``agent.turn`` and ``agent.tool_call`` but with the session
      instead of the execution; ``error`` is only ``true``; never an argument, a result or a text. The
      assistant panel listens to ``assistant.turn`` (the live token number while a question is worked on; the transcript it polls stays the
      source of what it keeps); no page listens to ``assistant.tool_call`` yet.
    - ``assistant.notice`` (``{"kind", "resets_at", "token"}``): a small fact the assistant window may show (card #290); ``kind`` is ``github_rate_limit``
      (the reading GitHub tools reached GitHub's limit), ``resets_at`` the UTC time they work again (``null``: not known), ``token`` whether it was the limit
      of the assigned token. The window reads the active notices with the session (``GET /api/assistant/sessions/{id}``); no page listens to the event yet.

    Also on the stream, but no page listens to them: ``guards.changed`` (``{"guard_id"}``, with ``"graph_id"`` and its old name
    ``"pipeline_id"`` for an attachment) and ``guard.fired`` (``{"task_id", "execution_id"}`` and the firing; the pages show the
    ``activity.created`` entry published with it), and ``definition.changed`` (``{"object_type", "object_id", "kind",
    "actor_kind", "actor_name"}``: an entry was added to the change log of a pipeline, action, guard or agent, see
    ``GET /api/{pipelines|actions|guards|agents}/{id}/changes``; sent after the commit, never with values; the open pipeline and action
    editors listen to it for their own graph, card #255).

    Clients that (re)connect should reload ``GET /api/tasks`` to resync, because
    events that happened while disconnected are not replayed.
    """
    if bus.full:
        raise HTTPException(503, "Too many open event streams")
    return StreamingResponse(
        event_stream(bus, check=check, opening=_opening(request, stop)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"},
    )
