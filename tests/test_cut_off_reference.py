"""A reference that was cut off (``${node:ID.data.`` with no closing brace) is an error in the check before publishing (ADR-146)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.test_preflight import _findings
from tests.test_text_handover import _action, hand_client

__all__ = ["hand_client"]  # the fixture of the hand-over tests, used by name


@pytest.mark.parametrize(
    ("cut_off", "shown"),
    [
        (  # the node of the reference does not exist here: the message names it as the readable form does
            "${node:a96a651a-3d4f-4def-97f6-93cbeb1ef658.data.",
            "${node:(deleted node).data.",
        ),
        (
            "Review: ${node:a96a651a-3d4f-4def-97f6-93cbeb1ef658.data.review and more text",
            "${node:(deleted node).data.review and more text",
        ),
        ("${(Ask).data.report", "${(Ask).data.report"),
        ("${input.text", "${input.text"),
    ],
)
def test_the_check_before_publishing_flags_a_reference_that_is_cut_off_in_an_output(
    hand_client: TestClient, cut_off: str, shown: str
) -> None:
    action = _action(hand_client, "Cut", ["text"], {"text": cut_off})
    found = _findings(hand_client, action)
    assert [(f["level"], f["code"]) for f in found] == [("error", "reference_unterminated")]
    assert found[0]["message"] == (
        f"{shown}: the reference is not closed: a '${{' needs a '}}' at the end of the reference"
    )


def test_a_text_with_a_dollar_and_a_closed_reference_or_a_shell_variable_is_no_finding(
    hand_client: TestClient,
) -> None:
    for fine in ("${input.text}", "price: $5 and ${HOME}", "cost ${"):
        action = _action(hand_client, "Fine", ["text"], {"text": fine})
        assert [f["code"] for f in _findings(hand_client, action)] == []
