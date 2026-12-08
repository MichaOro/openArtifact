"""The operations of the Artifact node's second shape (ADR-154): Operator, then Resource, then what the operation needs.

The node has two shapes of settings in one manifest. A node whose ``operation`` has a value is an old one: it is run by ``engine/artifact_runner.py``
with the settings it always had. A node whose ``operation`` has no value is a new one: its settings are ``operator``, ``object`` and what
they need, and this table says which resources an operator is offered for. The manifest's ``options_by`` of ``object`` is held equal to the table
by a test, and the run and the check before publication read the table, so they cannot differ.

Only the operator *Get* is built; the others are added to :data:`OFFERED` with their step.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from openartifact.models import NodeKind

GET = "Get"
BODY, TITLE, COMMENT, LABEL, STATUS, LANE, PARENT, FIELD, PIN = (
    "Body",
    "Title",
    "Comment",
    "Label",
    "Status",
    "Lane",
    "Parent",
    "Artifact field",
    "Pin",
)
NEWEST, ALL = "Newest", "All"
THIS, ANOTHER = "This artifact", "Another artifact"

#: For each operator the resources it is offered for (what the editor lists, in this order).
OFFERED: dict[str, tuple[str, ...]] = {
    GET: (BODY, TITLE, COMMENT, LABEL, STATUS, LANE, PARENT, FIELD, PIN),
}


def is_new_shape(config: Mapping[str, Any] | None) -> bool:
    """Whether a node with this config is of the second shape: its ``operation`` (the first shape's setting) has no value."""
    return not (config or {}).get("operation")


def value(config: Mapping[str, Any] | None, key: str) -> Any:
    """The node's value of a setting of the second shape: what it holds, else the default of the manifest (these settings are not in the
    effective config while a node holds no value for them)."""
    from openartifact.graph.node_types import (
        node_type,
    )  # the manifests import the engine (their rules), which imports this module

    return node_type(NodeKind.ARTIFACT).value_of(config, key)


def problem(config: Mapping[str, Any] | None) -> str | None:
    """What is wrong with the second-shape settings of a node, in plain words (``None``: nothing). Only what the settings alone decide: the
    pair is offered, a field is named, another card has a number. A value that is a reference (``${...}``) is not looked at before the run."""
    operator = str(value(config, "operator"))
    resource = str(value(config, "object"))
    if operator not in OFFERED:
        return f"The operator '{operator[:40]}' is not known: use {', '.join(OFFERED)}"
    if resource not in OFFERED[operator]:
        return (
            f"{operator} is not offered for '{resource[:40]}': use {', '.join(OFFERED[operator])}"
        )
    if operator == GET and resource == FIELD and not str(value(config, "field_name") or "").strip():
        return "Name the artifact field to read"
    if value(config, "which_card") == ANOTHER:
        number = str(value(config, "card_number") or "").strip().lstrip("#")
        if not number:
            return "Name the other card by its number"
        if "${" not in number and not number.isdigit():
            return f"'{number[:40]}' is not the number of a card"
    return None
