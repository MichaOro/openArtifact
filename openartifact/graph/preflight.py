"""The check before a graph is published (ADR-082): does everything it refers to exist?

It reads the **draft** of an action or a pipeline as data and runs nothing. For every setting of every node it looks at each ``${...}``:
a node by its id or its name, a card field, a secret, an input of the graph itself, a variable; and at the inputs a node maps and the
outputs a node declares. What it finds is a list of **findings**, each an *error* (something that cannot work: the reference names a node
that is not there, a secret that does not exist, a required input without a value) or a *warning* (something that may work: the node is
not in front of this one on every path, the variable is only set by a script, the node belongs to another action).

Only what is published runs, so a draft may be wrong; the check is asked for when someone publishes (the browser asks for it first and
shows the findings; the API refuses to publish over findings unless the caller acknowledges them), never when a draft is saved. It does
not need a run, so a dry run can ask the same question.
"""

from __future__ import annotations

import asyncio
import re
from collections import defaultdict, deque
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.agents.schemas import AgentConfig
from openartifact.agents.tool_config import http_tool_problem
from openartifact.artifact_fields.service import field_specs
from openartifact.engine import conditions, switch_rules
from openartifact.engine.branching import OLD_FORMAT, has_old_format, port_text
from openartifact.engine.chain import Line, is_branch, open_end, pipeline_chain
from openartifact.engine.context import (
    BUILT_IN_CARD,
    NO_RESULT_KINDS,
    PLACEMENT_KINDS,
    Reference,
    node_key,
    references_in,
)
from openartifact.engine.fields import problem_of, variable_names
from openartifact.engine.run_files import file_users
from openartifact.graph import artifact_operations
from openartifact.graph.content import graph_of
from openartifact.graph.contract import consumer_findings
from openartifact.graph.loops import LOOP_KINDS, NAME_OF_KIND, bodies
from openartifact.graph.node_types import NODE_TYPES, Ports, kind_of, node_type
from openartifact.graph.observe import describe, of_content
from openartifact.graph.observe_state import published_setting
from openartifact.graph.publishing import graph_for_run
from openartifact.graph.readable_references import explain, labels_of
from openartifact.graph.secret_scan import assigned, shapes
from openartifact.graph.syntax_checks import (
    CHECKERS,
    SyntaxJobs,
    SyntaxRefusedError,
    SyntaxResult,
    check_syntax,
)
from openartifact.models import Agent, AgentVersion, Graph, NodeKind, Secret
from openartifact.runtime import file_paths

Level = Literal["error", "warning"]

#: A script that names the key ``files`` (in a ``result`` it hands back): the static sign that a Code node returns files (ADR-119). A hint,
#: never a proof: the answer is only known when the script has run.
_NAMES_FILES = re.compile(r"""["']files["']""")
_SECRET = re.compile(r"\$\{secret:([^}\r\n]{1,80})\}")
#: A reference that was cut off: it starts like one (``${node:ID.data.``, ``${var.x``, ``${(Name).data.``) and the line ends before its ``}``.
#: A plain ``${HOME}`` or a ``${`` with nothing after it is not one.
_UNTERMINATED = re.compile(
    r"\$\{(?:(?:node|var|card|input|loop)[.:]|\([^)\r\n]*\)\.)[^}\r\n]*(?=[\r\n]|$)"
)
#: Kinds that can set variables in ways the check cannot read (a script, an agent).
_UNREADABLE_SETTERS = {"code"}


def _config_texts(kind: str) -> bool:
    """Whether the texts of this kind configure a call or a script, where ``password=…`` / ``Authorization: Bearer …`` lines are looked for
    too (ADR-101): the manifest says (``config_texts: true``), no kind is named here (ADR-079 addendum 1)."""
    try:
        return NODE_TYPES[kind_of(kind)].config_texts
    except (KeyError, ValueError):
        return False


#: The findings that **block** a publication: acknowledging does not help (ADR-102). A secret in plain text is never published, in no
#: version, whatever the owner confirms; the other findings (errors and warnings) are ones the caller may publish over (ADR-082).
BLOCKING_CODES = frozenset({"secret_value_in_text", "secret_in_plaintext"})


#: The findings about a reference that are about the **order** in which nodes run, not about the data a reference names (ADR-164): the node is not
#: in front of this one, a loop's value is read outside its branch or before it is made, the name belongs to another action. A client that judges
#: the data of a mapping leaves them out.
FLOW_CODES = frozenset(
    {"node_not_before", "loop_later_in_branch", "loop_outside", "node_elsewhere"}
)


@dataclass(frozen=True)
class FindingReference:
    """The reference a finding is about (ADR-164): ``text`` is the reference as it is written (``${node:ID.data.x}``), ``key`` the setting of the
    node it stands in (the first one, when the same text stands in more than one), ``source_id`` the node it names when that is one (an id, or a
    name that only one node has; ``None`` for a name no node has or more than one has, or a spelling that names none), ``about`` whether the finding
    is about the ``data`` the reference names or about the ``flow`` (see :data:`FLOW_CODES`)."""

    key: str
    text: str
    source_id: str | None
    about: Literal["data", "flow"]

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "text": self.text,
            "source_id": self.source_id,
            "about": self.about,
        }


@dataclass(frozen=True)
class Finding:
    """One thing the check found; ``node_id`` and ``node_name`` say where (the name is what the editor shows), ``code`` is stable. ``reference`` is
    the reference it is about, when it is about one (it is no part of what makes two findings the same)."""

    level: Level
    code: str
    node_id: str | None
    node_name: str
    message: str
    reference: FindingReference | None = field(default=None, compare=False)

    @property
    def blocking(self) -> bool:
        """Whether this finding stops a publication for good (a secret in plain text, ADR-102): publishing over it is refused."""
        return self.code in BLOCKING_CODES

    def as_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "code": self.code,
            "node_id": self.node_id,
            "node_name": self.node_name,
            "message": self.message,
            "blocking": self.blocking,
            "reference": self.reference.as_dict() if self.reference else None,
        }


def _strings(value: Any) -> Iterator[str]:
    """Every text in a setting value, however deep (a mapping value, an output value, a prompt)."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _strings(item)


def _named_strings(config: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """Every text of a node's configuration with the key of the setting it belongs to (the top-level key, however deep the text is)."""
    for key, value in config.items():
        for text in _strings(value):
            yield str(key), text


_NODE_BY_ID = re.compile(
    r"\$\{node:([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\."
)


def _produces_files(kind: str) -> bool:
    """Whether the kind can return text files (its manifest says ``produces_files: true``, ADR-119)."""
    try:
        return NODE_TYPES[kind_of(kind)].produces_files
    except (KeyError, ValueError):
        return False


def _result_files(kind: str) -> tuple[str, ...]:
    """The names of the files the kind leaves under a fixed name (an agent's ``output.md``, card #434)."""
    try:
        return NODE_TYPES[kind_of(kind)].result_files
    except (KeyError, ValueError):
        return ()


