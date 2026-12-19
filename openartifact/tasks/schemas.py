"""Request and response schemas for board tasks and for starting their processing."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    field_validator,
    model_validator,
)

from openartifact.engine.limits import ContentText
from openartifact.schemas_common import BODY_MAX_LENGTH as BODY_MAX_LENGTH
from openartifact.schemas_common import UtcDateTime
from openartifact.tasks.card_rules import CardMarks

TITLE_MAX_LENGTH = 255


def _blank_to_none(value: str | None) -> str | None:
    """Store an empty or whitespace-only body as NULL, any other trimmed."""
    if value is None or not value.strip():
        return None
    return value.strip()


Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=TITLE_MAX_LENGTH)
]
#: A card's body is a content text: at most the length in effect (``BODY_MAX_LENGTH`` by default, ADR-178 addendum 3).
Body = Annotated[ContentText | None, AfterValidator(_blank_to_none)]


class TaskCreate(BaseModel):
    """Payload for creating a task."""

    model_config = ConfigDict(extra="forbid")

    title: Title
    body: Body = None
    #: The lane by its id or its name (the service resolves it; the key a lane was made from is not taken, ADR-090); ``null`` or left out: the first lane.
    status: str | None = None
    #: The card's state (ADR-097) by name or id (``null`` or left out: the default state).
    state: str | None = None
    #: The labels the card carries (ADR-098), each by name or id; left out: none. A name that is not defined is refused (422), never made.
    labels: list[str] | None = None
    #: Create the card pinned: it joins the end of the pinned block of its lane (ADR-108); cannot be null.
    pinned: bool = False
    #: Parent artifact (the new one becomes its child).
    parent_id: str | None = None
    #: Pipeline to start with; the stage and action default to the first ones of the pipeline.
    pipeline_id: str | None = None
    stage_id: str | None = None
    action_id: str | None = None
    #: Values of the artifact fields by name, checked now (422 names the field); the fields' defaults
    #: fill what is not given (ADR-044).
    fields: dict[str, Any] = Field(default_factory=dict)


class TaskUpdate(BaseModel):
    """Partial update: only the fields that are sent are changed.

    ``status`` moves the task to another lane (its id or its name), ``title``/``body`` edit its content.
    ``body: null`` (or blank) clears the description; ``title`` and ``status`` cannot be null.
    """

    model_config = ConfigDict(extra="forbid")

    title: Title | None = None
    body: Body = None
    status: str | None = None
    #: The card's state (ADR-097) by name or id; cannot be null (there is always one).
    state: str | None = None
    #: The whole set of labels the card carries (ADR-098), each by name or id: it replaces what the card had (``[]`` takes them all off); cannot be null.
    labels: list[str] | None = None
    #: Pin the card (``true``: it joins the end of the pinned block of its lane) or unpin it (``false``: it goes to the top of the unpinned part); cannot be
    #: null. A pinned card moved to another lane stays pinned, at the end of that lane's pinned block (ADR-108).
    pinned: bool | None = None
    #: Position inside the (target) lane: put the task before this task. ``null`` = at the end.
    before_id: str | None = None
    #: Parent artifact. ``null`` removes the parent.
    parent_id: str | None = None
    #: Pipeline, stage and action to start with (``pipeline_id: null`` clears all three).
    pipeline_id: str | None = None
    stage_id: str | None = None
    action_id: str | None = None
    #: Field values to set; the others stay (``null`` as a value clears one: it reads as the default).
    fields: dict[str, Any] | None = None
    #: Labels to put on the card (by name or id) on top of the ones it has (ADR-111); not together with ``labels``.
    labels_add: list[str] | None = None
    #: Labels to take off the card (by name or id; one it does not carry is no error); not together with ``labels``, and no label may be in both lists.
    labels_remove: list[str] | None = None
    #: ``true``: archive the card after the other changes, in the same transaction (ADR-111). A card a run works on is archived when that run
    #: ends, if the run itself asks. ``false`` is no change: an archived card is taken out with ``unarchive``.
    archive: bool | None = None

    @model_validator(mode="after")
    def _check_fields(self) -> TaskUpdate:
        sent = self.model_fields_set
        if not sent:
            raise ValueError("At least one field to change is required")
        for name in (
            "title",
            "status",
            "state",
            "labels",
            "fields",
            "pinned",
            "labels_add",
            "labels_remove",
            "archive",
        ):
            if name in sent and getattr(self, name) is None:
                raise ValueError(f"{name} must not be null")
        if "labels" in sent and sent & {"labels_add", "labels_remove"}:
            raise ValueError(
                "Give either labels (the whole set) or labels_add/labels_remove, not both"
            )
        if self.archive is False:
            raise ValueError(
                "archive can only be true; take a card out of the archive with unarchive"
            )
        return self


class RunStart(BaseModel):
    """Body of ``POST /api/tasks/{id}/run``: the pipeline, and optionally where to start in it.

    Everything may be left out: the artifact then starts with the pipeline, stage and action it has.
    """

    model_config = ConfigDict(extra="forbid")

    pipeline_id: str | None = None
    stage_id: str | None = None
    action_id: str | None = None
    #: A dry run (ADR-086): everything that writes is skipped, the artifact stays as it is. ``inputs`` are values for the declared inputs
    #: of the entry (the action's when ``action_id`` is given, else the pipeline's own); ``version`` says which version of the graphs
    #: runs (``draft`` or ``published``). Both are for a dry run only.
    dry_run: bool = False
    inputs: dict[str, Any] | None = None
    version: Literal["draft", "published"] | None = None
    #: A dry run only (ADR-089): the action definition to run by itself, from its Trigger to its Output, instead of a pipeline.
    definition_id: str | None = None


class DryRunStart(BaseModel):
    """Body of ``POST /api/graphs/{graph}/dry-run``: a dry run of a pipeline or of an action definition by itself, on a card of the board
    (``task_id``, an id or number) or, left out, on the hidden card of the graph (ADR-089)."""

    model_config = ConfigDict(extra="forbid")

    task_id: str | None = None
    stage_id: str | None = None
    action_id: str | None = None
    inputs: dict[str, Any] | None = None
    version: Literal["draft", "published"] | None = None


class DryRunCard(BaseModel):
    """The hidden card the dry runs of a graph belong to when they were started without a card: ``null`` while none was made."""

    task_id: str | None = None
    number: int | None = None


class DryRunCheck(BaseModel):
    """Body of ``POST /api/tasks/{id}/dry-run/check``: what a dry run would be started with (the fields of :class:`RunStart`)."""

    model_config = ConfigDict(extra="forbid")

    pipeline_id: str | None = None
    stage_id: str | None = None
    action_id: str | None = None
    inputs: dict[str, Any] | None = None
    version: Literal["draft", "published"] | None = None
    definition_id: str | None = None


class DryRunProblems(BaseModel):
    """What would refuse the dry run, in plain words; empty when nothing was found."""

    problems: list[str]


class NeededFieldRead(BaseModel):
    """A card field a pipeline needs (ADR-116, addendum 3) and what this card has for it."""

    name: str
    #: The run cannot do without a value: the start is refused while it is empty. Else the setting has a default.
    required: bool
    #: ``"<node>: <setting>"`` of every place that points at the field.
    used_by: list[str]
    #: The artifact type has a field of this name; false: it must be added to the artifact fields first.
    defined: bool
    #: The card has no value for it (references inside the value resolved).
    empty: bool


class DryRunTarget(BaseModel):
    """One place an action definition is placed in a pipeline: where a dry run of the action starts."""

    pipeline_id: str
    pipeline_name: str
    stage_id: str
    stage_name: str
    action_id: str


class CardLabelRef(BaseModel):
    """A label as a card shows it (ADR-098): by id and name, with its tone."""

    id: str
    name: str
    tone: str
    #: ``#RRGGBB`` while the tone is ``custom`` (ADR-098 add.), else ``null``.
    hex: str | None = None


class ChildLane(BaseModel):
    """The children of a parent in one lane (ADR-109, addendum 2); the archived ones are an entry of their own (``archived``, no lane id)."""

    lane_id: str | None = None
    lane: str
    count: int
    archived: bool = False


class TaskRead(BaseModel):
    """A task as returned by the API."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    number: int
    title: str
    body: str | None
    status: str
    position: float
    #: Pinned (ADR-108): the card stands above the unpinned ones of its lane; ``position`` orders the pinned cards among themselves.
    pinned: bool = False
    parent_id: str | None
    pipeline_id: str | None
    stage_id: str | None
    action_id: str | None
    #: The values of the artifact fields by name (only those that are set; the others read as the
    #: field's default).
    fields: dict[str, Any] = Field(validation_alias=AliasChoices("field_values", "fields"))
    created_by: str
    created_at: UtcDateTime
    updated_at: UtcDateTime
    #: When a card rule archived the card (ADR-071); ``null`` while it is visible. An archived card is not in the board's list
    #: unless asked for (``include_archived``), but is read by its id or number.
    archived_at: UtcDateTime | None = None
    #: The id of the lane the card was archived from (the same as ``archived_from_lane_id``), and that lane's title now (``null`` when the lane is gone): where it goes back to.
    archived_from_status: str | None = None
    archived_from_lane: str | None = None
    #: The id of the lane the card was archived from (``null`` when the lane is gone): the web page and programs use it.
    archived_from_lane_id: str | None = None
    #: The lane the card is in, by name and by id (ADR-090): the web page and programs use these. ``status`` is the lane's id too (the storage value of
    #: ``tasks.status``, since migration 0096): not an input (a lane is given by id or name), the same text as ``lane_id``.
    lane_name: str | None = None
    lane_id: str | None = None
    #: The card's state by id and by name (ADR-097); the name is what the user gave the value and changes with a rename, the id does not.
    state_id: str | None = None
    state_name: str | None = None
    #: The labels the card carries (ADR-098), in the order of the label list: stored on the card (not derived like ``marks``).
    labels: list[CardLabelRef] = Field(default_factory=list)
    #: How many archived cards have this card as their parent (direct children only; an archived card keeps its parent link, ADR-071).
    #: Derived when the card is read; the board lists only cards that are not archived, so this is how it knows there are some (ADR-095 add.1).
    archived_children: int = 0
    #: How many questions to the user (comments of the kind ``question``, ADR-103) have no answer yet; derived when the card is read.
    open_questions: int = 0
    #: Whether the card waits for its children (ADR-182): its run ended at a node *Wait for children* and a wake of a child continues it. ``wake_remembered``:
    #: a wake is kept for it and not delivered yet (a busy card, a queue, the emergency stop). Derived when the card is read, from the row of ``card_waits``.
    waiting_for_children: bool = False
    wake_remembered: bool = False
    #: Whether the acting person watches the card (ADR-149, addendum 1): ``true`` or ``false`` in a list of cards, read with one query for the whole
    #: list; ``null`` where it is not read (one card by id or number, the events of a change) and when no person acts for the request (a managed token).
    watched: bool | None = None
    #: When the card entered its lane (its last move, or its creation; ADR-107): what the sort criterion *Time in the lane* reads. Derived when the
    #: card is read, with one grouped query for every card of a list.
    lane_since: UtcDateTime | None = None
    #: The newest of the card's activity, comments and last change (ADR-108): what the sort criterion *Last activity* reads, the moment the card
    #: rule fact "time since the last activity" counts from. Derived when the card is read, with the same grouped pass as ``lane_since``.
    last_activity: UtcDateTime | None = None
    #: What the card rules say about the card right now (derived when it is read, never stored): ``{"done": bool, "labels":
    #: [{"text", "tone"}], "colour": {"tone", "mode"} | null}``; ``null`` when no rule says anything.
    marks: CardMarks | None = None
    #: What the card's lane means for it (ADR-109): ``backlog``, ``in_progress`` or ``done``; ``null`` when no lane rule says. ``done`` is the
    #: finished card (the parent's progress counts it); it is not ``marks.done``, which only draws a card struck through. Derived when the card is read.
    phase: str | None = None
    #: The progress of a parent (ADR-109): its direct children, how many of them are done (stand in a lane that means done; an archived child
    #: never is) and whether all of them are (at least one child). ``0`` and ``false`` for a card without children.
    children_total: int = 0
    children_done: int = 0
    all_children_done: bool = False
    #: Where the children of a parent stand (ADR-109, addendum 2): the lanes that hold at least one of them, in the order of the lanes, with their
    #: count; the archived children as an own last entry (``archived`` true, no lane). Empty for a card without children. The same grouped pass as the progress.
    children_by_lane: list[ChildLane] = Field(default_factory=list)
    #: The body with its ``${card.x}`` references filled in (title, number, id and the field values); ``null`` when
    #: the body holds nothing to fill in. A convenience: ``body`` stays the original and ``fields`` the values, so a
    #: consumer may fill in itself. Set on a single artifact and in the events of a change, not in the list.
    body_resolved: str | None = None
    #: The resolved body as segments (the text that was written against the text a reference stands for):
    #: ``[{"text": str, "resolved": bool}, ...]``. Only there when the user's personal setting *Mark resolved references*
    #: is on and something was filled in; otherwise ``null`` and ``body_resolved`` is all there is.
    body_resolved_segments: list[dict[str, Any]] | None = None
    #: The same for the board's ``preview`` (the first words only), under the same two conditions.
    preview_segments: list[dict[str, Any]] | None = None
    #: The list of the board only: the first words of the resolved body, ``null`` when the body holds no reference
    #: (the client then shows the original as before). In the list asked with ``body=preview`` a body of more words than
    #: a preview shows is left out (``body`` is ``null``) and ``preview`` has its first words, with or without references.
    preview: str | None = None
    #: What was saved but cannot take effect (a reference to a field the artifact has not): a calm note, never a refusal.
    #: Only in the answer to a create or an update.
    warnings: list[str] = Field(default_factory=list)

    @field_validator("fields", mode="before")
    @classmethod
    def _from_json(cls, value: Any) -> Any:
        return json.loads(value) if isinstance(value, str) else value


