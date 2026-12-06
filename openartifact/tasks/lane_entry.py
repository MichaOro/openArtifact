"""What a lane does to a card that comes into it (ADR-109): the lane actions *Set the state* and *Labels* (a rule may have several actions, they run in the order of the rule).

Unlike the marks of the card rules (derived whenever a card is read, ADR-071) these are **stored changes**: when a card enters a lane (dragged or
moved through the API or MCP, created in it, taken out of the archive into it) the state is set and the labels are put on or taken off,
with an entry in the card's history under the actor ``lane rule``. They happen at one place, the service that changes the lane, never in a caller.

A rule that also has *Notify* tells that it was executed on the card (ADR-145): the notice waits in ``session.info`` until the caller has committed
(:meth:`TaskService._tell_rules`), so a change that is rolled back tells nothing; a hidden technical card tells nothing.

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
        r for r in rules.lanes.get(task.status, []) if r.enabled and r.has(*card_rules.ON_ENTRY)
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
    entries: list[ActivityRead] = []
    changed: set[str] = set()
    state_done = False

    # The rules in the order of the lane, the actions of each in the order of the rule: every stored change builds on what the one before it left.
    for rule in (r for r in mine if card_rules.holds(r, facts)):
        if rule.has("notify") and not task.technical:
            session.info.setdefault(card_rules.NOTICES, []).append(
                card_rules.Notice(
                    rule.name,
                    card_rules.position_of(rules, task.status, rule),
                    card_rules.card_link(task.number),
                )
            )
        for item in rule.actions:
            if item.action == "set_state" and not state_done:
                state_done = True  # the first holding *Set the state* wins
                if keep_state:
                    continue
                rows = {row.id: row for row in await states.ensure_default(session)}
                wanted = rows.get(str(item.params["state"]))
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
            elif item.action == "labels":
                added, removed = await label_rules.apply_effects(
                    session, task, item.params["labels"], item.params["others"]
                )
                if added or removed:
                    entries.append(
                        await record(
                            session,
                            task.id,
                            "labels",
                            LANE_RULE,
                            {"added": added, "removed": removed},
                        )
                    )
                    changed.add("labels")
    return entries, changed