def _label(node: Mapping[str, Any]) -> str:
    return str(node.get("label") or node.get("name") or "")


def _ancestors(start: str, edges: list[Mapping[str, Any]]) -> set[str]:
    """The nodes from which ``start`` can be reached along the connections."""
    incoming: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        incoming[str(edge["target_id"])].append(str(edge["source_id"]))
    seen: set[str] = set()
    queue = deque([start])
    while queue:
        for before in incoming.get(queue.popleft(), []):
            if before not in seen:
                seen.add(before)
                queue.append(before)
    return seen


def _declared(graph: Mapping[str, Any] | None, kind: str, key: str) -> list[dict[str, Any]]:
    if graph is None:
        return []
    for node in graph["nodes"]:
        if node["kind"] == kind:
            value = (node.get("config") or {}).get(key)
            return [dict(f) for f in value] if isinstance(value, list) else []
    return []


#: The settings of the list nodes (and the For Each of card #238) that name the text they read, by kind (card #237): empty is an error, it cannot work.
_LIST_SOURCES = {"split_list": "source", "join_list": "list", "for_each": "list"}


#: Kinds whose ``data`` is shaped by the user: a Code node returns any object in ``data`` ("result_data" names only the key ``files`` that the
#: application adds), so the check cannot tell which keys are lists (ADR-120 §2.4, addendum 2). Its ``files`` is not judged either (it is a list).
_FREE_DATA_KINDS = {NodeKind.SCRIPT}


def _list_fields(target: Mapping[str, Any]) -> set[str] | None:
    """The keys of ``data`` that are lists in the result of ``target``; ``None`` when the check cannot tell (a kind that does not declare
    what its data holds, an agent without an answer format). An agent says it by the types of its answer format, a kind by ``result_lists``."""
    config = target.get("config") or {}
    if target["kind"] == NodeKind.AGENT:
        fields = config.get("answer_format")
        if not isinstance(fields, list) or not fields:
            return None
        return {
            str(f["name"]) for f in fields if isinstance(f, Mapping) and f.get("type") == "list"
        }
    if target["kind"] in _FREE_DATA_KINDS:
        return None
    try:
        node_type = NODE_TYPES[kind_of(str(target["kind"]))]
    except (KeyError, ValueError):
        return None
    if not node_type.result_data:
        return None
    return set(node_type.result_lists)


def _variables_set(nodes: list[Mapping[str, Any]]) -> set[str] | None:
    """The variables the Edit Fields nodes of a graph set; ``None`` when a script or another node may set more (the check cannot tell)."""
    names: set[str] = set()
    for node in nodes:
        if node["kind"] in _UNREADABLE_SETTERS:
            return None
        if node["kind"] == "set":
            names |= set(variable_names(node.get("config") or {}))
    return names


def _is_guard_variable(name: str) -> bool:
    """Whether ``${var.NAME}`` is a value the system gives a guard action (guards/variables.py, ADR-177). The import is made here, not at
    module level: ``guards.service`` imports ``graph`` at module level, so ``graph`` may not import ``guards`` there too
    (no new two-way package dependency, tests/test_import_structure.py)."""
    from openartifact.guards.variables import is_guard_variable

    return is_guard_variable(name)


async def _guard_places(session: AsyncSession, graph_id: str) -> list[dict[str, Any]]:
    """The places a run of ``graph_id`` watches with a guard, with the action each runs (``guards/service.places_held``, ADR-177 §5.4). The
    import is made here for the same reason as in :func:`_is_guard_variable`."""
    from openartifact.guards.service import places_held

    return await places_held(session, graph_id)


def _needs_value(spec: Mapping[str, Any]) -> bool:
    """A required input without a default: it fails when nothing is mapped onto it."""
    return bool(spec.get("required")) and not str(spec.get("default") or "").strip()


