"""The card labels: the labels the user defines and the ones a card carries, any number of them (ADR-098).

A *label* means nothing to the application: ``Needs review``, ``Bug`` or the name of a project are all the same to it. The user sets and removes
them by hand on a card (and through the API and MCP), a rule can ask for them (*Has label ...*, by id, so a rename changes nothing), and the
board draws them as chips. They are rows of ``card_labels`` and ``task_labels`` (migration 0071).

**Not the marks of a rule:** a rule's action *label* (ADR-071) draws a chip that is computed and stored nowhere; the page calls that a *mark*. A
label here is stored on the card. Neither is the single state of the card (ADR-097).
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any
from uuid import uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.models import CardLabel, Task, TaskLabel
from openartifact.rules.catalog import CARD_TONES
from openartifact.tasks import card_rules
from openartifact.tasks.schemas import CardLabelRef, LabelRead, LabelsRead

NAME_MAX_LENGTH = 24
MAX_LABELS = 100
USED_MESSAGE = "A label that a rule asks for cannot be deleted."


class LabelError(Exception):
    """A change of the labels that is refused; ``code`` is the HTTP status the interfaces answer with."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _clean(value: str) -> str:
    text = value.strip()
    if not text:
        raise LabelError(422, "A label needs a name.")
    if len(text) > NAME_MAX_LENGTH:
        raise LabelError(422, f"A label name has at most {NAME_MAX_LENGTH} characters.")
    if any(unicodedata.category(c).startswith("C") for c in text):
        raise LabelError(422, "A label name must not contain control characters.")
    return text


def _tone(
    tone: str | None, hex_value: str | None, current: tuple[str, str | None] = ("neutral", None)
) -> tuple[str, str | None]:
    """The tone and the colour of one's own to store (``custom`` needs ``hex``), or a :class:`LabelError` (422) with the plain reason."""
    try:
        return card_rules.tone_and_colour(tone, hex_value, tones=CARD_TONES, current=current)
    except ValueError as error:
        raise LabelError(422, str(error)[:1].upper() + str(error)[1:]) from None


async def _rows(session: AsyncSession) -> list[CardLabel]:
    return list(
        (
            await session.scalars(select(CardLabel).order_by(CardLabel.position, CardLabel.name))
        ).all()
    )


def pick_label(rows: list[CardLabel], value: str) -> CardLabel | None:
    """The label a name or an id stands for, or ``None``. In this order: (1) a name written exactly as typed, (2) the **id**, (3) a name with
    trimming and case ignored (names are unique), like the lanes (ADR-090) and the states (ADR-097)."""
    wanted = value.strip()
    exact = next((r for r in rows if r.name == wanted), None)
    if exact is not None:
        return exact
    by_id = next((r for r in rows if r.id.casefold() == wanted.casefold()), None)
    if by_id is not None:
        return by_id
    return next((r for r in rows if r.name.casefold() == wanted.casefold()), None)


async def resolve_labels(session: AsyncSession, values: Iterable[str]) -> list[CardLabel]:
    """The labels a list of names or ids stands for, each once, in the order of the label list. An unknown one is a :class:`LabelError` (422)
    that names it: a label is never made by naming it on a card."""
    rows = await _rows(session)
    chosen: dict[str, CardLabel] = {}
    for value in values:
        label = pick_label(rows, value)
        if label is None:
            known = ", ".join(r.name for r in rows) or "none defined"
            raise LabelError(422, f"Unknown label '{value[:40]}'. Labels: {known}")
        chosen[label.id] = label
    return [r for r in rows if r.id in chosen]


async def labels_of(
    session: AsyncSession, task_ids: Iterable[str]
) -> dict[str, list[CardLabelRef]]:
    """The labels of the given cards by task id, in the order of the label list: one query however many cards there are."""
    ids = list(task_ids)
    found: dict[str, list[CardLabelRef]] = {}
    for start in range(0, len(ids), 500):
        rows = await session.execute(
            select(
                TaskLabel.task_id, CardLabel.id, CardLabel.name, CardLabel.tone, CardLabel.colour
            )
            .join(CardLabel, CardLabel.id == TaskLabel.label_id)
            .where(TaskLabel.task_id.in_(ids[start : start + 500]))
            .order_by(CardLabel.position, CardLabel.name)
        )
        for task_id, label_id, name, tone, colour in rows:
            found.setdefault(task_id, []).append(
                CardLabelRef(id=label_id, name=name, tone=tone, hex=colour)
            )
    return found


