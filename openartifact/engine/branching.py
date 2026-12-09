"""The If and Switch nodes: compare values of the run context and choose the way on.

Everything is plain text. The sides of a comparison are the node's texts with their ``${node...}`` /
``${var...}`` / ``${now}`` references replaced (:meth:`RunView.render`). Secrets are never replaced here. There
is no scripting, no pattern matching and no loop.

**If** (card #450) takes a tree of typed conditions (``engine/conditions.py``) and leaves by ``pass`` or ``not_pass``;
a value that cannot be converted, a reference that cannot be read or a tree that is not valid is an error of the node
(outcome ``fail``, port ``fail``: the setting *If the node fails* decides whether the run stops or the error output is
followed). There is no Else and the old flat rows are not read.

**Switch** (ADR-167) takes a list of rules, each a tree of the same conditions, and leaves by the output of the first rule that
holds; when none does, by its fallback (``else``, nothing, or the output of a rule). An error of a rule is an error of the node, as
for the If. :func:`decide_switch` is the decision alone (no step, no result of a node); :func:`evaluate_switch` turns it into the
result an action's step needs.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from openartifact.engine import conditions, switch_rules
from openartifact.engine.context import ContextError, RunView
from openartifact.engine.results import NodeResult
from openartifact.graph.node_types import Ports, node_type

SHOWN_CHARS = 200


#: The settings of the first If node (card #450 removed them): a node that still has one of them is refused.
OLD_IF_KEYS = frozenset(
    {"combine"} | {f"{name}_{n}" for name in ("left", "operator", "right") for n in range(1, 6)}
)
OLD_FORMAT = "old If format is no longer supported: set the conditions again"
_UNARY = {
    o.name for operators in conditions.operators_by_type().values() for o in operators if o.unary
}


def has_old_format(config: dict[str, Any] | None) -> bool:
    """Whether a node's stored settings are the five rows of the If node before card #450."""
    return any(config.get(key) is not None for key in OLD_IF_KEYS) if config else False


def _rendered(group: conditions.Group, view: RunView, path: str = "") -> conditions.Group:
    """The tree with the references of every ``left`` and ``right`` replaced; :class:`ContextError` names the path of the first that cannot be.

    A right side the operator ignores is not resolved (a reference in it may be one that cannot be read)."""
    items: list[conditions.Group | conditions.Condition] = []
    for index, item in enumerate(group.items):
        here = f"{path}.items[{index}]" if path else f"items[{index}]"
        if isinstance(item, conditions.Group):
            items.append(_rendered(item, view, here))
            continue
        try:
            left = view.render(item.left)
            right = "" if item.operator in _UNARY else view.render(item.right)
        except ContextError as problem:
            raise ContextError(f"{here}: {problem}") from problem
        items.append(replace(item, left=left, right=right))
    return conditions.Group(group.mode, tuple(items))


def _if_error(reason: str, data: dict[str, Any] | None = None) -> NodeResult:
    return NodeResult(
        "fail",
        reason=reason,
        error_kind="invalid_input",
        port=Ports.FAIL,
        data=data if data is not None else {"condition": None, "conditions": []},
    )


def evaluate_if(config: dict[str, Any], view: RunView) -> NodeResult:
    """The result of an If node: port *pass* or *not_pass*; an error of the node (outcome fail, port *fail*) when its conditions cannot be
    decided: a tree that is not valid, a reference that cannot be read or a value that does not fit its type.

    The type of a condition is the conversion of its texts (``engine/conditions.py``); numbers are read with the decimal separator frozen with the
    run (``view.decimal_separator``), strings with the node's ``case_sensitive``. The data holds ``condition`` and the evaluation of each condition.
    """
    if has_old_format(config):
        return _if_error(OLD_FORMAT)
    case_sensitive = config.get("case_sensitive", True) is not False
    raw = config.get("conditions")
    try:
        tree = conditions.parse_tree(raw)
    except conditions.ConditionTreeError as problem:
        return _if_error(f"Conditions: {problem}")
    try:
        tree = _rendered(tree, view)
    except ContextError as problem:
        return _if_error(f"Condition {problem}")
    outcome = conditions.evaluate_tree(
        tree, decimal_separator=view.decimal_separator, case_sensitive=case_sensitive
    )
    if outcome.passed is None:
        return _if_error(f"Condition {outcome.error}", outcome.to_data())
    port = Ports.PASS if outcome.passed else Ports.NOT_PASS
    return NodeResult("pass", output=port, port=port, data=outcome.to_data())


