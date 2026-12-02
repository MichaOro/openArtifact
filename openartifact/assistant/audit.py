"""What the assistant leaves in the security events (card #288, ADR-125 addendum).

The events are the internal record (table ``security_events``, logger ``openartifact.security``, ``GET /api/security-events``; no page).
Every event of a session carries three fields in its ``detail``: ``session_id``, ``channel`` (always ``assistant``) and ``requester``
(the user the session runs for, as ``security.actor()`` names them; the column ``actor`` holds the same, while the author in the change log
of a card stays ``assistant``).

Two events come from the tools:

* ``assistant.tool_refused`` (outcome ``refused``): a call that was not made. ``detail`` has the tool name and one reason from
  :data:`REASONS`, never an argument, a key or a text. Refusals have a budget of their own in the log (a model that retries a refused
  call in a loop cannot fill the table).
* ``assistant.tool_write`` (outcome ``ok``): a call of a tool that changes something and worked (a draft, a comment, a start). Calls that
  only read leave nothing: they are many and tell nothing the transcript does not.

The ``target`` of both is the session id.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any, Protocol

from openartifact.agents.tools import Tool, Toolbox, ToolCallRecord

CHANNEL = "assistant"
REFUSED_EVENT = "assistant.tool_refused"
WRITE_EVENT = "assistant.tool_write"
#: The refusals a session can have: the only text a refusal event carries about *why*.
REASONS = {
    "not_enabled": "the tool exists but is not offered to this session (it is off, or it writes and Allow writes is off)",
    "unknown_tool": "the model called a name that is no tool of the assistant",
    "invalid_arguments": "the arguments are not a JSON object, or a needed one is missing or of the wrong type",
    "needs_confirmation": "a start without the user's confirmation",
    "write_limit": "the session has used its write calls",
}
_NAME_CHARS = re.compile(r"[^A-Za-z0-9_.-]")
NAME_MAX = 64


class EventLog(Protocol):
    async def record(
        self,
        action: str,
        outcome: Any = ...,
        target: str = ...,
        detail: Mapping[str, Any] | None = ...,
        *,
        who: str | None = ...,
        throttle: str | None = ...,
    ) -> None: ...


def tool_label(name: str) -> str:
    """A tool name from the model is text of the model: only name characters, cut short."""
    return _NAME_CHARS.sub("_", name)[:NAME_MAX]


class SessionAudit:
    """The events of one session; ``log`` is the application's security log (``None``: nothing is recorded)."""

    def __init__(self, log: EventLog | None, session_id: str, requester: str) -> None:
        self._log = log
        self.session_id = session_id
        self.requester = requester or "unknown"

    def _detail(self, tool: str, **more: Any) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "channel": CHANNEL,
            "requester": self.requester,
            "tool": tool_label(tool),
            **more,
        }

    async def refused(self, tool: str, reason: str) -> None:
        if self._log is not None:
            await self._log.record(
                REFUSED_EVENT,
                "refused",
                self.session_id,
                self._detail(tool, reason=reason),
                who=self.requester,
                throttle=CHANNEL,
            )

    async def wrote(self, tool: str) -> None:
        if self._log is not None:
            await self._log.record(
                WRITE_EVENT, "ok", self.session_id, self._detail(tool), who=self.requester
            )


class AuditedToolbox(Toolbox):
    """The toolbox of a session: it tells :class:`SessionAudit` what it refuses before a tool is reached and what a write tool did.

    A refusal the tool itself makes (a start without confirmation, the write limit) is told by the tool (``AssistantToolError.reason``).
    ``known`` are the names the assistant could offer: a call of one of them that this session was not given is ``not_enabled``."""

    def __init__(
        self, tools: list[Tool], audit: SessionAudit, known: frozenset[str], **kwargs: Any
    ) -> None:
        super().__init__(tools, **kwargs)
        self._audit = audit
        self._known = known

    def _refusal(self, name: str, arguments: str) -> str | None:
        if name not in self._tools:
            return "not_enabled" if name in self._known else "unknown_tool"
        try:
            parsed = json.loads(arguments) if arguments.strip() else {}
        except ValueError:
            return "invalid_arguments"
        return None if isinstance(parsed, dict) else "invalid_arguments"

    async def call(self, call_id: str, name: str, arguments: str) -> ToolCallRecord:
        reason = self._refusal(name, arguments)
        record = await super().call(call_id, name, arguments)
        if reason is not None:
            await self._audit.refused(name, reason)
        elif not record.error and self._tools[name].writes:
            await self._audit.wrote(name)
        return record