class _Checker:
    def __init__(
        self,
        graph: Mapping[str, Any],
        definitions: Mapping[str, Mapping[str, Any]],
        card_fields: set[str],
        secrets: set[str],
        elsewhere_names: set[str],
        secret_values: Mapping[str, str] | None = None,
        purpose: str | None = None,
        agent_inputs: Mapping[str, set[str]] | None = None,
    ) -> None:
        self.graph = graph
        #: The inputs each agent (by id) declares in its published version: an agent node's own texts (a prompt, a repository, a branch ...) may
        #: take ``${input.NAME}`` of them, as well as of the Trigger.
        self.agent_inputs = agent_inputs or {}
        #: An action for guards (ADR-067) also reads the values the system gives it as ``${var.guard_*}`` (guards/variables.py, ADR-177).
        self.for_guard = graph["kind"] == "action" and purpose == "guard"
        self.nodes: list[Mapping[str, Any]] = list(graph["nodes"])
        self.edges: list[Mapping[str, Any]] = list(graph["edges"])
        self.by_id = {str(n["id"]): n for n in self.nodes}
        #: The names the editor writes a node by inside a reference (what a reference written with a name that names no node, or two, is told by)
        self.labels = labels_of(self.nodes)
        self.definitions = definitions
        self.card_fields = card_fields
        self.secrets = secrets
        self.secret_values = secret_values or {}
        self.elsewhere_names = elsewhere_names
        self.inputs = {f["name"] for f in _declared(graph, NodeKind.TRIGGER, "inputs")}
        self.variables = _variables_set(self.nodes) if graph["kind"] == "action" else None
        self.by_key: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for node in self.nodes:
            if node["kind"] not in NO_RESULT_KINDS or node["kind"] in PLACEMENT_KINDS:
                self.by_key[node_key(str(node["name"]))].append(node)
        self.findings: list[Finding] = []
        #: ``{node id: ids of the nodes whose settings refer to one of its files}`` (ADR-119)
        self.file_users = file_users([graph])
        #: The branch of every loop node (card #238), by the id of the loop node.
        self.bodies = bodies(self.nodes, self.edges)
        self._forward: list[Mapping[str, Any]] = [
            e for e in self.edges if e["target_port"] != Ports.NEXT
        ]
        #: The reference the check is looking at (setting, text, the node it names): what a finding made now is about (ADR-164).
        self._at: tuple[str, str, str | None] | None = None
        #: Put before the message of a finding made now: the guard and the input whose mapped text is being looked at (ADR-177 §5.4).
        self._prefix = ""

    def readable(self, message: str) -> str:
        """The message without an id: a reference written ``${node:<uuid>.field}`` reads ``${node:<name>.field}`` (the node's name; an id no
        node has any more reads ``(deleted node)``), so the user never reads a uuid in a check result (ADR-082 addendum 3)."""

        def name_of(match: re.Match[str]) -> str:
            node = self.by_id.get(match[1])
            return f"${{node:{_label(node) if node else '(deleted node)'}."

        return _NODE_BY_ID.sub(name_of, message)

    def add(self, level: Level, code: str, node: Mapping[str, Any], message: str) -> None:
        reference = None
        if self._at is not None:
            key, text, source = self._at
            reference = FindingReference(
                key, text, source, "flow" if code in FLOW_CODES else "data"
            )
        node_id = None if node.get("id") is None else str(node["id"])
        item = Finding(
            level, code, node_id, _label(node), self.readable(self._prefix + message), reference
        )
        if item not in self.findings:
            self.findings.append(item)

    def source_of(self, ref: Reference | None) -> str | None:
        """The node a reference names when it names one: by its id (even one no node has any more), or by a name that only one node has."""
        if ref is None or ref.kind != "node":
            return None
        if ref.node_id:
            return ref.node_id
        found = self.by_key.get(ref.name, [])
        return str(found[0]["id"]) if len(found) == 1 else None

    # ── a secret written in plain text (ADR-101) ─────────────────────

    def check_plaintext(self, node: Mapping[str, Any]) -> None:
        """A secret written in a text of the node (ADR-101, ADR-102). ERRORS (nothing is published): the value of a stored credential and a
        known token shape (GitHub, sk-…, AWS, Slack, Google, a private key). A WARNING the owner confirms: a bearer line or a ``password=``-
        style assignment in an HTTP or code node (a script may have one for good reasons). The messages name the field and the credential
        or the kind, never the text found. Only the published content is looked at (a mock is no setting)."""
        assignments = _config_texts(str(node["kind"]))
        for key, text in _named_strings(node.get("config") or {}):
            for name, value in self.secret_values.items():
                if value in text:
                    self.add(
                        "error",
                        "secret_value_in_text",
                        node,
                        f"the field '{key}' contains the value of the credential '{name}': use a reference (${{secret:{name}}}) instead",
                    )
            for kind in shapes(text):
                self.add(
                    "error",
                    "secret_in_plaintext",
                    node,
                    f"the field '{key}' looks like {kind} written in plain text: use a stored credential "
                    "(${secret:NAME} or the credential field of the node) instead",
                )
            if assignments:
                for kind in assigned(text):
                    self.add(
                        "warning",
                        "secret_assigned_in_plaintext",
                        node,
                        f"the field '{key}' looks like {kind} written in plain text: keep it in the credential store and refer to it with ${{secret:NAME}}",
                    )

    def check_unused_files(self, node: Mapping[str, Any]) -> None:
        """A Code node whose script names ``files`` while no setting of another node refers to one of its files (ADR-119): they would be gone when
        the execution ends. A warning the owner may publish over; it is a static look at the settings only, the script is not run."""
        if not _produces_files(str(node["kind"])) or self.file_users.get(str(node["id"])):
            return
        if any(_NAMES_FILES.search(text) for text in _strings(node.get("config") or {})):
            self.add(
                "warning",
                "files_unused",
                node,
                f"'{_label(node)}' returns files that no other node of this {self.graph['kind']} reads: they are gone when the execution ends. "
                f"Refer to one as ${{node:{_label(node)}.file:PATH}} in a later node, or leave the files out",
            )

    def check_agent_tool(self, node: Mapping[str, Any]) -> None:
        """An HTTP Request Tool that still has settings of its first kind is refused at run time (ADR-117): the check says so before, with the same text."""
        if str(node["kind"]) == NodeKind.HTTP_TOOL and (
            problem := http_tool_problem(node.get("config") or {})
        ):
            self.add("error", "http_tool_former_settings", node, problem)

    def check_edit_fields(self, node: Mapping[str, Any]) -> None:
        """An Edit Fields node in the JSON or the Markdown mode whose text the run would refuse (no name, a key that is not a variable name, not
        valid JSON): an error that says what the run says. A Mapping node is checked as before (its text is checked when it is saved)."""
        if node["kind"] == NodeKind.SET and (problem := problem_of(node.get("config") or {})):
            self.add("error", "edit_fields_invalid", node, problem)

    def check_conditions(self, node: Mapping[str, Any]) -> None:
        """The conditions of an If node (card #450): a node of the old format and a tree that is not valid are errors (the second names the path of
        the problem, the limits of the module among them), a secret in a text is an error (a branch could reveal it), an empty left value is a
        WARNING (the condition then compares nothing; it may be a reference that is filled later, so the owner decides). The references in the
        texts are checked with the rest of the node's texts (``check_node``). A deep nesting is no finding: only the interface asks."""
        if node["kind"] != NodeKind.IF:
            return
        config = node.get("config") or {}
        if has_old_format(config):
            self.add("error", "if_old_format", node, OLD_FORMAT)
            return
        try:
            tree = conditions.parse_tree(config.get("conditions"))
        except conditions.ConditionTreeError as problem:
            self.add(
                "error", "condition_tree_invalid", node, f"the conditions are not valid: {problem}"
            )
            return
        for path, text in conditions.texts_of(config.get("conditions")):
            if "${secret" in text:
                self.add(
                    "error",
                    "condition_secret",
                    node,
                    f"{path}: ${{secret:NAME}} cannot be used in a condition: a branch could reveal the secret",
                )
        self._empty_values(node, tree)

    def check_switch(self, node: Mapping[str, Any]) -> None:
        """The rules of a Switch (ADR-167): a node of the old format, no rule, a rule whose tree is not valid, a fallback that names a rule that is not
        there are errors (the one about a tree names the rule and the place in it); a secret in a text is an error as for the If node, an empty left
        value a WARNING. The references in the texts are checked with the rest of the node's texts (``check_node``)."""
        if node["kind"] != NodeKind.SWITCH:
            return
        config = node.get("config") or {}
        if switch_rules.has_old_format(config):
            self.add("error", "switch_old_format", node, switch_rules.OLD_FORMAT)
            return
        raw = config.get("rules")
        if not isinstance(raw, list) or not raw:
            self.add("error", "switch_rules_invalid", node, switch_rules.NO_RULES)
            return
        try:
            rules = switch_rules.read_rules(raw)
        except switch_rules.RulesError as problem:
            self.add("error", "switch_rules_invalid", node, f"the rules are not valid: {problem}")
            return
        for rule, item in zip(rules, raw, strict=True):
            where = f"rule {rule.position}: "
            for path, text in conditions.texts_of(item["conditions"]):
                if "${secret" in text:
                    self.add(
                        "error",
                        "condition_secret",
                        node,
                        f"{where}{path}: ${{secret:NAME}} cannot be used in a condition: a branch could reveal the secret",
                    )
            self._empty_values(node, rule.conditions, where=where)
        if problem_text := switch_rules.fallback_error(config):
            self.add("error", "switch_fallback_invalid", node, problem_text)

    def _empty_values(
        self, node: Mapping[str, Any], tree: conditions.Group, path: str = "", where: str = ""
    ) -> None:
        for index, item in enumerate(tree.items):
            here = f"{path}.items[{index}]" if path else f"items[{index}]"
            if isinstance(item, conditions.Group):
                self._empty_values(node, item, here, where)
            elif not item.left.strip():
                self.add(
                    "warning",
                    "condition_value_empty",
                    node,
                    f"{where}{here}: the value to compare is empty, so the condition compares nothing: write the value or a reference",
                )

    # ── what a node's settings refer to ──────────────────────────────

    def check_kind(self, node: Mapping[str, Any]) -> None:
        """A node whose kind is not registered here (the distribution that added it was removed later) is kept but cannot run."""
        try:
            kind_of(str(node["kind"]))
        except ValueError:
            self.add(
                "error",
                "unknown_kind",
                node,
                f"the node kind '{node['kind']}' is not registered in this installation (the distribution that adds it is missing); "
                "the node is kept but cannot run",
            )

    def check_node(self, node: Mapping[str, Any]) -> None:
        before = _ancestors(str(node["id"]), self.edges)
        for key, text in _named_strings(node.get("config") or {}):
            self.check_text(node, key, text, before)
        if (
            node["kind"] == NodeKind.JOIN_LIST
        ):  # the list of a Join List is read as a list (card #237)
            joined = str((node.get("config") or {}).get("list") or "").strip()
            for shown, ref, _ in references_in(joined):
                if ref is not None and shown == joined:
                    self._at = ("list", shown, self.source_of(ref))
                    self.check_list_reference(node, shown, ref, whole=True)
            self._at = None

    def check_text(self, node: Mapping[str, Any], key: str, text: str, before: set[str]) -> None:
        """The references in one text of the setting ``key``, read as a setting of ``node`` (``before``: the nodes in front of it)."""
        for found in _SECRET.finditer(text):
            if found[1] not in self.secrets:
                self._at = (key, found[0], None)
                self.add("error", "secret_missing", node, f"the secret '{found[1]}' does not exist")
        for cut in _UNTERMINATED.findall(text):
            self._at = (key, cut, None)
            self.add(
                "error",
                "reference_unterminated",
                node,
                f"{cut}: the reference is not closed: a '${{' needs a '}}' at the end of the reference",
            )
        for shown, ref, problem in references_in(text):
            self._at = (key, shown, self.source_of(ref))
            if ref is None:
                if (said := explain(shown, self.labels)) is not None:
                    self.add("error", "reference_unknown_node", node, said)
                else:
                    self.add("error", "reference_malformed", node, f"{shown}: {problem}")
            else:
                self.check_reference(node, shown, ref, before)
                self.check_list_reference(node, shown, ref, whole=False)
                self.check_branch_order(node, shown, ref)
        self._at = None

    # ── an If or a Switch in a pipeline (ADR-168) ────────────────────

    def check_branches(self) -> None:
        """The wiring of the If and Switch nodes of a pipeline: a port the run may leave by that has no connection ends the run as failed (a warning,
        naming the port), and a node that no line leads to never runs (a warning: from the first action of its stage for a node inside a stage,
        from the trigger for one between the stages)."""
        if self.graph["kind"] != "pipeline":
            return
        branches = [
            n
            for n in self.nodes
            if (n.get("stage_id") and n["kind"] != NodeKind.ACTION) or is_branch(n)  # type: ignore[arg-type]
        ]
        if not branches:
            return
        connected = {(str(e["source_id"]), str(e["source_port"])) for e in self.edges}
        reached = self._reached_in_stages()
        for node in branches:
            if str(node["id"]) not in reached:
                self.add(
                    "warning",
                    "branch_unreachable",
                    node,
                    f"'{_label(node)}' is not reached: no line from the "
                    + ("first action of its stage" if node.get("stage_id") else "trigger")
                    + " leads to it",
                )
            for port in node_type(node["kind"]).leaving_outputs(node.get("config")):
                if (str(node["id"]), port) not in connected and not open_end(port):
                    self.add(
                        "warning",
                        "branch_port_unconnected",
                        node,
                        f"the port '{port_text(dict(node), port)}' of '{_label(node)}' has no connection: a run that leaves there ends as failed",
                    )

    def check_line(self) -> list[str]:
        """The line between the stages of a pipeline (ADR-168): a stage or a pipeline node that no line from the trigger leads to is not part of the
        pipeline (a warning), a node that two connections lead to is a merge (a warning; the Complete is exempt: every branch may end there), and a
        way back to a node the line is in, with a branch node on the way round, is a loop: valid, so no finding, only a note of the check. Returns
        the notes."""
        if self.graph["kind"] != "pipeline":
            return []
        line = Line(self.nodes, self.edges)  # type: ignore[arg-type]
        reached = {n["id"] for n in line.reach([line.first()])}
        for node in self.nodes:
            if node["kind"] in (NodeKind.STAGE, NodeKind.PIPELINE) and node["id"] not in reached:
                self.add(
                    "warning",
                    "stage_unreachable",
                    node,
                    f"'{_label(node)}' is not part of the pipeline: no line from the trigger leads to it",
                )
        loops, joins = line.shape()
        for target_id, sources in joins.items():
            joined = self.by_id[target_id]
            names = ", ".join(f"'{_label(n)}'" for n in sources)
            self.add(
                "warning",
                "branch_merge",
                joined,
                f"'{_label(joined)}' is led to from {names}: whichever branch the run took, the "
                f"{'stage' if joined['kind'] == NodeKind.STAGE else 'node'} runs once and nothing waits for the other; "
                "a reference to an action of the branch that was not taken does not work there",
            )
        return [
            f"The line leads from '{_label(source)}' back to '{_label(back)}': a loop. It is valid; "
            "the step limit (Settings > Personal > Execution) ends one that does not end"
            for source, back in loops
        ]

    def _reached_in_stages(self) -> set[str]:
        """The nodes the line from the first action of each stage of the pipeline leads to (along every connection, the error outputs too)."""
        outgoing: dict[str, list[str]] = defaultdict(list)
        for edge in self.edges:
            outgoing[str(edge["source_id"])].append(str(edge["target_id"]))
        seen: set[str] = set()
        queue: deque[str] = deque(
            str(entry["first_action_id"])
            for entry in pipeline_chain(self.nodes, self.edges)  # type: ignore[arg-type]
            if entry["kind"] == NodeKind.STAGE and entry["first_action_id"]
        )
        while queue:
            current = queue.popleft()
            if current in seen:
                continue
            seen.add(current)
            queue.extend(outgoing.get(current, []))
        return seen

    # ── loops (card #238) ────────────────────────────────────────────

    def check_loops(self) -> None:
        """The wiring of the loops of the graph: each has a branch, the branch comes back, no loop of a kind inside another of its kind, and
        no question in a branch (the answer would start a new run, which has no loop)."""
        for node in self.nodes:
            kind = str(node["kind"])
            if kind not in LOOP_KINDS:
                continue
            port = LOOP_KINDS[kind][0]
            name = _label(node)
            if not any(
                e["source_id"] == node["id"] and e["source_port"] == port for e in self.edges
            ):
                self.add(
                    "error",
                    "loop_no_branch",
                    node,
                    f"'{name}' has nothing connected to its output '{port}': there is no branch to run "
                    + ("for each round" if kind == NodeKind.REPEAT else "for each item"),
                )
            if not any(
                e["target_id"] == node["id"] and e["target_port"] == Ports.NEXT for e in self.edges
            ):
                self.add(
                    "warning",
                    "loop_no_next",
                    node,
                    f"nothing leads back to the input 'next' of '{name}', so the branch runs only for the first "
                    + ("round" if kind == NodeKind.REPEAT else "item"),
                )
            if kind == NodeKind.REPEAT and not any(
                e["source_id"] == node["id"] and e["source_port"] == Ports.LIMIT for e in self.edges
            ):
                self.add(
                    "warning",
                    "loop_no_limit",
                    node,
                    f"nothing is connected to the output '{Ports.LIMIT}' of '{name}': when its limit of rounds is reached (or a round brings "
                    "no progress) the node fails, so connect it to say what happens then",
                )
            for other_id, body in self.bodies.items():
                inner = self.by_id.get(other_id)
                if (
                    inner is not None
                    and other_id != str(node["id"])
                    and str(node["id"]) in body
                    and (str(inner["kind"]) == kind or other_id in self.bodies[str(node["id"])])
                ):
                    # a loop inside another of its own kind, or two loops that have each other in their branch (a For Each in a Repeat and a
                    # Repeat in a For Each is fine: only one of them is in the branch of the other)
                    self.add(
                        "error",
                        "loop_nested",
                        node,
                        f"'{name}' is in the branch of '{_label(inner)}': "
                        + (
                            f"a {NODE_TYPES[kind_of(kind)].label} cannot be inside another one"
                            if str(inner["kind"]) == kind
                            else "the two loops cannot have each other in their branch"
                        ),
                    )
        for loop_id, body in self.bodies.items():
            loop = self.by_id[loop_id]
            for member in body:
                asking = self.by_id.get(member)
                if (
                    asking is not None
                    and asking["kind"] == NodeKind.ARTIFACT
                    and artifact_operations.asks_question(asking.get("config"))
                ):
                    self.add(
                        "error",
                        "loop_question",
                        asking,
                        f"'{_label(asking)}' asks a question in the branch of '{_label(loop)}': a question cannot be asked inside a loop "
                        "(the answer starts a new run, which does not have the loop)",
                    )
                if asking is not None and asking["kind"] == NodeKind.WAIT_CHILDREN:
                    self.add(
                        "error",
                        "loop_wait",
                        asking,
                        f"'{_label(asking)}' waits for children in the branch of '{_label(loop)}': a wait cannot be inside a loop "
                        "(the wake starts a new run, which does not have the loop)",
                    )

    def check_loop_reference(self, node: Mapping[str, Any], shown: str, ref: Reference) -> None:
        """``${loop.NAME}`` works in the branch of the loop node that makes NAME, and in that loop node itself (its ``collect`` reads it)."""
        kind = NAME_OF_KIND[ref.name]
        for loop_id, body in self.bodies.items():
            loop = self.by_id.get(loop_id)
            if (
                loop is not None
                and str(loop["kind"]) == kind
                and (str(node["id"]) in body or str(node["id"]) == loop_id)
            ):
                return
        what = NODE_TYPES[kind_of(kind)].label
        self.add(
            "error",
            "loop_outside",
            node,
            f"{shown} works only in the branch of a {what} node (what its output '{LOOP_KINDS[kind][0]}' leads to)",
        )

    def check_branch_order(self, node: Mapping[str, Any], shown: str, ref: Reference) -> None:
        """A node of a branch that reads the result of a node that comes later in the same branch gets it from the second item on only: the
        check says so (a warning). Without the connections that lead back, the later node is not in front of this one."""
        if ref.kind != "node":
            return
        target = self.by_id.get(ref.node_id) if ref.node_id else None
        if target is None and not ref.node_id:
            found = self.by_key.get(ref.name, [])
            target = found[0] if len(found) == 1 else None
        if target is None or str(target["id"]) == str(node["id"]):
            return
        for body in self.bodies.values():
            if (
                str(node["id"]) in body
                and str(target["id"]) in body
                and str(target["id"]) not in _ancestors(str(node["id"]), self._forward)
            ):
                self.add(
                    "warning",
                    "loop_later_in_branch",
                    node,
                    f"{shown}: '{_label(target)}' comes later in the branch, so it has not run yet for the first item and works from the second item on",
                )
                return

    def check_list_source(self, node: Mapping[str, Any]) -> None:
        """Split List and Join List: the text to split and the list to join must be set (card #237). The error is the check's own so that the
        user reads it before the run says it."""
        key = _LIST_SOURCES.get(str(node["kind"]))
        if key is None:
            return
        if not str((node.get("config") or {}).get(key) or "").strip():
            what = (
                "the text to split"
                if key == "source"
                else "the list to go through"
                if node["kind"] == NodeKind.FOR_EACH
                else "the list to join"
            )
            self.add(
                "error", "list_source_empty", node, f"{what} is not set: fill the field '{key}'"
            )

    def check_artifact(self, node: Mapping[str, Any]) -> None:
        """An Artifact node of the second shape (ADR-154) whose settings the run would refuse: an operator the node does not offer for the resource,
        no field named, no number for another card. An error that says what the run says. A node of the first shape is checked as before (the loop
        rule only)."""
        if node["kind"] != NodeKind.ARTIFACT:
            return
        config = node.get("config") or {}
        if artifact_operations.is_new_shape(config) and (
            problem := artifact_operations.problem(config)
        ):
            self.add("error", "artifact_invalid", node, problem)

    def check_workbench(self, node: Mapping[str, Any]) -> None:
        """A Workbench node (card #241): the operation needs its file name, Add needs content too, and a file name written out in full (no
        reference in it) must be a path the Workbench accepts. Errors, so the user reads them before the run says them."""
        if node["kind"] != NodeKind.WORKBENCH:
            return
        config = node.get("config") or {}
        operation = str(config.get("operation") or "List")
        if operation == "List":
            return
        name = str(config.get("file_name") or "").strip()
        if not name:
            self.add(
                "error",
                "workbench_name_empty",
                node,
                "the file name is not set: fill the field 'file_name'",
            )
        elif "${" not in name:
            try:
                file_paths.check_path(name)
            except file_paths.FilePathError as error:
                self.add(
                    "error",
                    "workbench_name_invalid",
                    node,
                    f"the file name is not allowed: {error}",
                )
        alias = str(config.get("hand_over_as") or "").strip()
        if operation == "Read" and alias:
            try:
                if "${" in alias:
                    raise file_paths.FilePathError("write it out, without a ${...} reference")
                file_paths.check_path(alias)
            except file_paths.FilePathError as error:
                self.add(
                    "error",
                    "workbench_alias_invalid",
                    node,
                    f"'Hand over as' is not allowed: {error}",
                )
        if operation == "Add" and not str(config.get("source") or "").strip():
            self.add(
                "error",
                "workbench_source_empty",
                node,
                "the content is not set: fill the field 'source'",
            )

    def check_list_reference(
        self, node: Mapping[str, Any], shown: str, ref: Reference, whole: bool
    ) -> None:
        """A reference that is read as a list points at a field the node leaves as something else: an error (``not_a_list``). It is read as a
        list when it is ``data.NAME.length`` or, with ``whole`` (the list of a Join List, which is only that reference), ``data.NAME``. Only what
        the check can tell is judged: an agent with an answer format, a kind that declares ``result_lists``; anything else is let through."""
        if ref.field != "data" or not ref.path:
            return
        if not (len(ref.path) == 2 and ref.path[1] == "length") and not (
            whole and len(ref.path) == 1
        ):
            return
        target = self.by_id.get(ref.node_id) if ref.node_id else None
        if target is None and not ref.node_id:
            found = self.by_key.get(ref.name, [])
            target = found[0] if len(found) == 1 else None
        lists = _list_fields(target) if target is not None else None
        if target is None or lists is None or ref.path[0] in lists:
            return
        self.add(
            "error",
            "not_a_list",
            node,
            f"{shown}: '{ref.path[0]}' of '{_label(target)}' is not a list"
            + (f" (its lists: {', '.join(sorted(lists))})" if lists else ""),
        )

    def _own_inputs(self, node: Mapping[str, Any]) -> set[str]:
        """The inputs the agent of an agent node declares, for the texts of the node itself. Not for the mapping of its inputs
        (``inputs``): there ``${input.NAME}`` is a value of this graph's Trigger that is given to the agent."""
        if node["kind"] != NodeKind.AGENT or (self._at or ("",))[0] == "inputs":
            return set()
        return self.agent_inputs.get(str((node.get("config") or {}).get("agent_id") or ""), set())

    def check_reference(
        self, node: Mapping[str, Any], shown: str, ref: Reference, before: set[str]
    ) -> None:
        if ref.kind == "card":
            if ref.name not in BUILT_IN_CARD and ref.name not in self.card_fields:
                self.add(
                    "error",
                    "card_field_missing",
                    node,
                    f"{shown}: the artifact has no field '{ref.name}'",
                )
        elif ref.kind == "input":
            if ref.name not in self.inputs and ref.name not in self._own_inputs(node):
                listed = ", ".join(sorted(self.inputs)) or "none"
                self.add(
                    "error",
                    "input_missing",
                    node,
                    f"{shown}: this {self.graph['kind']} declares no input '{ref.name}' (its inputs: {listed}); declare it on the Trigger",
                )
        elif ref.kind == "loop":
            self.check_loop_reference(node, shown, ref)
        elif ref.kind == "now":
            return  # ${now} is the time of the evaluation: it works in every node (card #448)
        elif ref.kind == "var":
            if (
                self.variables is not None
                and ref.name not in self.variables
                and not (self.for_guard and _is_guard_variable(ref.name))
            ):
                self.add(
                    "warning",
                    "variable_unknown",
                    node,
                    f"{shown}: no Edit Fields node of this action sets '{ref.name}'; it must be set before this node runs",
                )
        elif ref.node_id:
            self.check_node_by_id(node, shown, ref, before)
        else:
            self.check_node_by_name(node, shown, ref)

    def check_node_by_id(
        self, node: Mapping[str, Any], shown: str, ref: Reference, before: set[str]
    ) -> None:
        target = self.by_id.get(ref.node_id)
        if target is None:
            self.add(
                "error",
                "node_missing",
                node,
                f"{shown}: it refers to a node that does not exist any more (deleted, or in another {self.graph['kind']})",
            )
            return
        name = _label(target)
        if ref.node_id not in before and ref.node_id != str(node["id"]):
            self.add(
                "warning",
                "node_not_before",
                node,
                f"{shown}: '{name}' is not in front of this node on every path, so it may not have run yet",
            )
        if ref.field == "file":
            if target["kind"] == NodeKind.WORKBENCH:
                self.check_workbench_file(node, shown, ref, target)
            elif named := _result_files(str(target["kind"])):
                if ref.file not in named:
                    self.add(
                        "error",
                        "node_no_files",
                        node,
                        f"{shown}: '{name}' returns only the file {', '.join(named)} (output.md only for an answer longer than the run context keeps; the prompt files only when a node reads them; an Edit Fields node keeps a value that is too long for its variables in a file you do not read: use ${{var.NAME}}; text.md and json.json are only for the Markdown text and for content whose markers do not fit either), so there is no file '{ref.file}'",
                    )
            elif not _produces_files(str(target["kind"])):
                self.add(
                    "error",
                    "node_no_files",
                    node,
                    f"{shown}: '{name}' cannot return files (only a Code node does), so there is no file to read",
                )
            return
        if target["kind"] in PLACEMENT_KINDS:
            self.check_placement_output(node, shown, ref, target)
        elif target["kind"] in NO_RESULT_KINDS:
            self.add("error", "node_no_result", node, f"{shown}: '{name}' leaves no result to read")

    def check_workbench_file(
        self, node: Mapping[str, Any], shown: str, ref: Reference, target: Mapping[str, Any]
    ) -> None:
        """A reference to a file of a Workbench node (card #249): only a Read hands files over, the file under its own name (when that is written
        out in full) and under the fixed name of *Hand over as*. A name nobody hands over is an error; when the Read's own name changes from run to
        run (a reference in it) only the fixed name is certain, and any other name is a warning."""
        name = _label(target)
        config = target.get("config") or {}
        if str(config.get("operation") or "List") != "Read":
            self.add(
                "error",
                "node_no_files",
                node,
                f"{shown}: '{name}' hands over a file only with the operation Read, so there is no file to read",
            )
            return
        alias = str(config.get("hand_over_as") or "").strip()
        own = str(config.get("file_name") or "").strip()
        if ref.file == alias or (own and "${" not in own and ref.file == own):
            return
        if "${" in own:
            fixed = f"'{alias}' (Hand over as)" if alias else "none (set 'Hand over as')"
            self.add(
                "warning",
                "file_name_varies",
                node,
                f"{shown}: the file name of '{name}' changes with the run, so only a fixed name is certain; the fixed names it hands over: {fixed}",
            )
            return
        handed = ", ".join(f"'{n}'" for n in dict.fromkeys(n for n in (own, alias) if n)) or "none"
        self.add(
            "error",
            "file_not_handed",
            node,
            f"{shown}: '{name}' does not hand over a file '{ref.file}' (it hands over: {handed})",
        )

    def check_placement_output(
        self, node: Mapping[str, Any], shown: str, ref: Reference, target: Mapping[str, Any]
    ) -> None:
        name = _label(target)
        definition = self.definitions.get(str(target.get("definition_id") or ""))
        ends = NodeKind.COMPLETE if target["kind"] == "pipeline" else NodeKind.OUTPUT
        outputs = _declared(definition, ends, "outputs")
        inputs = _declared(definition, NodeKind.TRIGGER, "inputs")
        if not outputs and not inputs:
            self.add(
                "error",
                "placement_no_contract",
                node,
                f"{shown}: '{name}' declares no inputs or outputs, so it leaves no result of its own; declare outputs on its Output node",
            )
        elif ref.field == "data" and ref.path and outputs:
            declared = {o["name"] for o in outputs}
            if ref.path[0] not in declared:
                self.add(
                    "error",
                    "output_missing",
                    node,
                    f"{shown}: '{name}' has no output '{ref.path[0]}' (its outputs: {', '.join(sorted(declared))})",
                )
        elif ref.field == "data" and ref.path and not outputs:
            self.add(
                "error",
                "output_missing",
                node,
                f"{shown}: '{name}' declares no outputs, so it has no data '{ref.path[0]}'",
            )

    def check_node_by_name(self, node: Mapping[str, Any], shown: str, ref: Reference) -> None:
        found = self.by_key.get(ref.name, [])
        if len(found) > 1:
            self.add(
                "error",
                "name_ambiguous",
                node,
                f"{shown}: {len(found)} nodes are called '{ref.name}'; refer to the one you mean by its id (pick it in the list)",
            )
        elif not found:
            if ref.name in self.elsewhere_names:
                self.add(
                    "warning",
                    "node_elsewhere",
                    node,
                    f"{shown}: '{ref.name}' belongs to another action; it works only when that action ran before in the same run",
                )
            else:
                self.add("error", "node_missing", node, f"{shown}: no node is named '{ref.name}'")

    # ── the inputs a node maps ────────────────────────────────────────

    def check_mapping(self, node: Mapping[str, Any]) -> None:
        if node["kind"] not in PLACEMENT_KINDS or not node.get("definition_id"):
            return
        definition = self.definitions.get(str(node["definition_id"]))
        declared = _declared(definition, NodeKind.TRIGGER, "inputs")
        mapped = (node.get("config") or {}).get("input_values") or {}
        name = _label(node)
        for spec in declared:
            given = str(mapped.get(spec["name"]) or "").strip()
            has_default = bool(str(spec.get("default") or "").strip())
            if spec["required"] and not given and not has_default:
                self.add(
                    "error",
                    "input_not_given",
                    node,
                    f"'{name}' needs the input '{spec['name']}' (required) and it has no value here; give it one on this node",
                )
        known = {s["name"] for s in declared}
        for given_name in mapped:
            if given_name not in known:
                self.add(
                    "warning",
                    "input_unknown",
                    node,
                    f"'{name}' gives a value to '{given_name}', which the {node['kind']} does not declare",
                )

    # ── the inputs a place where a guard is attached maps (ADR-177 §5.4) ──

    def check_guard_inputs(
        self, places: Sequence[Mapping[str, Any]], references_only: bool = False
    ) -> None:
        """What each place where a guard is attached gives the inputs of the action the guard runs (``places``: ``guards/service.places_held``).
        Warnings: a required input without a value and without a default (``guard_input_not_given``: when the guard fires its action fails and
        the guard's fallback is done), a value for an input the action does not declare (``guard_input_unknown``), values while the guard runs no
        action that takes inputs (``guard_inputs_unused``); both are ignored when it fires. The references in the mapped texts are checked with
        the rules of a node setting, at their usual levels, as a setting of the watched node for a ``node`` scope and of the graph for the
        others (no order is judged there: such a guard fires while any part of the graph runs); each finding names the guard and the input and
        carries its reference with the setting ``guard:<attachment id>``. With ``references_only`` only those (ADR-164)."""
        for place in places:
            guard = str(place["guard"])
            node = self._watched(place)
            filled = {
                str(name): str(text)
                for name, text in (place.get("input_values") or {}).items()
                if str(text or "").strip()
            }
            inputs = [dict(spec) for spec in place.get("inputs") or []]
            if not inputs:
                if filled and not references_only:
                    self.add(
                        "warning",
                        "guard_inputs_unused",
                        node,
                        f"the guard '{guard}' gives values to {', '.join(repr(n) for n in sorted(filled))}, but it runs no action "
                        "that takes inputs: the values are not used",
                    )
                continue
            action = str(place.get("action") or "")
            declared = [str(spec["name"]) for spec in inputs]
            if not references_only:
                for spec in inputs:
                    if _needs_value(spec) and spec["name"] not in filled:
                        self.add(
                            "warning",
                            "guard_input_not_given",
                            node,
                            f"the guard '{guard}' runs '{action}', which needs the input '{spec['name']}' (required), and it has no "
                            "value here: when the guard fires, its action fails and the guard's fallback is done",
                        )
                for name in sorted(set(filled) - set(declared)):
                    self.add(
                        "warning",
                        "guard_input_unknown",
                        node,
                        f"the guard '{guard}' gives a value to '{name}', which its action '{action}' does not declare "
                        f"(its inputs: {', '.join(declared)}): the value is not used",
                    )
            before = (
                _ancestors(str(node["id"]), self.edges)
                if place.get("scope_type") == "node" and node.get("id") is not None
                else set(self.by_id)
            )
            for name in declared:
                if name in filled:
                    self._prefix = f"guard '{guard}', input '{name}': "
                    self.check_text(node, f"guard:{place['id']}", filled[name], before)
            self._prefix = ""

    def _watched(self, place: Mapping[str, Any]) -> Mapping[str, Any]:
        """The node a finding about a place is told at: the node, stage or action card it watches, else (the whole graph, or a node the draft
        no longer has) the graph itself, without a node."""
        if place.get("scope_type") not in ("pipeline", "definition"):
            found = self.by_id.get(str(place.get("scope_id")))
            if found is not None:
                return found
        return {"id": None, "name": self.graph.get("name") or "", "kind": self.graph["kind"]}


