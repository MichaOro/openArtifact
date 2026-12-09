"""The draft tools of the assistant for graphs: create a pipeline or action, add, change and delete a node, connect and disconnect
(card #260, ADR-125 addendum).

Every tool EDITS THE DRAFT and nothing else: there is no tool that publishes, republishes, discards, restores, deletes a graph or renames
one, and the allow-list is this module's :data:`TOOLS` (``assistant/registry.py``), not a list of what is forbidden. A handler calls the
repository calls the REST routes of ``api/graphs.py`` call (``GraphRepository.create/add_node/update_node/delete_node/connect/
disconnect``), so the rules of a node, a setting and a connection are the REST layer's rules, and writes the change log with the author
``Author("assistant", ...)`` and the kind words of those routes (ADR-126 addendum 1). What a tool adds on top is only what a model needs:
a node is named by its name (unique in the graph) or its id, a setting that is a credential is refused, and a text that looks like a
secret in plain text is refused with the way out (``${secret:NAME}``).

The texts of the graph are data of the user and the arguments of a call are the model's: an error message names the setting and the kind
of secret it recognised, never the text.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any

from pydantic import ValidationError

from openartifact.agents.service import node_hints as agent_node_hints
from openartifact.assistant.tool import ACTOR, AssistantTool, AssistantToolError, ToolContext
from openartifact.assistant.tools_graphs import _GRAPH, _object, _text, find_graph
from openartifact.changes import recorder
from openartifact.changes.schemas import ChangeRead
from openartifact.changes.sites import differing, record_for
from openartifact.comments.schemas import Author
from openartifact.engine import switch_rules
from openartifact.engine.conditions import operators_by_type
from openartifact.graph import artifact_operations
from openartifact.graph.editing import (
    artifact_mapping_error,
    edge_names,
    field_names,
    graph_writes,
    node_state,
)
from openartifact.graph.node_types import kind_of, node_type
from openartifact.graph.repository import GraphRepository, NodeError, PurposeError
from openartifact.graph.rules import EdgeError
from openartifact.graph.schemas import EdgeCreate, GraphCreate, NodeCreate, NodeUpdate
from openartifact.graph.secret_scan import assigned, shapes
from openartifact.graph.validators import VALIDATORS
from openartifact.models import Graph, GraphEdge, GraphKind, GraphNode, NodeKind

#: The first line of every description: what the model must know before it calls.
EDITS_DRAFT = "Edits the draft; the user publishes."
_AUTHOR = Author("assistant", ACTOR)
#: Where a node goes when the call gives no place: the next column to the right of the others; an action inside its stage, one under the other.
_COLUMN, _TOP = 200.0, 164.0
_ACTION_X, _ACTION_Y, _ACTION_STEP = 24.0, 48.0, 56.0


def _if_conditions() -> str:
    """What the model must know to write the ``conditions`` of an If node (card #450): the shape of the tree, the operators of each type, the
    texts and the ports. Built from the module, so the list cannot differ from what the node accepts."""
    operators = "; ".join(
        f"{name}: {', '.join(o.name for o in ops)}" for name, ops in operators_by_type().items()
    )
    return (
        'An If node takes `conditions`, a tree: {"type": "group", "mode": "all" or "any", "items": [groups or conditions]} where a condition '
        'is {"type": "condition", "value_type": "string"|"number"|"boolean"|"datetime"|"array"|"object", "operator": ..., "left": text, "right": text}. '
        f"Operators by value_type: {operators}. is empty, is not empty, is true and is false take no right text. The value_type is the "
        "conversion: a text that does not fit it is an error of the node, not a quiet false. array and object read the left text as JSON text "
        "(for example ${node.NAME.data.items}; an empty text, text that is not JSON and JSON of the other type are errors, nesting is read to 20 levels): "
        'contains takes a JSON value on the right (2, "a", null) or, when that is not JSON, the plain text; the length operators take a whole '
        "number; has key takes a path such as a.b or items.0 (a key that holds a dot cannot be addressed). left and right are texts that may hold ${var.name}, "
        "${node.NAME.output} or ${now} (UTC, ISO 8601); never a secret. Groups may be nested; a group has at least one item. "
        "The If has the outputs pass and not_pass (a condition that does not hold is not_pass, not an error) and, only with "
        'config {"on_failure": "error_output"}, the output fail for an error; there is no else.'
    )


IF_CONDITIONS = _if_conditions()

#: What the model must know to write the ``rules`` of a Switch node (ADR-167); the limits are those of the module.
SWITCH_RULES = (
    f"A Switch node takes `rules`, a list of at most {switch_rules.MAX_RULES} rules, each "
    '{"name": optional text shown on its output, "conditions": a tree as the If node takes it} (a new rule has no id; the server gives '
    'it one, "r1", "r2" ...). The first rule whose conditions hold takes the run; the rest are not evaluated. The output of the rule '
    "at place N is `case_N`. When a rule is moved or removed, its connection follows it only if the rule keeps its `id`: when you "
    "change `rules`, send the rules you keep with the ids get_graph gave them and in the order you want. `fallback` says what "
    'happens when no rule holds: "none" (the default: the action ends there), "else" (the output `else`, optionally named by '
    '`fallback_name`) or "rule" (the output of the rule whose id is in `fallback_rule`). Only with config '
    '{"on_failure": "error_output"} the output fail is there for an error.'
)
_NODE = {
    "type": "string",
    "description": "The name (unique in the graph) or the id of a node of the graph.",
}
_CONFIG = {
    "type": "object",
    "description": "Settings of the node by key, as get_node_type lists them; merged per key, null resets a key. Credential settings "
    "cannot be set. A secret is never typed here: write ${secret:NAME}.",
    "additionalProperties": True,
}


# ── what the arguments say ───────────────────────────────────────────


def _fail(error: ValidationError) -> AssistantToolError:
    """The first problem of an argument, by its place and its rule, never by the value that was sent."""
    first = error.errors()[0]
    place = ".".join(str(p) for p in first["loc"])
    return AssistantToolError(f"{place or 'argument'}: {first['msg']}")


def _number(args: dict[str, Any], key: str) -> float | None:
    value = args.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise AssistantToolError(f"{key} must be a number")
    return float(value)


def _config(args: dict[str, Any]) -> dict[str, Any] | None:
    value = args.get("config")
    if value is None:
        return None
    if not isinstance(value, dict) or not all(isinstance(k, str) for k in value):
        raise AssistantToolError("config must be an object of settings by key")
    return value


def _texts(value: Any) -> Iterator[str]:
    """Every text in a setting value, however deep."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _texts(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _texts(item)


def refuse_deleting(kind: str, config: dict[str, Any]) -> None:
    """A setting that makes an Artifact node delete a card is refused (ADR-157): the operator *Delete*, the operation *Delete artifact* and a switch that allows
    deleting. MCP deletes nothing and the assistant may do nothing that MCP cannot, so the user sets this in the editor; archiving is allowed, as MCP archives.
    The refusal is in the two tools that write the settings of a node (``add_node`` and ``update_node``) and nowhere else: the user's own saving of the same
    settings goes through the node route of the editor. The message names the setting, never the value."""
    if kind != NodeKind.ARTIFACT.value:
        return
    if key := artifact_operations.sets_deleting(config):
        raise AssistantToolError(
            f"'{key}' would make this node delete a card, and the assistant does not set that: deleting is the user's decision. "
            "Leave the node as it is or use Archive, and tell the user: set this yourself in the editor, "
            "the operator Delete (or the operation Delete artifact) and the switch Allow deleting in the node's settings"
        )


async def refuse_secrets(ctx: ToolContext, kind: str, config: dict[str, Any]) -> None:
    """A setting that holds a credential, or a text that looks like a secret written in plain text, is refused before anything is saved.

    ``kind`` is the kind of node. The ways a text is found out are the ones of ``graph/secret_scan.py`` and the publication check
    (ADR-101, ADR-102): the shape of a known token, the value of a stored credential, and the ``password=...`` kind of line (not in a
    ``code`` setting: a script may have a variable of that name for good reasons). The message names the setting and the kind, never the
    text."""
    settings = {s.key: s for s in node_type(kind).config_settings}
    values: Any = None
    for key, value in config.items():
        setting = settings.get(key)
        if setting is not None and (
            setting.type == "credential" or setting.check is VALIDATORS["secret_names"]
        ):  # a credential, or the names of the stored secrets a script may read
            raise AssistantToolError(
                f"'{key}' is a credential setting: the assistant does not set credentials. "
                "The user picks the stored credential in the editor"
            )
        for text in _texts(value):
            for found in shapes(text) or (
                [] if setting and setting.type == "code" else assigned(text)
            ):
                raise AssistantToolError(
                    f"'{key}' looks like {found} written in plain text and is not saved: keep it in the credential store "
                    "(Settings, Credentials) and write ${secret:NAME} instead"
                )
            if values is None:
                values = await ctx.secret_values()
            for name, secret in values.items():
                if secret in text:
                    raise AssistantToolError(
                        f"'{key}' contains the value of the stored credential '{name}' and is not saved: "
                        f"write ${{secret:{name}}} instead"
                    )


def _kind_name(graph: Graph) -> str:
    return str(graph.kind.value if isinstance(graph.kind, GraphKind) else graph.kind)


def _is(value: str, node: GraphNode | GraphEdge) -> bool:
    return node.id.lower() == value.lower()


def _node_of(nodes: Sequence[GraphNode], ref: str, what: str = "node") -> GraphNode:
    """A node of the graph by id, else by name (any case); an error that lists the ids when a name is not unique."""
    wanted = ref.strip().lower()
    found = [n for n in nodes if _is(wanted, n)] or [n for n in nodes if n.name.lower() == wanted]
    if not found:
        raise AssistantToolError(f"not_found: No {what} '{ref}' in this graph. See get_graph")
    if len(found) > 1:
        raise AssistantToolError(
            f"'{ref}' names more than one node: use the id ({', '.join(n.id for n in found)})"
        )
    return found[0]


def _name_free(nodes: Sequence[GraphNode], name: str, own_id: str | None = None) -> None:
    """Nodes are called by their name here, so two of one graph may not share it (the REST layer allows that; the tool does not)."""
    wanted = name.strip().lower()
    if any(n.name.lower() == wanted and n.id != own_id for n in nodes):
        raise AssistantToolError(
            f"A node called '{name.strip()}' exists: names are unique in a graph"
        )


def _announce(ctx: ToolContext, changes: list[ChangeRead]) -> None:
    if ctx.bus is not None:
        for change in changes:
            recorder.announce(ctx.bus, change)


def _node_view(node: GraphNode, nodes: Sequence[GraphNode]) -> dict[str, Any]:
    stage = next((n.name for n in nodes if n.id == node.stage_id), None)
    kind_type = node_type(node.kind)
    return {
        "id": node.id,
        "name": node.name,
        "kind": node.kind,
        "stage": stage,
        "config": node.config or {},
        "inputs": [p.name for p in kind_type.inputs],
        "outputs": [p.name for p in kind_type.outputs],
    }


def _place(nodes: Sequence[GraphNode], stage: GraphNode | None) -> tuple[float, float]:
    """A place for a node the call gave none: the next column right of the others, a node of a stage (an action, an If) under the others of its stage."""
    if stage is not None:
        inside = [n for n in nodes if n.stage_id == stage.id]
        return _ACTION_X, _ACTION_Y + _ACTION_STEP * len(inside)
    top = [n for n in nodes if n.stage_id is None]
    return (max((n.x for n in top), default=-_COLUMN) + _COLUMN), _TOP


# ── create_graph ─────────────────────────────────────────────────────


async def create_graph(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    kind, name = _text(args, "kind").lower(), _text(args, "name")
    if kind not in (GraphKind.PIPELINE.value, GraphKind.ACTION.value):
        raise AssistantToolError("kind must be pipeline or action")
    try:
        body = GraphCreate(
            name=name
        )  # a pipeline-purpose graph; an action for guards is not made here
    except ValidationError as error:
        raise _fail(error) from None
    async with ctx.session() as db:
        repo = GraphRepository(db)
        if any(g.name.lower() == body.name.lower() for g in await repo.list_all(GraphKind(kind))):
            raise AssistantToolError(
                f"A {kind} called '{body.name}' exists: names are unique per kind here"
            )
        try:
            graph = await repo.create(
                body.name, GraphKind(kind), body.purpose, body.description, body.tags
            )
        except (
            PurposeError
        ) as error:  # cannot happen with the purpose above; the REST route refuses the same way
            raise AssistantToolError(str(error)) from error
        change = await record_for(db, kind, graph.id, "created", _AUTHOR, {"name": graph.name})
        nodes, _ = await repo.graph(graph.id)
        await db.commit()
        _announce(ctx, [change])
        return {
            "id": graph.id,
            "name": graph.name,
            "kind": kind,
            "published_version": None,
            "nodes": [_node_view(n, nodes) for n in nodes],
        }


# ── add_node ─────────────────────────────────────────────────────────


async def add_node(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    ref, kind, name = _text(args, "graph"), _text(args, "kind").lower(), _text(args, "name")
    config, x, y = _config(args), _number(args, "x"), _number(args, "y")
    try:
        node_kind = kind_of(kind)
    except ValueError:
        raise AssistantToolError(
            f"Unknown node kind '{kind}'. Find the kinds with list_node_types"
        ) from None
    if config:
        refuse_deleting(kind, config)
        await refuse_secrets(ctx, kind, config)
    async with ctx.session() as db:
        graph = await find_graph(db, ref)
        async with graph_writes(graph.id):
            repo = GraphRepository(db)
            nodes, _ = await repo.graph(graph.id)
            _name_free(nodes, name)
            stage = _node_of(nodes, str(args["stage"]), "stage") if args.get("stage") else None
            if node_kind == NodeKind.ACTION and stage is None:
                raise AssistantToolError("An action needs a stage of this graph: say stage")
            if x is None and y is None:
                x, y = _place(nodes, stage)
            try:
                body = NodeCreate(
                    kind=node_kind,
                    name=name,
                    x=x or 0.0,
                    y=y or 0.0,
                    stage_id=stage.id if stage else None,
                    config=config,
                )
            except ValidationError as error:
                raise _fail(error) from None
            problem = await artifact_mapping_error(db, kind, (config or {}).get("agent_id"), config)
            if problem is not None:
                raise AssistantToolError(problem)
            try:
                node = await repo.add_node(graph, body)
            except NodeError as error:
                raise AssistantToolError(str(error)) from error
            await repo.touch(graph)
            change = await record_for(
                db,
                _kind_name(graph),
                graph.id,
                "node_added",
                _AUTHOR,
                {"node": node.name, "node_kind": node.kind},
            )
            await db.commit()
            _announce(ctx, [change])
            warnings = await repo.reference_hints(node)
            if node.kind == NodeKind.AGENT:
                warnings += await agent_node_hints(db, node)
            nodes, _ = await repo.graph(graph.id)
            return {"graph": graph.name, "node": _node_view(node, nodes), "warnings": warnings}


# ── update_node ──────────────────────────────────────────────────────


async def update_node(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    ref, node_ref = _text(args, "graph"), _text(args, "node")
    config, x, y = _config(args), _number(args, "x"), _number(args, "y")
    name = _text(args, "name") if args.get("name") is not None else None
    if name is None and config is None and x is None and y is None:
        raise AssistantToolError("Nothing to change: give name, x, y or config")
    async with ctx.session() as db:
        graph = await find_graph(db, ref)
        async with graph_writes(graph.id):
            repo = GraphRepository(db)
            nodes, _ = await repo.graph(graph.id)
            node = _node_of(nodes, node_ref)
            if config:
                refuse_deleting(node.kind, config)
                await refuse_secrets(ctx, node.kind, config)
            if name is not None:
                _name_free(nodes, name, node.id)
            sent: dict[str, Any] = {
                k: v
                for k, v in (("name", name), ("x", x), ("y", y), ("config", config))
                if v is not None
            }
            try:
                body = NodeUpdate(**sent)
            except ValidationError as error:
                raise _fail(error) from None
            problem = await artifact_mapping_error(
                db,
                node.kind,
                (config or {}).get("agent_id", (node.config or {}).get("agent_id")),
                config,
            )
            if problem is not None:
                raise AssistantToolError(problem)
            before, previous = node_state(node), node.name
            try:
                report = await repo.update_node(node, body)
            except NodeError as error:
                raise AssistantToolError(str(error)) from error
            await repo.touch(graph)
            fields = field_names(differing(before, node_state(node)))
            change = (
                await record_for(
                    db,
                    _kind_name(graph),
                    graph.id,
                    "node_changed",
                    _AUTHOR,
                    {
                        "node": node.name,
                        "node_kind": node.kind,
                        "fields": fields,
                        **({"was": previous} if "name" in fields else {}),
                    },
                )
                if fields
                else None
            )
            await db.commit()
            if change is not None:
                _announce(ctx, [change])
            if report.graphs and ctx.bus is not None:
                ctx.bus.publish("graph.changed", {"graph_ids": sorted(report.graphs)})
            warnings = await repo.reference_hints(node)
            if node.kind == NodeKind.AGENT:
                warnings += await agent_node_hints(db, node)
            nodes, _ = await repo.graph(graph.id)
            result: dict[str, Any] = {
                "graph": graph.name,
                "node": _node_view(node, nodes),
                "changed": fields,
                "warnings": warnings,
            }
            if report.notices:
                result["notices"] = report.notices
            return result


# ── delete_node ──────────────────────────────────────────────────────


async def delete_node(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    ref, node_ref = _text(args, "graph"), _text(args, "node")
    async with ctx.session() as db:
        graph = await find_graph(db, ref)
        async with graph_writes(graph.id):
            repo = GraphRepository(db)
            nodes, _ = await repo.graph(graph.id)
            node = _node_of(nodes, node_ref)
            name, kind = node.name, node.kind
            try:
                await repo.delete_node(graph, node)
            except NodeError as error:
                raise AssistantToolError(str(error)) from error
            await repo.touch(graph)
            change = await record_for(
                db,
                _kind_name(graph),
                graph.id,
                "node_removed",
                _AUTHOR,
                {"node": name, "node_kind": kind},
            )
            await db.commit()
            _announce(ctx, [change])
            return {"graph": graph.name, "deleted": {"id": node.id, "name": name, "kind": kind}}


# ── connect, disconnect ──────────────────────────────────────────────


async def connect(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    ref = _text(args, "graph")
    source_ref, target_ref = _text(args, "source"), _text(args, "target")
    source_port, target_port = _text(args, "source_port"), _text(args, "target_port")
    async with ctx.session() as db:
        graph = await find_graph(db, ref)
        async with graph_writes(graph.id):
            repo = GraphRepository(db)
            nodes, edges = await repo.graph(graph.id)
            source, target = (
                _node_of(nodes, source_ref, "source node"),
                _node_of(nodes, target_ref, "target node"),
            )
            try:
                body = EdgeCreate(
                    source_id=source.id,
                    source_port=source_port,
                    target_id=target.id,
                    target_port=target_port,
                )
            except ValidationError as error:
                raise _fail(error) from None
            same = next(
                (
                    e
                    for e in edges
                    if (e.source_id, e.source_port, e.target_id, e.target_port)
                    == (source.id, source_port, target.id, target_port)
                ),
                None,
            )
            if same is not None:  # already so: nothing changes, nothing is logged
                return {"graph": graph.name, "edge": _edge_view(same, nodes), "unchanged": True}
            replaced = next(
                (e for e in edges if e.source_id == source.id and e.source_port == source_port),
                None,
            )
            was = _edge_view(replaced, nodes) if replaced is not None else None
            try:
                edge = await repo.connect(graph, body)
            except (NodeError, EdgeError) as error:
                raise AssistantToolError(str(error)) from error
            await repo.touch(graph)
            change = await record_for(
                db, _kind_name(graph), graph.id, "edge_added", _AUTHOR, await edge_names(db, edge)
            )
            await db.commit()
            _announce(ctx, [change])
            result: dict[str, Any] = {"graph": graph.name, "edge": _edge_view(edge, nodes)}
            if was is not None:
                result["replaced"] = was  # an output has one connection: the earlier one is gone
            return result


def _edge_view(edge: GraphEdge, nodes: Sequence[GraphNode]) -> dict[str, Any]:
    names = {n.id: n.name for n in nodes}
    return {
        "id": edge.id,
        "source": names.get(edge.source_id, ""),
        "source_port": edge.source_port,
        "target": names.get(edge.target_id, ""),
        "target_port": edge.target_port,
    }


async def disconnect(ctx: ToolContext, args: dict[str, Any]) -> dict[str, Any]:
    ref, edge_ref = _text(args, "graph"), _text(args, "edge")
    async with ctx.session() as db:
        graph = await find_graph(db, ref)
        async with graph_writes(graph.id):
            repo = GraphRepository(db)
            nodes, edges = await repo.graph(graph.id)
            edge = next((e for e in edges if _is(edge_ref.strip(), e)), None)
            if edge is None:
                raise AssistantToolError(
                    f"not_found: No edge '{edge_ref}' in this graph. See get_graph"
                )
            view, names = _edge_view(edge, nodes), await edge_names(db, edge)
            await repo.disconnect(edge)
            await repo.touch(graph)
            change = await record_for(
                db, _kind_name(graph), graph.id, "edge_removed", _AUTHOR, names
            )
            await db.commit()
            _announce(ctx, [change])
            return {"graph": graph.name, "removed": view}


# ── the tools ────────────────────────────────────────────────────────

_AT = {
    "type": "number",
    "description": "Place on the canvas; leave out and the node goes next to the others.",
}

TOOLS: tuple[AssistantTool, ...] = (
    AssistantTool(
        "create_graph",
        f"{EDITS_DRAFT} Creates a new pipeline or action definition: a pipeline starts with a trigger and a complete node, an action "
        "with a trigger and an output, connected. Nothing is published; the name is unique per kind.",
        _object(
            {
                "kind": {"type": "string", "enum": ["pipeline", "action"]},
                "name": {"type": "string", "description": "The name of the new graph."},
            },
            ["kind", "name"],
        ),
        create_graph,
        writes=True,
        data_only=True,
        area="pipelines",
    ),
    AssistantTool(
        "add_node",
        f"{EDITS_DRAFT} Adds a node to the draft of a pipeline or action. `kind` is a node kind (list_node_types); an action node needs "
        "`stage`, the name of a stage of the graph. `config` holds settings by key (get_node_type), checked like the editor checks them; "
        f"a secret is only ever written as ${{secret:NAME}}. {IF_CONDITIONS} {SWITCH_RULES} Names are unique in a graph. Returns the node with its ports.",
        _object(
            {
                "graph": _GRAPH,
                "kind": {
                    "type": "string",
                    "description": "The kind of node, e.g. code, if, http, output.",
                },
                "name": {
                    "type": "string",
                    "description": "The name of the node, unique in the graph.",
                },
                "stage": {
                    "type": "string",
                    "description": "A stage of the graph (name or id): for an action node, which needs one, and for an If or Switch node of a pipeline, which sits between the actions of a stage; without one it sits on the line between the stages.",
                },
                "config": _CONFIG,
                "x": _AT,
                "y": _AT,
            },
            ["graph", "kind", "name"],
        ),
        add_node,
        writes=True,
        data_only=True,
        area="pipelines",
    ),
    AssistantTool(
        "update_node",
        f"{EDITS_DRAFT} Changes a node of the draft: its name, its place, or its settings (`config`, merged per key, null resets a "
        f"key, checked like the editor checks them; a secret is only ever written as ${{secret:NAME}}). {IF_CONDITIONS} {SWITCH_RULES} A change that "
        "changes nothing is not logged. Returns the node.",
        _object(
            {
                "graph": _GRAPH,
                "node": _NODE,
                "name": {"type": "string", "description": "The new name, unique in the graph."},
                "x": _AT,
                "y": _AT,
                "config": _CONFIG,
            },
            ["graph", "node"],
        ),
        update_node,
        writes=True,
        data_only=True,
        area="pipelines",
    ),
    AssistantTool(
        "delete_node",
        f"{EDITS_DRAFT} Deletes a node from the draft with its connections (a stage with its actions). The trigger and the ending of a "
        "graph stay.",
        _object({"graph": _GRAPH, "node": _NODE}, ["graph", "node"]),
        delete_node,
        writes=True,
        data_only=True,
        area="pipelines",
    ),
    AssistantTool(
        "connect",
        f"{EDITS_DRAFT} Connects an output port of one node to an input port of another (get_graph lists the ports of each node). An "
        "output has one connection: an earlier one from the same port is replaced and the answer says so. An invalid connection is "
        "refused with the reason.",
        _object(
            {
                "graph": _GRAPH,
                "source": {
                    **_NODE,
                    "description": "The node the connection starts at (name or id).",
                },
                "source_port": {
                    "type": "string",
                    "description": "The output port, e.g. out, pass, not_pass (an If node), case_1 .. case_20, else (a Switch node).",
                },
                "target": {**_NODE, "description": "The node the connection ends at (name or id)."},
                "target_port": {"type": "string", "description": "The input port, e.g. in."},
            },
            ["graph", "source", "source_port", "target", "target_port"],
        ),
        connect,
        writes=True,
        data_only=True,
        area="pipelines",
    ),
    AssistantTool(
        "disconnect",
        f"{EDITS_DRAFT} Removes one connection from the draft; `edge` is its id from get_graph.",
        _object(
            {"graph": _GRAPH, "edge": {"type": "string", "description": "The id of the edge."}},
            ["graph", "edge"],
        ),
        disconnect,
        writes=True,
        data_only=True,
        area="pipelines",
    ),
)