class LaneRead(BaseModel):
    """A board lane: ``id`` is its address (a uuid), ``title`` its name, what the user sees."""

    #: The id of the lane (a uuid, ADR-090): never changes, says nothing, survives a rename. Programs and the web page address a lane by it.
    id: str
    #: What ``tasks.status`` holds: the lane's id (the same text as ``id``, since migration 0096). INTERNAL, never serialised (``exclude``) and not an input.
    status: str = Field(exclude=True)
    title: str
    #: Order on the board, ascending (gaps are possible after a deletion).
    position: int
    #: Palette index of the lane's colour (1 to 8), by place on the board.
    hue: int
    #: How the lane draws its cards: ``normal``, or ``finished`` (titles struck through and dimmed).
    style: str
    artifact_count: int
    #: How many of those the board shows: the cards that are not archived (an archived card still counts in ``artifact_count``). INTERNAL like
    #: ``status``: it is not serialised, the board's manifest (``tasks/manifest.py``) answers it.
    visible_count: int = Field(default=0, exclude=True)
    #: Whether the lane could be deleted now: it holds no artifacts and is not the last lane.
    deletable: bool
    #: Whether the board shows the lane folded to a strip of number icons (card #213, ADR-115): the same on every device.
    collapsed: bool = False
    #: What the lane means (ADR-109): ``backlog``, ``in_progress`` or ``done`` (a lane rule *Lane meaning* without a condition); ``null`` when it
    #: means nothing. A card in a ``done`` lane is finished.
    meaning: str | None = None


