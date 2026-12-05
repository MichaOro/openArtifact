"""The extension points of the artifact dialog, the card rules and the artifact fields (ADR-131, addendum 29).

The dialog (``components/create_task_modal.html``) and the card rules (``components/card_rules_modal.html``) are windows of the board page (page id
``board``). Their tabs, the blocks of the Details tab and the footer are page regions the server draws (``regions/artifact_dialog/``,
``regions/card_rules/``); a part with tabs is drawn twice, once for the tab button and once for its panel (see ``TABS_CONTRACT``). The tabs and the
sections of the dialog may carry a module as well; the page plans them once with ``static/js/tasks/dialog-parts.js`` and the
artifact dialog calls the planned functions when it shows a card, so a card costs no import. The built-in keys are pinned against that file by
a test. The rail of the dialog is a slot of its own (``openartifact.artifact-dialog.rail.<group>``, addendum 2) and is not touched.

``openartifact.artifact-fields.field-types`` is a client slot only: the types the fields editor offers besides its own. It is additive; the
kinds of the server (text, number, boolean, choice) are the core's, so a type of this slot is a preset of one of them.
"""

from __future__ import annotations

from openartifact_core import DistributionContext, PageComponent, declare_region

#: The page id the route passes (``page_id``): the dialogs are windows of the board page.
PAGE = "board"
DIALOG_TABS_SLOT = "openartifact.artifact-dialog.tabs"
DIALOG_SECTIONS_SLOT = "openartifact.artifact-dialog.sections"
DIALOG_FOOTER_SLOT = "openartifact.artifact-dialog.footer"
RULES_TABS_SLOT = "openartifact.card-rules.tabs"
FIELD_TYPES_SLOT = "openartifact.artifact-fields.field-types"

#: The tabs of the dialog: key, order, adapt level. The history is the audit trail of the card, so it is locked; the Details and the
#: Comments tabs are what the dialog opens on and what the assistant's jump to a comment needs, so they keep their place.
DIALOG_TABS = (
    ("details", 100, "ordered"),
    ("comments", 200, "ordered"),
    ("history", 300, "locked"),
)
#: The blocks of the Details tab: key, order, adapt level. The title and the body are what the script reads; the labels and the warning
#: (the notes of the last save) are drawn only when a card has them, so the script does without them.
DIALOG_SECTIONS = (
    ("title", 100, "ordered"),
    ("labels", 200, "hidable"),
    ("body", 300, "ordered"),
    ("warning", 400, "hidable"),
)
#: The parts of the footer of the read-only view: the group at the left (back, start processing), close, edit, send a comment. The Save of the
#: form is the footer of the form itself (the shared form macro) and is not part of this region.
DIALOG_FOOTER = (
    ("start", 100, "ordered"),
    ("close", 200, "ordered"),
    ("edit", 300, "ordered"),
    ("comments-send", 400, "ordered"),
)
#: The tabs of the card rules: key, order, adapt level. The rules are what the dialog is for; the script builds the other four panes from
#: their panel when it is there and does without a pane that is not.
RULES_TABS = (
    ("rules", 100, "ordered"),
    ("states", 200, "hidable"),
    ("labels", 300, "hidable"),
    ("sorting", 400, "hidable"),
    ("header", 500, "hidable"),
)

TABS_CONTRACT = (
    "a component's template is drawn twice by the same include, once with dialog_piece == 'tab' (draw the tab button "
    "<button role=tab data-tab=KEY aria-controls=PANEL-ID> inside the tab list) and once with dialog_piece == 'panel' (draw the "
    "role=tabpanel element with that id, hidden unless it is the first); the page's tab list switches them. "
)


def _drawn(
    ctx: DistributionContext, slot: str, folder: str, parts: tuple[tuple[str, int, str], ...]
) -> None:
    for key, order, adapt in parts:
        ctx.contribute(
            slot,
            key,
            PageComponent(f"regions/{folder}/{key.replace('-', '_')}.html"),
            order=order,
            adapt=adapt,
        )


def contribute(ctx: DistributionContext) -> None:
    declare_region(
        ctx,
        DIALOG_TABS_SLOT,
        PAGE,
        "the tabs of the artifact dialog (Details, Comments, History)",
        TABS_CONTRACT
        + "the part's module (optional) runs once when the page loads with ctx {dialog, panel, t, request}; its default export (ctx, config) "
        "returns {show(task), hide()} (both optional), called when the dialog shows a saved card and when it closes",
    )
    _drawn(ctx, DIALOG_TABS_SLOT, "artifact_dialog", DIALOG_TABS)
    declare_region(
        ctx,
        DIALOG_SECTIONS_SLOT,
        PAGE,
        "the blocks of the Details tab of the artifact dialog",
        "a component's template draws one block inside the Details panel after the one before it (the title is [data-view-title], "
        "the body [data-view-body]); its module (optional) runs once with ctx {dialog, t, request}; its default export (ctx, config) "
        "returns {show(task, element)} where element is the part's own [data-artifact-section=KEY] if its template drew one, "
        "called each time the Details view is drawn",
    )
    _drawn(ctx, DIALOG_SECTIONS_SLOT, "artifact_dialog/sections", DIALOG_SECTIONS)
    declare_region(
        ctx,
        DIALOG_FOOTER_SLOT,
        PAGE,
        "the footer of the artifact dialog's read-only view",
        "a component's template draws one element of <footer class=modal__footer> after the one before it; the buttons the dialog's "
        "script reads are [data-view-back], [data-card-action=run], [data-modal-close], [data-view-edit] and [data-comments-send]",
    )
    for key, order, adapt in DIALOG_FOOTER:
        ctx.contribute(
            DIALOG_FOOTER_SLOT,
            key,
            PageComponent(f"regions/artifact_dialog/footer_{key.replace('-', '_')}.html"),
            order=order,
            adapt=adapt,
        )
    declare_region(
        ctx,
        RULES_TABS_SLOT,
        PAGE,
        "the tabs of the card rules window (the rules of a lane and of the board)",
        TABS_CONTRACT
        + "the tab's button carries data-tab and the panel the id the button names; the window shows the tabs of the board's settings and "
        "of a lane's settings by data-tab (rules, states, labels, sorting, header)",
    )
    _drawn(ctx, RULES_TABS_SLOT, "card_rules", RULES_TABS)
    declare_region(
        ctx,
        FIELD_TYPES_SLOT,
        PAGE,
        "the field types the artifact fields editor offers besides its own",
        "a part is a module only (no template, additive: the built-in types cannot be hidden or replaced); its default export (ctx, config) "
        "returns {value, label, base, preset?} with base one of text, number, boolean, single, multi (the kinds of the server) and a preset "
        "of the field's own settings (max_length, min_value, max_value, integer_only, default, options); ctx is {t, request}",
    )
