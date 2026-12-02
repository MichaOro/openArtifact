"""The words and sorts the neighbours of a node are told in (ADR-069 addendum 2): the label of a connector as the editor writes it, the sort of
a connection by the connector it leaves from, the name of a node that links to something."""

from __future__ import annotations

from typing import Any

import pytest

from openartifact.engine import neighbours
from openartifact.graph.node_types import Ports


@pytest.mark.parametrize(
    ("kind", "port", "label"),
    [
        ("code", "pass", "On Pass"),
        ("code", "fail", "On Fail"),
        ("code", "in", "Input"),
        ("code", "no-such-port", "no-such-port"),  # no label: the name itself
        ("no-such-kind", "pass", "pass"),  # a kind this version does not know
    ],
)
def test_a_connector_is_written_as_the_editor_writes_it(kind: str, port: str, label: str) -> None:
    assert neighbours.port_label(kind, port) == label


@pytest.mark.parametrize(
    ("port", "sort"),
    [
        (Ports.PASS, "pass"),
        (Ports.ERROR, "failure"),
        (Ports.FAIL, "failure"),
        (Ports.YES, "branch"),
        (Ports.NO, "branch"),
        (Ports.ELSE, "branch"),
        ("case_3", "branch"),
        (Ports.TOOL, "tool"),
        (Ports.TOOLS, "tool"),
        (Ports.START, "stage"),
        (Ports.END, "stage"),
        (Ports.OUT, "next"),
        (Ports.EACH, "next"),
    ],
)
def test_a_connection_is_sorted_by_the_connector_it_leaves_from(port: str, sort: str) -> None:
    assert neighbours.connection_of(port) == sort


@pytest.mark.parametrize(
    ("node", "name"),
    [
        ({"name": "Build", "label": "Linked", "definition_name": "Definition"}, "Definition"),
        ({"name": "Build", "label": "Linked"}, "Linked"),
        ({"name": "Build"}, "Build"),
        ({}, ""),
        ({"definition_name": "Definition", "placement_number": 2}, "Definition #2"),
        ({"name": "Build", "placement_number": 0}, "Build"),
    ],
)
def test_a_node_is_called_by_what_it_links_to_and_its_number_when_it_has_one(
    node: dict[str, Any], name: str
) -> None:
    assert neighbours.display_name(node) == name


def test_the_connectors_of_a_kind_are_ordered_as_it_lists_them_and_unknown_ones_come_last() -> None:
    assert neighbours._order("code", "pass") < neighbours._order("code", "fail")
    last = neighbours._order("code", "no-such-port")
    assert last > neighbours._order("code", "fail")
    assert neighbours._order("no-such-kind", "pass") == 0
