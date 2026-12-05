"""What the example adds to the artifact dialog and to the artifact fields (ADR-131, addendum 29): one tab after the dialog's own (its template draws
the tab button and the panel, its module fills the panel with the card shown) and one field type (a module only: a preset of the number type)."""

from __future__ import annotations

from openartifact.extension import ARTIFACT_DIALOG_TABS_SLOT, ARTIFACT_FIELD_TYPES_SLOT
from openartifact_core import DistributionContext, PageComponent


def contribute(ctx: DistributionContext) -> None:
    ctx.contribute(
        ARTIFACT_DIALOG_TABS_SLOT,
        "notes",
        PageComponent("notes/dialog_tab.html", module="/static/notes/dialog-tab.js"),
        order=400,  # after History (300)
    )
    ctx.contribute(
        ARTIFACT_FIELD_TYPES_SLOT,
        "notes-percent",
        PageComponent("", module="/static/notes/field-type.js"),
        order=100,
    )
