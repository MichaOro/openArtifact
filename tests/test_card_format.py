"""The card rules' custom colour and the Format action (ADR-071, addendum): a hex colour as a tone of its own, the title and the body of a card drawn
with a colour and effects, the old *Set card as done* kept for the rules that have it."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from openartifact.tasks.card_rules import Rule, normalise_hex
from tests.test_card_rules import card, client, put_lane, rule, visible

__all__ = ["client"]  # the fixture of the card rules, used here by name


@pytest.mark.parametrize(
    ("given", "expected"),
    [("#2e7d32", "#2E7D32"), ("2E7D32", "#2E7D32"), ("#abc", "#AABBCC"), ("  #0F0 ", "#00FF00")],
)
def test_a_hex_colour_is_written_as_upper_case_rrggbb(given: str, expected: str) -> None:
    assert normalise_hex(given) == expected


@pytest.mark.parametrize("bad", ["", "#12", "#12345", "#GGGGGG", "red", "#2E7D32AA", None, 12])
def test_a_hex_colour_that_does_not_fit_is_refused_with_the_way_to_write_it(bad: Any) -> None:
    with pytest.raises(ValueError, match=r"#RGB or #RRGGBB"):
        normalise_hex(bad)


def test_a_colour_rule_takes_the_tone_custom_with_its_hex() -> None:
    parsed = Rule.model_validate(
        {"action": "colour", "params": {"tone": "custom", "hex": "#2e7d32"}}
    )
    assert parsed.actions[0].params == {"tone": "custom", "hex": "#2E7D32", "mode": "fill"}


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"tone": "custom"}, r"colour: a colour is written as #RGB or #RRGGBB"),
        ({"tone": "custom", "hex": "banana"}, r"colour: a colour is written as #RGB or #RRGGBB"),
        ({"tone": "red", "hex": "#FF0000"}, "a hex colour needs the tone 'custom'"),
    ],
)
def test_a_custom_colour_that_does_not_fit_says_why(params: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Rule.model_validate({"action": "colour", "params": params})


def test_a_custom_colour_reaches_the_card_marks(client: TestClient) -> None:
    card(client, "Green")
    put_lane(
        client, "backlog", rule("colour", None, tone="custom", hex="2e7d32", mode="border")
    ).raise_for_status()
    assert visible(client)["Green"]["marks"]["colour"] == {
        "tone": "custom",
        "hex": "#2E7D32",
        "mode": "border",
    }


def test_the_api_refuses_a_bad_hex_with_a_plain_reason(client: TestClient) -> None:
    reply = put_lane(client, "backlog", rule("colour", None, tone="custom", hex="#12"))
    assert reply.status_code == 422
    assert "#RGB or #RRGGBB" in reply.text


def test_a_format_rule_keeps_the_colour_and_the_effects_that_are_on() -> None:
    parsed = Rule.model_validate(
        {
            "action": "format",
            "params": {
                "title": {"bold": True, "strikethrough": True, "italic": False},
                "body": {"tone": "custom", "hex": "#abc"},
            },
        }
    )
    assert parsed.actions[0].params == {
        "title": {"bold": True, "strikethrough": True},
        "body": {"tone": "custom", "hex": "#AABBCC"},
    }


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({}, "choose a colour or an effect"),
        ({"title": {"bold": False}}, "choose a colour or an effect"),
        ({"title": {"bold": "yes"}}, "bold is true or false"),
        ({"title": {"shadow": True}}, "unknown setting 'shadow'"),
        ({"headline": {"bold": True}}, "unknown setting 'headline'"),
        ({"body": {"tone": "custom", "hex": "#12"}}, "format body: a colour is written as"),
        ({"body": {"tone": "pink"}}, "tone is one of"),
        ({"body": {"hex": "#FFF", "bold": True}}, "needs the tone 'custom'"),
    ],
)
def test_a_format_rule_that_does_not_fit_says_why(params: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        Rule.model_validate({"action": "format", "params": params})


def test_a_format_rule_draws_the_title_and_the_body_and_the_first_rule_wins(
    client: TestClient,
) -> None:
    card(client, "Formatted")
    first = rule("format", None, title={"bold": True, "tone": "red"})
    second = rule("format", None, title={"italic": True}, body={"underline": True})
    put_lane(client, "backlog", first, second).raise_for_status()
    marks = visible(client)["Formatted"]["marks"]
    assert marks["format"]["title"] == {
        "tone": "red",
        "hex": None,
        "bold": True,
        "italic": False,
        "strikethrough": False,
        "underline": False,
    }
    assert marks["format"]["body"] is None, "the second rule is not looked at: the first one won"
    assert marks["done"] is False


def test_the_old_set_card_as_done_still_works(client: TestClient) -> None:
    card(client, "Finished")
    put_lane(client, "backlog", {"action": "set_done"}).raise_for_status()
    assert visible(client)["Finished"]["marks"]["done"] is True
    assert client.get("/api/lanes/backlog/rules").json()["rules"][0]["actions"] == [
        {"action": "set_done", "params": {}}
    ]
