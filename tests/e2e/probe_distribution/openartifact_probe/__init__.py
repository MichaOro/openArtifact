"""A distribution for the browser tests of the board's card slots: one part of ``openartifact.board.card-parts`` and one of
``openartifact.board.card-actions`` whose answers come from values the test sets on the page (``window.__probe``), that is from outside the card."""

from __future__ import annotations

from pathlib import Path

from openartifact.ui.regions.board import CARD_ACTIONS_SLOT, CARD_PARTS_SLOT
from openartifact_core import Distribution, DistributionContext, PageComponent, contribute_assets

STATIC = Path(__file__).parent / "static"


def register(ctx: DistributionContext) -> None:
    ctx.contribute(
        CARD_PARTS_SLOT, "probe", PageComponent("", module="/static/probe/card-chip.js"), order=300
    )
    ctx.contribute(
        CARD_ACTIONS_SLOT,
        "probe",
        PageComponent("", module="/static/probe/card-action.js"),
        order=300,
    )
    contribute_assets(ctx, static=STATIC)


distribution = Distribution("probe", "0.1.0", register, core=">=1.1,<2", needs=("openartifact",))