@dataclass
class SwitchDecision:
    """What a Switch decided, without the step that records it.

    ``port``: the output it leaves by, ``None`` when nothing leaves (the fallback *None*). ``matched``: the output of the rule that held, ``None``
    when none did. ``fallback``: what was taken when no rule held (``else``, ``none`` or ``rule``), ``None`` when a rule held. ``cases``: the rules
    that were evaluated, in order, with their conditions. ``error``: why the node could not decide (then ``port`` is ``None`` and ``fallback`` too)."""

    port: str | None = None
    matched: str | None = None
    fallback: str | None = None
    cases: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None

    def data(self) -> dict[str, Any]:
        """The data of the step."""
        return {"matched": self.matched, "fallback": self.fallback, "cases": self.cases}


def _stopped(reason: str, cases: list[dict[str, Any]] | None = None) -> SwitchDecision:
    return SwitchDecision(error=reason, cases=cases if cases is not None else [])


def decide_switch(config: dict[str, Any], view: RunView) -> SwitchDecision:
    """Which output a Switch leaves by: the first rule whose conditions hold, else its fallback.

    The rules are tried in order and the ones after the first that holds are not evaluated, so a reference in them is not read. A rule that cannot
    be decided (a text that does not fit its type, a reference that cannot be read) ends the decision with an error that names the rule and the
    condition; so does a node whose settings cannot be followed (the old format, no rule, a fallback that names a rule that is not there)."""
    if switch_rules.has_old_format(config):
        return _stopped(switch_rules.OLD_FORMAT)
    raw = config.get("rules")
    if not isinstance(raw, list) or not raw:
        return _stopped(switch_rules.NO_RULES)
    try:
        rules = switch_rules.read_rules(raw)
    except switch_rules.RulesError as problem:
        return _stopped(f"Rules: {problem}")
    if unusable := switch_rules.fallback_error(config):
        return _stopped(unusable)
    case_sensitive = config.get("case_sensitive", True) is not False
    cases: list[dict[str, Any]] = []
    for rule in rules:
        row: dict[str, Any] = {
            "case": rule.port,
            "name": rule.name,
            "result": None,
            "conditions": [],
        }
        cases.append(row)
        try:
            tree = _rendered(rule.conditions, view)
        except ContextError as problem:
            return _stopped(f"{rule.label}: Condition {problem}", cases)
        outcome = conditions.evaluate_tree(
            tree, decimal_separator=view.decimal_separator, case_sensitive=case_sensitive
        )
        row["result"] = outcome.passed
        row["conditions"] = outcome.to_data()["conditions"]
        if outcome.passed is None:
            return _stopped(f"{rule.label}: Condition {outcome.error}", cases)
        if outcome.passed:
            return SwitchDecision(port=rule.port, matched=rule.port, cases=cases)
    fallback = str(config.get("fallback") or "none")
    if fallback == "none":
        return SwitchDecision(fallback="none", cases=cases)
    if fallback == "rule":
        wanted = str(config.get("fallback_rule"))
        port = next(rule.port for rule in rules if rule.id == wanted)
        return SwitchDecision(port=port, fallback="rule", cases=cases)
    return SwitchDecision(port=Ports.ELSE, fallback="else", cases=cases)


#: The note of a step whose Switch had no rule that held and the fallback *None*: the action ends there as passed (ADR-167).
NONE_NOTE = "No rule held and the fallback is None: the action ends here"


def evaluate_switch(config: dict[str, Any], view: RunView) -> NodeResult:
    """The result of a Switch node: the step passes through the output of the first rule that holds, or of its fallback; with the fallback *None* it
    passes through ``none`` and ends the action; an error of the node is the outcome ``fail`` through ``fail`` (the setting *If the node fails*
    decides whether the run stops or the error output is followed). The data holds ``matched``, ``fallback`` and the rules that were checked."""
    decision = decide_switch(config, view)
    if decision.error is not None:
        return NodeResult(
            "fail",
            reason=decision.error,
            error_kind="invalid_input",
            port=Ports.FAIL,
            data=decision.data(),
        )
    if decision.port is None:
        return NodeResult(
            "pass",
            output=Ports.NONE,
            reason=NONE_NOTE,
            port=Ports.NONE,
            ends_action=True,
            data=decision.data(),
        )
    return NodeResult("pass", output=decision.port, port=decision.port, data=decision.data())


def port_text(node: dict[str, Any], port: str) -> str:
    """How a message names an output of a branch node, as the editor labels it: *Pass*, *Not pass*, *Else*, *Case 2*; a rule with a name adds it
    (*Case 2 (Gold)*)."""
    text = next(
        (p.label for p in node_type(node["kind"]).outputs if p.name == port and p.label), port
    )
    place = switch_rules.position_of(port)
    rules = switch_rules.stored_rules(node.get("config"))
    if place is not None and isinstance(rules, list) and 0 < place <= len(rules):
        rule = rules[place - 1]
        name = rule.get("name") if isinstance(rule, dict) else None
        if name:
            text = f"{text} ({name})"
    return text