class LaneWrite(BaseModel):
    """Payload for creating a lane or changing a lane's title."""

    model_config = ConfigDict(extra="forbid")

    title: str


class LaneOrder(BaseModel):
    """Payload for putting the lanes in a new order: every lane exactly once, by name or id."""

    model_config = ConfigDict(extra="forbid")

    lanes: list[str] = Field(min_length=1)


class LaneUpdate(BaseModel):
    """Payload for changing a lane: a new ``title``, a new ``style``, or both (at least one)."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    style: str | None = None
    #: Fold the lane to a strip (``true``) or unfold it (``false``); a view, no card changes (ADR-115).
    collapsed: StrictBool | None = None


class StateRead(BaseModel):
    """A value of the card state (ADR-097)."""

    #: The id (a uuid): never changes, says nothing, survives a rename; rules and cards point at it.
    id: str
    name: str
    #: One of the semantic tones (green, red, yellow, blue, neutral) or ``custom`` (then ``hex`` is the colour).
    tone: str
    hex: str | None = None
    position: int
    #: The value a new card gets; exactly one.
    is_default: bool
    #: Whether the board draws a chip for this value on a card (default off for a value that is made now).
    show_on_card: bool = False
    #: How many cards have it, and how many rules ask for it (by a *State is ...* condition).
    artifact_count: int
    rule_count: int
    #: Whether it could be deleted now: not the default and used by no card and no rule.
    deletable: bool


class StatesRead(BaseModel):
    """The title of the field (``Status`` unless renamed) and its values in order."""

    title: str
    states: list[StateRead]


class StateWrite(BaseModel):
    """Payload for adding a value."""

    model_config = ConfigDict(extra="forbid")

    name: str
    tone: str | None = None
    #: The colour of one's own as ``#RGB`` / ``#RRGGBB``: only with the tone ``custom``, which needs it.
    hex: str | None = None
    show_on_card: bool = False


class StateUpdate(BaseModel):
    """Payload for changing a value: ``name``, ``tone``, ``default`` (true: it becomes the default), ``show_on_card``, or a combination (at least one)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    tone: str | None = None
    hex: str | None = None
    default: bool | None = None
    show_on_card: bool | None = None


