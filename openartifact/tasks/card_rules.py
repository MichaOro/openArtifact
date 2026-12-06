"""Card rules (ADR-071): what a lane and the board do with cards, by *when* a condition tree holds *then* an action.

The rules are the ones of the retention (ADR-052) and the guards (ADR-060): a list per place, each with a condition tree
(``rules/tree.py``, fields of ``rules/catalog.py`` ``lane`` and ``board``) and an action. The actions are a small registry
(``ACTIONS``):

- ``set_done`` (lane): the card is drawn as finished (struck through and dimmed);
- ``archive`` (lane, board): the card is hidden from the board's list (``tasks.archived_at``), by the sweeper;
- ``delete`` (board): an *archived* card is deleted for good, by the sweeper; never one with children or a running run;
- ``label`` (lane, board): the card gets a short text in a tone, like the chip *Draft*;
- ``unmark`` (lane, board): while its condition holds, every mark of the card with that text is not drawn (taking off wins over giving, whatever
  the order of the rules);
- ``set_state`` and ``labels`` (lane): stored changes made once when a card enters the lane (``lane_entry.py``), in the order of the rule's actions;
- ``colour`` (lane, board): the card is tinted (fill) or framed (border) in one of a few semantic tones;
- ``move`` (lane, board): after every saved change of a card whose condition holds, the card is moved to the lane ``params.lane_id`` (card #369,
  ADR-071 addendum 9; ``rule_moves.py`` does it, the service calls it): a stored change like the entry actions, with its own loop guard;
- ``notify`` (lane, board): one notification per card the rule is executed on, naming the rule (ADR-145). A rule is executed at the moment one of its
  :data:`ACTING` actions is carried out on a card (archived, deleted, moved, entered with a state or labels); the marks are only drawn, so a rule
  that notifies has one of those too.

*Marks* (done, labels, colour) are derived whenever a card is read from the facts of the moment (time in the lane, time since
the last activity, ...), never stored; ``archive`` and ``delete`` change the data and are done by ``card_sweeper.py``.

A rule has one to six *actions* (``Rule.actions``), all from the same condition; the first shape of a rule (one ``action`` and its ``params``) is still
read and stored as ``actions: [that one]``. A stored rule that no longer validates is skipped alone (:func:`load_rules`), the others stay active.

A rule **without a condition holds for every card** of its place (a lane that draws its cards as finished is a rule *Set card as
done* without a condition); the retention rules, whose action cannot be undone, do nothing without one. ``delete`` needs a condition.
When several rules say something about one card: labels add up (the same label once), the first matching colour rule wins (the
rules of the card's lane come before those of the board, each in the order of its list), done and archive hold when any rule holds.

The rules are one row of ``app_settings`` (key ``cards.rules``, JSON: ``{"lanes": {lane id: [rule]}, "board": [rule]}``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    ValidationError,
    field_validator,
    model_serializer,
    model_validator,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.models import AppSetting, Lane, PipelineRun, Task, TaskActivity, TaskComment
from openartifact.models.enums import RunStatus
from openartifact.notifications import Notifications
from openartifact.rules import tree
from openartifact.rules.catalog import BOARD, CARD_TONES, LANE, RuleSchema

logger = logging.getLogger(__name__)

KEY = "cards.rules"
LOG_KEY = "cards.rules.log"
MAX_RULES = 20
MAX_NAME = 80
MAX_LABEL = 24
LOG_KEEP = 100
TONES = CARD_TONES
MODES = ("fill", "border")
#: The activity kinds that mean the card came into its lane (a move, or its creation); the others say that something happened.
ENTERED_LANE = ("lane", "created", "unarchived")
#: Activity that is no sign of life of the card (the sweeper's own entry).
NOT_ACTIVITY = ("archived",)
SCHEMAS: dict[str, RuleSchema] = {"lane": LANE, "board": BOARD}
ACTIONS = (
    "set_done",
    "archive",
    "delete",
    "label",
    "unmark",
    "colour",
    "format",
    "phase",
    "set_state",
    "labels",
    "move",
    "notify",
)
#: Names that are still accepted as input and stored as their successor (``add_labels`` became ``labels``, ADR-071 addendum 8).
LEGACY_ACTIONS = {"add_labels": "labels"}
#: The most actions (the *Then* rows) one rule has.
MAX_ACTIONS = 6
#: The kinds that may appear once in a rule: two of them would contradict each other (two states, a colour and another colour, ...).
ONCE_ONLY = (
    "set_state",
    "phase",
    "colour",
    "format",
    "archive",
    "delete",
    "labels",
    "set_done",
    "move",
    "notify",
)
#: Why a rule is off although the user did not switch it off (``Rule.disabled_reason``): ``loop``, the loop guard of the moves (``rule_moves.py``).
DISABLED_REASONS = ("loop",)
#: What a lane can mean (the ``phase`` action, ADR-109): the usual columns of a board. A card in a lane that means ``done`` is finished.
PHASES = ("backlog", "in_progress", "done")
#: The most labels one ``labels`` action names in its map.
MAX_RULE_LABELS = 50
#: What a ``labels`` action does with a label: put it on the card or take it off (a label that is not named is kept).
LABEL_EFFECTS = ("add", "remove")
#: The actions that change a card for good when it enters the lane (ADR-109); the others only say how a card is drawn or hidden.
ON_ENTRY = ("set_state", "labels")
#: The actions that are carried out on a card at a moment (the others are drawn whenever the card is read): a rule with *Notify* is executed when one of
#: these is, so it has one.
ACTING = ("archive", "delete", "move", *ON_ENTRY)
#: The tone of a ``colour`` rule that is a colour of the owner's own: ``params.hex`` carries it (ADR-071, addendum).
CUSTOM = "custom"
_HEX = re.compile(r"#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})")
#: The effects of a ``format`` rule on the title and on the body of a card.
FORMAT_PARTS = ("title", "body")
FORMAT_EFFECTS = ("bold", "italic", "strikethrough", "underline")
_CHUNK = 500


def normalise_hex(value: Any) -> str:
    """``#RGB`` or ``#RRGGBB`` (the ``#`` may be left out) as upper-case ``#RRGGBB``; ``ValueError`` with the reason otherwise."""
    match = _HEX.fullmatch(value.strip()) if isinstance(value, str) else None
    if match is None:
        raise ValueError("a colour is written as #RGB or #RRGGBB (for example #2E7D32)")
    digits = match.group(1).upper()
    if len(digits) == 3:
        digits = "".join(c * 2 for c in digits)
    return f"#{digits}"