async def label_ids_by_task(session: AsyncSession, task_ids: Iterable[str]) -> dict[str, list[str]]:
    """The label ids of the given cards (the fact a rule's *Has label ...* reads); one query."""
    found = await labels_of(session, task_ids)
    return {task_id: [ref.id for ref in refs] for task_id, refs in found.items()}


async def set_labels(
    session: AsyncSession, task: Task, wanted: list[CardLabel]
) -> tuple[list[str], list[str]]:
    """Make ``wanted`` the whole set of the card's labels. Returns the names added and the names taken off (both empty when nothing changed)."""
    have = {ref.id: ref.name for ref in (await labels_of(session, [task.id])).get(task.id, [])}
    want = {label.id: label.name for label in wanted}
    removed = [name for label_id, name in have.items() if label_id not in want]
    added = [name for label_id, name in want.items() if label_id not in have]
    for label_id in have.keys() - want.keys():
        await session.execute(
            delete(TaskLabel).where(TaskLabel.task_id == task.id, TaskLabel.label_id == label_id)
        )
    for label_id in want.keys() - have.keys():
        session.add(TaskLabel(task_id=task.id, label_id=label_id))
    if added or removed:
        await session.flush()
    return added, removed


async def changed_set(
    session: AsyncSession, task: Task, add: Iterable[str], remove: Iterable[str]
) -> list[CardLabel]:
    """The whole set of labels the card carries after putting ``add`` on and taking ``remove`` off (names or ids, ADR-111). An unknown name is
    a :class:`LabelError` (422); a label named in both lists is one too, because the change would contradict itself. A label to take off that
    the card does not carry is no error."""
    adding = await resolve_labels(session, add)
    removing = await resolve_labels(session, remove)
    both = sorted({r.name for r in adding} & {r.name for r in removing})
    if both:
        raise LabelError(422, f"Label {', '.join(both)} is both added and removed")
    gone = {r.id for r in removing}
    have = set((await label_ids_by_task(session, [task.id])).get(task.id, []))
    wanted = (have | {r.id for r in adding}) - gone
    return [r for r in await _rows(session) if r.id in wanted]


async def add_labels(session: AsyncSession, task: Task, label_ids: Iterable[str]) -> list[str]:
    """Put the labels with these ids on the card, keeping the ones it has (a label that is not defined any more is skipped). Returns the names added
    (empty when the card carried them all): what a lane's *Labels* action does for the labels it puts on (ADR-109), never taking a label off."""
    rows = {row.id: row for row in await _rows(session)}
    have = {ref.id for ref in (await labels_of(session, [task.id])).get(task.id, [])}
    added: list[str] = []
    for label_id in dict.fromkeys(label_ids):
        row = rows.get(label_id)
        if row is None or label_id in have:
            continue
        session.add(TaskLabel(task_id=task.id, label_id=label_id))
        added.append(row.name)
    if added:
        await session.flush()
    return added


async def remove_labels(session: AsyncSession, task: Task, label_ids: Iterable[str]) -> list[str]:
    """Remove the labels with these ids from the card (a label that is not defined any more is skipped). Returns the names removed."""
    have = {ref.id: ref.name for ref in (await labels_of(session, [task.id])).get(task.id, [])}
    removed: list[str] = []
    for label_id in label_ids:
        if label_id in have:
            await session.execute(
                delete(TaskLabel).where(
                    TaskLabel.task_id == task.id, TaskLabel.label_id == label_id
                )
            )
            removed.append(have[label_id])
    if removed:
        await session.flush()
    return removed