class StateOrder(BaseModel):
    """Payload for putting the values in a new order: every value exactly once, by name or id."""

    model_config = ConfigDict(extra="forbid")

    states: list[str] = Field(min_length=1)


class StateTitle(BaseModel):
    """Payload for renaming the field."""

    model_config = ConfigDict(extra="forbid")

    title: str


class LabelRead(BaseModel):
    """A label of the board (ADR-098)."""

    #: The id (a uuid): never changes, says nothing, survives a rename; cards and rules point at it.
    id: str
    name: str
    #: One of the semantic tones (green, red, yellow, blue, neutral) or ``custom`` (then ``hex`` is the colour).
    tone: str
    hex: str | None = None
    position: int
    #: Whether the board draws it as a chip on the cards that carry it (default off for a label that is made now).
    show_on_card: bool = False
    #: How many cards carry it, and how many rules ask for it (by a *Has label ...* condition).
    artifact_count: int
    rule_count: int
    #: Whether it could be deleted now: no rule asks for it (the cards that carry it lose it, after the user confirmed).
    deletable: bool


class LabelsRead(BaseModel):
    """The labels in order."""

    labels: list[LabelRead]


class LabelWrite(BaseModel):
    """Payload for adding a label."""

    model_config = ConfigDict(extra="forbid")

    name: str
    tone: str | None = None
    #: The colour of one's own as ``#RGB`` / ``#RRGGBB``: only with the tone ``custom``, which needs it.
    hex: str | None = None
    show_on_card: bool = False