def tone_and_colour(
    tone: str | None,
    hex_value: str | None,
    *,
    tones: Sequence[str],
    current: tuple[str, str | None] = ("neutral", None),
) -> tuple[str, str | None]:
    """The tone and the colour of a status value or a label (ADR-097 / ADR-098 addenda): one of ``tones``, or ``custom`` with a hex colour.

    ``current`` is what the row has now (a new row: neutral). A hex colour only goes with the tone ``custom``; ``custom`` needs one (the row's own
    colour when it has it). ``ValueError`` with the plain reason otherwise.
    """
    chosen = current[0] if tone is None else tone
    if chosen == CUSTOM:
        if hex_value is None and current[0] == CUSTOM:
            return CUSTOM, current[1]
        if hex_value is None:
            raise ValueError("the tone 'custom' needs a hex colour (for example #2E7D32)")
        return CUSTOM, normalise_hex(hex_value)
    if chosen not in tones:
        raise ValueError(f"The tone is one of {', '.join((*tones, CUSTOM))}.")
    if hex_value is not None:
        raise ValueError("a hex colour needs the tone 'custom'")
    return chosen, None


def _colour_choice(params: Mapping[str, Any], where: str, *, optional: bool) -> dict[str, str]:
    """``{tone}`` or ``{tone: custom, hex}`` of a ``colour`` rule or of one part of a ``format`` rule (nothing when it is left as it is)."""
    tone = params.get("tone")
    if tone is None and optional:
        if params.get("hex") is not None:
            raise ValueError(f"{where}: a hex colour needs the tone 'custom'")
        return {}
    if tone == CUSTOM:
        try:
            return {"tone": CUSTOM, "hex": normalise_hex(params.get("hex"))}
        except ValueError as error:
            raise ValueError(f"{where}: {error}") from None
    if tone not in TONES:
        raise ValueError(f"{where}: tone is one of {', '.join((*TONES, CUSTOM))}")
    if params.get("hex") is not None:
        raise ValueError(f"{where}: a hex colour needs the tone 'custom'")
    return {"tone": tone}


def _format_params(params: Mapping[str, Any]) -> dict[str, Any]:
    """The settings of a ``format`` rule: for ``title`` and ``body`` a ``tone`` (or custom ``hex``) and the effects that are on."""
    extra = set(params) - set(FORMAT_PARTS)
    if extra:
        raise ValueError(
            f"format: unknown setting {sorted(extra)[0]!r}: use {', '.join(FORMAT_PARTS)}"
        )
    result: dict[str, Any] = {}
    for part in FORMAT_PARTS:
        given = params.get(part) or {}
        if not isinstance(given, Mapping):
            raise ValueError(f"format: {part} is a group of settings")
        unknown = set(given) - {"tone", "hex", *FORMAT_EFFECTS}
        if unknown:
            raise ValueError(f"format: {part}: unknown setting {sorted(unknown)[0]!r}")
        entry: dict[str, Any] = _colour_choice(given, f"format {part}", optional=True)
        for effect in FORMAT_EFFECTS:
            flag = given.get(effect, False)
            if not isinstance(flag, bool):
                raise ValueError(f"format {part}: {effect} is true or false")
            if flag:
                entry[effect] = True
        if entry:
            result[part] = entry
    if not result:
        raise ValueError("format: choose a colour or an effect for the title or the body")
    return result


class Condition(tree.ConditionBase):
    """A condition over a card (checked against the ``board`` schema, which has every field a lane rule may use)."""

    SCHEMA: ClassVar[RuleSchema] = BOARD


