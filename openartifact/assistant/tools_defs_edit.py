"""The draft tools of the assistant for agents and guards (card #270, ADR-125 addendum): they change the DRAFT and never publish.

``set_agent_draft`` merges the given top-level fields into the current draft of an agent and saves it through ``AgentService.save_draft``
(the validation is ``AgentConfig``, the one the REST route uses); ``set_guard_draft`` hands the given fields to ``GuardService.update``
(the guard definition is its draft; a field that is left out keeps its value). Both write as ``Author("assistant", name)``, so the change
log (ADR-126) records ``draft_saved`` / ``settings_changed`` with the NAMES of the changed fields, never a value.

What is deliberately not here: publishing, restoring, discarding, deleting, switching an agent on or off, attaching or detaching a guard
or switching an attachment (those act at once or make something live; the user does them, the assistant may only say so), and the fields
that connect an external system or name a credential. A secret typed in plain text is refused; ``${secret:NAME}`` is the way.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from openartifact.agents.schemas import AgentConfig
from openartifact.assistant.tool import AssistantTool, AssistantToolError, ToolContext
from openartifact.changes.sites import differing
from openartifact.comments.schemas import Author
from openartifact.exceptions import ArtifactError
from openartifact.graph import secret_scan
from openartifact.guards.schemas import GuardDefinitionWrite
from openartifact.guards.service import GuardService

#: The fields of an agent's draft the assistant may not set: where the agent runs and the systems and credentials it is connected to
#: (``ext_secret`` and ``git_secret`` are NAMES of stored secrets, ``repo``/``base``/``branch``/``branch_missing``/``target``/``bring_in``/``push`` say what a run clones and pushes).
REFUSED_AGENT_FIELDS: tuple[str, ...] = (
    "runtime",
    "ext_provider",
    "ext_secret",
    "ext_gateway",
    "git_secret",
    "repo",
    "base",
    "branch",
    "branch_missing",
    "target",
    "bring_in",
    "push",
)
#: The texts that are prose for the model: only the token shapes are refused there, not a line such as "token: ..." of an instruction.
PROSE_FIELDS = ("system_prompt", "user_prompt", "description")
#: The fields of a guard definition (``GuardDefinitionWrite``).
GUARD_FIELDS = tuple(GuardDefinitionWrite.model_fields)
HINT = "use a reference ${secret:NAME} to a stored credential instead"


def _object(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def _ref(args: dict[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise AssistantToolError(f"{key} is needed (the id or the name)")
    return value.strip()


def _fields(args: dict[str, Any]) -> dict[str, Any]:
    fields = args.get("fields")
    if not isinstance(fields, dict) or not fields:
        raise AssistantToolError("fields is needed: an object with the fields to change")
    return dict(fields)


def _author(ctx: ToolContext) -> Author:
    if ctx.actor is None:
        raise AssistantToolError("this tool cannot write here")
    return ctx.actor


def _strings(value: Any, path: str) -> list[tuple[str, str]]:
    """Every text in ``value`` with the name of the top-level field it sits in."""
    if isinstance(value, str):
        return [(path, value)]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v, path)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v, path)]
    return []


async def _no_secrets(ctx: ToolContext, fields: dict[str, Any]) -> None:
    """Refuse a plaintext secret: a token shape, an assignment such as ``password=...`` (not in prose), or the value of a stored
    credential. The message names the field and the kind, never the text."""
    stored = await ctx.secret_values()
    for key, value in fields.items():
        for field, text in _strings(value, key):
            kinds = secret_scan.scan(text, assignments=field not in PROSE_FIELDS)
            if not kinds and any(v and v in text for v in stored.values()):
                kinds = ["the value of a stored credential"]
            if kinds:
                raise AssistantToolError(
                    f"{field} looks like it holds {', '.join(kinds)}: a secret never goes into a definition in plain text, {HINT}"
                )


def _refused(error: ValidationError) -> AssistantToolError:
    """The first problems of a validation, by field and message (the value is not repeated)."""
    lines = []
    for item in error.errors()[:5]:
        where = ".".join(str(p) for p in item["loc"])
        lines.append(f"{where}: {item['msg']}" if where else str(item["msg"]))
    return AssistantToolError("invalid: " + "; ".join(lines) + ". Nothing was changed")


def _from(error: ArtifactError) -> AssistantToolError:
    text = str(error.message)
    if error.status == 404:
        return AssistantToolError(f"not_found: {text}")
    return AssistantToolError(f"{text}. Nothing was changed")


# ── set_agent_draft ──────────────────────────────────────────────────

_AGENT_FIELDS = sorted(set(AgentConfig.model_fields) - set(REFUSED_AGENT_FIELDS))


async def set_agent_draft(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    ref, fields = _ref(args, "agent"), _fields(args)
    actor = _author(ctx)
    if ctx.agents is None:
        raise AssistantToolError("this tool cannot write here")
    named = [k for k in REFUSED_AGENT_FIELDS if k in fields]
    if named:
        raise AssistantToolError(
            f"{', '.join(named)} cannot be set by the assistant: they choose where the agent runs and connect external systems and "
            "credentials, the user sets them in the agent's form"
        )
    unknown = sorted(set(fields) - set(AgentConfig.model_fields))
    if unknown:
        raise AssistantToolError(
            f"unknown field {', '.join(unknown)}; the fields are: {', '.join(_AGENT_FIELDS)}"
        )
    await _no_secrets(ctx, fields)
    try:
        before = await ctx.agents.get(ref)
        merged = {
            **before.draft.model_dump(),
            **fields,
        }  # the given fields replace theirs, nothing else is dropped
        try:
            config = AgentConfig.model_validate(merged)
        except ValidationError as error:
            raise _refused(error) from None
        after = await ctx.agents.save_draft(before.id, config, actor)
    except ArtifactError as error:
        raise _from(error) from None
    changed = differing(before.draft.model_dump(), after.draft.model_dump())
    return {
        "agent": after.name,
        "id": after.id,
        "changed_fields": changed,
        "published_version": after.published_number,
        "draft_changed": after.draft_changed,
        "problems": after.problems,
        "note": "Only the draft changed. The user publishes it; nothing that runs uses it before.",
    }


# ── set_guard_draft ──────────────────────────────────────────────────


async def set_guard_draft(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    ref, fields = _ref(args, "guard"), _fields(args)
    actor = _author(ctx)
    guards: GuardService | None = ctx.guards
    if guards is None:
        raise AssistantToolError("this tool cannot write here")
    unknown = sorted(set(fields) - set(GUARD_FIELDS))
    if unknown:
        raise AssistantToolError(
            f"unknown field {', '.join(unknown)}; the fields are: {', '.join(GUARD_FIELDS)}"
        )
    await _no_secrets(ctx, fields)
    try:
        data = GuardDefinitionWrite.model_validate(fields)
    except ValidationError as error:
        raise _refused(error) from None
    try:
        wanted = ref.lower()
        found = [g for g in await guards.list() if wanted in (g.id.lower(), g.name.lower())]
        found = [g for g in found if g.id.lower() == wanted] or found
        if not found:
            raise AssistantToolError(f"not_found: No guard '{ref}'")
        if len(found) > 1:
            raise AssistantToolError(f"'{ref}' names several guards: use the id")
        before = found[0]
        given = data.model_dump(exclude_unset=True)
        consequence = given.get("consequence") or before.consequence
        action = given.get("action_id", before.action_id)
        if consequence == "run_action" and action is None:
            # the service would make a new action definition for it: a side effect outside the draft
            raise AssistantToolError(
                "consequence run_action needs an action_id (a guard action); the assistant does not create one here. Nothing was changed"
            )
        after = await guards.update(before.id, data, actor)
    except ArtifactError as error:
        raise _from(error) from None
    return {
        "guard": after.name,
        "id": after.id,
        "changed_fields": sorted(k for k in given if k in GUARD_FIELDS),
        "published_version": after.published_version,
        "draft_changed": after.draft_changed,
        "attached_to": after.used_by,
        "note": "Only the draft changed. The user publishes it; attachments are untouched.",
    }


TOOLS: tuple[AssistantTool, ...] = (
    AssistantTool(
        name="set_agent_draft",
        description=(
            "Edits the draft of an agent; the user publishes it. Give only the fields to change: they are merged into the current draft "
            "(other fields stay) and the draft is saved if it is valid, else nothing changes. Nothing that runs uses the draft before "
            "the user publishes it. The runtime, the external provider, secret, gateway, repository and git credential cannot be set "
            f"here. Never write a secret into a text: use ${{secret:NAME}}. Fields: {', '.join(_AGENT_FIELDS)}."
        ),
        parameters=_object(
            {
                "agent": {"type": "string", "description": "The id or the name of the agent."},
                "fields": {
                    "type": "object",
                    "description": "The fields to set, for example user_prompt, system_prompt, model, temperature, inputs.",
                },
            },
            ["agent", "fields"],
        ),
        handler=set_agent_draft,
        writes=True,
        data_only=True,
        area="agents",
    ),
    AssistantTool(
        name="set_guard_draft",
        description=(
            "Edits the draft of a guard definition; the user publishes it. Give only the fields to change, the others keep their value. "
            "Attachments, switching them on and off and publishing are not touched, so nothing that runs changes until the user "
            f"publishes. Never write a secret into a text: use ${{secret:NAME}}. Fields: {', '.join(GUARD_FIELDS)}."
        ),
        parameters=_object(
            {
                "guard": {"type": "string", "description": "The id or the name of the guard."},
                "fields": {"type": "object", "description": "The fields to set."},
            },
            ["guard", "fields"],
        ),
        handler=set_guard_draft,
        writes=True,
        data_only=True,
        area="guards",
    ),
)

__all__ = ["REFUSED_AGENT_FIELDS", "TOOLS", "set_agent_draft", "set_guard_draft"]