#: The most time the check before publishing gives the syntax checks of all the code of a graph together (each job has a short limit of its own).
SYNTAX_BUDGET_SECONDS = 30


def _code_of(node: Mapping[str, Any]) -> list[tuple[str, str]]:
    """The code texts of a node that has a syntax to check, as ``(language, text)``: the language of the setting (fixed, or the one the node
    chose in its language setting, else that setting's default). A language without a checker is left out; an empty text has nothing to check."""
    try:
        kind = NODE_TYPES[kind_of(str(node["kind"]))]
    except (KeyError, ValueError):
        return []
    config = node.get("config") or {}
    found = []
    for setting in kind.settings:
        if setting.syntax is None:
            continue
        language = setting.syntax.get("language")
        if language is None:
            chosen = next((s for s in kind.settings if s.key == setting.syntax["by"]), None)
            language = config.get(setting.syntax["by"], chosen.default if chosen else None)
        text = config.get(setting.key)
        if (
            isinstance(language, str)
            and language in CHECKERS
            and isinstance(text, str)
            and text.strip()
        ):
            found.append((language, text))
    return found


def _where(result: SyntaxResult) -> str:
    if result.line is None:
        return ""
    return f" in line {result.line}" + (f", column {result.column}" if result.column else "")


async def _syntax_findings(
    checker: _Checker, nodes: list[Mapping[str, Any]], jobs: SyntaxJobs, notes: list[str]
) -> None:
    """A syntax error in the code of a node is an error (it cannot work). A text is checked once however many nodes hold it, all within
    :data:`SYNTAX_BUDGET_SECONDS`. What could not be checked is a note of the answer, never a finding: no finding may need an acknowledgement
    because a runner was away."""
    results: dict[tuple[str, str], SyntaxResult | None] = {}
    try:
        async with asyncio.timeout(SYNTAX_BUDGET_SECONDS):
            for node in nodes:
                for language, text in _code_of(node):
                    if (language, text) in results:
                        continue
                    try:
                        results[(language, text)] = await check_syntax(
                            language, text, jobs.runtime, jobs.operator
                        )
                    except SyntaxRefusedError:  # a text above the limit of its setting is the setting's own error, not this check's
                        results[(language, text)] = None
    except TimeoutError:
        notes.append("Not all code was checked: the check took too long")
    for node in nodes:
        for language, text in _code_of(node):
            result = results.get((language, text))
            if result is None:
                continue
            if result.status == "error":
                checker.add(
                    "error",
                    "code_syntax",
                    node,
                    f"the code has a syntax error{_where(result)}: {result.message}",
                )
            elif result.status == "not_checked":
                note = f"{_label(node)}: the code was not checked: {result.message}"
                if note not in notes:
                    notes.append(note)


