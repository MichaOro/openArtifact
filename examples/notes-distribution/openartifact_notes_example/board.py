"""What the example adds to the board (ADR-131, addendum 27): one chip on every card and one item in the board's options menu. Both are parts that
are only a module (the slots draw nothing on the server); the board plans them once and calls their functions per card and per click."""

from __future__ import annotations

from openartifact.extension import BOARD_CARD_PARTS_SLOT, BOARD_MENU_SLOT
from openartifact_core import DistributionContext, PageComponent


def contribute(ctx: DistributionContext) -> None:
    ctx.contribute(
        BOARD_CARD_PARTS_SLOT,
        "notes",
        PageComponent("", module="/static/notes/card-chip.js"),
        order=300,  # after the card's own chips (100) and marks (200)
    )
    ctx.contribute(
        BOARD_MENU_SLOT,
        "notes",
        PageComponent("", module="/static/notes/board-menu.js"),
        order=350,  # between "Show archive" (300) and "Settings" (400)
    )
