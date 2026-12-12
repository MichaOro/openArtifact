"""Every window is a form manifest (ADR-065): each ``modal(...)`` of the templates is a window drawn from a manifest or a named
exception with its reason. A new window that is neither fails here, so the rule is kept by a check and not only by a document."""

from __future__ import annotations

import re
from pathlib import Path

from openartifact.distribution import build_core
from openartifact.graph.manifest import read_all
from openartifact.ui import forms
from openartifact_core import TEMPLATES_SLOT, Registry, directories
from openartifact_core.shell import region_slot

TEMPLATES = Path(__file__).resolve().parent.parent / "openartifact" / "templates"

#: Windows whose fields are a manifest: the id of the dialog -> the form (``ui/forms/<form>.yaml``) or "nodes" (the settings of a
#: node kind, ``graph/nodes/*.yaml``, ADR-053/054).
MANIFEST_WINDOWS = {
    "answer-modal": "answer",  # the window that answers a question to the user (ADR-103)
    "approval-modal": "approval",  # the window that decides a yes/no question (ADR-105)
    "reply-modal": "reply",  # the window that answers a free-text question that carries on in its pipeline (ADR-150)
    "agent-modal": "agent",  # the window of the agents list
    "credential-modal": "credential",
    "graph-modal": "action",  # the window of the pipeline list and of the action list (form: pipeline or action)
    "guard-modal": "guard",
    "node-modal": "nodes",
    "node-window": "nodes",  # the node window with two registers that replaces the inspector kind by kind: its Settings register is drawn from the kind's manifest (ADR-053, addendum of card 456)
    "guard-inputs-modal": "nodes",  # what a guard's place gives the inputs of its action: the setting input_values of the action kind's manifest (ADR-177 §5.7)
}

#: Handmade windows that are allowed, each with why. A window moves out of this list when it becomes a manifest (the owner schedules
#: that, or a change that rebuilds it does); a new window is never added here without a reason that is one of the first three.
EXCEPTIONS = {
    # a question or a notice, no fields
    "confirm-modal": "a question (the shared confirm component)",
    "leave-modal": "a question (the shared leave component)",
    "token-modal": "shows a token once, no fields to fill in",
    "version-modal": "displays a published version of an agent, read-only",
    "children-overlay-modal": "displays the children of a card as rows to open, no fields (ADR-095 add.4)",
    "workbench-modal": "displays the files kept with a card as a tree and the text of the picked one, no fields; the user can only upload a file (a button, dropped files) and remove an uploaded one (card #241, #368, ADR-123)",
    "help-modal": "displays the help document of a setting (the (i) of a field), read-only, no fields",
    "reader-modal": "displays one long text as large as the window allows, read-only (ADR-096)",
    "system-modal": "displays what the system reports (the executions it ended, to open, rerun or acknowledge, and the findings of the start, to acknowledge) as rows in two sections, no fields (ADR-106 add.3, card #295)",
    # one choice or one name (binding rule 3: the name is the title)
    "guard-attach-modal": "a picker: attach an existing guard or make a new one; a guard whose action takes inputs adds the setting input_values of the action kind's manifest, as guard-inputs-modal (ADR-177)",
    "workbench-draft-modal": "a picker: the text files chosen for a card that is being created, kept in the browser until the card exists, no fields (ADR-123 addendum)",
    "new-modal": "a name dialog (the name goes into the title when it is migrated)",
    "watch-modal": "a picker: the kinds of notice to watch a card for, as checkboxes the server lists, no text fields (ADR-149)",
    # still handmade, waiting for a manifest (the owner schedules them; see the list in guides/extending.md)
    "provider-modal": "to migrate: the LLM provider dialog (text, a credential chooser and a model list)",
    "retention-modal": "to migrate: the retention rule (a rule tree and a select)",
    "card-rules-modal": "to migrate: the rules of a lane and of the board (a rule tree and a select; the frame of retention-modal)",
    "fields-modal": "to migrate: the artifact fields dialog (a rows widget with add, remove and order)",
    "create-task-modal": "to migrate: the create-artifact dialog (its fields are dynamic)",
}