async def _observe_findings(
    session: AsyncSession, graph_id: str, content: dict[str, Any]
) -> list[Finding]:
    """A change of the observe mode goes live with the publication (ADR-088): said as a warning the owner confirms."""
    graph = await session.get(Graph, graph_id)
    if graph is None or graph.kind != "pipeline":
        return []
    draft = of_content(content)
    now = await published_setting(session, graph)
    if draft == now:
        return []
    if draft is not None and now is None:
        text = (
            f"Observe mode will be switched on with this publication ({describe(draft)}): from then on every run of this pipeline, "
            "from any start, is a dry run that changes nothing"
        )
        code = "observe_on"
    elif draft is None:
        text = "Observe mode will be switched off with this publication: the pipeline runs for real again"
        code = "observe_off"
    else:
        text = f"Observe mode will change with this publication (from {describe(now)} to {describe(draft)}) and its observation starts again"
        code = "observe_changed"
    return [Finding("warning", code, None, content["name"], text)]


async def _agent_inputs(
    session: AsyncSession, nodes: Sequence[Mapping[str, Any]]
) -> dict[str, set[str]]:
    """The names of the inputs the published version of each agent an agent node uses declares (an agent that cannot be read has none)."""
    ids = {
        str((n.get("config") or {}).get("agent_id") or "")
        for n in nodes
        if n["kind"] == NodeKind.AGENT
    } - {""}
    found: dict[str, set[str]] = {}
    for agent_id in sorted(ids):
        agent = await session.get(Agent, agent_id)
        if agent is None or agent.published_number is None:
            continue
        stored = await session.scalar(
            select(AgentVersion.config).where(
                AgentVersion.agent_id == agent.id, AgentVersion.number == agent.published_number
            )
        )
        found[agent_id] = {i.name for i in AgentConfig.loads(stored).inputs}
    return found


