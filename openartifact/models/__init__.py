"""Database models and the value sets stored in their string columns, one module per area.

``board`` (artifacts, lanes, artifact types), ``graphs`` (pipelines and action definitions), ``runs`` (the current
run, executions and their steps), ``credentials`` (secrets), ``agents`` (agents, versions, LLM providers and models), ``settings`` (settings
changed at run time)
and ``enums`` (the value sets). Everything is imported from here: ``from openartifact.models import Task``.

Live: ``Task`` (an artifact, a card on the board; ``status`` is the key of its ``Lane``), ``Lane``, ``Graph``,
``GraphNode`` and ``GraphEdge`` (a pipeline or an action definition and what it is made of) and
``PipelineRun`` with ``RunStage`` (the current processing of a task) and ``Execution`` (the history: one
row per start, with the steps it recorded in ``RunNodeResult``). ``TaskNumberSeq`` is the counter that
numbers tasks.

The indexes and constraints declared here are the ones the migrations create; ``alembic check``
(tests/test_migrations.py) fails when the two drift apart.
"""

from openartifact.models.agents import Agent, AgentVersion, LlmModel, LlmProvider
from openartifact.models.assistant import AssistantMessage, AssistantSession
from openartifact.models.board import (
    ArtifactField,
    CardLabel,
    CardState,
    CreateRequest,
    Lane,
    Task,
    TaskActivity,
    TaskComment,
    TaskLabel,
    TaskNumberSeq,
)
from openartifact.models.changes import DefinitionChange
from openartifact.models.credentials import (
    Credential,
    CredentialEvent,
    ExternalCredential,
    InternalCredential,
    InternalToken,
    Secret,
)
from openartifact.models.enums import (
    UNFINISHED,
    CreatedBy,
    GraphKind,
    GraphPurpose,
    NodeKind,
    ProviderKind,
    RunStatus,
    StageStatus,
    StartedBy,
)
from openartifact.models.findings import StartupFinding
from openartifact.models.graphs import Graph, GraphEdge, GraphNode, GraphVersion
from openartifact.models.guards import GuardAttachment, GuardDefinition, GuardVersion
from openartifact.models.handbook import HandbookPage
from openartifact.models.runs import (
    AgentTurn,
    CardWait,
    Execution,
    ExecutionQueue,
    PipelineRun,
    RunFile,
    RunNodeResult,
    RunStage,
    WorkbenchFile,
)
from openartifact.models.security import BrowserSession, SecurityEvent
from openartifact.models.settings import AppSetting
from openartifact.models.tags import PageTag, PageTagLink
from openartifact.models.watch import CardWatch, MissedNotification

__all__ = [
    "UNFINISHED",
    "Agent",
    "AgentTurn",
    "AgentVersion",
    "AppSetting",
    "ArtifactField",
    "AssistantMessage",
    "AssistantSession",
    "BrowserSession",
    "CardLabel",
    "CardState",
    "CardWait",
    "CardWatch",
    "CreateRequest",
    "CreatedBy",
    "Credential",
    "CredentialEvent",
    "DefinitionChange",
    "Execution",
    "ExecutionQueue",
    "ExternalCredential",
    "Graph",
    "GraphEdge",
    "GraphKind",
    "GraphNode",
    "GraphPurpose",
    "GraphVersion",
    "GuardAttachment",
    "GuardDefinition",
    "GuardVersion",
    "HandbookPage",
    "InternalCredential",
    "InternalToken",
    "Lane",
    "LlmModel",
    "LlmProvider",
    "MissedNotification",
    "NodeKind",
    "PageTag",
    "PageTagLink",
    "PipelineRun",
    "ProviderKind",
    "RunFile",
    "RunNodeResult",
    "RunStage",
    "RunStatus",
    "Secret",
    "SecurityEvent",
    "StageStatus",
    "StartedBy",
    "StartupFinding",
    "Task",
    "TaskActivity",
    "TaskComment",
    "TaskLabel",
    "TaskNumberSeq",
    "WorkbenchFile",
]