async def apply_effects(
    session: AsyncSession, task: Task, effects: Mapping[str, str], others: str
) -> tuple[list[str], list[str]]:
    """What a lane's *Labels* action does to a card that enters it (ADR-071 addendum 8): the labels the map takes off (``remove``), every label the
    map does not name when ``others`` is ``remove`` (the ones created later as well: they are read from the card), then the labels it puts on
    (``add``). A label id that is not defined any more does nothing. Returns the names added and the names removed (both empty: nothing changed)."""
    have = [ref.id for ref in (await labels_of(session, [task.id])).get(task.id, [])]
    drop = [
        i for i in have if effects.get(i) == "remove" or (others == "remove" and i not in effects)
    ]
    removed = await remove_labels(session, task, drop) if drop else []
    added = await add_labels(session, task, [i for i, effect in effects.items() if effect == "add"])
    return added, removed


async def tasks_with_all(session: AsyncSession, label_ids: list[str]) -> set[str]:
    """The ids of the cards that carry every one of ``label_ids`` (an empty list: the empty set; the caller does not ask without a label)."""
    holders: set[str] | None = None
    for label_id in label_ids:
        rows = set(
            (
                await session.scalars(
                    select(TaskLabel.task_id).where(TaskLabel.label_id == label_id)
                )
            ).all()
        )
        holders = rows if holders is None else holders & rows
    return holders or set()


def _walk(group: Any) -> Iterable[Any]:
    for item in group.items:
        if item.type == "group":
            yield from _walk(item)
        else:
            yield item


def _named_in(rule: card_rules.Rule) -> set[str]:
    """The label ids a rule names: in a *Has label ...* condition, or in the map of a lane *Labels* action (ADR-109, ADR-071 addendum 8)."""
    named = {
        str(v)
        for condition in _walk(rule.when)
        if condition.field == "label"
        for v in (condition.value if isinstance(condition.value, list) else [condition.value])
    }
    for action in rule.of("labels"):
        named |= {str(x) for x in action.params["labels"]}
    return named


def label_ids_in(rules: card_rules.CardRules) -> dict[str, int]:
    """How many rules name each label (by id) in a *Has label ...* condition, over the rules of every lane and of the board."""
    counted: dict[str, int] = {}
    every = [*rules.board, *(rule for lane in rules.lanes.values() for rule in lane)]
    for rule in every:
        for label_id in _named_in(rule):
            counted[label_id] = counted.get(label_id, 0) + 1
    return counted


def uses_labels(rules: card_rules.CardRules) -> bool:
    """Whether any rule that is on asks about labels (only then are the cards' labels looked up when the rules are read)."""
    every = [*rules.board, *(rule for lane in rules.lanes.values() for rule in lane)]
    return any(r.enabled and any(c.field == "label" for c in _walk(r.when)) for r in every)


async def check_rules(session: AsyncSession, rules: Iterable[card_rules.Rule]) -> None:
    """Refuse (422) a rule that asks for a label that does not exist."""
    known = {r.id for r in await _rows(session)}
    for rule in rules:
        if not _named_in(rule) <= known:
            raise LabelError(422, "A rule asks for a label that does not exist.")


async def effective_labels(session: AsyncSession) -> LabelsRead:
    """The labels in order, each with how many cards carry it and how many rules ask for it."""
    rows = await _rows(session)
    counts = dict(
        (
            await session.execute(
                select(TaskLabel.label_id, func.count())
                .join(Task, Task.id == TaskLabel.task_id)
                .where(Task.technical.is_(False))
                .group_by(TaskLabel.label_id)
            )
        ).all()
    )
    in_rules = label_ids_in(await card_rules.load_rules(session))
    return LabelsRead(
        labels=[
            LabelRead(
                id=row.id,
                name=row.name,
                tone=row.tone,
                hex=row.colour,
                position=row.position,
                show_on_card=row.show_on_card,
                artifact_count=counts.get(row.id, 0),
                rule_count=in_rules.get(row.id, 0),
                deletable=in_rules.get(row.id, 0) == 0,
            )
            for row in rows
        ]
    )


def _check_unique(rows: list[CardLabel], name: str, *, ignoring: str | None = None) -> None:
    for other in rows:
        if other.id != ignoring and other.name.casefold() == name.casefold():
            raise LabelError(422, f'Another label is already called "{other.name}".')