async def check(
    session: AsyncSession,
    graph_id: str,
    secret_values: Mapping[str, str] | None = None,
    syntax: SyntaxJobs | None = None,
    notes: list[str] | None = None,
    references_only: bool = False,
) -> list[Finding]:
    """The findings for the draft of the graph ``graph_id`` (an action or a pipeline), errors first. Reads only.

    ``secret_values`` are the values of the stored credentials (``SecretStore.plain_values``), used only to find one typed into a node
    (ADR-101); they are compared and never returned or logged. Without them the check still recognises the usual token shapes.

    ``syntax`` (where code is checked, ``graph/syntax_checks.py``) adds a check of the code of the nodes that have a syntax; without it nothing is
    read as code, which is what a start of a run and the assistant do. ``notes`` collects what could not be checked.

    ``references_only`` looks at the references in the settings and nothing else (no code, no secret in a text, no wiring, no contract of another
    graph): the findings that have a ``reference`` (ADR-164), for a client that judges the mapping of a graph and asks often."""
    content = await graph_of(session, graph_id, mocks=True)
    definition_ids = {
        str(n["definition_id"])
        for n in content["nodes"]
        if n.get("definition_id") and n["kind"] in (NodeKind.ACTION, NodeKind.PIPELINE)
    }
    # what a placement is checked against is the contract of the version that RUNS (published, else the draft: graph/contract.py), not the
    # draft of the action that may be half edited
    definitions = {i: await graph_for_run(session, i) for i in sorted(definition_ids)}
    fields = {spec.name for spec in await field_specs(session)}
    secrets = set(await session.scalars(select(Secret.name)))
    others = (await session.execute(select(Graph.id, Graph.kind).where(Graph.id != graph_id))).all()
    elsewhere: set[str] = set()
    for other_id, other_kind in others:
        if other_kind != "action":
            continue
        other = await graph_of(session, other_id)
        elsewhere |= {
            node_key(str(n["name"])) for n in other["nodes"] if n["kind"] not in NO_RESULT_KINDS
        }
    purpose = await session.scalar(select(Graph.purpose).where(Graph.id == graph_id))
    checker = _Checker(
        content,
        definitions,
        fields,
        secrets,
        elsewhere,
        secret_values,
        purpose,
        await _agent_inputs(session, content["nodes"]),
    )
    # the places where a guard is attached are live (ADR-081): what they map is checked as it will be at the next start (ADR-177 §5.4)
    places = await _guard_places(session, graph_id)
    if references_only:
        for node in content["nodes"]:
            checker.check_node(node)
        checker.check_guard_inputs(places, references_only=True)
        return sorted(checker.findings, key=lambda f: (f.level != "error", f.node_name, f.code))
    for node in content["nodes"]:
        checker.check_kind(node)
        checker.check_node(node)
        checker.check_list_source(node)
        checker.check_workbench(node)
        checker.check_artifact(node)
        checker.check_plaintext(node)
        checker.check_agent_tool(node)
        checker.check_edit_fields(node)
        checker.check_conditions(node)
        checker.check_switch(node)
        checker.check_mapping(node)
        checker.check_unused_files(node)
    checker.check_guard_inputs(places)
    checker.check_loops()
    checker.check_branches()
    loop_notes = checker.check_line()
    if notes is not None:
        notes.extend(loop_notes)
    if syntax is not None:
        await _syntax_findings(
            checker, list(content["nodes"]), syntax, notes if notes is not None else []
        )
    found = sorted(checker.findings, key=lambda f: (f.level != "error", f.node_name, f.code))
    mocks = sum(1 for n in content["nodes"] if (n.get("mock") or {}).get("enabled"))
    if mocks:  # a mock lives in the draft only (ADR-087): the owner should know it stays behind
        found.append(
            Finding(
                "warning",
                "mocks_not_published",
                None,
                content["name"],
                f"{mocks} mock(s) are set in this draft; they are not published and a real run never uses them",
            )
        )
    found.extend(await _observe_findings(session, graph_id, content))
    # publishing this graph changes its contract for the graphs that run it: said as warnings, the owner decides
    for item in await consumer_findings(session, graph_id):
        found.append(Finding("warning", item["code"], None, item["where"], item["message"]))
    return found
