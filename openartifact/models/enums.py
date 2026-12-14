"""The value sets stored in string columns (kinds, statuses, origins)."""

from __future__ import annotations

import enum


class CreatedBy(enum.StrEnum):
    """How a task came to be (``tasks.created_by``)."""

    USER = "user"
    API = "api"
    MCP = "mcp"
    ACTION = "action"


class StartedBy(enum.StrEnum):
    """How a run was started (``pipeline_runs.started_by``, ``executions.started_by``); the business
    logic is the same for all of them, the history shows the way."""

    USER = "user"  # the browser
    API = "api"  # the REST integration API
    MCP = "mcp"  # the MCP server
    SYSTEM = "system"  # the application itself


class RunStatus(enum.StrEnum):
    """State of a run (``pipeline_runs.status``) and of an execution (``executions.status``).

    ``QUEUED`` is only ever the state of an *execution*: a start that has not begun yet because a limit was reached (ADR-129). A run row
    (``pipeline_runs``) is made when the processing really starts, so it never holds it.

    ``WAITING`` is also only the state of an *execution*: a run in the middle of its pipeline that has to wait before its next action with an agent
    because the weighted quota has no room for it (ADR-128). It holds no job and no place; the run row stays ``running`` (the card is in
    processing for every lock) and the run read says ``waiting``.
    """

    QUEUED = "queued"
    WAITING = "waiting"
    RUNNING = "running"
    STOPPED = "stopped"
    DONE = "done"
    FAILED = "failed"


UNFINISHED = frozenset({RunStatus.QUEUED, RunStatus.WAITING, RunStatus.RUNNING})
"""The statuses of an execution that has not ended: it waits (``queued``, ``waiting``) or runs. Retention and deleting never touch these."""


class StageStatus(enum.StrEnum):
    """State of one stage of a run (``run_stages.status``)."""

    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"


class GraphKind(enum.StrEnum):
    """What a ``graphs`` row is: a pipeline, or the definition of what an action does."""

    PIPELINE = "pipeline"
    ACTION = "action"


class GraphPurpose(enum.StrEnum):
    """What an action definition is for (ADR-067): a ``pipeline`` action is used by the stages of a pipeline, a ``guard`` action
    only by guards. Every pipeline is ``pipeline``. The two never mix."""

    PIPELINE = "pipeline"
    GUARD = "guard"


class NodeKind(enum.StrEnum):
    """Kinds of nodes in a graph."""

    TRIGGER = "trigger"
    STAGE = "stage"
    ACTION = "action"
    COMPLETE = "complete"
    OUTPUT = "output"
    TIMER = "timer"
    PIPELINE = "pipeline"
    CODE = "code"
    SCRIPT = "script"
    HTTP = "http"
    IF = "if"
    SWITCH = "switch"
    AGENT = "agent"
    SET = "set"
    MCP_TOOL = "mcp_tool"
    GITHUB_TOOL = "github_tool"
    TAVILY_TOOL = "tavily_tool"
    OPENARTIFACT_TOOL = "openartifact_tool"
    HTTP_TOOL = "http_tool"
    CODE_TOOL = "code_tool"
    GITHUB = "github"
    POSTGRES = "postgres"
    POSTGRES_TOOL = "postgres_tool"
    SQLITE = "sqlite"
    SQLITE_TOOL = "sqlite_tool"
    HANDOVER_TOOL = "handover_tool"
    ARTIFACT = "artifact"
    CONTEXT = "context"
    KEENABLE_SEARCH = "keenable_search"
    SPLIT_LIST = "split_list"
    JOIN_LIST = "join_list"
    FOR_EACH = "for_each"
    REPEAT = "repeat"
    WORKBENCH = "workbench"
    WAIT_CHILDREN = "wait_children"


class ProviderKind(enum.StrEnum):
    """What an ``llm_providers`` row is: the built-in OpenRouter, an OpenAI-compatible endpoint, or OpenCode's own service (ADR-184, 5.5; for OpenCode only).

    The address of ``openrouter`` and of ``opencode_zen`` is fixed in the code (``agents/client.py``, ``fixed_address``) and no ``base_url`` is stored for them.
    """

    OPENROUTER = "openrouter"
    OPENAI_COMPATIBLE = "openai_compatible"
    OPENCODE_ZEN = "opencode_zen"

    @property
    def label(self) -> str:
        """What a sentence a person reads calls the kind."""
        return {"openrouter": "OpenRouter", "opencode_zen": "OpenCode Zen"}.get(
            self.value, "OpenAI-compatible endpoint"
        )