class LabelUpdate(BaseModel):
    """Payload for changing a label: ``name``, ``tone``, ``show_on_card``, or a combination (at least one)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    tone: str | None = None
    hex: str | None = None
    show_on_card: bool | None = None


class LabelOrder(BaseModel):
    """Payload for putting the labels in a new order: every label exactly once, by name or id."""

    model_config = ConfigDict(extra="forbid")

    labels: list[str] = Field(min_length=1)


class SortCriterion(BaseModel):
    """One criterion of a sort rule (ADR-107): ``key`` (title, number, state, labels, updated, created, in_lane, waiting, running, last_activity, phase), ``direction`` (asc or desc) and,
    for ``state``, ``labels`` and ``phase`` only, ``order``: the ids of the values first to last (what ascending means for them)."""

    model_config = ConfigDict(extra="forbid")

    key: str
    direction: str = "asc"
    order: list[str] | None = None


class SortRule(BaseModel):
    """How the cards of a lane (or the board's default) are ordered: ``mode`` is ``manual`` (the position the user gave by dragging), ``rule`` (the
    ``criteria`` in order, a tie falls to the next) or, for a lane only, ``default`` (what the board's default says). The criteria are kept in
    every mode, so switching back to ``rule`` finds them again."""

    model_config = ConfigDict(extra="forbid")

    mode: str = "manual"
    criteria: list[SortCriterion] = Field(default_factory=list)


class LaneSortRead(SortRule):
    """The rule of one lane: its id (a uuid) and its title."""

    id: str
    name: str


class SortRead(BaseModel):
    """The board's default rule and the rule of every lane, in the order of the lanes (ADR-107)."""

    default: SortRule
    lanes: list[LaneSortRead]


class LaneHeaderShow(BaseModel):
    """What a lane header shows (ADR-115): ``count`` (the number of cards), ``sort`` (the mark of a sorted lane), ``add`` (the plus) and ``collapse``
    (the arrow that folds the lane). Every element is shown unless it was switched off. The lane's context menu is not configurable: it is always there."""

    model_config = ConfigDict(extra="forbid")

    count: StrictBool = True
    sort: StrictBool = True
    add: StrictBool = True
    collapse: StrictBool = True


class LaneHeaderOverride(BaseModel):
    """A lane's own choices: an element that is ``None`` is not decided by the lane, it follows the board's default."""

    model_config = ConfigDict(extra="forbid")

    count: StrictBool | None = None
    sort: StrictBool | None = None
    add: StrictBool | None = None
    collapse: StrictBool | None = None


class LaneHeaderLaneRead(LaneHeaderOverride):
    """The choices of one lane (its id, its title) and what its header shows after the board's default and these choices."""

    id: str
    name: str
    shown: LaneHeaderShow


class LaneHeaderRead(BaseModel):
    """The board's default and the choices of every lane, in the order of the lanes (ADR-115)."""

    default: LaneHeaderShow
    lanes: list[LaneHeaderLaneRead]


class LaneHeaderLaneWrite(LaneHeaderOverride):
    """A lane's choices in a request: the lane by its id or its title."""

    lane: str


class LaneHeaderWrite(BaseModel):
    """The whole set to store: the default and the lanes that decide something themselves; a lane that is not listed follows the default."""

    model_config = ConfigDict(extra="forbid")

    default: LaneHeaderShow = Field(default_factory=LaneHeaderShow)
    lanes: list[LaneHeaderLaneWrite] = Field(default_factory=list)


class LaneSortWrite(SortRule):
    """A lane's rule in a request: the lane by its id or its title."""

    lane: str


class SortWrite(BaseModel):
    """The whole set of rules to store: the default and the lanes that have a rule of their own or ``manual``; a lane that is not listed takes the
    board's default."""

    model_config = ConfigDict(extra="forbid")

    default: SortRule = Field(default_factory=SortRule)
    lanes: list[LaneSortWrite] = Field(default_factory=list)