class Group(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["group"] = "group"
    mode: Literal["all", "any"] = "all"
    items: list[Annotated[Condition | Group, Field(discriminator="type")]] = Field(
        default_factory=list
    )


Group.model_rebuild()


def _label_params(params: Mapping[str, Any], *, legacy: bool) -> dict[str, Any]:
    """The settings of a ``labels`` action: ``labels`` (label id -> ``add`` or ``remove``; an id that is not named is kept) and ``others`` (``keep``,
    the default, or ``remove``: what happens to every label of the card that the map does not name). ``legacy``: the settings of the old
    ``add_labels`` (a list of ids to put on; an empty list took every label off)."""
    if legacy:
        given = params.get("labels")
        if not isinstance(given, list) or not all(isinstance(x, str) and x.strip() for x in given):
            raise ValueError("add_labels: name the labels as a list of ids")
        extra = set(params) - {"labels"}
        if extra:
            raise ValueError(f"add_labels: unknown parameter {sorted(extra)[0][:40]!r}")
        ids = list(dict.fromkeys(x.strip() for x in given))
        params = {"labels": dict.fromkeys(ids, "add"), "others": "keep" if ids else "remove"}
    extra = set(params) - {"labels", "others"}
    if extra:
        raise ValueError(f"labels: unknown parameter {sorted(extra)[0][:40]!r}")
    given = params.get("labels", {})
    if not isinstance(given, Mapping):
        raise ValueError("labels: name the labels as a map of label id to add or remove")
    if len(given) > MAX_RULE_LABELS:
        raise ValueError(f"labels: name at most {MAX_RULE_LABELS} labels")
    chosen: dict[str, str] = {}
    for label_id, effect in given.items():
        if not isinstance(label_id, str) or not label_id.strip():
            raise ValueError("labels: a label is named by its id (a text)")
        if effect not in LABEL_EFFECTS:
            raise ValueError(
                f"labels: a label is put on (add) or taken off (remove), not {str(effect)[:40]!r}"
            )
        if label_id.strip() in chosen:
            raise ValueError(f"labels: the label {label_id.strip()[:40]!r} is named twice")
        chosen[label_id.strip()] = effect
    others = params.get("others", "keep")
    if others not in ("keep", "remove"):
        raise ValueError("labels: others is keep or remove")
    if not chosen and others == "keep":
        raise ValueError(
            "labels: the rule has no effect: add or remove a label, or remove all others"
        )
    return {"labels": chosen, "others": others}


class Action(BaseModel):
    """One *then* of a rule: ``action`` with its ``params``.

    ``params``: ``move`` needs ``lane_id`` (the lane's id; a title is turned into the id when the rules are saved); ``label`` needs ``text`` (1 to 24 characters) and ``tone``; ``unmark`` needs ``text`` (the mark to hide); ``colour`` needs ``tone`` and
    may name the ``mode`` (``fill``, the default, or ``border``); ``labels`` takes ``labels`` (id -> ``add`` or ``remove``) and ``others``
    (``keep`` or ``remove``); the other actions take none. ``add_labels`` (the old name of ``labels``, with a list of ids) is read as ``labels``.
    """

    model_config = ConfigDict(extra="forbid")

    action: str
    params: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _legacy_name(cls, data: Any) -> Any:
        if isinstance(data, dict) and data.get("action") in LEGACY_ACTIONS:
            params = data.get("params") or {}
            if isinstance(params, Mapping):
                return {
                    **data,
                    "action": LEGACY_ACTIONS[data["action"]],
                    "params": _label_params(params, legacy=True),
                }
        return data

    @field_validator("action")
    @classmethod
    def _known(cls, action: str) -> str:
        if action not in ACTIONS:
            raise ValueError(f"unknown action {action[:40]!r}: use {', '.join(ACTIONS)}")
        return action

    @model_validator(mode="after")
    def _params(self) -> Action:
        params, action = self.params, self.action
        if action in ("label", "unmark"):
            text = params.get("text")
            if not isinstance(text, str) or not 1 <= len(text.strip()) <= MAX_LABEL:
                raise ValueError(f"{action}: give a text of 1 to {MAX_LABEL} characters")
            if action == "label":
                if params.get("tone") not in TONES:
                    raise ValueError(f"label: tone is one of {', '.join(TONES)}")
                extra = set(params) - {"text", "tone"}
                self.params = {"text": text.strip(), "tone": params["tone"]}
            else:
                extra = set(params) - {"text"}
                self.params = {"text": text.strip()}
        elif action == "colour":
            chosen = _colour_choice(params, "colour", optional=False)
            mode = params.get("mode", "fill")
            if mode not in MODES:
                raise ValueError(f"colour: mode is one of {', '.join(MODES)}")
            extra = set(params) - {"tone", "hex", "mode"}
            self.params = {**chosen, "mode": mode}
        elif action == "format":
            extra = set()
            self.params = _format_params(params)
        elif action == "phase":
            if params.get("phase") not in PHASES:
                raise ValueError(f"phase: the lane means one of {', '.join(PHASES)}")
            extra = set(params) - {"phase"}
            self.params = {"phase": params["phase"]}
        elif action == "set_state":
            state = params.get("state")
            if not isinstance(state, str) or not state.strip():
                raise ValueError("set_state: name the state (its id)")
            extra = set(params) - {"state"}
            self.params = {"state": state.strip()}
        elif action == "labels":
            extra = set()
            self.params = _label_params(params, legacy=False)
        elif action == "move":
            lane = params.get("lane_id")
            if not isinstance(lane, str) or not lane.strip():
                raise ValueError("move: name the lane to move the card to (its id or its title)")
            extra = set(params) - {"lane_id"}
            self.params = {"lane_id": lane.strip()}
        else:
            extra = set(params)
            self.params = {}
        if extra:
            raise ValueError(f"{action}: unknown parameter {sorted(extra)[0][:40]!r}")
        return self


class Rule(BaseModel):
    """*When* the condition tree holds for a card, *then* its ``actions`` (one to six, each with its ``params``, see :class:`Action`).

    The first shape of a rule had one ``action`` and its ``params`` beside ``when``: it is still read (and stored as ``actions: [that one]``).
    A rule that is off (``enabled`` false) stays stored and holds for nothing; a rule with a ``delete`` action is off until it is switched on.
    Each of ``set_state``, ``phase``, ``colour``, ``format``, ``archive``, ``delete``, ``labels`` (and ``set_done``) may appear once in a rule:
    two of them would contradict each other; ``label`` and ``unmark`` may appear several times.
    """

    model_config = ConfigDict(extra="forbid")

    when: Group = Field(default_factory=Group)
    actions: list[Action] = Field(default_factory=list)
    name: str | None = Field(default=None, max_length=MAX_NAME * 4)
    enabled: bool = True
    #: Why the rule is off when the application switched it off (``loop``, see ``DISABLED_REASONS``); only a rule that is off carries one, and
    #: switching it on forgets it. The editor shows it beside "off".
    disabled_reason: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _first_shape(cls, data: Any) -> Any:
        """The old shape (``action`` and ``params`` beside ``when``) is one action of the new one; ``delete`` is off until it is switched on."""
        if not isinstance(data, dict):
            return data
        if "action" in data or "params" in data:
            if "actions" in data:
                raise ValueError(
                    "give either actions or the single action with its params, not both"
                )
            rest = {k: v for k, v in data.items() if k not in ("action", "params")}
            one = {"action": data.get("action"), "params": data.get("params") or {}}
            data = {**rest, "actions": [one]}
        actions = data.get("actions")
        if (
            "enabled" not in data
            and isinstance(actions, list)
            and any(isinstance(a, dict) and a.get("action") == "delete" for a in actions)
        ):
            data = {**data, "enabled": False}
        return data

    @field_validator("name")
    @classmethod
    def _label(cls, name: str | None) -> str | None:
        if name is None:
            return None
        name = name.strip()
        if len(name) > MAX_NAME:
            raise ValueError(f"the name is at most {MAX_NAME} characters")
        return name or None

    @model_validator(mode="after")
    def _check(self) -> Rule:
        if self.enabled:
            self.disabled_reason = None
        elif self.disabled_reason is not None and self.disabled_reason not in DISABLED_REASONS:
            raise ValueError(f"disabled_reason is one of {', '.join(DISABLED_REASONS)}")
        tree.check_bounds(self.when)
        if not 1 <= len(self.actions) <= MAX_ACTIONS:
            raise ValueError(f"a rule has 1 to {MAX_ACTIONS} actions, not {len(self.actions)}")
        kinds = [a.action for a in self.actions]
        for kind in ONCE_ONLY:
            if kinds.count(kind) > 1:
                raise ValueError(
                    f"a rule can have the action {kind} only once (two of them would contradict each other)"
                )
        if "notify" in kinds and not any(k in ACTING for k in kinds):
            raise ValueError(
                "Notify needs another action that is carried out on a card: hide it, delete it, move it, set its state or labels"
                " (marks are only drawn, a rule with only marks is never executed)"
            )
        if "delete" in kinds and tree.group_is_empty(self.when):
            raise ValueError(
                "delete: give at least one condition (an empty rule would hit every archived card)"
            )
        return self

    def has(self, *kinds: str) -> bool:
        """Whether the rule has an action of one of these kinds."""
        return any(a.action in kinds for a in self.actions)

    def of(self, kind: str) -> list[Action]:
        """The actions of one kind, in the order of the rule."""
        return [a for a in self.actions if a.action == kind]

    def usable(self) -> bool:
        return self.enabled


class RuleList(BaseModel):
    """The body of ``PUT``: the rules of one place."""

    model_config = ConfigDict(extra="forbid")

    rules: list[Rule] = Field(default_factory=list, max_length=MAX_RULES)


class CardRules(BaseModel):
    """Every rule: per lane (by its id) and for the board."""

    model_config = ConfigDict(extra="forbid")

    lanes: dict[str, list[Rule]] = Field(default_factory=dict)
    board: list[Rule] = Field(default_factory=list, max_length=MAX_RULES)

    def for_card(self, lane: str) -> list[Rule]:
        """The rules that may say something about a card of ``lane``: its lane's first, then the board's; only those that are on."""
        return [r for r in (*self.lanes.get(lane, []), *self.board) if r.enabled]

    def has_moves(self) -> bool:
        """Whether any rule that is on moves cards (what the service looks at after a saved change: nothing else is read without one)."""
        return any(
            r.enabled and r.has("move")
            for r in (*self.board, *(r for rules in self.lanes.values() for r in rules))
        )

    def any_on(self) -> bool:
        return any(r.enabled for rules in self.lanes.values() for r in rules) or any(
            r.enabled for r in self.board
        )


class LabelMark(BaseModel):
    text: str
    tone: str


class ColourMark(BaseModel):
    tone: str
    mode: str = "fill"
    #: Only for the tone ``custom``: the colour as ``#RRGGBB``.
    hex: str | None = None

    @model_serializer(mode="wrap")
    def _without_hex(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if data.get("hex") is None:
            data.pop("hex", None)  # a tone has no hex: the mark stays {tone, mode} as it was
        return data


class TextFormat(BaseModel):
    """How the title or the body of a card is drawn: a colour (a tone, or ``custom`` with its ``hex``) and the effects that are on."""

    tone: str | None = None
    hex: str | None = None
    bold: bool = False
    italic: bool = False
    strikethrough: bool = False
    underline: bool = False


class FormatMark(BaseModel):
    title: TextFormat | None = None
    body: TextFormat | None = None


class CardMarks(BaseModel):
    """What the rules say about a card right now (derived when it is read, not stored)."""

    done: bool = False
    #: What the card's lane means for it (ADR-109): ``backlog``, ``in_progress`` or ``done``; ``null`` when no ``phase`` rule holds. It is not
    #: ``done``: that mark only draws a card struck through and stays what it was.
    phase: str | None = None
    labels: list[LabelMark] = Field(default_factory=list)
    colour: ColourMark | None = None
    format: FormatMark | None = None


def check_place(rules: Sequence[Rule], scope: str) -> None:
    """Raise :class:`ValueError` unless every action is one the place offers (``scope``: ``lane`` or ``board``)."""
    offered = tuple(c.key for c in SCHEMAS[scope].consequences)
    for rule in rules:
        for action in rule.actions:
            if action.action not in offered:
                raise ValueError(f"{scope} rules offer {', '.join(offered)}, not {action.action!r}")


# ── storage ───────────────────────────────────────────────────────────


_WARNED: set[str] = set()


def _skip(where: str, index: int, error: Exception) -> None:
    """A stored rule that no longer fits is left out (it does nothing, rather than acting on a guess); the warning is logged once per problem."""
    if isinstance(error, ValidationError) and error.errors():
        first = error.errors()[0]
        reason = f"{'.'.join(str(x) for x in first['loc'])}: {first['msg']}"[:200]
    else:
        reason = str(error)[:200] or type(error).__name__
    message = f"{where} rule {index + 1}: {reason}"
    if message not in _WARNED:
        _WARNED.add(message)
        logger.warning("Card rule skipped, it no longer fits (%s)", message)


def _read_list(raw: Any, where: str) -> list[Rule]:
    if not isinstance(raw, list):
        _skip(where, 0, ValueError("not a list of rules"))
        return []
    found: list[Rule] = []
    for index, item in enumerate(raw[:MAX_RULES]):
        try:
            found.append(Rule.model_validate(item))
        except (ValueError, ValidationError) as error:
            _skip(where, index, error)
    return found


async def load_rules(session: AsyncSession) -> CardRules:
    """The stored rules. A rule that no longer validates (an action that is not known any more, ...) is skipped **alone**: the others stay active.
    The first shape (``action`` + ``params``) is read as ``actions: [that one]`` and ``add_labels`` as ``labels``."""
    row = await session.get(AppSetting, KEY)
    if row is None:
        return CardRules()
    try:
        raw = json.loads(row.value)
    except ValueError:
        _skip("all", 0, ValueError("the stored rules are not JSON"))
        return CardRules()
    if not isinstance(raw, dict):
        _skip("all", 0, ValueError("the stored rules are not an object"))
        return CardRules()
    lanes = raw.get("lanes")
    return CardRules(
        lanes={
            str(lane): found
            for lane, items in (lanes.items() if isinstance(lanes, dict) else [])
            if (found := _read_list(items, f"lane {lane}"))
        },
        board=_read_list(raw.get("board", []), "board"),
    )


async def _store(session: AsyncSession, rules: CardRules) -> None:
    value = json.dumps(rules.model_dump(mode="json"))
    row = await session.get(AppSetting, KEY)
    if row is None:
        session.add(AppSetting(key=KEY, value=value))
    else:
        row.value = value


def is_finished_rule(rule: Rule) -> bool:
    """The rule a lane that draws its cards as finished has: *Set card as done*, on, without a condition."""
    return rule.has("set_done") and rule.enabled and tree.group_is_empty(rule.when)


async def save_lane_rules(session: AsyncSession, lane: str, rules: Sequence[Rule]) -> CardRules:
    """Replace the rules of one lane; the lane's ``style`` follows (finished while it has the unconditional *done* rule)."""
    check_place(rules, "lane")
    stored = await load_rules(session)
    if rules:
        stored.lanes[lane] = list(rules)
    else:
        stored.lanes.pop(lane, None)
    await _store(session, stored)
    row = await session.get(Lane, lane)
    if row is not None:
        row.style = "finished" if any(is_finished_rule(r) for r in rules) else "normal"
    return stored


async def save_board_rules(session: AsyncSession, rules: Sequence[Rule]) -> CardRules:
    check_place(rules, "board")
    stored = await load_rules(session)
    stored.board = list(rules)
    await _store(session, stored)
    return stored


async def set_lane_finished(session: AsyncSession, lane: str, finished: bool) -> None:
    """The old switch of a lane (``style``) as a rule: on adds the unconditional *done* rule, off removes it (others stay)."""
    stored = await load_rules(session)
    others = [r for r in stored.lanes.get(lane, []) if not is_finished_rule(r)]
    if finished:
        others.insert(0, Rule(actions=[Action(action="set_done")]))
    if others:
        stored.lanes[lane] = others
    else:
        stored.lanes.pop(lane, None)
    await _store(session, stored)


def rule_key(rule: Rule) -> str:
    """A short fingerprint of what a rule says (its condition and its actions, not its name or whether it is on): the activity of a card names the rule
    that moved it by place and this key, so that the loop guard finds the same rule again unless somebody edited it in the meantime."""
    body = rule.model_dump(mode="json", exclude={"name", "enabled", "disabled_reason"})
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:12]


async def switch_off(
    session: AsyncSession, refs: Iterable[tuple[str, str | None, str]], reason: str
) -> list[tuple[str, str | None, int, Rule]]:
    """Switch off the stored rules that ``refs`` name, each ``(place, lane id, key)`` with ``place`` ``lane`` or ``board`` and ``key`` of
    :func:`rule_key`, and give them the ``reason`` (one of ``DISABLED_REASONS``). A rule that was edited since (another key) or is off already is
    left as it is. Returns ``(place, lane id, 1-based position, rule)`` for each rule that was switched off; nothing is stored when none was."""
    wanted = set(refs)
    stored = await load_rules(session)
    done: list[tuple[str, str | None, int, Rule]] = []
    places: list[tuple[str, str | None, list[Rule]]] = [
        *(("lane", lane, rules) for lane, rules in stored.lanes.items()),
        ("board", None, stored.board),
    ]
    for place, lane, rules in places:
        for index, rule in enumerate(rules):
            if rule.enabled and (place, lane, rule_key(rule)) in wanted:
                rule.enabled = False
                rule.disabled_reason = reason
                done.append((place, lane, index + 1, rule))
    if done:
        await _store(session, stored)
    return done


def lane_meaning(rules: Sequence[Rule]) -> str | None:
    """What a lane means (ADR-109): the phase of its first rule that is on and has no condition (the whole lane), or ``None``.
    A ``phase`` rule with a condition names the phase of some cards only; it never makes a lane a done lane."""
    for rule in rules:
        if rule.has("phase") and rule.enabled and tree.group_is_empty(rule.when):
            return str(rule.of("phase")[0].params["phase"])
    return None


async def lane_meanings(session: AsyncSession) -> dict[str, str]:
    """The meaning of every lane that has one, by lane id (see :func:`lane_meaning`)."""
    stored = await load_rules(session)
    found = {lane: lane_meaning(rules) for lane, rules in stored.lanes.items()}
    return {lane: meaning for lane, meaning in found.items() if meaning is not None}


async def finished_lanes(session: AsyncSession) -> set[str]:
    """The lanes that have the unconditional *done* rule (what ``LaneRead.style`` ``finished`` says)."""
    stored = await load_rules(session)
    return {lane for lane, rules in stored.lanes.items() if any(is_finished_rule(r) for r in rules)}


# ── facts ─────────────────────────────────────────────────────────────


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _chunks(ids: Sequence[str]) -> Iterable[Sequence[str]]:
    for start in range(0, len(ids), _CHUNK):
        yield ids[start : start + _CHUNK]


async def moments(
    session: AsyncSession, tasks: Sequence[Task]
) -> dict[str, tuple[datetime, datetime]]:
    """Per card: when it entered its lane (its last move, or its creation, or the moment it was taken out of the archive) and the moment of its last
    activity (the newest of its activity, comments and last change, as the fact *time since the last activity* counts it). The first is the value of
    *Time in the lane*, the second of *Last activity*, which the sort criteria of those names read (ADR-107, ADR-108). Two grouped queries per chunk,
    however many cards there are."""
    ids = [t.id for t in tasks]
    entered: dict[str, datetime] = {}
    active: dict[str, datetime] = {}
    for chunk in _chunks(ids):
        rows = await session.execute(
            select(TaskActivity.task_id, TaskActivity.kind, func.max(TaskActivity.created_at))
            .where(TaskActivity.task_id.in_(chunk))
            .group_by(TaskActivity.task_id, TaskActivity.kind)
        )
        for task_id, kind, moment in rows:
            moment = _aware(moment)
            if kind in ENTERED_LANE:
                entered[task_id] = max(entered.get(task_id, moment), moment)
            if kind not in NOT_ACTIVITY:
                active[task_id] = max(active.get(task_id, moment), moment)
        comments = await session.execute(
            select(TaskComment.task_id, func.max(TaskComment.created_at))
            .where(TaskComment.task_id.in_(chunk))
            .group_by(TaskComment.task_id)
        )
        for task_id, moment in comments:
            moment = _aware(moment)
            active[task_id] = max(active.get(task_id, moment), moment)
    found: dict[str, tuple[datetime, datetime]] = {}
    for task in tasks:
        created = _aware(task.created_at)
        found[task.id] = (
            max(entered.get(task.id, created), created),
            max(active.get(task.id, created), _aware(task.updated_at), created),
        )
    return found


async def lane_since(session: AsyncSession, tasks: Sequence[Task]) -> dict[str, datetime]:
    """When each card entered its lane (see :func:`moments`)."""
    return {task_id: since for task_id, (since, _) in (await moments(session, tasks)).items()}


def _as_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def uses_field(rules: CardRules | Rule, key: str) -> bool:
    """Whether a rule that is on (or this one rule) tests the card field ``key``: the facts that cost a query are only read for it."""
    if isinstance(rules, Rule):
        return rules.enabled and key in tree.fields_of(rules.when)
    every = [*rules.board, *(rule for lane in rules.lanes.values() for rule in lane)]
    return any(r.enabled and key in tree.fields_of(r.when) for r in every)


async def load_facts(
    session: AsyncSession,
    tasks: Sequence[Task],
    now: datetime,
    *,
    labels: bool = False,
    phase: bool = False,
) -> dict[str, dict[str, Any]]:
    """The facts every condition reads, per task id; three grouped queries however many cards there are.

    ``phase`` adds the fact ``phase`` (what the card's lane means, ADR-109: ``backlog``, ``in_progress`` or ``done``; a card in a lane that means
    nothing has no such fact, so a condition on it never holds) from the rules, which are one setting read once; callers ask for it only while a
    rule tests it (:func:`uses_field`). It is the meaning of the LANE and not the phase mark of the card: a rule that names the phase of some cards
    must not depend on itself.

    ``labels`` adds the fact ``label`` (the ids of the labels a card carries, ADR-098) with one more grouped query; callers ask for it only while a
    rule tests labels (:func:`uses_field`), so nothing is queried for it otherwise.

    *Time in the lane* counts from the card's last move (or its creation); *time since the last activity* from the newest of its
    activity, comments and last change; *time since archived* only exists for an archived card (a condition on it never holds for
    another).
    """
    ids = [t.id for t in tasks]
    entered: dict[str, datetime] = {}
    active: dict[str, datetime] = {}
    for chunk in _chunks(ids):
        rows = await session.execute(
            select(TaskActivity.task_id, TaskActivity.kind, func.max(TaskActivity.created_at))
            .where(TaskActivity.task_id.in_(chunk))
            .group_by(TaskActivity.task_id, TaskActivity.kind)
        )
        for task_id, kind, moment in rows:
            moment = _aware(moment)
            if kind in ENTERED_LANE and moment > entered.get(task_id, moment):
                entered[task_id] = moment
            elif kind in ENTERED_LANE:
                entered.setdefault(task_id, moment)
            if kind not in NOT_ACTIVITY and moment > active.get(task_id, moment):
                active[task_id] = moment
            elif kind not in NOT_ACTIVITY:
                active.setdefault(task_id, moment)
        comments = await session.execute(
            select(TaskComment.task_id, func.max(TaskComment.created_at))
            .where(TaskComment.task_id.in_(chunk))
            .group_by(TaskComment.task_id)
        )
        for task_id, moment in comments:
            moment = _aware(moment)
            active[task_id] = max(active.get(task_id, moment), moment)
    carried: dict[str, list[str]] = {}
    if labels:
        from openartifact.tasks import (
            labels as card_labels,
        )  # imported here: labels.py reads the rules from this module

        carried = await card_labels.label_ids_by_task(session, ids)
    meanings = await lane_meanings(session) if phase else {}
    facts: dict[str, dict[str, Any]] = {}
    for task in tasks:
        created = _aware(task.created_at)
        since = max(entered.get(task.id, created), created)
        latest = max(active.get(task.id, created), _aware(task.updated_at), created)
        found: dict[str, Any] = {
            "lane": task.status,  # the lane's id (ADR-090, addendum 3)
            "state": task.state_id,
            "in_lane": max((now - since).total_seconds(), 0.0),
            "idle": max((now - latest).total_seconds(), 0.0),
            "age": max((now - created).total_seconds(), 0.0),
            "title": task.title,
            "body": task.body or "",
            "has_parent": "yes" if task.parent_id else "no",
        }
        if labels:
            found["label"] = carried.get(task.id, [])
        if (meaning := meanings.get(task.status)) is not None:
            found["phase"] = meaning
        if task.archived_at is not None:
            found["archived_for"] = max((now - _aware(task.archived_at)).total_seconds(), 0.0)
        try:
            values = json.loads(task.field_values or "{}")
        except ValueError:
            values = {}
        for name, value in values.items():
            text = _as_text(value)
            if text is not None:
                found[f"field.{name}"] = text
        facts[task.id] = found
    return facts


# ── evaluation ────────────────────────────────────────────────────────


def holds(rule: Rule, facts: Mapping[str, Any]) -> bool:
    """Whether a rule that is on holds for one card (no condition: for every card)."""
    return rule.enabled and (tree.group_is_empty(rule.when) or tree.evaluate(rule.when, facts))


def _mark_key(text: str) -> str:
    """How two mark texts are compared: trimmed, case-insensitive."""
    return text.strip().casefold()


def marks_of(
    lane: str, rules: CardRules, facts: Mapping[str, Any], *, archived: bool = False
) -> CardMarks | None:
    """The marks of one card, or ``None`` when no rule says anything about it."""
    marks = CardMarks()
    seen: set[tuple[str, str]] = set()
    hidden: set[str] = set()
    for rule in rules.for_card(lane):
        if not rule.has("set_done", "label", "unmark", "colour", "format", "phase") or not holds(
            rule, facts
        ):
            continue
        for item in rule.actions:
            params = item.params
            if item.action == "phase":
                if marks.phase is None:  # the first rule that holds names it
                    marks.phase = params["phase"]
            elif item.action == "set_done":
                marks.done = True
            elif item.action == "label":
                key = (params["text"], params["tone"])
                if key not in seen:
                    seen.add(key)
                    marks.labels.append(LabelMark(text=key[0], tone=key[1]))
            elif item.action == "unmark":
                hidden.add(_mark_key(params["text"]))
            elif item.action == "colour":
                if marks.colour is None:
                    marks.colour = ColourMark(**params)
            elif (
                item.action == "format" and marks.format is None
            ):  # the first rule that formats wins, like the first colour
                marks.format = FormatMark(**params)
    if hidden:  # taking a mark off wins over giving it, whatever the order of the rules
        marks.labels = [m for m in marks.labels if _mark_key(m.text) not in hidden]
    if not (marks.done or marks.phase or marks.labels or marks.colour or marks.format):
        return None
    return marks


async def marks_for(
    session: AsyncSession, tasks: Sequence[Task], now: datetime | None = None
) -> dict[str, CardMarks]:
    """The marks of the cards that have any, by task id (nothing is queried while no rule is on)."""
    if not tasks:
        return {}
    rules = await load_rules(session)
    if not rules.any_on():
        return {}
    facts = await load_facts(
        session,
        tasks,
        now or datetime.now(UTC),
        labels=uses_field(rules, "label"),
        phase=uses_field(rules, "phase"),
    )
    found: dict[str, CardMarks] = {}
    for task in tasks:
        marks = marks_of(task.status, rules, facts[task.id], archived=task.archived_at is not None)
        if marks is not None:
            found[task.id] = marks
    return found


@dataclass
class Progress:
    """What a parent knows of its direct children (ADR-109): how many are ``done`` of ``total``, and where they stand: ``lanes`` (lane id ->
    children there) and ``archived`` (the archived ones, in no lane of the board)."""

    done: int = 0
    total: int = 0
    lanes: dict[str, int] = field(default_factory=dict)
    archived: int = 0


async def progress(session: AsyncSession, parent_ids: Sequence[str]) -> dict[str, Progress]:
    """Per parent that has children: its :class:`Progress` over its direct children (ADR-109). A child is done while its own marks say its phase is
    ``done`` (it stands in a lane that means done); an archived child counts as it did when it was archived (owner's rule of 2026-12-01, supersedes
    card #185): done when the lane it was archived from (``archived_from_status``) means done, else not done; it counts in the total either way.
    The count per lane comes from the same pass. Two queries per
    chunk and one grouped pass over the children."""
    found: dict[str, Progress] = {}
    for chunk in _chunks(list(parent_ids)):
        children = list(
            await session.scalars(
                select(Task).where(Task.parent_id.in_(chunk), Task.technical.is_(False))
            )
        )
        if not children:
            continue
        marks = await marks_for(session, [c for c in children if c.archived_at is None])
        meanings = (
            await lane_meanings(session) if any(c.archived_at is not None for c in children) else {}
        )
        for child in children:
            known = found.setdefault(child.parent_id or "", Progress())
            known.total += 1
            if child.archived_at is not None:
                known.archived += 1
                if meanings.get(child.archived_from_status or "") == "done":
                    known.done += 1
                continue
            known.lanes[child.status] = known.lanes.get(child.status, 0) + 1
            if (mark := marks.get(child.id)) is not None and mark.phase == "done":
                known.done += 1
    return found


def wants(action: str, task: Task, rules: CardRules, facts: Mapping[str, Any]) -> list[Rule]:
    """The rules with ``action`` that hold for a card (empty: none)."""
    return [r for r in rules.for_card(task.status) if r.has(action) and holds(r, facts)]


# ── telling that a rule was executed (ADR-145) ────────────────────────

#: Where a notice waits in ``session.info`` until the transaction that did what the rule asked has committed.
NOTICES = "card_rule_notices"
#: The page a notification of a rule leads to when it concerns no card that is still there: the board.
BOARD_LINK = "/"


def card_link(number: int) -> str:
    """The page that shows a card (the board opens it)."""
    return f"/?artifact={number}"


@dataclass(frozen=True)
class Notice:
    """A rule with *Notify* that was executed on a card: what the notification needs (the rule's name, its place in its list, where it leads)."""

    name: str | None
    position: int
    link: str


def position_of(rules: CardRules, lane: str, rule: Rule) -> int:
    """The place of a rule in its list, counted from one the way the list of rules shows it (*Rule 2*): in the lane's list or in the board's.
    Found by identity: two rules that say the same are still two."""
    for items in (rules.lanes.get(lane, []), rules.board):
        for index, item in enumerate(items):
            if item is rule:
                return index + 1
    return 1


def notices_for(
    action: str, task: Task, rules: CardRules, facts: Mapping[str, Any], *, link: str
) -> list[Notice]:
    """The notices of the rules that hold for a card, have the action and the action *Notify*: one per rule."""
    return [
        Notice(r.name, position_of(rules, task.status, r), link)
        for r in wants(action, task, rules, facts)
        if r.has("notify")
    ]


def tell(notifications: Notifications, notices: Iterable[Notice]) -> None:
    """Send one notification per notice (each swallows its own failure)."""
    for notice in notices:
        notifications.rule_executed(notice.name, notice.position, link=notice.link)


# ── deleting: what is never deleted ───────────────────────────────────


async def running_ids(session: AsyncSession, ids: Sequence[str]) -> set[str]:
    """The cards among ``ids`` that a run is running on."""
    found: set[str] = set()
    for chunk in _chunks(list(ids)):
        found |= set(
            await session.scalars(
                select(PipelineRun.task_id).where(
                    PipelineRun.task_id.in_(chunk), PipelineRun.status == RunStatus.RUNNING
                )
            )
        )
    return found


async def delete_blockers(session: AsyncSession, ids: Sequence[str]) -> dict[str, str]:
    """Why a card must not be deleted by a rule: it has children (they would lose their parent), or a run is running."""
    blocked: dict[str, str] = {}
    for chunk in _chunks(list(ids)):
        parents = await session.scalars(
            select(Task.parent_id).where(Task.parent_id.in_(chunk)).distinct()
        )
        for parent in parents:
            if parent is not None:
                blocked[parent] = "it has child cards"
        running = await session.scalars(
            select(PipelineRun.task_id).where(
                PipelineRun.task_id.in_(chunk), PipelineRun.status == RunStatus.RUNNING
            )
        )
        for task_id in running:
            blocked[task_id] = "it is being processed"
    return blocked


async def append_log(session: AsyncSession, entries: Sequence[dict[str, Any]]) -> None:
    """Remember what a rule deleted (the last ``LOG_KEEP``): the card's activity goes with the card."""
    if not entries:
        return
    row = await session.get(AppSetting, LOG_KEY)
    kept: list[dict[str, Any]] = []
    if row is not None:
        try:
            kept = list(json.loads(row.value))
        except ValueError:
            kept = []
    kept = [*entries, *kept][:LOG_KEEP]
    value = json.dumps(kept)
    if row is None:
        session.add(AppSetting(key=LOG_KEY, value=value))
    else:
        row.value = value


async def read_log(session: AsyncSession) -> list[dict[str, Any]]:
    row = await session.get(AppSetting, LOG_KEY)
    if row is None:
        return []
    try:
        return list(json.loads(row.value))
    except ValueError:
        return []
