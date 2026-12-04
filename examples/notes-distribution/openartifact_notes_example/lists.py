"""What the example adds to the lists of agents (ADR-131, addendum 25): one column, a part that is only a module (the slot draws nothing on the
server), for the lists named in its configuration."""

from __future__ import annotations

from openartifact.extension import LISTS_COLUMNS_SLOT
from openartifact_core import DistributionContext, PageComponent


def contribute(ctx: DistributionContext) -> None:
    ctx.contribute(
        LISTS_COLUMNS_SLOT,
        "notes",
        PageComponent("", module="/static/notes/agent-column.js", config={"lists": ["agents"]}),
        order=150,  # after the first fact of an agent's card (100), before the second (200)
    )