async def create_label(
    session: AsyncSession,
    name: str,
    tone: str | None,
    show_on_card: bool = False,
    hex_value: str | None = None,
) -> LabelsRead:
    """Append a label (at most :data:`MAX_LABELS`). :class:`LabelError` (422) for a bad name, a duplicate or the limit."""
    chosen = _clean(name)
    rows = await _rows(session)
    if len(rows) >= MAX_LABELS:
        raise LabelError(422, f"There are at most {MAX_LABELS} labels.")
    _check_unique(rows, chosen)
    chosen_tone, colour = _tone(tone or "neutral", hex_value)
    session.add(
        CardLabel(
            id=str(uuid4()),
            name=chosen,
            tone=chosen_tone,
            colour=colour,
            position=max((r.position for r in rows), default=-1) + 1,
            show_on_card=show_on_card,
        )
    )
    try:
        await session.commit()
    except IntegrityError as error:  # the same name created at the same time (the unique index)
        await session.rollback()
        raise LabelError(422, f'Another label is already called "{chosen}".') from error
    return await effective_labels(session)


async def update_label(
    session: AsyncSession,
    ref: str,
    name: str | None,
    tone: str | None,
    show_on_card: bool | None = None,
    hex_value: str | None = None,
) -> LabelsRead:
    """Change a label's name, tone and/or whether the board draws it on a card (the id stays; cards and rules follow a rename).

    :class:`LabelError`: 404 unknown, 422 for nothing to change or a bad name or tone.
    """
    rows = await _rows(session)
    label = pick_label(rows, ref)
    if label is None:
        raise LabelError(404, f"Unknown label '{ref[:40]}'")
    if name is None and tone is None and hex_value is None and show_on_card is None:
        raise LabelError(422, "Give a name, a tone, show_on_card, or a combination.")
    chosen = label.name
    if name is not None:
        chosen = _clean(name)
        _check_unique(rows, chosen, ignoring=label.id)
        label.name = chosen
    if tone is not None or hex_value is not None:
        label.tone, label.colour = _tone(tone, hex_value, (label.tone, label.colour))
    if show_on_card is not None:
        label.show_on_card = show_on_card
    try:
        await session.commit()
    except IntegrityError as error:
        await session.rollback()
        raise LabelError(422, f'Another label is already called "{chosen}".') from error
    return await effective_labels(session)


async def reorder_labels(session: AsyncSession, values: list[str]) -> LabelsRead:
    """Put the labels in the order of ``values`` (each a name or an id): every label exactly once, else a :class:`LabelError` (422)."""
    rows = await _rows(session)
    chosen: list[CardLabel] = []
    for value in values:
        label = pick_label(rows, value)
        if label is None:
            raise LabelError(422, f"Unknown label '{value[:40]}'")
        if label in chosen:
            raise LabelError(422, f'The label "{label.name}" is named twice.')
        chosen.append(label)
    missing = [r.name for r in rows if r not in chosen]
    if missing:
        raise LabelError(
            422, f"Every label must be named exactly once; missing: {', '.join(missing)}."
        )
    for index, label in enumerate(chosen):
        label.position = index
    await session.commit()
    return await effective_labels(session)


async def delete_label(session: AsyncSession, ref: str, *, confirm: bool = False) -> LabelsRead:
    """Delete a label. :class:`LabelError`: 404 unknown; 409 while a rule asks for it (the message says how many); 409 while cards carry it unless
    ``confirm`` is true (the message says how many; with ``confirm`` the label is taken off those cards and then deleted)."""
    rows = await _rows(session)
    label = pick_label(rows, ref)
    if label is None:
        raise LabelError(404, f"Unknown label '{ref[:40]}'")
    rules = label_ids_in(await card_rules.load_rules(session)).get(label.id, 0)
    if rules:
        raise LabelError(409, f"{USED_MESSAGE} It is used by {rules} rule(s).")
    cards = (
        await session.scalar(
            select(func.count()).select_from(TaskLabel).where(TaskLabel.label_id == label.id)
        )
        or 0
    )
    if cards and not confirm:
        raise LabelError(
            409,
            f"{cards} card(s) carry this label. Deleting it takes it off them: repeat the request with confirm=true.",
        )
    await session.execute(delete(TaskLabel).where(TaskLabel.label_id == label.id))
    await session.delete(label)
    await session.commit()
    return await effective_labels(session)
