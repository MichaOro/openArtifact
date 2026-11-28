"""Where a request comes from, as far as the application can tell (ADR-110): a request that an agent's TOOL makes carries a marker the model cannot set.

A question to the user is answered by a person (in the application) or by a request that is not made by an agent's tool: a user's script, an HTTP
Request *node* of a pipeline. The engine puts :data:`TOOL_ORIGIN_HEADER` on every request that the HTTP Request Tool and the MCP Client Tool of an agent
make, **after** the headers the model's parameters could set, and drops a header of that name the model or the node's configuration put there; the
server refuses to answer a question when the header is there.

What this covers: the requests the engine makes for those two tools. What it does not: a Code Tool that runs its own program (``curl`` with a token
it can read), a foreign program, a person who sends the header on purpose (that only restricts that person's own request). It is a guard against an agent
answering for the person by mistake or by an injected instruction, not a defence against code that is allowed to run anything.
"""

from __future__ import annotations

from collections.abc import Mapping

#: The marker the engine puts on the requests of an agent's tools.
TOOL_ORIGIN_HEADER = "X-OpenArtifact-Origin"
TOOL_ORIGIN_VALUE = "agent-tool"
#: What the server says to such an answer (403 ``not_answerable_by_tool``).
NOT_ANSWERABLE_BY_TOOL = "A question to the user is answered by a person, not by a tool of an agent (a request made by an agent's HTTP or MCP tool)"


def mark_tool_origin(headers: Mapping[str, str]) -> dict[str, str]:
    """``headers`` with the marker: a header of that name that was there (any spelling) is replaced, so the model cannot take it away or change it."""
    marked = {k: v for k, v in headers.items() if k.lower() != TOOL_ORIGIN_HEADER.lower()}
    marked[TOOL_ORIGIN_HEADER] = TOOL_ORIGIN_VALUE
    return marked


def made_by_tool(headers: Mapping[str, str]) -> bool:
    """Whether a request carries the marker (whatever the spelling of the name)."""
    return any(name.lower() == TOOL_ORIGIN_HEADER.lower() for name in headers)