MODAL = re.compile(r"\{%-?\s*call\s+modal\(\s*(?:\"([a-z0-9-]+)\"|([a-z_]+))")
#: A manifest window is made by the shared macro ``{{ manifest_modal("id", ...) }}`` (templates/components/manifest_modal.html).
MANIFEST_MODAL = re.compile(r"\{\{\s*manifest_modal\(\s*\"([a-z0-9-]+)\"")


def _windows() -> dict[str, list[str]]:
    """The windows the templates declare: id -> the files. A window whose id is a macro parameter (the shared dialogs) is named
    by the parameter and checked through the macro's own callers below."""
    found: dict[str, list[str]] = {}
    for path in sorted(TEMPLATES.rglob("*.html")):
        if path.name == "modal.html":  # the macro itself (its usage example is a comment)
            continue
        text = path.read_text(encoding="utf-8")
        for literal, variable in MODAL.findall(text):
            found.setdefault(literal or f"<{variable}>", []).append(path.name)
        for literal in MANIFEST_MODAL.findall(text):
            found.setdefault(literal, []).append(path.name)
    return found


def unknown_windows(core: Registry) -> dict[str, list[str]]:
    """The windows of the templates that the components of the region ``windows`` of ``core`` draw (the dialogs every page carries,
    from any distribution) and that are neither a manifest window nor a named exception: id -> the template files."""
    directories_ = [d for _, d in directories(core, TEMPLATES_SLOT)]
    unknown: dict[str, list[str]] = {}
    for contribution in core.contributions(region_slot("windows")):
        name = contribution.value.template
        path = next(d / name for d in directories_ if (d / name).is_file())
        text = path.read_text(encoding="utf-8")
        found = [lit or f"<{var}>" for lit, var in MODAL.findall(text)] + MANIFEST_MODAL.findall(
            text
        )
        for window in found:
            if window not in MANIFEST_WINDOWS and window not in EXCEPTIONS and window != "<id>":
                unknown.setdefault(window, []).append(name)
    return unknown


def test_every_window_of_the_shell_is_a_manifest_window_or_a_named_exception() -> None:
    """The windows every page carries come from the region ``windows`` (ADR-131, addendum 9): the rule reaches those of any distribution."""
    core = build_core()
    assert [c.key for c in core.contributions(region_slot("windows"))], "the region has windows"
    assert unknown_windows(core) == {}


def test_every_window_is_a_form_manifest_or_a_named_exception() -> None:
    shared = {
        "<id>": "the macros of the shared dialogs (confirm, leave, name dialogs): exceptions above"
    }
    unknown = {
        window: files
        for window, files in _windows().items()
        if window not in MANIFEST_WINDOWS and window not in EXCEPTIONS and window not in shared
    }
    assert not unknown, (
        f"a window that is neither a form manifest nor a named exception: {unknown}. Describe it in ui/forms/<name>.yaml and draw it with "
        "FormView (ADR-065); only a question, a display-only window or a picker is an exception, with its reason in this test."
    )


def test_a_manifest_window_has_its_manifest_and_an_exception_is_still_a_window() -> None:
    windows = _windows()
    node_kinds = {m.kind for m in read_all()}
    assert node_kinds, "the node manifests exist"
    for window, form in MANIFEST_WINDOWS.items():
        assert window in windows, (
            f"{window} is no longer in a template: take it out of MANIFEST_WINDOWS"
        )
        if form != "nodes":
            assert form in forms.FORMS, f"{window}: no form manifest ui/forms/{form}.yaml"
    for window, why in EXCEPTIONS.items():
        assert why.strip(), window
        # shared dialogs are made by macros with a parameter id: their literal ids are in no template, so they are not checked here
        if window in {"confirm-modal", "leave-modal", "new-modal"}:
            continue
        assert window in windows, f"{window} is no longer in a template: take it out of EXCEPTIONS"
        assert window not in MANIFEST_WINDOWS
