"""The operations of the Artifact node's second shape (ADR-154): Operator, then Resource, then what the operation needs.

The node has two shapes of settings in one manifest. A node whose ``operation`` has a value is an old one: it is run by ``engine/artifact_runner.py``
with the settings it always had. A node whose ``operation`` has no value is a new one: its settings are ``operator``, ``object`` and what
they need, and this table says which resources an operator is offered for. The manifest's ``options_by`` of ``object`` is held equal to the table
by a test, and the run and the check before publication read the table, so they cannot differ.

The operators *Get* (ADR-154), *Create* and *Remove* (ADR-155), *Update* (ADR-156) and *Archive* and *Delete* (ADR-157) are built, and with ADR-182 *Get* of the
*Children*, *Start* of the *Processing* of another card and *Wake* of the *Parent*.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from openartifact.graph import artifact_changes
from openartifact.models import NodeKind

GET, CREATE, UPDATE, REMOVE, ARCHIVE, DELETE, START, WAKE = (
    "Get",
    "Create",
    "Update",
    "Remove",
    "Archive",
    "Delete",
    "Start",
    "Wake",
)
BODY, TITLE, COMMENT, LABEL, STATUS, LANE, PARENT, FIELD, PIN, CARD, CHILDREN, PROCESSING = (
    "Body",
    "Title",
    "Comment",
    "Label",
    "Status",
    "Lane",
    "Parent",
    "Artifact field",
    "Pin",
    "Card",
    "Children",
    "Processing",
)
NEWEST, ALL = "Newest", "All"
#: What *Create* of a *Comment* writes: a comment, a question the user answers with text, a question the user answers with yes or no.
COMMENT_AS, QUESTION_AS, YES_NO_AS = "Comment", "Question", "Yes or no"
WRITE_AS = (COMMENT_AS, QUESTION_AS, YES_NO_AS)
#: The operations of the first shape that ask a question (the run ends at the node, ADR-103, ADR-105, ADR-150).
FIRST_SHAPE_QUESTIONS = ("Ask yes or no", "Ask the user")
THIS, ANOTHER = "This artifact", "Another artifact"
#: The two switches that allow deleting a card: the first shape's (``allow_delete``) and the second shape's (``allow_deleting``). A node of one shape never reads the
#: other's.
DELETE_SWITCHES = ("allow_delete", "allow_deleting")
#: The first shape's operation that deletes the card of the run.
FIRST_SHAPE_DELETE = "Delete artifact"

#: For each operator the resources it is offered for (what the editor lists, in this order).
OFFERED: dict[str, tuple[str, ...]] = {
    GET: (BODY, TITLE, COMMENT, LABEL, STATUS, LANE, PARENT, FIELD, PIN, CHILDREN),
    CREATE: (COMMENT, LABEL, CARD),
    UPDATE: (BODY, TITLE, STATUS, LANE, PARENT, FIELD, PIN),
    REMOVE: (LABEL,),
    ARCHIVE: (CARD,),
    DELETE: (CARD,),
    START: (PROCESSING,),
    WAKE: (PARENT,),
}
#: The operators that work on the run's own card or on another one by its number. A comment, a label put on and a new card are not: they
#: are the run's own card's (or nobody's), whatever ``which_card`` was left holding when the operator was changed. *Start* is: it needs another card (a card does
#: not start itself, ADR-182), and the check says so when the choice is left at this card. *Wake* is not: it goes from the run's own card to its parent.
CARD_CHOICE = (GET, UPDATE, REMOVE, ARCHIVE, DELETE, START)
#: The settings that name where the parent goes on when it is woken (*Wake*): its pipeline, stage and action, each by name or id; none of them: where it waits.
PLACE_KEYS = ("place_pipeline", "place_stage", "place_action")


def is_new_shape(config: Mapping[str, Any] | None) -> bool:
    """Whether a node with this config is of the second shape: its ``operation`` (the first shape's setting) has no value."""
    return not (config or {}).get("operation")


def sets_deleting(config: Mapping[str, Any]) -> str | None:
    """The key of ``config`` that makes an Artifact node delete a card, else ``None``: the operator *Delete* (second shape), the operation *Delete artifact*
    (first shape) or a switch that allows deleting turned on. Used where a writer other than the user's own editor puts settings into a node (the assistant, which
    may do nothing that MCP cannot, and MCP deletes nothing). A value is read as the settings would read it, so a spelling that only differs in case or in
    spaces counts; a switch counts as on unless it is off or has no value."""
    for key, name in (("operation", FIRST_SHAPE_DELETE), ("operator", DELETE)):
        given = config.get(key)
        if isinstance(given, str) and given.strip().lower() == name.lower():
            return key
    for key in DELETE_SWITCHES:
        if config.get(key) not in (None, False, "", 0):
            return key
    return None


def value(config: Mapping[str, Any] | None, key: str) -> Any:
    """The node's value of a setting of the second shape: what it holds, else the default of the manifest (these settings are not in the
    effective config while a node holds no value for them)."""
    from openartifact.graph.node_types import (
        node_type,
    )  # the manifests import the engine (their rules), which imports this module

    return node_type(NodeKind.ARTIFACT).value_of(config, key)


def names_another_card(config: Mapping[str, Any] | None) -> bool:
    """Whether the node works on another card than the run's own: the operator takes a choice of card and the choice is another card."""
    return str(value(config, "operator")) in CARD_CHOICE and value(config, "which_card") == ANOTHER


def asks_question(config: Mapping[str, Any] | None) -> bool:
    """Whether the node asks a question, so the run ends at it and the answer goes on after it: *Ask the user* and *Ask yes or no* of the first
    shape, *Create* of a *Comment* written as a question or a yes or no question of the second."""
    if not is_new_shape(config):
        return (config or {}).get("operation") in FIRST_SHAPE_QUESTIONS
    return (
        value(config, "operator") == CREATE
        and value(config, "object") == COMMENT
        and value(config, "write_as") in (QUESTION_AS, YES_NO_AS)
    )


def what_is_written(config: Mapping[str, Any] | None) -> str:
    """``comment`` or ``question``: what *Create* of a *Comment* writes (a yes or no question is a question too)."""
    return "comment" if value(config, "write_as") == COMMENT_AS else "question"


def label_problem(name: str) -> str | None:
    """Why a label name cannot be used (plain words), or ``None``; the name is worked out already."""
    if not name.strip():
        return "Name the label"
    if "\n" in name or "\r" in name:
        return "A label name is one line"
    return None


def update_value_problem(resource: str, text: str) -> str | None:
    """Why a value cannot be given to a resource by *Update* (plain words), or ``None``; the value is worked out already. A card always has a title, a
    status and a lane, so these three cannot be given no value; a text, a field and a parent can (no value is a value: it clears them)."""
    if resource == TITLE and not text.strip():
        return "A card must have a title"
    if resource == STATUS and not text.strip():
        return "Name the status"
    if resource == LANE and not text.strip():
        return "Name the lane"
    if resource == PARENT:
        number = text.strip().lstrip("#")
        if number and not number.isdigit():
            return f"'{number[:40]}' is not the number of a card"
    return None


def problem(config: Mapping[str, Any] | None) -> str | None:
    """What is wrong with the second-shape settings of a node, in plain words (``None``: nothing). Only what the settings alone decide: the
    pair is offered, a field is named, a text or a label is given, a new card has a title, another card has a number. A value that is a
    reference (``${...}``) is not looked at before the run."""
    operator = str(value(config, "operator"))
    resource = str(value(config, "object"))
    if operator not in OFFERED:
        return f"The operator '{operator[:40]}' is not known: use {', '.join(OFFERED)}"
    if resource not in OFFERED[operator]:
        return (
            f"{operator} is not offered for '{resource[:40]}': use {', '.join(OFFERED[operator])}"
        )
    if (
        operator in (GET, UPDATE)
        and resource == FIELD
        and not str(value(config, "field_name") or "").strip()
    ):
        return f"Name the artifact field to {'read' if operator == GET else 'update'}"
    if operator == UPDATE:
        given = str(value(config, "value") or "")
        # a value that is a reference is worked out when the node runs
        if "${" not in given and (message := update_value_problem(resource, given)):
            return message
    if operator == CREATE and resource == COMMENT:
        if (way := str(value(config, "write_as"))) not in WRITE_AS:
            return f"'{way[:40]}' is not a way to write: use {', '.join(WRITE_AS)}"
        if not str(value(config, "value") or "").strip():
            return f"The {what_is_written(config)} is empty"
    if (
        resource == LABEL
        and operator in (CREATE, REMOVE)
        and not str(value(config, "value") or "").strip()
    ):
        return "Name the label"
    if operator == CREATE and resource == CARD:
        try:
            listed = artifact_changes.normalise(value(config, "new_card"))
        except ValueError as error:
            return str(error)
        if message := artifact_changes.run_problem(listed, creating=True):
            return message
    if operator == START and not names_another_card(config):
        return "Start processing works on another card: choose Another artifact and name its number"
    if operator == WAKE:
        named = [str(value(config, key) or "").strip() for key in PLACE_KEYS]
        if (named[1] or named[2]) and not named[0]:
            return "A stage or an action of the parent needs its pipeline"
        if named[2] and not named[1]:
            return "An action of the parent needs its stage"
    if names_another_card(config):
        number = str(value(config, "card_number") or "").strip().lstrip("#")
        if not number:
            return "Name the other card by its number"
        if "${" not in number and not number.isdigit():
            return f"'{number[:40]}' is not the number of a card"
    return None
