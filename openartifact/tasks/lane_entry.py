"""What a lane does to a card that comes into it (ADR-109): the lane rules *Set the state*, *Reset the state*, *Put labels on the card* and *Clear all labels*.

Unlike the marks of the card rules (derived whenever a card is read, ADR-071) these are **stored changes**: when a card enters a lane (dragged or
moved through the API or MCP, created in it, taken out of the archive into it) the state is set or reset and the labels are cleared or put on,
with an entry in the card's history under the actor ``lane rule``. They happen at one place, the service that changes the lane, never in a caller.

A rule that names a state or a label that is not defined any more does nothing. A state the request set
itself (``keep_state``) is not overridden: the user asked for both, the explicit one wins.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from openartifact.activity.recorder import record
from openartifact.activity.schemas import ActivityRead
from openartifact.comments.schemas import Author
from openartifact.models import Task
from openartifact.tasks import card_rules, states
from openartifact.tasks import labels as label_rules

#: Who the history names for these changes (the web page shows it as "Lane rule").
LANE_RULE = Author("system", "lane rule")


async def apply(
    session: AsyncSession, task: Task, *, keep_state: bool = False
) -> tuple[list[ActivityRead], set[str]]:
    """Apply the entry rules of the card's lane (in the caller's transaction, not committed). Returns the history entries to publish after the
    commit and what changed (``state``, ``labels``)."""
    rules = await card_rules.load_rules(session)
    mine = [
        r for r in rules.lanes.get(task.status, []) if r.enabled and r.action in card_rules.ON_ENTRY
    ]
    if not mine:
        return [], set()
    facts = (
        await card_rules.load_facts(
            session,
            [task],
            datetime.now(UTC),
            labels=card_rules.uses_field(rules, "label"),
            phase=card_rules.uses_field(rules, "phase"),
        )
    )[task.id]
    holding = [r for r in mine if card_rules.holds(r, facts)]
    entries: list[ActivityRead] = []
    changed: set[str] = set()

    # The state: a *Set the state* rule names one; *Reset the state* gives the card the default value (a card always has a state, ADR-097).
    # When both hold, the one that names a state wins.
    state_rule = next((r for r in holding if r.action == "set_state"), None)
    reset_rule = next((r for r in holding if r.action == "clear_state"), None)
    if (state_rule is not None or reset_rule is not None) and not keep_state:
        rows = {row.id: row for row in await states.ensure_default(session)}
        if state_rule is not None:
            wanted = rows.get(str(state_rule.params["state"]))
        else:
            wanted = next((r for r in rows.values() if r.is_default), None)
        if wanted is not None and wanted.id != task.state_id:
            before = rows.get(task.state_id or "")
            task.state_id = wanted.id
            await session.flush()
            entries.append(
                await record(
                    session,
                    task.id,
                    "state",
                    LANE_RULE,
                    {"from": before.name if before else None, "to": wanted.name},
                )
            )
            changed.add("state")

    # The labels: *Clear all labels* first, then *Put labels on the card*, so both on one lane replace the labels of the card.
    if any(r.action == "clear_labels" for r in holding):
        carried = (await label_rules.label_ids_by_task(session, [task.id])).get(task.id, [])
        removed = await label_rules.remove_labels(session, task, carried) if carried else []
        if removed:
            entries.append(
                await record(
                    session, task.id, "labels", LANE_RULE, {"added": [], "removed": removed}
                )
            )
            changed.add("labels")
    ids = [str(i) for r in holding if r.action == "add_labels" for i in r.params["labels"]]
    if ids:
        added = await label_rules.add_labels(session, task, ids)
        if added:
            entries.append(
                await record(session, task.id, "labels", LANE_RULE, {"added": added, "removed": []})
            )
            changed.add("labels")
    return entries, changed
