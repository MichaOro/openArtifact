"""The run of one assistant session (card #268, ADR-127 addendum): the turn loop of the agent runtime, without a pipeline.

A session needs no card and no execution. :func:`start_session` freezes the definition (ADR-125), stores the user's first message and runs
``agents.loop.run_turns`` as a background task with a toolbox of its own: the **allow-list** of the frozen definition, nothing else, and the
write tools only when *Allow writes* is on. The transcript goes through ``assistant/store.py``. Only ONE session runs at a time
(:class:`AssistantBusyError`).

What ends a session: the answer (``done``), a limit of the definition (iterations, token budget, time: ``limit``, the model still writes a
last answer from what it found, see ``agents/loop.py``), :func:`stop_session` or the emergency stop (``stopped``), any other failure
(``failed``). ``run_turns`` does not look at the emergency stop, so a watcher task of the session does (every :data:`WATCH_SECONDS`) and
cancels the loop. A session that a crash left ``running`` is closed as ``failed`` by :func:`recover` at the start of the application.

The provider's key is resolved here like ``engine/executors._with_secrets`` does and masked in everything that leaves the run: the stored
transcript, the error text and (by construction) the events, which carry ids, names, counts and states, never an argument or a text.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI

from openartifact import database
from openartifact.agents import client
from openartifact.agents.board_tool_names import (
    ASSISTANT_EXCLUDED_TOOLS,
    BOARD_TOOLS,
    RUN_ONLY_TOOLS,
)
from openartifact.agents.board_toolbox import board_tools
from openartifact.agents.client import UNENCRYPTED_REFUSED
from openartifact.agents.loop import run_turns
from openartifact.agents.runtime import endpoint_of, settings_of
from openartifact.agents.tool_slot import ToolEnv, foreign_spec
from openartifact.agents.tools import Tool, Toolbox
from openartifact.assistant import config as setting
from openartifact.assistant import registry, store
from openartifact.assistant.audit import AuditedToolbox, SessionAudit
from openartifact.assistant.config import AssistantError
from openartifact.assistant.frame import frame_added_tools, frame_board_tools
from openartifact.assistant.freeze import freeze_assistant
from openartifact.assistant.limits import limit_board_tools, refuse_draft_dry_runs
from openartifact.assistant.long_text import mark_board_tools
from openartifact.assistant.prompt import SYSTEM_PROMPT
from openartifact.assistant.start_grant import consume_start, grant_start, revoke_start
from openartifact.assistant.tool import ACTOR, ToolContext, WriteBudget, as_tool
from openartifact.comments.schemas import Author
from openartifact.credentials.refs import mask_text
from openartifact.credentials.store import SecretResolveError
from openartifact.engine import stop_switch
from openartifact.graph.repository import GraphRepository
from openartifact.logging_config import masked_in_logs
from openartifact.models import GraphKind, ProviderKind
from openartifact.security import actor

logger = logging.getLogger(__name__)

__all__ = ["consume_start", "grant_start", "revoke_start"]

#: How often a running session looks at the emergency stop (the loop itself never does).
WATCH_SECONDS = 1.0
INTERRUPTED = "Interrupted by restart"
EMERGENCY = "Emergency stop"
#: The tool node id every tool of the assistant carries, so the loop reports its calls as events.
TOOL_NODE = "assistant"

_TURN_KEYS = (
    "turn",
    "state",
    "finish_reason",
    "tokens",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "tool_calls",
    "wrap_up",
)
_TOOL_KEYS = ("turn", "state", "tool", "ok", "duration_ms")


class AssistantBusyError(RuntimeError):
    """A session runs already: only one runs at a time."""


class AssistantStateError(RuntimeError):
    """The session cannot take a message now (it is unknown, it still runs or it was never finished)."""


@dataclass
class _Run:
    session_id: str = ""
    task: asyncio.Task[None] | None = None
    loop: asyncio.Task[Any] | None = None
    #: Why the loop was cancelled: ``stopped`` (the user) or ``emergency``; ``None`` while nothing ended it from outside.
    reason: str | None = None
    #: The user the run is for (``security.actor()`` of the request that claimed it): the requester of its security events.
    requester: str = ""

    def alive(self) -> bool:
        return self.task is None or not self.task.done()


def _current(app: FastAPI) -> _Run | None:
    run: _Run | None = getattr(app.state, "assistant_run", None)
    return run if run is not None and run.alive() else None


def is_running(app: FastAPI, session_id: str) -> bool:
    """Whether this session is the one that runs now (the run of this process, not only a ``running`` row)."""
    run = _current(app)
    return run is not None and run.session_id == session_id


def allowed_names(frozen: dict[str, Any]) -> list[str]:
    """The tools the session may use: the frozen names that are on the allow-list of the assistant (and no tool of a run only), and
    that are no write tool unless *Allow writes* is on. Anything else is neither offered nor callable."""
    listed = set(setting.allowed_tools())
    writes = bool(frozen.get("allow_writes"))
    return [
        n
        for n in frozen.get("tools") or []
        if n in listed
        and n not in RUN_ONLY_TOOLS
        and n not in ASSISTANT_EXCLUDED_TOOLS
        and (writes or n not in setting.write_tools())
    ]


#: The note of a session whose last answer the model stopped at its token limit (card #429): the window shows it, the answer stays as it is.
ANSWER_CUT = "The answer was cut at the model's token limit"


def _budget(app: FastAPI, session_id: str) -> WriteBudget:
    """The write calls of a session (card #260): one budget per session, kept while the process runs, so a message that continues the
    session does not start a new count. Without an id (a toolbox built for a test) a new one."""
    if not session_id:
        return WriteBudget()
    budgets: dict[str, WriteBudget] | None = getattr(app.state, "assistant_write_budgets", None)
    if budgets is None:
        budgets = app.state.assistant_write_budgets = {}
    return budgets.setdefault(session_id, WriteBudget())


async def _never_published(ref: str) -> bool | None:
    """Whether the pipeline or action ``ref`` (id, slug or name) has never been published; ``None`` when none is named so."""
    wanted = ref.strip().lower()
    async with database.new_session() as db:
        for kind in (GraphKind.PIPELINE, GraphKind.ACTION):
            for graph in await GraphRepository(db).list_all(kind):
                if wanted in (graph.id.lower(), (graph.slug or "").lower(), graph.name.lower()):
                    return graph.published_number is None
    return None


def build_toolbox(
    app: FastAPI,
    frozen: dict[str, Any],
    mask: Any = None,
    session_id: str = "",
    requester: str | None = None,
) -> Toolbox:
    """The toolbox of a session: the tools of :func:`allowed_names`, nothing else. The board tools act as ``Author("assistant", ...)``;
    the tools of ``assistant/registry.py`` (card #259) read through a session of their own. What the session refuses and what its write
    calls do goes to the security events with the session id and the ``requester`` (default: the actor of the current request)."""
    names = allowed_names(frozen)
    audit = SessionAudit(
        getattr(app.state, "security_log", None),
        session_id,
        actor() if requester is None else requester,
    )
    budget = _budget(app, session_id)
    board_names = [n for n in names if n in BOARD_TOOLS]
    # the tools other distributions add (slot ``openartifact.agent-tools``) go through the very same layers as the board tools below
    added_names = [n for n in names if foreign_spec(n) is not None]
    tools: list[Tool] = []
    notes: list[str] = []
    if board_names or added_names:
        board = app.state.assistant_board(
            ACTOR
        )  # made by app.py: the domain does not import the API layer
        node = {
            "node_id": TOOL_NODE,
            "config": {
                "tools_mode": "selected",
                "tool_names": "\n".join([*board_names, *added_names]),
                "allow_write": bool(frozen.get("allow_writes")),
            },
        }
        tools, notes = board_tools(
            node,
            board,
            prefix="assistant",
            label=ACTOR,
            surface="assistant",
            env=ToolEnv("assistant", ACTOR, database.new_session),
        )
        # a long comment or card body is shown in parts, marked, with the way to the rest (card #429); before the frame, which wraps the final answer
        mark_board_tools(tools)
        # text of users and runs reaches the model as data (card #269); the channels mcp and run never see the frame
        frame_board_tools(tools)
        # what a tool of another distribution answers is data too, whatever it holds (it is not known to carry no text of others)
        frame_added_tools(tools, added_names)
        # a draft is not run by the assistant (card #272): the user tries it in the editor
        refuse_draft_dry_runs(tools, _never_published)
        # every write call spends the budget of the session and a bulk call holds at most ten cards (card #261)
        limit_board_tools(tools, budget, audit)
    # the tools of the assistant itself (card #259): only those the definition names, each with a session of its own
    context = ToolContext(
        database.new_session,
        lambda: app.state.secret_store.plain_values(),
        app.state.event_bus,
        budget,
        agents=app.state.agents,
        guards=app.state.guards,
        actor=Author("assistant", ACTOR),
        artifacts=app.state.artifacts,
        comments=app.state.comments,
        session_id=session_id,
        github_credential=str(frozen.get("github_credential") or ""),
        notices=getattr(app.state, "assistant_notices", None),
        github_base=app.state.settings.assistant_github_test_base,
    )
    for name in names:
        own = registry.registered(name)
        if own is not None:
            tools.append(
                as_tool(
                    own, context, prefix="assistant", node_id=TOOL_NODE, label=ACTOR, audit=audit
                )
            )
    return AuditedToolbox(tools, audit, frozenset(setting.allowed_tools()), mask=mask, notes=notes)


async def start_session(app: FastAPI, first_message: str) -> str:
    """Start a session with the user's first message; the run goes on in the background. Returns the id of the session.

    :class:`AssistantBusyError` when a session runs, :class:`AssistantError` when the definition cannot run (or the emergency stop is on).
    """
    if not first_message.strip():
        raise ValueError("The message is empty")
    run = _claim(app)
    try:
        frozen = await _prepare()
        async with database.new_session() as db:
            created = await store.create_session(db, store.snapshot_of(frozen), first_message)
            await store.append_message(db, created.id, "user", first_message)
            await db.commit()
        run.session_id = created.id
        _launch(app, run, frozen, [{"role": "user", "content": first_message}], 0, 0)
    except BaseException:
        app.state.assistant_run = None
        raise
    return created.id


async def send_message(
    app: FastAPI, session_id: str, text: str, *, confirm_start: bool = False
) -> None:
    """Continue a finished session with one more user message. With ``confirm_start`` (the user's click on "Confirm" in the panel, card
    #275) the new run is granted a token for ONE start, atomically: after the claim and before the first model turn, and it is revoked
    with the end of that run like any other. A plain message carries no token. What the model reads is the SAID part of the transcript (the messages of
    the user and the answers of the assistant): the tool calls and their results are not replayed, the store keeps their arguments cut."""
    if not text.strip():
        raise ValueError("The message is empty")
    run = _claim(app)
    try:
        frozen = await _prepare()
        async with database.new_session() as db:
            found = await store.get_session(
                db, session_id
            )  # SessionNotFoundError for an unknown id
            if found.status == "running":
                raise AssistantStateError("The session is still running")
            history: list[dict[str, Any]] = [
                {"role": m.role, "content": m.text}
                for m in found.messages or []
                if m.role in ("user", "assistant") and m.text.strip()
            ]
            await store.reopen_session(db, session_id)
            await store.append_message(db, session_id, "user", text)
            await db.commit()
        run.session_id = session_id
        if confirm_start:
            grant_start(session_id)
        _launch(
            app,
            run,
            frozen,
            [*history, {"role": "user", "content": text}],
            found.tokens_in,
            found.tokens_out,
        )
    except BaseException:
        revoke_start(session_id)  # a token of a run that did not start must not stay
        app.state.assistant_run = None
        raise


async def stop_session(app: FastAPI, session_id: str) -> bool:
    """Stop the running session cleanly: the loop is cancelled, the transcript so far is stored and the status is ``stopped``.
    Returns whether this session was running."""
    run = _current(app)
    if run is None or run.session_id != session_id or run.task is None:
        return False
    run.reason = run.reason or "stopped"
    if run.loop is not None:
        run.loop.cancel()
    await asyncio.shield(_wait(run.task))
    return True


async def shutdown(app: FastAPI) -> None:
    """At the end of the application: the running session is cancelled and awaited, so its transcript is stored as ``failed``
    (``Interrupted by restart``) while the database is still open, and no task of it opens a connection after the engine is disposed."""
    run = _current(app)
    if run is None or run.task is None:
        return
    run.task.cancel()
    await asyncio.gather(run.task, return_exceptions=True)


async def wait_session(app: FastAPI, session_id: str) -> None:
    """Wait until the session that runs now has ended (a no-op when it does not run)."""
    run = _current(app)
    if run is not None and run.session_id == session_id and run.task is not None:
        await asyncio.shield(_wait(run.task))


async def recover() -> int:
    """At the start of the application: every session that is still ``running`` was cut off by a restart; closed as ``failed``."""
    async with database.new_session() as db:
        closed = await store.close_running(db, INTERRUPTED)
        await db.commit()
    return closed


async def _wait(task: asyncio.Task[None]) -> None:
    await asyncio.wait({task})


def _claim(app: FastAPI) -> _Run:
    """Take the one place for a session (no ``await`` between the check and the claim, so two starts cannot both pass)."""
    if _current(app) is not None:
        raise AssistantBusyError("A session of the assistant is running already")
    run = _Run(requester=actor())
    app.state.assistant_run = run
    return run


async def _prepare() -> dict[str, Any]:
    async with database.new_session() as db:
        if (await stop_switch.load(db))[0]:
            raise AssistantError(stop_switch.MESSAGE)
        return await freeze_assistant(db)


def _launch(
    app: FastAPI,
    run: _Run,
    frozen: dict[str, Any],
    conversation: list[dict[str, Any]],
    tokens_in: int,
    tokens_out: int,
) -> None:
    run.task = asyncio.create_task(
        _supervise(app, run, frozen, conversation, tokens_in, tokens_out),
        name=f"assistant-session-{run.session_id}",
    )


def _publish_turn(app: FastAPI, session_id: str, payload: dict[str, Any]) -> None:
    data = {k: payload[k] for k in _TURN_KEYS if k in payload}
    if "error" in payload:
        data["error"] = True  # the text of an error can hold what the provider echoed
    app.state.event_bus.publish("assistant.turn", {"session_id": session_id, **data})


def _publish_tool_call(app: FastAPI, session_id: str, payload: dict[str, Any]) -> None:
    data = {k: payload[k] for k in _TOOL_KEYS if k in payload}
    app.state.event_bus.publish("assistant.tool_call", {"session_id": session_id, **data})


async def _watch(app: FastAPI, run: _Run) -> None:
    """The loop does not look at the emergency stop: this does, and cancels the loop when it is on."""
    while True:
        await asyncio.sleep(WATCH_SECONDS)
        try:
            async with database.new_session() as db:
                active = (await stop_switch.load(db))[0]
        except Exception:  # a failed read must not end the watch
            logger.exception("The assistant could not read the emergency stop")
            continue
        if active:
            run.reason = run.reason or "emergency"
            if run.loop is not None:
                run.loop.cancel()
            return


async def _supervise(
    app: FastAPI,
    run: _Run,
    frozen: dict[str, Any],
    conversation: list[dict[str, Any]],
    tokens_in: int,
    tokens_out: int,
) -> None:
    session_id = run.session_id
    provider = frozen["provider"]
    secret = provider.get("secret_name")
    values: list[str] = []
    detail: dict[str, Any] = {"turns": []}
    data: dict[str, Any] = {"usage": None}
    status, error = "failed", None
    watcher: asyncio.Task[None] | None = None
    try:
        try:
            resolved = await app.state.secret_store.resolve([secret] if secret else [])
        except SecretResolveError as problem:
            error = str(problem)
            return
        values = [v for v in resolved.values() if v]
        with masked_in_logs(values):
            if (
                provider.get("kind") != ProviderKind.OPENROUTER
                and str(provider.get("base_url") or "").startswith("http://")
                and not provider.get("allow_http")
            ):
                error = UNENCRYPTED_REFUSED
                return
            box = build_toolbox(
                app,
                frozen,
                mask=(lambda text: mask_text(text, values)) if values else None,
                session_id=session_id,
                requester=run.requester,
            )
            detail["tool_notes"] = list(box.notes)
            settings = settings_of(frozen)
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": SYSTEM_PROMPT},
                *conversation,
            ]
            run.loop = asyncio.create_task(
                run_turns(
                    time.monotonic(),
                    endpoint_of(provider, resolved.get(secret) if secret else None),
                    str(frozen["model"]),
                    messages,
                    settings,
                    box,
                    data,
                    detail,
                    complete=client.complete,
                    sleep=asyncio.sleep,
                    signal=lambda event, payload: (
                        _publish_turn if event == "turn" else _publish_tool_call
                    )(app, session_id, payload),
                )
            )
            watcher = asyncio.create_task(_watch(app, run))
            if run.reason is not None:  # stopped between the start and here
                run.loop.cancel()
            try:
                result = await run.loop
            except asyncio.CancelledError:
                if run.reason is None:  # the application ends: not a stop of the user
                    status, error = "failed", INTERRUPTED
                    raise
                status = "stopped"
                error = EMERGENCY if run.reason == "emergency" else None
            else:
                limited = [
                    t.get("wrap_up")
                    for t in detail["turns"]
                    if t.get("wrap_up") and t.get("wrap_up") != "a failed request"
                ]
                if result.outcome == "pass":
                    status = "limit" if limited else "done"
                    if detail["turns"] and detail["turns"][-1].get("finish_reason") == "length":
                        error = ANSWER_CUT  # the window says it: a cut answer is not a finished one
                else:
                    status = "limit" if limited else "failed"
                    error = result.reason or "The session failed"
    except asyncio.CancelledError:
        raise
    except Exception as problem:  # the text of an exception may hold a URL or an echoed key
        status, error = "failed", f"The session failed ({type(problem).__name__})"
        logger.exception("An assistant session failed")
    finally:
        if watcher is not None:
            watcher.cancel()
        revoke_start(
            session_id
        )  # a confirmation does not outlive the run it was given to (card #271)
        try:
            await _record(session_id, detail, data, values, status, error, tokens_in, tokens_out)
        except Exception:
            logger.exception("The transcript of an assistant session could not be stored")
        if getattr(app.state, "assistant_run", None) is run:
            app.state.assistant_run = None


def _mask(text: str | None, values: list[str]) -> str:
    return mask_text(text or "", values) if values else (text or "")


async def _record(
    session_id: str,
    detail: dict[str, Any],
    data: dict[str, Any],
    values: list[str],
    status: str,
    error: str | None,
    tokens_in: int,
    tokens_out: int,
) -> None:
    """Write the turns of the run as messages (the model's text with its tool calls, then one message per tool result) and close the
    session. Every text is masked for the provider's key first."""
    usage = data.get("usage") or {}
    async with database.new_session() as db:
        for turn in detail["turns"]:
            calls = turn.get("tool_calls") or []
            text = _mask(turn.get("text"), values)
            if text.strip() or calls:
                await store.append_message(
                    db,
                    session_id,
                    "assistant",
                    text,
                    tool_calls=[
                        {
                            "name": c.get("tool", ""),
                            "arguments": _mask(c.get("arguments"), values),
                            "ok": not c.get("error"),
                        }
                        for c in calls
                    ],
                    tokens=int(turn.get("tokens") or 0),
                )
            for call in calls:
                await store.append_message(
                    db, session_id, "tool", _mask(call.get("result"), values)
                )
        await store.finish_session(
            db,
            session_id,
            status,
            tokens_in=tokens_in + int(usage.get("prompt_tokens") or 0),
            tokens_out=tokens_out + int(usage.get("completion_tokens") or 0),
            error=_mask(error, values) if error else None,
        )
        await db.commit()
